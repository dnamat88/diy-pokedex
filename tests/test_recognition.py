"""Recognition response parsing, against a scripted fake Vision and an invented Dex."""

import json

import pytest

from pokedex.dex import Dex
from pokedex.ports import VisionError
from pokedex.recognition import Cause, Match, NoMatch, ScanFailure, recognise
from tests.dex_fixtures import MOSSLING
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
