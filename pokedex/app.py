"""The runtime: one main thread, one event queue, workers that post back.

The main thread takes items off the queue, hands each to the Core (see
``core.py``) and carries out the Commands it returns: drawing on the Display,
starting workers, asking the Narrator, powering off. What happens, and in what
order Device, the GestureDetector and the Preview pacing see each item, is the
Core's to decide; this module only moves items and Commands between the Core
and the ports.

Slow work (starting the camera, Capture and Recognition) runs in worker threads
that post their results back as events; Voices and Readings run in the
Narrator's threads, which post back the same way. A ticker thread posts
``Tick(now)`` from the Clock about every 50 ms. Raw button edges are posted as
they come. No asyncio, no extra processes.

A Scan's worker calls ``recognise`` (see ``recognition.py``), which does the
Capture and the Recognition and decides whether a Match is uncertain. The
worker only turns the outcome into events: ``Captured`` once the Frame is
taken, then ``Recognised`` with the Entry in every Language (Device needs them
all for a Hold) or ``ScanFailed`` with the cause. Any other error in it is a
Scan failure with cause unknown: the app stays up.

A frame can take longer to draw than a Tick lasts (about 190 ms on a Pi 3B+).
Ticks that queue up back to back while one is drawn are handled as the last
of them (``take``): every Tick rule is "now has passed X", so the earlier ones
add nothing, and skipping them keeps a button edge from waiting behind a
backlog of stale frames. Every other item is handled, in order.

Once the camera has started, its worker becomes the Preview worker: it waits
for an ``AskPreview``, takes one picture and posts it back; the main thread
hands it to the Core with the Clock time it is handled at. The Core asks on a
Tick or right after a picture arrives, so the Preview never adds a thread that
sleeps on the Clock. If the camera fails to give a picture the Preview stops and
Idle stays plain; a Capture can still try.
"""

import logging
import queue
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PIL.Image import Image

from pokedex import screens
from pokedex.config import Config
from pokedex.core import AskPreview, Command, Core, Draw, Item, PreviewPicture
from pokedex.device import (
    CameraReady,
    Captured,
    Event,
    LoadVoice,
    PowerOff,
    Recognised,
    ScanFailed,
    StartCamera,
    StartReading,
    StartScan,
    StopReading,
    Tick,
)
from pokedex.dex import Dex
from pokedex.language import Language
from pokedex.narrator import Narrator
from pokedex.ports import Ports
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
class _UnstampedPicture:
    """A Preview picture from the Preview worker; the main loop stamps it with the Clock
    time it is handled, making it Core's ``PreviewPicture``."""

    picture: Image


# What the main loop takes off the queue: Core's Items, plus what only the runtime handles.
type _Queued = Item | _UnstampedPicture | _Stop | _WorkerCrashed


def take[T](items: Sequence[T]) -> tuple[T, list[T]]:
    """The next of ``items`` to handle, and those left after it.

    Of Ticks at the front back to back, only the last is taken; the others are dropped.
    """
    first = 0
    while first + 1 < len(items) and all(isinstance(i, Tick) for i in items[first : first + 2]):
        first += 1
    return items[first], list(items[first + 1 :])


class App:
    def __init__(self, config: Config, ports: Ports, dex: Dex) -> None:
        self._config = config
        self._ports = ports
        self._dex = dex
        self._queue: queue.Queue[_Queued] = queue.Queue()
        self._pending: list[_Queued] = []  # taken off the queue, not handled yet
        self._stopping = threading.Event()
        self._core = Core(config)
        self._preview_wanted = threading.Event()  # the Preview worker may take a picture
        cache = ReadingCache(
            config.paths.data_dir / READINGS_DIR, cap_bytes=config.reading.cache_cap_mb * 1_000_000
        )
        self._narrator = Narrator(
            ports.synth, ports.speaker, config.language.voices, cache, self._post
        )

    def run(self) -> None:
        """Run until ``stop()``. An unexpected error ends the process (systemd restarts it)."""
        commands = self._core.start(now=self._ports.clock.now())
        # Listen before the first screen, so a push during Starting up is queued, not lost.
        self._ports.button.listen(self._queue.put)
        self._narrator.start()
        self._carry_out(commands)
        self._spawn("ticker", self._tick_forever)
        while True:
            match self._take():
                case _Stop():
                    return
                case _WorkerCrashed(error):
                    raise error
                case _UnstampedPicture(picture):  # the time it is handled, for the next ask
                    at = self._ports.clock.now()
                    self._carry_out(self._core.handle(PreviewPicture(picture, at)))
                case item:
                    self._carry_out(self._core.handle(item))

    def stop(self) -> None:
        """Ask the main loop to return. Safe from any thread."""
        self._stopping.set()
        self._queue.put(_Stop())

    def _take(self) -> _Queued:
        """The next item to handle, waiting for one if there is none (see ``take``)."""
        if not self._pending:
            self._pending.append(self._queue.get())
        while True:
            try:
                self._pending.append(self._queue.get_nowait())
            except queue.Empty:
                break
        item, self._pending = take(self._pending)
        return item

    def _post(self, event: Event | _UnstampedPicture) -> None:
        self._queue.put(event)

    def _carry_out(self, commands: list[Command]) -> None:
        for command in commands:
            match command:
                case Draw(render, picture):
                    image = screens.render(
                        render.screen,
                        render.language,
                        render.overlay,
                        render.voice_loading,
                        preview=picture,
                        panel=self._config.display.size,
                    )
                    self._ports.display.show(image)
                case AskPreview():
                    self._preview_wanted.set()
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

    def _start_camera(self) -> None:
        self._ports.camera.start()
        self._post(CameraReady())
        if self._core.preview_on:
            self._preview_forever()

    def _preview_forever(self) -> None:
        """Take a Preview picture on each ``AskPreview``, and post it."""
        while True:
            self._preview_wanted.wait()
            self._preview_wanted.clear()
            try:
                picture = self._ports.camera.preview()
            except Exception:
                log.exception("the Preview stopped")
                return
            self._post(_UnstampedPicture(picture))

    def _scan(self, scan_id: int) -> None:
        """Post the Scan's outcome: for a Match, its Entry in every Language (Device needs them
        all for a Hold). Whatever goes wrong becomes a Scan failure; the app stays up."""
        try:
            result = recognise(
                camera=self._ports.camera,
                vision=self._ports.vision,
                embedder=self._ports.embedder,
                dex=self._dex,
                threshold=self._config.recognition.confidence_threshold,
                margin_threshold=self._config.recognition.margin_threshold,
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
