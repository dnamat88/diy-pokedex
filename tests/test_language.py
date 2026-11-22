"""Behaviour: a Hold switches the Active Language to the next one, EN → FR → IT → EN.

Read the golden PNGs next to these tests to see each screen:
tests/goldens/hold_overlay-<language>.png ("Release for <next Language>", over Idle) and
tests/goldens/language_toast-<language>.png (the new Language's name, over Idle).
"""

import pytest

from pokedex.config import Config
from pokedex.dex import Dex
from pokedex.language import Language, next_language
from tests.conftest import Golden
from tests.fakes import WAIT_S, FakePorts
from tests.harness import IDLE, boot_to_idle, hold_down, press, release, running
from tests.test_scan import CARD, MOSSLING_REPLY


@pytest.mark.parametrize("language", list(Language))
def test_a_hold_switches_to_the_next_language(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden, language: Language
) -> None:
    new = next_language(language)
    with running(config, fakes, dex, boot=language):
        boot_to_idle(fakes)

        # Held past 1 s: an overlay says what releasing will do, in the current Language.
        hold_down(fakes, 1.2)
        golden(fakes.display.wait_for(IDLE + 2)[IDLE + 1], f"hold_overlay-{language}")

        # Released: everything is in the new Language, with a toast naming it.
        release(fakes)
        golden(fakes.display.wait_for(IDLE + 3)[IDLE + 2], f"language_toast-{new}")

        # The toast goes after about 1.5 s, leaving Idle in the new Language.
        fakes.clock.advance(1.4)
        assert len(fakes.display.shown) == IDLE + 3
        fakes.clock.advance(0.2)
        golden(fakes.display.wait_for(IDLE + 4)[IDLE + 3], f"idle-{new}")


def test_the_overlay_redraws_only_when_its_bar_moves(
    config: Config, fakes: FakePorts, dex: Dex
) -> None:
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        hold_down(fakes, 1.2)
        fakes.display.wait_for(IDLE + 2)
        fakes.clock.advance(0.001)  # the bar is still at the same percent
        assert len(fakes.display.shown) == IDLE + 2
        fakes.clock.advance(0.5)
        fakes.display.wait_for(IDLE + 3)


def test_three_holds_come_back_to_the_first_language(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        for _ in range(3):
            hold_down(fakes, 1.2)
            release(fakes)
        fakes.clock.advance(2.0)
        shown = fakes.display.wait_for(IDLE + 8)
        # Overlay and toast for each Hold: EN → FR, FR → IT, IT → EN.
        golden(shown[IDLE + 1], "hold_overlay-en")
        golden(shown[IDLE + 2], "language_toast-fr")
        golden(shown[IDLE + 3], "hold_overlay-fr")
        golden(shown[IDLE + 4], "language_toast-it")
        golden(shown[IDLE + 5], "hold_overlay-it")
        golden(shown[IDLE + 6], "language_toast-en")
        golden(shown[IDLE + 7], "idle-en")


def test_a_card_on_screen_re_renders_in_the_new_language(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        fakes.display.wait_for(CARD + 1)

        hold_down(fakes, 1.2)
        release(fakes)

        # Overlay over the Card, then the Card in French at once (under the toast),
        # then the plain French Card once the toast has gone.
        golden(fakes.display.wait_for(CARD + 2)[CARD + 1], "hold_overlay_card-en")
        golden(fakes.display.wait_for(CARD + 3)[CARD + 2], "language_toast_card-fr")
        fakes.clock.advance(2.0)
        golden(fakes.display.wait_for(CARD + 4)[CARD + 3], "card-fr")


def test_a_hold_while_starting_up_is_ignored(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    with running(config, fakes, dex):
        fakes.display.wait_for(1)
        assert fakes.camera.starting.wait(WAIT_S)

        hold_down(fakes, 1.2)
        release(fakes)
        fakes.clock.advance(2.0)
        assert len(fakes.display.shown) == 1  # still Starting up, no overlay, no toast

        # Once ready, Idle is still in the boot Language.
        fakes.camera.report_ready()
        fakes.display.wait_for(2)
        fakes.synth.loading.open()
        golden(fakes.display.wait_for(3)[2], "idle-en")


def test_a_press_after_a_hold_still_scans(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        hold_down(fakes, 1.2)
        release(fakes)
        fakes.clock.advance(2.0)
        fakes.display.wait_for(IDLE + 4)

        fakes.camera.capturing.close()  # stay on "Hold still…"
        press(fakes)
        golden(fakes.display.wait_for(IDLE + 5)[IDLE + 4], "scan_capture-fr")
        fakes.camera.capturing.open()
