"""Behaviour: holding the button for 4 s shuts the device down cleanly.

Read the golden PNGs next to these tests to see each screen:
tests/goldens/hold_countdown-en.png (the red bar half way to Shutdown),
tests/goldens/turning_off-<language>.png and tests/goldens/off.png (all black).
"""

import pytest

from pokedex.config import Config
from pokedex.dex import Dex
from pokedex.language import Language
from tests.conftest import Golden
from tests.fakes import WAIT_S, FakePorts
from tests.harness import IDLE, boot_to_idle, hold_down, press, release, running
from tests.test_scan import CARD, MOSSLING_REPLY


def test_a_red_bar_fills_up_towards_shutdown_while_held(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        hold_down(fakes, 1.2)
        fakes.display.wait_for(IDLE + 2)

        # Half way between the Hold threshold (1 s) and the Long hold threshold (4 s).
        fakes.clock.advance(1.3)
        golden(fakes.display.wait_for(IDLE + 3)[IDLE + 2], "hold_countdown-en")

        # Released before 4 s: only the Language changes, no Shutdown.
        release(fakes)
        golden(fakes.display.wait_for(IDLE + 4)[IDLE + 3], "language_toast-fr")
        assert fakes.power.poweroffs == 0


@pytest.mark.parametrize("language", list(Language))
def test_a_long_hold_turns_the_device_off_before_the_release(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden, language: Language
) -> None:
    with running(config, fakes, dex, boot=language):
        boot_to_idle(fakes)

        # Still down at 4 s: Shutdown starts at once, with "Turning off…".
        hold_down(fakes, 4.0)
        golden(fakes.display.wait_for(IDLE + 2)[IDLE + 1], f"turning_off-{language}")

        # About 1 s later: black, then the Power port is asked to shut down.
        fakes.clock.advance(0.5)
        assert len(fakes.display.shown) == IDLE + 2
        assert fakes.power.poweroffs == 0
        fakes.clock.advance(0.5)
        golden(fakes.display.wait_for(IDLE + 3)[IDLE + 2], "off")
        fakes.power.wait_for_poweroff()

        # The button is still down; letting go now changes nothing.
        release(fakes)
        fakes.clock.advance(2.0)
        assert len(fakes.display.shown) == IDLE + 3
        assert fakes.power.poweroffs == 1


def test_nothing_after_shutdown_has_started_brings_the_device_back(
    config: Config, fakes: FakePorts, dex: Dex
) -> None:
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        hold_down(fakes, 4.0)
        fakes.display.wait_for(IDLE + 2)

        # A release, another push and a Hold during "Turning off…" are all ignored.
        release(fakes)
        press(fakes)
        hold_down(fakes, 0.4)  # 0.4 + 0.6 more = 1 s held, then 1 s since Shutdown started
        fakes.clock.advance(0.6)
        release(fakes)
        fakes.power.wait_for_poweroff()

        # So are a push and a Long hold once the screen is black.
        press(fakes)
        hold_down(fakes, 5.0)
        release(fakes)
        fakes.clock.advance(1.0)
        assert len(fakes.display.shown) == IDLE + 3  # "Turning off…", then black
        assert fakes.power.poweroffs == 1


def test_a_long_hold_over_a_card_turns_off_too(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        fakes.display.wait_for(CARD + 1)

        hold_down(fakes, 4.0)
        golden(fakes.display.wait_for(CARD + 2)[CARD + 1], "turning_off-en")
        fakes.clock.advance(1.0)
        fakes.power.wait_for_poweroff()


def test_a_scan_that_finishes_during_shutdown_is_ignored(
    config: Config, fakes: FakePorts, dex: Dex
) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    fakes.vision.thinking.close()  # keep the Recognition in progress
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        assert fakes.vision.thinking.reached.wait(WAIT_S)

        hold_down(fakes, 4.0)
        shown = len(fakes.display.wait_for(IDLE + 4))  # Hold still…, Looking…, Turning off…
        fakes.vision.thinking.open()  # the Match arrives now
        fakes.clock.advance(1.0)
        fakes.power.wait_for_poweroff()
        assert len(fakes.display.shown) == shown + 1  # only black, no Card


def test_a_long_hold_while_starting_up_turns_off(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    with running(config, fakes, dex):
        fakes.display.wait_for(1)
        assert fakes.camera.starting.wait(WAIT_S)
        fakes.synth.loading.open()
        fakes.display.wait_for(2)  # Starting up again, with the Voice ready
        fakes.clock.wait_for_sleeper()  # the ticker is running

        # No Hold overlay while Starting up, but the Long hold still works.
        hold_down(fakes, 4.0)
        golden(fakes.display.wait_for(3)[2], "turning_off-en")
        fakes.clock.advance(1.0)
        fakes.power.wait_for_poweroff()
