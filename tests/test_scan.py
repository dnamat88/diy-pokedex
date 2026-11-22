"""Behaviour: a Press scans what the device points at and shows its Card.

Read the golden PNGs next to these tests to see each screen:
tests/goldens/scan_capture-<language>.png ("Hold still…"),
tests/goldens/scan_recognition-<language>.png ("Looking…") and
tests/goldens/card-<language>.png (the invented Species at Dex number 42).
"""

import json

import pytest

from pokedex.config import Config
from pokedex.dex import Dex
from pokedex.language import Language
from tests.conftest import Golden
from tests.dex_fixtures import MOSSLING
from tests.fakes import WAIT_S, FakePorts
from tests.harness import running

# The model names the Species and also sends a Dex number of its own, which is wrong:
# the Dex says the invented Mossling is number 42. The Card must show 42.
MOSSLING_REPLY = json.dumps(
    {"species": "Mossling", "form": None, "confidence": 0.93, "dex_number": 7}
)
assert MOSSLING == 42

IDLE, HOLD_STILL, LOOKING, CARD = 1, 2, 3, 4  # indexes into what the display showed


def boot_to_idle(fakes: FakePorts) -> None:
    fakes.display.wait_for(1)
    fakes.camera.report_ready()
    fakes.display.wait_for(IDLE + 1)


def press(fakes: FakePorts) -> None:
    now = fakes.clock.now()
    fakes.button.edge(pressed=True, at=now)
    fakes.button.edge(pressed=False, at=now + 0.2)


@pytest.mark.parametrize("language", list(Language))
def test_a_press_on_idle_shows_hold_still_then_looking_then_the_card(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden, language: Language
) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    with running(config, fakes, dex, boot=language):
        boot_to_idle(fakes)

        press(fakes)

        shown = fakes.display.wait_for(CARD + 1)
        golden(shown[HOLD_STILL], f"scan_capture-{language}")
        golden(shown[LOOKING], f"scan_recognition-{language}")
        # Artwork, name and types in the Active Language; Dex number #0042 from the Dex,
        # not the 7 in the model's reply; footer "Press to scan again".
        golden(shown[CARD], f"card-{language}")


def test_the_frame_goes_to_vision(config: Config, fakes: FakePorts, dex: Dex) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        fakes.display.wait_for(CARD + 1)
    [(frame, _)] = fakes.vision.asked
    assert frame == fakes.camera.capture()


def test_a_press_during_a_scan_in_progress_is_ignored(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    fakes.camera.capturing.close()
    fakes.vision.thinking.close()
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)

        # Pressed again during "Hold still…", and again during "Looking…".
        assert fakes.camera.capturing.reached.wait(WAIT_S)
        press(fakes)
        fakes.camera.capturing.open()
        assert fakes.vision.thinking.reached.wait(WAIT_S)
        press(fakes)
        fakes.vision.thinking.open()

        # The extra Presses were handled before the reply arrived. Had either started
        # a new Scan, "Hold still…" would come next; instead the Card does.
        shown = fakes.display.wait_for(CARD + 1)
        golden(shown[HOLD_STILL], "scan_capture-en")
        golden(shown[LOOKING], "scan_recognition-en")
        golden(shown[CARD], "card-en")
    assert fakes.camera.captures == 1
    assert len(fakes.vision.asked) == 1


def test_the_card_stays_until_the_next_press(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    fakes.vision.replies += [MOSSLING_REPLY, MOSSLING_REPLY]
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        fakes.display.wait_for(CARD + 1)

        # Ten minutes pass with the Card on screen: nothing changes.
        for _ in range(10):
            fakes.clock.advance(60.0)
        assert len(fakes.display.shown) == CARD + 1

        # The next Press starts a new Scan straight from the Card.
        press(fakes)
        shown = fakes.display.wait_for(CARD + 2)
        golden(shown[CARD + 1], "scan_capture-en")
