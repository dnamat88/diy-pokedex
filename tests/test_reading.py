"""Behaviour: once the Card shows, the device reads its Description aloud.

Read the golden PNGs next to these tests to see each Card footer:
tests/goldens/card_voice_loading-<language>.png ("Loading voice…", "…" in the chip),
tests/goldens/card_reading-<language>.png ("Reading…") and
tests/goldens/card-<language>.png ("Press to go back", once the Reading is over).
"""

import logging

import pytest

from pokedex.config import Config
from pokedex.dex import Dex
from pokedex.language import Language
from tests.conftest import Golden
from tests.dex_fixtures import MOSSLING_ENTRIES
from tests.fakes import WAIT_S, FakePorts, from_cache, sentences
from tests.harness import IDLE, boot_to_idle, hold_down, press, running
from tests.test_scan import CARD, CARD_READING, MOSSLING_REPLY

DESCRIPTION = {language: entry[2] for language, entry in MOSSLING_ENTRIES.items()}
FIRST, SECOND = sentences(DESCRIPTION[Language.EN])


def test_the_description_is_read_sentence_by_sentence_after_the_card_shows(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    fakes.speaker.playing.close()  # keep the first sentence playing
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)

        # The first sentence is playing, and the Card is already on screen: "Reading…".
        assert fakes.speaker.playing.reached.wait(WAIT_S)
        shown = fakes.display.wait_for(CARD_READING + 1)
        golden(shown[CARD_READING], "card_reading-en")
        assert fakes.speaker.played == [FIRST]

        # Let it play: the second sentence follows, then "Press to scan again".
        fakes.speaker.let_play()
        golden(fakes.display.wait_for(CARD + 1)[CARD], "card-en")
    assert fakes.speaker.played == [FIRST, SECOND]


@pytest.mark.parametrize("language", list(Language))
def test_the_card_shows_before_the_voice_is_ready(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden, language: Language
) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    with running(config, fakes, dex, boot=language):
        # The camera is ready but the Voice is still loading: Idle with "…" in the chip.
        fakes.display.wait_for(1)
        fakes.camera.report_ready()
        fakes.display.wait_for(2)

        # The Scan finishes first: the Card shows at once, waiting for the Voice.
        press(fakes)
        card = 4  # after Starting up, Idle, "Hold still…", "Looking…"
        golden(fakes.display.wait_for(card + 1)[card], f"card_voice_loading-{language}")
        assert fakes.speaker.played == []

        # The Voice is ready: the Reading plays, then the Card says "Press to scan again".
        fakes.synth.loading.open()
        shown = fakes.display.wait_for(card + 3)
        golden(shown[card + 1], f"card_reading-{language}")
        golden(shown[card + 2], f"card-{language}")
    assert fakes.speaker.played == sentences(DESCRIPTION[language])


def test_a_press_during_a_reading_stops_it_and_goes_back_to_idle(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    fakes.vision.replies += [MOSSLING_REPLY, MOSSLING_REPLY]
    fakes.speaker.playing.close()
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        assert fakes.speaker.playing.reached.wait(WAIT_S)

        # Pressed during the first sentence: the Speaker stops and Idle is back, to aim
        # again; no Scan of the same Subject starts by itself.
        press(fakes)
        idle = CARD_READING + 1
        golden(fakes.display.wait_for(idle + 1)[idle], "idle-en")
        assert fakes.speaker.stops == 1
        assert fakes.camera.captures == 1

        # The next Press scans, and reads its own Card from the start; the old Reading
        # never resumes.
        fakes.speaker.let_play()
        press(fakes)
        new_card = idle + (CARD - IDLE)
        golden(fakes.display.wait_for(new_card + 1)[new_card], "card-en")
    assert fakes.speaker.played == [FIRST, FIRST, SECOND]


def test_a_press_on_the_card_goes_back_to_idle(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        fakes.display.wait_for(CARD + 1)  # the Reading is over: "Press to go back"

        press(fakes)
        golden(fakes.display.wait_for(CARD + 2)[CARD + 1], "idle-en")
    assert fakes.camera.captures == 1
    assert fakes.speaker.stops == 0  # nothing was playing


def test_a_reading_heard_before_plays_from_the_cache(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    fakes.vision.replies += [MOSSLING_REPLY, MOSSLING_REPLY]
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        fakes.display.wait_for(CARD + 1)

        # Back to Idle, then the same Subject again: the Reading is not synthesised a
        # second time.
        press(fakes)
        press(fakes)
        second_card = CARD + 1 + (CARD - IDLE)
        golden(fakes.display.wait_for(second_card + 1)[second_card], "card-en")
    assert fakes.synth.made == [FIRST, SECOND]
    assert fakes.speaker.played == [FIRST, SECOND, from_cache(DESCRIPTION[Language.EN])]
    assert list((config.paths.data_dir / "readings").glob("*.wav")) != []


def test_an_error_while_synthesising_stops_the_reading_and_keeps_the_card(
    config: Config,
    fakes: FakePorts,
    dex: Dex,
    golden: Golden,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    fakes.synth.broken = RuntimeError("an invented Synth bug")
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        # The Reading stops after the first sentence; the Card stays, ready for a new Scan.
        golden(fakes.display.wait_for(CARD + 1)[CARD], "card-en")
        fakes.clock.advance(60.0)
        assert len(fakes.display.shown) == CARD + 1
    assert fakes.speaker.played == [FIRST]
    assert any(record.levelno == logging.ERROR and record.exc_info for record in caplog.records), (
        "the error was not logged"
    )


def test_a_long_hold_during_a_reading_stops_it(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    fakes.speaker.playing.close()
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        assert fakes.speaker.playing.reached.wait(WAIT_S)

        hold_down(fakes, 4.0)
        golden(fakes.display.wait_for(CARD_READING + 2)[CARD_READING + 1], "turning_off-en")
        assert fakes.speaker.stops == 1
