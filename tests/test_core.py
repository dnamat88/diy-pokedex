"""Core: the order in which Device, the GestureDetector and the Preview pacing see things.

Items in, Commands out: no threads, no Clock, no hardware. The Preview's own rules
(when a picture is asked for, which ones are drawn) are in test_preview.py.
"""

import pytest

from pokedex.config import Config
from pokedex.core import AskPreview, Command, Core, Draw
from pokedex.device import (
    CameraReady,
    LoadVoice,
    Recognised,
    Render,
    ScanFailed,
    StartCamera,
    StartScan,
    Tick,
    VoiceReady,
)
from pokedex.language import Language
from pokedex.ports import ButtonEdge
from pokedex.recognition import Cause
from pokedex.screens import HoldOverlay, Idle, StartingUp


def idle(config: Config, *, voice_ready: bool = True) -> Core:
    """A Core booted at Clock time 0, on Idle (with its Voice ready, unless not)."""
    core = Core(config)
    core.start(now=0.0)
    core.handle(CameraReady())
    if voice_ready:
        core.handle(VoiceReady(config.language.boot))
    return core


def scan(core: Core, at: float) -> int:
    """Press the button at ``at``; the id of the Scan it starts."""
    core.handle(ButtonEdge(pressed=True, at=at))
    released = core.handle(ButtonEdge(pressed=False, at=at + 0.2))
    [scan_id] = [c.scan_id for c in released if isinstance(c, StartScan)]
    return scan_id


def draws(commands: list[Command]) -> list[Render]:
    return [c.render for c in commands if isinstance(c, Draw)]


def test_start_draws_starting_up_and_starts_the_camera_and_the_voice(config: Config) -> None:
    commands = Core(config).start(now=0.0)

    assert commands == [
        Draw(Render(StartingUp(), Language.EN, voice_loading=True), None),
        StartCamera(),
        LoadVoice(Language.EN),
    ]


def test_handle_before_start_is_a_clear_error(config: Config) -> None:
    with pytest.raises(RuntimeError, match=r"before Core\.start\(\)"):
        Core(config).handle(Tick(0.0))


def test_a_tick_goes_to_device_before_the_gestures_it_gives(config: Config) -> None:
    core = idle(config)
    core.handle(Recognised(scan(core, at=0.0), None))  # No match until 3 s
    core.handle(ButtonEdge(pressed=True, at=1.0))

    # At 3.5 s No match gives way to Idle, and the push is a Hold in progress: the
    # overlay is drawn over Idle, not over No match.
    commands = core.handle(Tick(3.5))

    assert draws(commands) == [
        Render(Idle(), Language.EN, preview=True),
        Render(Idle(), Language.EN, HoldOverlay(Language.FR, 50)),
    ]


def test_a_tick_asks_for_a_preview_picture_after_device_has_drawn(config: Config) -> None:
    core = idle(config)
    core.handle(ScanFailed(scan(core, at=0.0), Cause.CAMERA))  # no Preview under it, for 10 s

    commands = core.handle(Tick(10.0))  # Idle again: the Preview shows under it

    assert commands == [Draw(Render(Idle(), Language.EN, preview=True), None), AskPreview()]


def test_a_tick_asks_for_no_preview_picture_once_a_gesture_covered_the_screen(
    config: Config,
) -> None:
    core = idle(config)
    core.handle(ButtonEdge(pressed=True, at=0.0))

    commands = core.handle(Tick(1.5))  # the Hold overlay covers Idle

    assert AskPreview() not in commands
    assert draws(commands) == [Render(Idle(), Language.EN, HoldOverlay(Language.FR, 17))]
