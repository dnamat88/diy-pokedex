"""Behaviour: a Hold switches the Active Language to the next one, EN → FR → IT → EN.

The new Language's Voice loads at once, and a Card on screen is read again in the
new Language, so a child can compare.

Read the golden PNGs next to these tests to see each screen:
tests/goldens/hold_overlay-<language>.png ("Release for <next Language>", over Idle),
tests/goldens/language_toast-<language>.png (the new Language's name, over Idle) and
tests/goldens/language_toast_voice_loading-<language>.png (the same, "…" in the chip).
"""

import pytest

from pokedex.config import Config
from pokedex.dex import Dex
from pokedex.language import Language, next_language
from tests.conftest import Golden
from tests.dex_fixtures import MOSSLING_ENTRIES
from tests.fakes import WAIT_S, FakePorts, from_cache, sentences, wait_until
from tests.harness import IDLE, boot_to_idle, hold_down, press, release, running
from tests.test_scan import CARD, CARD_READING, MOSSLING_REPLY

DESCRIPTION = {language: entry[2] for language, entry in MOSSLING_ENTRIES.items()}


def voice(config: Config, language: Language) -> tuple[str, str | None]:
    """What FakeSynth records when it loads ``language``'s Voice: model and speaker id."""
    v = config.language.voices[language]
    return v.model, v.speaker


def hold(fakes: FakePorts) -> None:
    """A Hold: down past the Press threshold, then released."""
    hold_down(fakes, 1.2)
    release(fakes)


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

        # Released: everything is in the new Language, with a toast naming it,
        # and its Voice starts loading: "…" in the chip until it is ready.
        fakes.synth.loading.close()
        release(fakes)
        shown = fakes.display.wait_for(IDLE + 4)
        golden(shown[IDLE + 2], f"language_toast-{new}")
        golden(shown[IDLE + 3], f"language_toast_voice_loading-{new}")
        fakes.synth.loading.open()
        golden(fakes.display.wait_for(IDLE + 5)[IDLE + 4], f"language_toast-{new}")
        assert fakes.synth.loads[-1] == voice(config, new)

        # The toast goes after about 1.5 s, leaving Idle in the new Language.
        fakes.clock.advance(1.4)
        assert len(fakes.display.shown) == IDLE + 5
        fakes.clock.advance(0.2)
        golden(fakes.display.wait_for(IDLE + 6)[IDLE + 5], f"idle-{new}")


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


def test_a_slow_panel_does_not_hold_back_the_release(
    config: Config, fakes: FakePorts, dex: Dex
) -> None:
    # On the device a frame takes longer to draw than a Tick lasts. Ticks that pile up
    # while a frame is drawn count as one, so the release is not stuck behind a backlog
    # of stale overlay frames and the screen keeps up with the button.
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        fakes.display.drawing.close()
        hold_down(fakes, 1.2)
        fakes.display.drawing.reached.wait(WAIT_S)
        for _ in range(40):  # 2 s of Ticks while the first overlay frame is still drawing
            fakes.clock.advance(0.05)
        release(fakes)
        fakes.display.drawing.open()
        wait_until(lambda: fakes.synth.loads[-1] == voice(config, Language.FR), "the Hold")
        assert len(fakes.display.shown) <= IDLE + 1 + 5


