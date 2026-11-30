"""Runs the real app against the fakes, as the device would run it."""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace

from pokedex.app import App
from pokedex.config import Config, TimingConfig
from pokedex.dex import Dex
from pokedex.language import Language
from tests.fakes import WAIT_S, FakePorts

# Durations for tests that build a Device ``State`` by hand.
TIMING = TimingConfig(
    tick_s=0.05, message_timeout_s=10.0, toast_s=1.5, turning_off_s=1.0, no_match_s=3.0
)


@contextmanager
def running(
    config: Config, fakes: FakePorts, dex: Dex, *, boot: Language = Language.EN
) -> Iterator[App]:
    """Run the app's main loop in a thread, the way ``run`` does on the device."""
    config = replace(config, language=replace(config.language, boot=boot))
    app = App(config, fakes.ports(), dex)
    errors: list[BaseException] = []

    def main() -> None:
        try:
            app.run()
        except BaseException as error:
            errors.append(error)

    thread = threading.Thread(target=main, name="main", daemon=True)
    thread.start()
    try:
        yield app
    finally:
        app.stop()
        thread.join(WAIT_S)
        if errors:
            raise errors[0]


# What the display shows while booting: Starting up (Voice loading), Idle (Voice still
# loading), then Idle once the Voice is ready. Indexes into ``fakes.display.shown``.
STARTING_UP, IDLE_VOICE_LOADING, IDLE = 0, 1, 2


def boot_to_idle(fakes: FakePorts) -> None:
    """Switch on, let the camera and then the Voice get ready, and wait for Idle."""
    fakes.display.wait_for(STARTING_UP + 1)
    fakes.camera.report_ready()
    fakes.display.wait_for(IDLE_VOICE_LOADING + 1)
    fakes.synth.loading.open()
    fakes.display.wait_for(IDLE + 1)


def press(fakes: FakePorts) -> None:
    now = fakes.clock.now()
    fakes.button.edge(pressed=True, at=now)
    fakes.button.edge(pressed=False, at=now + 0.2)


def hold_down(fakes: FakePorts, seconds: float) -> None:
    """Push the button and keep it down for ``seconds`` of Clock time (one Tick at the end)."""
    fakes.button.edge(pressed=True, at=fakes.clock.now())
    fakes.clock.advance(seconds)


def release(fakes: FakePorts) -> None:
    fakes.button.edge(pressed=False, at=fakes.clock.now())
