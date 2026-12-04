"""Recognition: the Capture, then the reply parsed, against a fake camera, a scripted fake
Vision and an invented Dex."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from pokedex.dex import Dex, DexWriter, EntryType
from pokedex.language import Language
from pokedex.ports import VisionError
from pokedex.recognition import (
    FORM_WORDS,
    REGIONAL_PREFIXES,
    Cause,
    Match,
    NoMatch,
    ScanFailure,
    recognise,
    strip_prefix,
)
from tests.dex_fixtures import FROST, FROSTIAN, MOSSLING, frostian_artwork_png
from tests.fakes import FakeCamera, FakeVision

THRESHOLD = 0.6


def run(
    vision: FakeVision,
    dex: Dex,
    *,
    camera: FakeCamera | None = None,
    threshold: float = THRESHOLD,
    on_captured: Callable[[], None] = lambda: None,
) -> Match | NoMatch:
    return recognise(
        camera=camera or FakeCamera(),
        vision=vision,
        embedder=None,
        dex=dex,
        threshold=threshold,
        margin_threshold=0.035,
        on_captured=on_captured,
    )


def reply(text: str, dex: Dex, *, threshold: float = THRESHOLD) -> Match | NoMatch:
    vision = FakeVision()
    vision.replies.append(text)
    return run(vision, dex, threshold=threshold)


def mossling(confidence: float) -> str:
    return json.dumps({"species": "Mossling", "form": None, "confidence": confidence})


# --- The Capture ---------------------------------------------------------------


def test_sends_the_captured_frame_with_a_prompt_asking_for_structured_json(dex: Dex) -> None:
    camera = FakeCamera()
    camera.frame = b"\xff\xd8 an invented frame"
    vision = FakeVision()
    vision.replies.append('{"species": null, "form": null, "confidence": 0.0}')
    run(vision, dex, camera=camera)
    [(prompt, jpeg)] = vision.asked
    assert jpeg == camera.frame
    for field in ('"species"', '"form"', '"confidence"', "JSON", "English"):
        assert field in prompt


def test_on_captured_is_called_once_after_the_capture_and_before_vision(dex: Dex) -> None:
    camera = FakeCamera()
    vision = FakeVision()
    vision.replies.append(mossling(0.9))
    seen: list[tuple[int, int]] = []  # (Captures taken, questions asked) at each call

    def on_captured() -> None:
        seen.append((camera.captures, len(vision.asked)))

    run(vision, dex, camera=camera, on_captured=on_captured)
    assert seen == [(1, 0)]


def test_on_captured_is_called_even_when_recognition_then_fails(dex: Dex) -> None:
    vision = FakeVision()
    vision.replies.append(VisionError(None, "invented DNS failure"))
    calls: list[None] = []
    with pytest.raises(ScanFailure):
        run(vision, dex, on_captured=lambda: calls.append(None))
    assert len(calls) == 1


def test_a_failing_capture_is_a_camera_scan_failure(dex: Dex) -> None:
    camera = FakeCamera()
    camera.broken = OSError("invented sensor timeout")
    vision = FakeVision()
    calls: list[None] = []
    with pytest.raises(ScanFailure) as failure:
        run(vision, dex, camera=camera, on_captured=lambda: calls.append(None))
    assert failure.value.cause is Cause.CAMERA
    assert calls == []  # no Frame was taken
    assert vision.asked == []


# --- Uncertain match -----------------------------------------------------------


def test_a_confidence_below_the_threshold_is_an_uncertain_match(dex: Dex) -> None:
    result = reply(mossling(0.59), dex)
    # Still a Match, never a No match.
    assert result == Match(dex_number=MOSSLING, form=None, uncertain=True)


def test_a_confidence_at_the_threshold_is_a_plain_match(dex: Dex) -> None:
    result = reply(mossling(0.6), dex)
    assert result == Match(dex_number=MOSSLING, form=None, uncertain=False)


def test_the_threshold_is_the_one_passed_in(dex: Dex) -> None:
    result = reply(mossling(0.93), dex, threshold=0.95)
    assert isinstance(result, Match)
    assert result.uncertain


# --- The reply -----------------------------------------------------------------


def test_a_named_species_is_a_match_resolved_in_the_dex(dex: Dex) -> None:
    result = reply(mossling(0.93), dex)
    assert result == Match(dex_number=MOSSLING, form=None, uncertain=False)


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


def test_when_the_model_corrects_itself_its_last_json_object_counts(dex: Dex) -> None:
    first = json.dumps({"species": "Nothingmon", "form": None, "confidence": 0.0})
    text = f"```json\n{first}\n```\nWait, let me correct myself:\n```json\n{mossling(0.9)}\n```"
    assert reply(text, dex) == Match(dex_number=MOSSLING, form=None, uncertain=False)


def test_a_stray_brace_before_the_json_object_is_skipped(dex: Dex) -> None:
    text = f"I answer in the {{species, form}} shape:\n{mossling(0.9)}"
    assert reply(text, dex) == Match(dex_number=MOSSLING, form=None, uncertain=False)


def test_an_object_nested_in_the_reply_is_not_taken_for_the_reply(dex: Dex) -> None:
    text = json.dumps(
        {"species": "Mossling", "form": None, "confidence": 0.9, "extra": {"species": "Other"}}
    )
    assert reply(text, dex) == Match(dex_number=MOSSLING, form=None, uncertain=False)


def test_a_form_label_is_kept_in_lower_case(dex: Dex) -> None:
    result = reply('{"species": "Mossling", "form": "Mega", "confidence": 0.9}', dex)
    assert isinstance(result, Match)
    assert result.form == "mega"


@pytest.mark.parametrize("form", ['""', '"default"', '"Normal"', '"null"', '"None"'])
def test_a_default_form_label_means_no_form(dex: Dex, form: str) -> None:
    result = reply(f'{{"species": "Mossling", "form": {form}, "confidence": 0.9}}', dex)
    assert isinstance(result, Match)
    assert result.form is None


@pytest.mark.parametrize(("word", "label"), sorted(FORM_WORDS.items()))
def test_a_short_form_word_becomes_the_form_label_the_dex_stores(
    dex: Dex, word: str, label: str
) -> None:
    text = json.dumps({"species": "Mossling", "form": word.title(), "confidence": 0.9})
    assert reply(text, dex) == Match(dex_number=MOSSLING, form=label, uncertain=False)


def test_a_short_form_word_inside_a_longer_label_is_spelled_out(dex: Dex) -> None:
    word, label = sorted(FORM_WORDS.items())[0]
    text = json.dumps({"species": "Mossling", "form": f"{word}-style", "confidence": 0.9})
    assert reply(text, dex) == Match(dex_number=MOSSLING, form=f"{label} style", uncertain=False)


@pytest.mark.parametrize("prefix", sorted(REGIONAL_PREFIXES))
def test_a_regional_prefix_becomes_the_form(prefix: str) -> None:
    assert strip_prefix(f"{prefix.title()} Mossling", None) == ("Mossling", prefix)


@pytest.mark.parametrize(
    ("word", "label"), sorted((w, lb) for w, lb in FORM_WORDS.items() if lb in REGIONAL_PREFIXES)
)
def test_a_short_regional_prefix_becomes_the_form_label(word: str, label: str) -> None:
    assert strip_prefix(f"{word.title()} Mossling", None) == ("Mossling", label)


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
    assert result == Match(dex_number=MOSSLING, form=FROSTIAN, uncertain=False)


def test_a_regional_prefix_without_a_form_label_resolves_with_that_form(dex: Dex) -> None:
    prefix = sorted(REGIONAL_PREFIXES)[0]
    text = json.dumps({"species": f"{prefix.title()} Mossling", "form": None, "confidence": 0.8})
    assert reply(text, dex) == Match(dex_number=MOSSLING, form=prefix, uncertain=False)


def test_a_prefixed_name_the_dex_cannot_resolve_is_no_match(dex: Dex) -> None:
    prefix = sorted(REGIONAL_PREFIXES)[0]
    text = json.dumps({"species": f"{prefix} Nothingmon", "form": None, "confidence": 0.9})
    assert reply(text, dex) == NoMatch()


@pytest.mark.parametrize(
    ("species", "form"),
    [
        ("Mega Mossling", "mega"),
        ("MEGA Mossling", "mega"),
        ("Gigantamax Mossling", "gigantamax"),
        ("Gmax Mossling", "gigantamax"),
        ("Mega Mossling X", "mega x"),
        ("Mega Mossling y", "mega y"),
    ],
)
def test_a_mega_or_gigantamax_prefix_becomes_the_form(species: str, form: str) -> None:
    assert strip_prefix(species, None) == ("Mossling", form)


def test_a_mega_letter_completes_the_models_bare_mega_label() -> None:
    assert strip_prefix("Mega Mossling Y", "mega") == ("Mossling", "mega y")


def test_a_mega_prefixed_species_is_a_match_with_its_form(dex: Dex, tmp_path: Path) -> None:
    add_forms(tmp_path / "data", "mega x", "mega y")
    text = json.dumps({"species": "Mega Mossling Y", "form": None, "confidence": 0.9})
    assert reply(text, dex) == Match(dex_number=MOSSLING, form="mega y", uncertain=False)


# --- A Form label with fewer words than the stored one --------------------------


def add_forms(data_dir: Path, *labels: str) -> None:
    """More invented Forms of Mossling, stored in this order."""
    with DexWriter(data_dir) as writer:
        for label in labels:
            for language in Language:
                writer.add_entry(
                    MOSSLING,
                    label,
                    language,
                    name=f"Mossling ({label})",
                    types=(EntryType(FROST, "Frost"),),
                    description=None,
                    artwork_png=frostian_artwork_png(),
                )


def mossling_as(form: str) -> str:
    return json.dumps({"species": "Mossling", "form": form, "confidence": 0.9})


def test_a_label_the_dex_stores_with_more_words_is_that_stored_form(
    dex: Dex, tmp_path: Path
) -> None:
    add_forms(tmp_path / "data", "spiky gigantamax")
    result = reply(mossling_as("Gmax"), dex)
    assert result == Match(dex_number=MOSSLING, form="spiky gigantamax", uncertain=False)


def test_of_several_stored_forms_holding_the_label_the_first_stored_wins(
    dex: Dex, tmp_path: Path
) -> None:
    add_forms(tmp_path / "data", "sleepy gigantamax", "spiky gigantamax")
    result = reply(mossling_as("gigantamax"), dex)
    assert result == Match(dex_number=MOSSLING, form="sleepy gigantamax", uncertain=False)


def test_an_exact_stored_label_wins_over_longer_ones(dex: Dex, tmp_path: Path) -> None:
    add_forms(tmp_path / "data", f"{FROSTIAN} calm")
    result = reply(mossling_as(FROSTIAN), dex)
    assert result == Match(dex_number=MOSSLING, form=FROSTIAN, uncertain=False)


def test_the_labels_words_must_all_be_whole_words_of_the_stored_one(
    dex: Dex, tmp_path: Path
) -> None:
    add_forms(tmp_path / "data", "megaton")
    # No stored Form holds the word: the label stays, and the Card shows the
    # Default Form flagged form_unknown.
    assert reply(mossling_as("mega"), dex) == Match(MOSSLING, "mega", uncertain=False)
    assert reply(mossling_as("frostian wild"), dex) == Match(
        MOSSLING, "frostian wild", uncertain=False
    )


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
        run(vision, dex)
    assert failure.value.cause is cause


def test_a_scan_failure_never_carries_the_error_body(dex: Dex) -> None:
    vision = FakeVision()
    vision.replies.append(VisionError(429, "an invented body that echoes the request"))
    with pytest.raises(ScanFailure) as failure:
        run(vision, dex)
    assert "invented body" not in str(failure.value)
