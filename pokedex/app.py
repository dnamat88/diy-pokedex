"""The runtime: one main thread, one event queue, workers that post back.

The main thread owns all state. It takes events off the queue, runs them
through ``device.step`` and carries out the effects. Slow work (starting the
camera, later Recognition and Readings) runs in worker threads that post their
results back as events. A ticker thread posts ``Tick(now)`` from the Clock
about every 50 ms. No asyncio, no extra processes.
"""

import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass

from pokedex import device, screens
from pokedex.config import Config
from pokedex.device import CameraReady, Effect, Event, Render, StartCamera, Tick
from pokedex.ports import Ports

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Stop:
    pass


@dataclass(frozen=True)
class _WorkerCrashed:
    error: BaseException


class App:
    def __init__(self, config: Config, ports: Ports) -> None:
        self._config = config
        self._ports = ports
        self._queue: queue.Queue[Event | _Stop | _WorkerCrashed] = queue.Queue()
        self._stopping = threading.Event()

    def run(self) -> None:
        """Run until ``stop()``. An unexpected error ends the process (systemd restarts it)."""
        state, effects = device.start(self._config.language.boot)
        self._carry_out(effects)
        self._spawn("ticker", self._tick_forever)
        while True:
            item = self._queue.get()
            match item:
                case _Stop():
                    return
                case _WorkerCrashed(error):
                    raise error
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

    def _start_camera(self) -> None:
        self._ports.camera.start()
        self._post(CameraReady())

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
