"""The runtime: one main thread, one event queue, workers that post back.

The main thread owns all state. It takes events off the queue, runs them
through ``device.step`` and carries out the effects. Slow work (starting the
camera, Capture and Recognition) runs in worker threads that post their
results back as events; Voices and Readings run in the Narrator's threads,
which post back the same way. A ticker thread posts ``Tick(now)`` from the Clock
about every 50 ms. Raw button edges go through the GestureDetector on the
main thread, and so does each Tick, so it can report a push still in
progress; Device only ever sees Gestures. No asyncio, no extra processes.

A Scan's worker calls ``recognise`` (see ``recognition.py``), which does the
Capture and the Recognition and decides whether a Match is uncertain. The
worker only turns the outcome into events: ``Captured`` once the Frame is
taken, then ``Recognised`` with the Entry in every Language (Device needs them
all for a Hold) or ``ScanFailed`` with the cause. Any other error in it is a
Scan failure with cause unknown: the app stays up.

A frame can take longer to draw than a Tick lasts (about 190 ms on a Pi 3B+).
Ticks that queue up back to back while one is drawn are handled as the last
of them: every Tick rule is "now has passed X", so the earlier ones add
nothing, and skipping them keeps a button edge from waiting behind a backlog
of stale frames. Every other item is handled, in order.

The Preview bypasses Device: its pictures are not events. Device only says,
in each ``Render``, whether the Preview shows under that screen. Once the
camera has started, its worker becomes the Preview worker: it waits to be
asked, takes one picture and posts it back. When to ask, and which pictures
are drawn, is ``PreviewPacing``'s to decide (see ``preview.py``); the main
thread asks on a Tick or right after a picture arrives, so the Preview never
adds a thread that sleeps on the Clock. If the camera fails to give a picture
the Preview stops and Idle stays plain; a Capture can still try.
"""

import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass

from PIL.Image import Image

from pokedex import device, screens
from pokedex.config import Config
from pokedex.device import (
    CameraReady,
    Captured,
    Effect,
    Event,
    LoadVoice,
    PowerOff,
    Recognised,
    Render,
    ScanFailed,
    StartCamera,
    StartReading,
    StartScan,
    StopReading,
    Tick,
)
from pokedex.dex import Dex
from pokedex.gestures import GestureDetector
from pokedex.language import Language
from pokedex.narrator import Narrator
from pokedex.ports import ButtonEdge, Ports
from pokedex.preview import PreviewPacing
from pokedex.reading_cache import READINGS_DIR, ReadingCache
from pokedex.recognition import Cause, Match, ScanFailure, recognise

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Stop:
    pass


@dataclass(frozen=True)
class _WorkerCrashed:
    error: BaseException


@dataclass(frozen=True)
class _PreviewPicture:
    picture: Image


type _Item = Event | ButtonEdge | _Stop | _WorkerCrashed | _PreviewPicture


