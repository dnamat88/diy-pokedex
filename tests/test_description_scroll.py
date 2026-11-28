"""The Card's Description scrolls up its LCD strip during the Reading (#48).

Checked on ``step`` with made-up Tick times: the Description waits at the top,
moves one step at a fixed pace, stops at the end, waits for the Voice, jumps to
the end when the Reading is over, and starts again from the top after a Hold.
Only a step that moves the text redraws the Card.

See tests/goldens/card_long_description_<mid|end>-<panel>-en.png for how a
scrolled Description looks. Text is invented.
"""

from dataclasses import replace

import pytest

from pokedex.device import (
    SCROLL_PAUSE_S,
    SCROLL_STEP_PX,
    SCROLL_STEP_S,
    ReadingFinished,
    Recognised,
    Render,
    State,
    Tick,
    VoiceLoading,
    VoiceReady,
    step,
)
from pokedex.dex import Entry
from pokedex.gestures import Hold, Press
from pokedex.language import Language
from pokedex.screens import PANEL, Card, Idle, ScanInProgress, ScanStep, description_overflow
from tests.dex_fixtures import long_mossling_entries

SHOWN = 1000.0  # when the Card shows
FIRST_STEP = SHOWN + SCROLL_PAUSE_S


def scanning(*, voice_loading: bool = False, panel: tuple[int, int] = PANEL) -> State:
    return State(
        ScanInProgress(ScanStep.RECOGNITION),
        Language.EN,
        now=SHOWN,
        message_timeout_s=10.0,
        no_match_s=3.0,
        toast_s=1.5,
        turning_off_s=1.0,
        scan_id=1,
        voice_loading=voice_loading,
        panel=panel,
    )


def card_shown(
    entries: dict[Language, Entry] | None = None, **kw: object
) -> tuple[State, list[object]]:
    return step(scanning(**kw), Recognised(1, entries or long_mossling_entries()))  # type: ignore[arg-type]


def tick(state: State, now: float) -> tuple[State, list[Render]]:
    new, effects = step(state, Tick(now))
    return new, [e for e in effects if isinstance(e, Render)]


def scroll_of(state: State) -> int:
    assert isinstance(state.screen, Card)
    return state.screen.scroll


def test_a_long_description_waits_at_the_top_then_moves_one_step_at_a_time() -> None:
    state, _ = card_shown()
    assert scroll_of(state) == 0

    state, renders = tick(state, FIRST_STEP - 0.05)
    assert renders == [] and scroll_of(state) == 0

    state, [render] = tick(state, FIRST_STEP)
    assert isinstance(render.screen, Card) and render.screen.scroll == SCROLL_STEP_PX

    state, renders = tick(state, FIRST_STEP + SCROLL_STEP_S / 2)  # between two steps
    assert renders == []

    state, [render] = tick(state, FIRST_STEP + SCROLL_STEP_S)
    assert render.screen.scroll == 2 * SCROLL_STEP_PX  # type: ignore[union-attr]


def test_it_stops_at_the_end_and_draws_nothing_more() -> None:
    state, _ = card_shown()
    end = description_overflow(state.screen, Language.EN)  # type: ignore[arg-type]
    assert end > SCROLL_STEP_PX

    state, [render] = tick(state, FIRST_STEP + 60)  # long after the end is due
    assert render.screen.scroll == end  # type: ignore[union-attr]
    for later in (61, 62, 120):
        state, renders = tick(state, FIRST_STEP + later)
        assert renders == []


def test_a_description_that_fits_does_not_scroll() -> None:
    short = {
        language: replace(entry, description="Moss on its back.")
        for language, entry in long_mossling_entries().items()
    }
    state, _ = card_shown(short)
    for now in (FIRST_STEP, FIRST_STEP + 1, FIRST_STEP + 30):
        state, renders = tick(state, now)
        assert renders == [] and scroll_of(state) == 0


def test_it_waits_for_the_voice_before_it_starts_the_pause() -> None:
    state, _ = card_shown(voice_loading=True)
    state, renders = tick(state, FIRST_STEP + 5)
    assert renders == [] and scroll_of(state) == 0

    ready = FIRST_STEP + 6
    state, _ = tick(state, ready)
    state, _ = step(state, VoiceReady(Language.EN))  # the chip loses its "…"
    state, renders = tick(state, ready + SCROLL_PAUSE_S - 0.05)
    assert renders == [] and scroll_of(state) == 0
    state, [render] = tick(state, ready + SCROLL_PAUSE_S)
    assert render.screen.scroll == SCROLL_STEP_PX  # type: ignore[union-attr]


def test_when_the_reading_is_over_the_description_jumps_to_the_end_and_stays() -> None:
    state, _ = card_shown()
    state, _ = tick(state, FIRST_STEP)  # one step in
    end = description_overflow(state.screen, Language.EN)  # type: ignore[arg-type]

    state, [render] = step(state, ReadingFinished(state.reading_id, stopped=False))
    assert render.screen == replace(state.screen, reading=False, scroll=end)  # type: ignore[type-var]
    for later in (1, 2, 30):
        state, renders = tick(state, FIRST_STEP + later)
        assert renders == []


def test_a_hold_starts_it_again_from_the_top_in_the_new_language() -> None:
    state, _ = card_shown()
    state, _ = tick(state, FIRST_STEP + 3 * SCROLL_STEP_S)
    assert scroll_of(state) > 0

    held = FIRST_STEP + 4 * SCROLL_STEP_S
    state, _ = tick(state, held)
    state, _ = step(state, Hold())
    assert state.language == Language.FR and scroll_of(state) == 0
    assert state.scroll_max == description_overflow(state.screen, Language.FR)  # type: ignore[arg-type]

    # The French Voice loads first, then the Description waits its pause again.
    state, _ = step(state, VoiceLoading(Language.FR))
    state, _ = tick(state, held + 5)
    assert scroll_of(state) == 0
    state, _ = step(state, VoiceReady(Language.FR))
    state, renders = tick(state, held + 5 + SCROLL_PAUSE_S)
    assert scroll_of(state) == SCROLL_STEP_PX


def test_a_press_on_the_card_goes_back_to_idle_and_stops_scrolling() -> None:
    state, _ = card_shown()
    state, _ = tick(state, FIRST_STEP)
    state, _ = step(state, Press())
    assert state.screen == Idle()
    state, renders = tick(state, FIRST_STEP + 10)
    assert all(not isinstance(r.screen, Card) for r in renders)


@pytest.mark.parametrize("panel", [PANEL, (240, 240)])
def test_how_far_it_scrolls_follows_the_panel(panel: tuple[int, int]) -> None:
    state, _ = card_shown(panel=panel)
    assert state.scroll_max == description_overflow(state.screen, Language.EN, panel)  # type: ignore[arg-type]
