"""The runtime: one main thread, one event queue, workers that post back.

The main thread owns all state. It takes events off the queue, runs them
through ``device.step`` and carries out the effects. Slow work (starting the
camera, later Recognition and Readings) runs in worker threads that post their
results back as events. A ticker thread posts ``Tick(now)`` from the Clock
about every 50 ms. Raw button edges go through the GestureDetector on the
main thread; Device only ever sees Gestures. No asyncio, no extra processes.
"""

import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass

from pokedex import device, screens
from pokedex.config import Config
from pokedex.device import (
    CameraReady,
    Captured,
    Effect,
    Event,
    Recognised,
    Render,
    StartCamera,
    StartScan,
    Tick,
)
from pokedex.dex import Dex
from pokedex.gestures import GestureDetector
from pokedex.language import Language
from pokedex.ports import ButtonEdge, Ports
from pokedex.recognition import Match, recognise

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Stop:
    pass


@dataclass(frozen=True)
class _WorkerCrashed:
    error: BaseException


class App:
    def __init__(self, config: Config, ports: Ports, dex: Dex) -> None:
        self._config = config
        self._ports = ports
        self._dex = dex
        self._queue: queue.Queue[Event | ButtonEdge | _Stop | _WorkerCrashed] = queue.Queue()
        self._stopping = threading.Event()

    def run(self) -> None:
        """Run until ``stop()``. An unexpected error ends the process (systemd restarts it)."""
        state, effects = device.start(self._config.language.boot)
        self._carry_out(effects)
        gestures = GestureDetector(hold_s=self._config.gestures.hold_s)
        self._ports.button.listen(self._queue.put)
        self._spawn("ticker", self._tick_forever)
        while True:
            item = self._queue.get()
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
                case _:
                    state, effects = device.step(state, item)
                    self._carry_out(effects)

    def stop(self) -> None:
        """Ask the main loop to return. Safe from any thread."""
        self._stopping.set()
        self._queue.put(_Stop())

    def _post(self, event: Event) -> None:
        self._queue.put(event)

    def _carry_out(self, effects: list[Effect]) -> None:
        for effect in effects:
            match effect:
                case Render(screen, language):
                    self._ports.display.show(screens.render(screen, language))
                case StartCamera():
                    self._spawn("camera", self._start_camera)
                case StartScan(scan_id):
                    self._spawn("scan", lambda: self._scan(scan_id))

    def _start_camera(self) -> None:
        self._ports.camera.start()
        self._post(CameraReady())

    def _scan(self, scan_id: int) -> None:
        frame = self._ports.camera.capture()
        self._post(Captured(scan_id))
        result = recognise(frame, vision=self._ports.vision, dex=self._dex)
        entries = None
        if isinstance(result, Match):
            entries = {
                lang: self._dex.entry(result.dex_number, result.form, lang) for lang in Language
            }
        self._post(Recognised(scan_id, entries))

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
