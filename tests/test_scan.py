"""Behaviour: a Press scans what the device points at and shows its Card.

Read the golden PNGs next to these tests to see each screen:
tests/goldens/scan_capture-<language>.png ("Hold still…"),
tests/goldens/scan_recognition-<language>.png ("Looking…"),
tests/goldens/card_reading-<language>.png (the invented Species at Dex number 42, while
its Description is read aloud) and tests/goldens/card-<language>.png (the same Card once
the Reading is over).
"""

import json

import pytest

from pokedex import screens
from pokedex.config import Config
from pokedex.dex import Dex, Entry, EntryType
from pokedex.language import Language
from tests.conftest import Golden
from tests.dex_fixtures import MOSSLING, artwork_png
from tests.fakes import WAIT_S, FakePorts
from tests.harness import boot_to_idle, press, running

# The model names the Species and also sends a Dex number of its own, which is wrong:
# the Dex says the invented Mossling is number 42. The Card must show 42.
MOSSLING_REPLY = json.dumps(
    {"species": "Mossling", "form": None, "confidence": 0.93, "dex_number": 7}
)
assert MOSSLING == 42

# Indexes into what the display showed, after Starting up and Idle (twice: see harness):
# "Hold still…", "Looking…", the Card while its Reading plays, the Card once it is over.
HOLD_STILL, LOOKING, CARD_READING, CARD = 3, 4, 5, 6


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
        # not the 7 in the model's reply; footer "Reading…", then "Press to go back".
        golden(shown[CARD_READING], f"card_reading-{language}")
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

        # The next Press goes back to Idle, to aim at the next Subject.
        press(fakes)
        shown = fakes.display.wait_for(CARD + 2)
        golden(shown[CARD + 1], "idle-en")


def test_a_dark_type_badge_is_black_with_an_outline(golden: Golden) -> None:
    """The Dark badge is black like the background around it: only its outline shows it.

    See tests/goldens/card_dark_type-en.png."""
    entry = Entry(
        dex_number=99,
        name="Shadowling",  # invented
        types=(EntryType("dark", "Shade"), EntryType("fire", "Ember")),
        description="",
        artwork=artwork_png(),
    )
    image = screens.render(screens.Card({Language.EN: entry}), Language.EN)
    golden(image, "card_dark_type-en")
