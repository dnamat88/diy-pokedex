"""Device: replies for a Scan or a Reading that is no longer expected are dropped.

A stale reply is hard or impossible to cause through the button alone (a Press
during a Scan is ignored), so this delicate rule is checked on ``step`` directly.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from pokedex.device import (
    Captured,
    ReadingFinished,
    Recognised,
    ScanFailed,
    StartReading,
    State,
    step,
)
from pokedex.dex import Entry
from pokedex.language import Language
from pokedex.recognition import Cause
from pokedex.screens import (
    Card,
    Idle,
    ScanFailureMessage,
    ScanInProgress,
    ScanStep,
    ScreenState,
)
from tests.dex_fixtures import MOSSLING, seed_dex


@pytest.fixture
def entries(tmp_path: Path) -> dict[Language, Entry]:
    dex = seed_dex(tmp_path)
    return {lang: dex.entry(MOSSLING, None, lang) for lang in Language}


def on(screen: ScreenState) -> State:
    """Device showing ``screen``, waiting for replies to Scan 2."""
    return State(
        screen,
        Language.EN,
        now=1000.0,
        message_timeout_s=10.0,
        no_match_s=3.0,
        toast_s=1.5,
        turning_off_s=1.0,
        scan_id=2,
    )


def test_a_reply_for_an_older_scan_is_dropped(entries: dict[Language, Entry]) -> None:
    capturing = on(ScanInProgress(ScanStep.CAPTURE))
    assert step(capturing, Captured(scan_id=1)) == (capturing, [])
    assert step(capturing, Recognised(scan_id=1, entries=entries)) == (capturing, [])
    assert step(capturing, ScanFailed(scan_id=1, cause=Cause.CAMERA)) == (capturing, [])

    looking = on(ScanInProgress(ScanStep.RECOGNITION))
    assert step(looking, Recognised(scan_id=1, entries=entries)) == (looking, [])
    assert step(looking, ScanFailed(scan_id=1, cause=Cause.NETWORK)) == (looking, [])


def test_a_reply_after_the_scan_is_over_is_dropped(entries: dict[Language, Entry]) -> None:
    card = on(Card(entries))
    assert step(card, Captured(scan_id=2)) == (card, [])
    assert step(card, Recognised(scan_id=2, entries=entries)) == (card, [])
    assert step(card, ScanFailed(scan_id=2, cause=Cause.UNKNOWN)) == (card, [])

    idle = on(Idle())
    assert step(idle, Recognised(scan_id=2, entries=entries)) == (idle, [])
    assert step(idle, ScanFailed(scan_id=2, cause=Cause.UNKNOWN)) == (idle, [])


def test_the_reply_for_the_current_scan_shows_the_card(entries: dict[Language, Entry]) -> None:
    new, _ = step(on(ScanInProgress(ScanStep.RECOGNITION)), Recognised(scan_id=2, entries=entries))
    assert new.screen == Card(entries, reading=True)


def test_a_failure_for_the_current_scan_shows_its_cause() -> None:
    new, _ = step(on(ScanInProgress(ScanStep.CAPTURE)), ScanFailed(scan_id=2, cause=Cause.CAMERA))
    assert new.screen == ScanFailureMessage(Cause.CAMERA)


def test_the_card_starts_its_reading_with_a_new_id(entries: dict[Language, Entry]) -> None:
    state = replace(on(ScanInProgress(ScanStep.RECOGNITION)), reading_id=5)
    new, effects = step(state, Recognised(scan_id=2, entries=entries))
    assert StartReading(6, entries[Language.EN], Language.EN) in effects
    assert new.reading_id == 6


def test_a_reading_finished_for_an_older_reading_is_dropped(
    entries: dict[Language, Entry],
) -> None:
    reading = replace(on(Card(entries, reading=True)), reading_id=6)
    assert step(reading, ReadingFinished(5, stopped=True)) == (reading, [])

    new, _ = step(reading, ReadingFinished(6, stopped=False))
    assert new.screen == Card(entries, reading=False)
