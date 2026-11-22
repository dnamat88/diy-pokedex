"""Recognition response parsing, against a scripted fake Vision and an invented Dex."""

import json

import pytest

from pokedex.dex import Dex
from pokedex.ports import VisionError
from pokedex.recognition import (
    REGIONAL_PREFIXES,
    Cause,
    Match,
    NoMatch,
    ScanFailure,
    recognise,
    strip_prefix,
)
from tests.dex_fixtures import FROSTIAN, MOSSLING
from tests.fakes import FakeVision

FRAME = b"\xff\xd8 an invented frame"


def reply(text: str, dex: Dex) -> Match | NoMatch:
    vision = FakeVision()
    vision.replies.append(text)
    return recognise(FRAME, vision=vision, dex=dex)


def test_sends_the_frame_with_a_prompt_asking_for_structured_json(dex: Dex) -> None:
    vision = FakeVision()
    vision.replies.append('{"species": null, "form": null, "confidence": 0.0}')
    recognise(FRAME, vision=vision, dex=dex)
    [(jpeg, prompt)] = vision.asked
    assert jpeg == FRAME
    for field in ('"species"', '"form"', '"confidence"', "JSON", "English"):
        assert field in prompt


def test_a_named_species_is_a_match_resolved_in_the_dex(dex: Dex) -> None:
    result = reply('{"species": "Mossling", "form": null, "confidence": 0.93}', dex)
    assert result == Match(dex_number=MOSSLING, form=None, confidence=0.93)


def test_the_models_dex_number_is_never_trusted(dex: Dex) -> None:
    text = json.dumps({"species": "Mossling", "form": None, "confidence": 0.9, "dex_number": 7})
    result = reply(text, dex)
    assert isinstance(result, Match)
    assert result.dex_number == MOSSLING


def test_the_species_name_is_matched_ignoring_case(dex: Dex) -> None:
    result = reply('{"species": "MOSSLING", "form": null, "confidence": 0.8}', dex)
    assert isinstance(result, Match)


def test_a_reply_wrapped_in_a_code_fence_is_accepted(dex: Dex) -> None:
    text = '```json\n{"species": "Mossling", "form": null, "confidence": 0.7}\n```'
    assert isinstance(reply(text, dex), Match)


def test_a_form_label_is_kept_in_lower_case(dex: Dex) -> None:
    result = reply('{"species": "Mossling", "form": "Mega", "confidence": 0.9}', dex)
    assert isinstance(result, Match)
    assert result.form == "mega"


@pytest.mark.parametrize("form", ['""', '"default"', '"Normal"'])
def test_a_default_form_label_means_no_form(dex: Dex, form: str) -> None:
    result = reply(f'{{"species": "Mossling", "form": {form}, "confidence": 0.9}}', dex)
    assert isinstance(result, Match)
    assert result.form is None


@pytest.mark.parametrize("prefix", sorted(REGIONAL_PREFIXES))
def test_a_regional_prefix_becomes_the_form(prefix: str) -> None:
    assert strip_prefix(f"{prefix.title()} Mossling", None) == ("Mossling", prefix)


def test_a_prefix_matching_the_models_form_label_is_stripped() -> None:
    assert strip_prefix("Frostian Mossling", FROSTIAN) == ("Mossling", FROSTIAN)


def test_the_models_form_label_wins_over_a_regional_prefix() -> None:
    prefix = sorted(REGIONAL_PREFIXES)[0]
    assert strip_prefix(f"{prefix} Mossling", "mega") == ("Mossling", "mega")


@pytest.mark.parametrize(
    ("species", "form"),
    [("Mossling", None), ("Mossling", FROSTIAN), ("Frostian Mossling", None), ("Mr Moss", None)],
    ids=["one-word", "one-word-with-form", "unknown-prefix", "two-word-name"],
)
def test_a_name_without_a_form_prefix_is_unchanged(species: str, form: str | None) -> None:
    assert strip_prefix(species, form) == (species, form)


def test_a_prefix_alone_is_not_stripped_to_nothing() -> None:
    prefix = sorted(REGIONAL_PREFIXES)[0]
    assert strip_prefix(prefix.title(), None) == (prefix.title(), None)