def test_three_holds_come_back_to_the_first_language(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        # Each Hold shows four screens: the overlay, the toast, the toast while the
        # Voice loads, the toast once it is ready. Wait for them before the next Hold.
        for i in range(1, 4):
            hold(fakes)
            fakes.display.wait_for(IDLE + 1 + 4 * i)
        fakes.clock.advance(2.0)
        shown = fakes.display.wait_for(IDLE + 14)
        # EN → FR, FR → IT, IT → EN.
        golden(shown[IDLE + 1], "hold_overlay-en")
        golden(shown[IDLE + 2], "language_toast-fr")
        golden(shown[IDLE + 5], "hold_overlay-fr")
        golden(shown[IDLE + 6], "language_toast-it")
        golden(shown[IDLE + 9], "hold_overlay-it")
        golden(shown[IDLE + 10], "language_toast-en")
        golden(shown[IDLE + 13], "idle-en")


def test_a_hold_with_a_card_reads_it_again_in_the_new_language(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        fakes.display.wait_for(CARD + 1)  # the English Reading is over

        # Overlay over the Card, then the Card in French at once (under the toast).
        fakes.synth.loading.close()
        hold_down(fakes, 1.2)
        golden(fakes.display.wait_for(CARD + 2)[CARD + 1], "hold_overlay_card-en")
        release(fakes)
        golden(fakes.display.wait_for(CARD + 3)[CARD + 2], "language_toast_card-fr")

        # Once the toast has gone, the Card waits for the French Voice to read it.
        fakes.display.wait_for(CARD + 4)  # "…" in the chip
        fakes.clock.advance(2.0)
        golden(fakes.display.wait_for(CARD + 5)[CARD + 4], "card_voice_loading-fr")

        # The French Voice is ready: the Card is read in French, then the Reading is over.
        fakes.synth.loading.open()
        shown = fakes.display.wait_for(CARD + 7)
        golden(shown[CARD + 5], "card_reading-fr")
        golden(shown[CARD + 6], "card-fr")
    assert fakes.speaker.played == sentences(DESCRIPTION[Language.EN]) + sentences(
        DESCRIPTION[Language.FR]
    )
    # The French Voice has more than one speaker: the one from config reaches the Synth.
    assert fakes.synth.loads == [voice(config, Language.EN), ("fr_FR-upmc-medium", "pierre")]


def test_a_hold_during_a_reading_stops_it_and_reads_in_the_new_language(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    fakes.speaker.playing.close()  # keep each sentence playing
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        assert fakes.speaker.playing.reached.wait(WAIT_S)  # the first English sentence

        # Held during the Reading: it stops, and the Card is read again in French.
        hold(fakes)
        wait_until(lambda: len(fakes.speaker.played) == 2, "the first French sentence")
        assert fakes.speaker.stops == 1
        fakes.display.wait_for(CARD_READING + 5)  # overlay, toast, "…", Voice ready

        fakes.clock.advance(2.0)
        golden(fakes.display.wait_for(CARD_READING + 6)[CARD_READING + 5], "card_reading-fr")
        fakes.speaker.let_play()
        golden(fakes.display.wait_for(CARD_READING + 7)[CARD_READING + 6], "card-fr")
    first_en = sentences(DESCRIPTION[Language.EN])[0]
    assert fakes.speaker.played == [first_en, *sentences(DESCRIPTION[Language.FR])]


def test_rapid_holds_play_a_cached_reading_at_once_and_load_only_the_last_voice(
    config: Config, fakes: FakePorts, dex: Dex
) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        fakes.display.wait_for(CARD + 1)  # the English Reading is over, and cached

        # EN → FR: the French Voice starts loading, and takes its time.
        fakes.synth.loading.close()
        fakes.synth.loading.reached.clear()
        hold(fakes)
        assert fakes.synth.loading.reached.wait(WAIT_S)

        # FR → IT → EN before it is ready: English was heard before, so its Reading
        # plays from the cache at once, while the French Voice still loads.
        hold(fakes)
        hold(fakes)
        wait_until(
            lambda: fakes.speaker.played[-1:] == [from_cache(DESCRIPTION[Language.EN])],
            "the English Reading from the cache",
        )
        assert not fakes.synth.loading.is_open()

        # The French load is not interrupted; then only English, the last asked for,
        # is loaded. Italian never is.
        fakes.synth.loading.open()
        en, fr = voice(config, Language.EN), voice(config, Language.FR)
        wait_until(lambda: fakes.synth.loads == [en, fr, en], "the English Voice loaded again")
    assert fakes.synth.made == sentences(DESCRIPTION[Language.EN])  # nothing else synthesised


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
        hold(fakes)
        fakes.display.wait_for(IDLE + 5)  # overlay, toast, toast while the Voice loads, toast
        fakes.clock.advance(2.0)
        fakes.display.wait_for(IDLE + 6)

        fakes.camera.capturing.close()  # stay on "Hold still…"
        press(fakes)
        golden(fakes.display.wait_for(IDLE + 7)[IDLE + 6], "scan_capture-fr")
        fakes.camera.capturing.open()
