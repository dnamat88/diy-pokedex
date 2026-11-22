"""Device: replies for a Scan that is no longer expected are dropped.

A stale reply cannot happen yet through the button alone (a Press during a
Scan is ignored), so this delicate rule is checked on ``step`` directly.
"""

from pathlib import Path

import pytest

from pokedex.device import Captured, Recognised, State, step
from pokedex.dex import Entry
from pokedex.language import Language
from pokedex.screens import Card, Idle, ScanInProgress, ScanStep
from tests.dex_fixtures import MOSSLING, seed_dex


@pytest.fixture
def entries(tmp_path: Path) -> dict[Language, Entry]:
    dex = seed_dex(tmp_path)
    return {lang: dex.entry(MOSSLING, None, lang) for lang in Language}


def test_a_reply_for_an_older_scan_is_dropped(entries: dict[Language, Entry]) -> None:
    capturing = State(ScanInProgress(ScanStep.CAPTURE), Language.EN, scan_id=2)
    assert step(capturing, Captured(scan_id=1)) == (capturing, [])
    assert step(capturing, Recognised(scan_id=1, entries=entries)) == (capturing, [])

    looking = State(ScanInProgress(ScanStep.RECOGNITION), Language.EN, scan_id=2)
    assert step(looking, Recognised(scan_id=1, entries=entries)) == (looking, [])


def test_a_reply_after_the_scan_is_over_is_dropped(entries: dict[Language, Entry]) -> None:
    card = State(Card(entries), Language.EN, scan_id=2)
    assert step(card, Captured(scan_id=2)) == (card, [])
    assert step(card, Recognised(scan_id=2, entries=entries)) == (card, [])

    idle = State(Idle(), Language.EN, scan_id=2)
    assert step(idle, Recognised(scan_id=2, entries=entries)) == (idle, [])


def test_the_reply_for_the_current_scan_shows_the_card(entries: dict[Language, Entry]) -> None:
    looking = State(ScanInProgress(ScanStep.RECOGNITION), Language.EN, scan_id=2)
    new, _ = step(looking, Recognised(scan_id=2, entries=entries))
    assert new.screen == Card(entries)