def test_a_prefixed_species_resolves_with_its_form(dex: Dex) -> None:
    result = reply('{"species": "Frostian Mossling", "form": "Frostian", "confidence": 0.8}', dex)
    assert result == Match(dex_number=MOSSLING, form=FROSTIAN, confidence=0.8)


def test_a_regional_prefix_without_a_form_label_resolves_with_that_form(dex: Dex) -> None:
    prefix = sorted(REGIONAL_PREFIXES)[0]
    text = json.dumps({"species": f"{prefix.title()} Mossling", "form": None, "confidence": 0.8})
    assert reply(text, dex) == Match(dex_number=MOSSLING, form=prefix, confidence=0.8)


def test_a_prefixed_name_the_dex_cannot_resolve_is_no_match(dex: Dex) -> None:
    prefix = sorted(REGIONAL_PREFIXES)[0]
    text = json.dumps({"species": f"{prefix} Nothingmon", "form": None, "confidence": 0.9})
    assert reply(text, dex) == NoMatch()


@pytest.mark.parametrize("species", ["null", '""'])
def test_no_species_is_no_match(dex: Dex, species: str) -> None:
    result = reply(f'{{"species": {species}, "form": null, "confidence": 0.1}}', dex)
    assert result == NoMatch()


def test_a_species_the_dex_cannot_resolve_is_no_match(dex: Dex) -> None:
    result = reply('{"species": "Nothingmon", "form": null, "confidence": 0.99}', dex)
    assert result == NoMatch()


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Mossling, I think",
        "[1, 2]",
        '{"species": 42, "form": null, "confidence": 0.9}',
        '{"species": "Mossling", "form": 3, "confidence": 0.9}',
        '{"species": "Mossling", "form": null}',
        '{"species": "Mossling", "form": null, "confidence": "high"}',
        '{"species": "Mossling", "form": null, "confidence": true}',
        '{"species": "Mossling", "form": null, "confidence": 1.5}',
    ],
    ids=[
        "empty",
        "prose",
        "not-an-object",
        "species-not-text",
        "form-not-text",
        "no-confidence",
        "confidence-not-a-number",
        "confidence-boolean",
        "confidence-out-of-range",
    ],
)
def test_a_malformed_reply_is_a_scan_failure(dex: Dex, text: str) -> None:
    with pytest.raises(ScanFailure) as failure:
        reply(text, dex)
    assert failure.value.cause is Cause.UNKNOWN


@pytest.mark.parametrize(
    ("error", "cause"),
    [
        (VisionError(None, "name resolution failed"), Cause.NETWORK),
        (ConnectionRefusedError(), Cause.NETWORK),
        (TimeoutError(), Cause.NETWORK),
        (VisionError(429, "too many requests"), Cause.QUOTA),
        (VisionError(402, "payment required"), Cause.QUOTA),
        (VisionError(401, "unauthorized"), Cause.KEY),
        (VisionError(403, "forbidden"), Cause.KEY),
        (VisionError(500, "internal error"), Cause.UNKNOWN),
        (VisionError(400, "bad request"), Cause.UNKNOWN),
    ],
    ids=[
        "no-response",
        "connection-refused",
        "timeout",
        "http-429",
        "http-402",
        "http-401",
        "http-403",
        "http-500",
        "http-400",
    ],
)
def test_a_vision_error_is_a_scan_failure_with_its_cause(
    dex: Dex, error: Exception, cause: Cause
) -> None:
    vision = FakeVision()
    vision.replies.append(error)
    with pytest.raises(ScanFailure) as failure:
        recognise(FRAME, vision=vision, dex=dex)
    assert failure.value.cause is cause


def test_a_scan_failure_never_carries_the_error_body(dex: Dex) -> None:
    vision = FakeVision()
    vision.replies.append(VisionError(429, "an invented body that echoes the request"))
    with pytest.raises(ScanFailure) as failure:
        recognise(FRAME, vision=vision, dex=dex)
    assert "invented body" not in str(failure.value)