class App:
    def __init__(self, config: Config, ports: Ports, dex: Dex) -> None:
        self._config = config
        self._ports = ports
        self._dex = dex
        self._queue: queue.Queue[_Item] = queue.Queue()
        self._stopping = threading.Event()
        self._next: _Item | None = None
        self._preview = PreviewPacing(config.camera.preview_fps)
        self._preview_wanted = threading.Event()  # the Preview worker may take a picture
        cache = ReadingCache(
            config.paths.data_dir / READINGS_DIR, cap_bytes=config.reading.cache_cap_mb * 1_000_000
        )
        self._narrator = Narrator(
            ports.synth, ports.speaker, config.language.voices, cache, self._post
        )

    def run(self) -> None:
        """Run until ``stop()``. An unexpected error ends the process (systemd restarts it)."""
        state, effects = device.start(
            self._config.language.boot,
            now=self._ports.clock.now(),
            timing=self._config.timing,
            panel=self._config.display.size,
        )
        gestures = GestureDetector(
            hold_s=self._config.gestures.hold_s, long_hold_s=self._config.gestures.long_hold_s
        )
        # Listen before the first screen, so a push during Starting up is queued, not lost.
        self._ports.button.listen(self._queue.put)
        self._narrator.start()
        self._carry_out(effects)
        self._spawn("ticker", self._tick_forever)
        while True:
            item = self._take()
            match item:
                case _Stop():
                    return
                case _WorkerCrashed(error):
                    raise error
                case ButtonEdge():
                    gestures, detected = gestures.edge(item)
                    for gesture in detected:
                        state, effects = device.step(state, gesture)
                        self._carry_out(effects)
                case Tick(now):
                    state, effects = device.step(state, item)
                    self._carry_out(effects)
                    gestures, detected = gestures.tick(now)
                    for gesture in detected:
                        state, effects = device.step(state, gesture)
                        self._carry_out(effects)
                    self._ask_for_preview(now)
                case _PreviewPicture(picture):
                    self._show_preview(picture)
                case _:
                    state, effects = device.step(state, item)
                    self._carry_out(effects)

    def stop(self) -> None:
        """Ask the main loop to return. Safe from any thread."""
        self._stopping.set()
        self._queue.put(_Stop())

    def _take(self) -> _Item:
        """The next item to handle; of Ticks queued back to back, only the last."""
        if self._next is not None:
            item, self._next = self._next, None
        else:
            item = self._queue.get()
        while isinstance(item, Tick):
            try:
                following = self._queue.get_nowait()
            except queue.Empty:
                break
            if not isinstance(following, Tick):
                self._next = following
                break
            item = following
        return item

    def _post(self, event: Event) -> None:
        self._queue.put(event)

    def _carry_out(self, effects: list[Effect]) -> None:
        for effect in effects:
            match effect:
                case Render():
                    self._draw(effect, self._preview.drawing(effect))
                case StartCamera():
                    self._spawn("camera", self._start_camera)
                case StartScan(scan_id):
                    self._spawn("scan", lambda: self._scan(scan_id))
                case LoadVoice(language):
                    self._narrator.load(language)
                case StartReading(reading_id, entry, language):
                    self._narrator.read(reading_id, entry, language)
                case StopReading():
                    self._narrator.stop()
                case PowerOff():
                    self._ports.power.poweroff()

    def _draw(self, render: Render, picture: Image | None) -> None:
        image = screens.render(
            render.screen,
            render.language,
            render.overlay,
            render.voice_loading,
            preview=picture,
            panel=self._config.display.size,
        )
        self._ports.display.show(image)

    def _start_camera(self) -> None:
        self._ports.camera.start()
        self._post(CameraReady())
        if self._preview.on:
            self._preview_forever()

    def _preview_forever(self) -> None:
        """Take a Preview picture each time the main thread asks for one, and post it."""
        while True:
            self._preview_wanted.wait()
            self._preview_wanted.clear()
            try:
                picture = self._ports.camera.preview()
            except Exception:
                log.exception("the Preview stopped")
                return
            self._post(_PreviewPicture(picture))

    def _ask_for_preview(self, now: float) -> None:
        if self._preview.ask(now):
            self._preview_wanted.set()

    def _show_preview(self, picture: Image) -> None:
        """Draw the screen on screen again over ``picture``, unless it is to be dropped."""
        shown = self._preview.arrived(picture)
        if shown is not None:
            self._draw(shown, picture)
        self._ask_for_preview(self._ports.clock.now())  # without waiting for the next Tick

    def _scan(self, scan_id: int) -> None:
        """Post the Scan's outcome: for a Match, its Entry in every Language (Device needs them
        all for a Hold). Whatever goes wrong becomes a Scan failure; the app stays up."""
        try:
            result = recognise(
                camera=self._ports.camera,
                vision=self._ports.vision,
                dex=self._dex,
                threshold=self._config.recognition.confidence_threshold,
                on_captured=lambda: self._post(Captured(scan_id)),
            )
            if isinstance(result, Match):
                entries = {
                    lang: self._dex.entry(result.dex_number, result.form, lang) for lang in Language
                }
                self._post(Recognised(scan_id, entries, result.uncertain))
            else:
                self._post(Recognised(scan_id, None))
        except ScanFailure as failure:
            log.warning("scan %d failed: %s", scan_id, failure)
            self._post(ScanFailed(scan_id, failure.cause))
        except Exception:
            log.exception("scan %d crashed", scan_id)
            self._post(ScanFailed(scan_id, Cause.UNKNOWN))

    def _tick_forever(self) -> None:
        clock = self._ports.clock
        while not self._stopping.is_set():
            clock.sleep(self._config.timing.tick_s)
            self._post(Tick(clock.now()))

    def _spawn(self, name: str, work: Callable[[], None]) -> None:
        def guarded() -> None:
            try:
                work()
            except BaseException as error:
                log.exception("worker %s crashed", name)
                self._queue.put(_WorkerCrashed(error))

        threading.Thread(target=guarded, name=name, daemon=True).start()
