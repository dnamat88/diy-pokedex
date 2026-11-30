"""Behaviour: when nothing is found, or the Scan can't complete, the child is told so.

Read the golden PNGs next to these tests to see each screen:
tests/goldens/no_match-<language>.png ("No Pokémon found" under an amber reticle) and
tests/goldens/scan_failure_<cause>-<language>.png ("!", the cause and a hint).
Both say "Press to try again". No match gives way to Idle after 3 s, over the Preview
so the child can aim again (see test_preview.py); a Scan failure after 10 s.
"""

import json
import logging
from collections.abc import Callable

import pytest

from pokedex.config import Config
from pokedex.dex import Dex, Entry
from pokedex.language import Language
from pokedex.ports import VisionError
from pokedex.recognition import Cause
from tests.conftest import Golden
from tests.fakes import FakePorts
from tests.harness import IDLE, boot_to_idle, press, running

HOLD_STILL, LOOKING = IDLE + 1, IDLE + 2  # indexes into what the display showed

NOTHING_REPLY = json.dumps({"species": None, "form": None, "confidence": 0.2})
UNKNOWN_SPECIES_REPLY = json.dumps({"species": "Nothingmon", "form": None, "confidence": 0.9})
MOSSLING_REPLY = json.dumps({"species": "Mossling", "form": None, "confidence": 0.93})


def no_match(fakes: FakePorts) -> int:
    """Script a No match; return the index of the screen that shows it."""
    fakes.vision.replies.append(NOTHING_REPLY)
    return LOOKING + 1


def failing_with(cause: Cause) -> Callable[[FakePorts], int]:
    """Script a Scan failure with ``cause``; the function returns the index of its screen."""

    def script(fakes: FakePorts) -> int:
        match cause:
            case Cause.CAMERA:
                fakes.camera.broken = OSError("invented sensor timeout")
                return HOLD_STILL + 1  # no Frame, so no "Looking…"
            case Cause.NETWORK:
                fakes.vision.replies.append(VisionError(None, "invented DNS failure"))
            case Cause.QUOTA:
                fakes.vision.replies.append(VisionError(429, "invented daily allocation used"))
            case Cause.KEY:
                fakes.vision.replies.append(VisionError(401, "invented bad token"))
            case Cause.UNKNOWN:
                fakes.vision.replies.append("not JSON at all")
        return LOOKING + 1

    return script


@pytest.mark.parametrize("language", list(Language))
def test_an_empty_result_shows_no_match(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden, language: Language
) -> None:
    shown_at = no_match(fakes)
    with running(config, fakes, dex, boot=language):
        boot_to_idle(fakes)
        press(fakes)
        # "?", "No Pokémon found", footer "Press to try again".
        golden(fakes.display.wait_for(shown_at + 1)[shown_at], f"no_match-{language}")


def test_a_species_the_dex_cannot_resolve_shows_no_match(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    fakes.vision.replies.append(UNKNOWN_SPECIES_REPLY)
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        golden(fakes.display.wait_for(LOOKING + 2)[LOOKING + 1], "no_match-en")


@pytest.mark.parametrize("language", list(Language))
@pytest.mark.parametrize("cause", list(Cause))
def test_each_scan_failure_shows_its_cause_and_hint(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden, language: Language, cause: Cause
) -> None:
    shown_at = failing_with(cause)(fakes)
    with running(config, fakes, dex, boot=language):
        boot_to_idle(fakes)
        press(fakes)
        # "!", then e.g. "No Wi-Fi" / "Check the network"; footer "Press to try again".
        shown = fakes.display.wait_for(shown_at + 1)
        golden(shown[shown_at], f"scan_failure_{cause}-{language}")


def test_an_unexpected_error_in_the_scan_is_something_went_wrong_and_the_app_keeps_running(
    config: Config,
    fakes: FakePorts,
    dex: Dex,
    golden: Golden,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fakes.vision.replies += [RuntimeError("an invented bug"), MOSSLING_REPLY]
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        golden(fakes.display.wait_for(LOOKING + 2)[LOOKING + 1], "scan_failure_unknown-en")

        # Still running: the next Press scans and shows the Card (and reads it).
        press(fakes)
        golden(fakes.display.wait_for(LOOKING + 6)[LOOKING + 5], "card-en")
    assert any(record.levelno == logging.ERROR and record.exc_info for record in caplog.records), (
        "the unexpected error was not logged"
    )


def test_an_unexpected_error_after_a_match_is_something_went_wrong_and_the_app_keeps_running(
    config: Config,
    fakes: FakePorts,
    dex: Dex,
    golden: Golden,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Recognition finds a Match, then reading its Entry from the Dex breaks: outside
    # recognise, so nothing names a cause, and the Scan ends as an unknown failure.
    entry = dex.entry
    broken = [RuntimeError("an invented bug")]

    def entry_once_broken(dex_number: int, form: str | None, language: Language) -> Entry:
        if broken:
            raise broken.pop()
        return entry(dex_number, form, language)

    monkeypatch.setattr(dex, "entry", entry_once_broken)
    fakes.vision.replies += [MOSSLING_REPLY, MOSSLING_REPLY]
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        golden(fakes.display.wait_for(LOOKING + 2)[LOOKING + 1], "scan_failure_unknown-en")

        # Still running: the next Press scans and shows the Card.
        press(fakes)
        golden(fakes.display.wait_for(LOOKING + 6)[LOOKING + 5], "card-en")


@pytest.mark.parametrize(
    ("outcome", "seconds"),
    [(no_match, 3.0), (failing_with(Cause.NETWORK), 10.0)],
    ids=["no-match", "scan-failure"],
)
def test_the_message_gives_way_to_idle_after_its_time(
    config: Config,
    fakes: FakePorts,
    dex: Dex,
    golden: Golden,
    outcome: Callable[[FakePorts], int],
    seconds: float,
) -> None:
    shown_at = outcome(fakes)
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        fakes.display.wait_for(shown_at + 1)

        fakes.clock.advance(seconds - 1.0)
        assert len(fakes.display.shown) == shown_at + 1

        fakes.clock.advance(1.0)
        golden(fakes.display.wait_for(shown_at + 2)[shown_at + 1], "idle-en")


@pytest.mark.parametrize(
    "outcome", [no_match, failing_with(Cause.QUOTA)], ids=["no-match", "scan-failure"]
)
def test_a_press_on_the_message_tries_again(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden, outcome: Callable[[FakePorts], int]
) -> None:
    shown_at = outcome(fakes)
    fakes.vision.replies.append(MOSSLING_REPLY)
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        fakes.display.wait_for(shown_at + 1)

        press(fakes)
        golden(fakes.display.wait_for(shown_at + 2)[shown_at + 1], "scan_capture-en")
