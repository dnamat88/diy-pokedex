"""Recognition with the embedding search (#110), against a fake camera, a scripted fake
Vision, a fake Embedder and an invented gallery Dex.

Embeddings here are short, hand-made vectors: each Form points along its own axis,
so a test can place the Frame exactly between Forms and know every similarity.
"""

import io
import json
import math
from collections.abc import Sequence
from pathlib import Path

import pytest
from PIL import Image

from pokedex.dex import Dex
from pokedex.ports import VisionError
from pokedex.recognition import (
    PICK,
    PROMPT,
    Cause,
    Match,
    NoMatch,
    ScanFailure,
    recognise,
)
from tests.dex_fixtures import FROSTIAN, MOSSLING, blobbit_name, reference_jpeg, seed_gallery
from tests.fakes import FakeCamera, FakeEmbedder, FakeVision

MARGIN = 0.035
FRAME = b"\xff\xd8 an invented frame"  # not a picture PIL can open: no box is ever cut
PEBBLE, CRAG = 7, 8  # Blobbits: invented Species


def axis(i: int, size: int = 12) -> list[float]:
    return [1.0 if j == i else 0.0 for j in range(size)]


def between(*weights: tuple[int, float]) -> list[float]:
    """A vector with these weights on these axes."""
    vector = [0.0] * 12
    for i, weight in weights:
        vector[i] = weight
    return vector


# Mossling, its Frostian Form, and two Blobbits, each along its own axis.
LOOKS = {
    (MOSSLING, None): axis(0),
    (MOSSLING, FROSTIAN): axis(1),
    (PEBBLE, None): axis(2),
    (CRAG, None): axis(3),
}

# A Frame clearly nearest Mossling: its margin over Pebble is far above MARGIN.
SURE = between((0, 1.0), (2, 0.3))
# A Frame almost as near Pebble as Mossling: the margin is below MARGIN.
UNSURE = between((0, 1.0), (2, 0.98), (1, 0.5))


@pytest.fixture
def gallery(tmp_path: Path) -> Dex:
    return seed_gallery(tmp_path / "data", LOOKS)


def answer(species: str | None, form: str | None = None, **extra: object) -> str:
    return json.dumps({"species": species, "form": form, "confidence": 1, **extra})


def pick(reference: object) -> str:
    return json.dumps({"reference": reference})


def scan(
    vision: FakeVision,
    embedder: FakeEmbedder,
    dex: Dex,
    frame: Sequence[float],
    *,
    camera: FakeCamera | None = None,
) -> Match | NoMatch:
    if camera is None:
        camera = FakeCamera()
        camera.frame = FRAME
    embedder.embeddings[camera.frame] = frame
    return recognise(
        camera=camera,
        vision=vision,
        embedder=embedder,
        dex=dex,
        threshold=0.6,
        margin_threshold=MARGIN,
        on_captured=lambda: None,
    )


def scripted(*replies: str | Exception) -> FakeVision:
    vision = FakeVision()
    vision.replies.extend(replies)
    return vision


def references(parts: Sequence[str | bytes]) -> list[tuple[str, bytes]]:
    """The (caption, picture) pairs before the Frame in a pick's message."""
    pairs = list(zip(parts[0::2], parts[1::2], strict=False))
    return [(c, p) for c, p in pairs if isinstance(c, str) and c.startswith("Reference ")]


# --- The question and the search, at once ----------------------------------------


def test_the_frame_is_embedded_and_asked_about(gallery: Dex) -> None:
    vision, embedder = scripted(answer("Mossling")), FakeEmbedder()
    scan(vision, embedder, gallery, SURE)
    assert vision.asked == [(PROMPT, FRAME)]
    assert embedder.embedded == [FRAME]


def test_the_question_asks_for_the_subjects_box() -> None:
    assert '"box"' in PROMPT and "0 to 1000" in PROMPT


# --- The margin gate ----------------------------------------------------------------


def test_a_sure_search_is_a_match_on_the_first_form_without_a_pick(gallery: Dex) -> None:
    vision = scripted(answer("Blobbit 7"))  # the question disagrees: the search wins
    result = scan(vision, FakeEmbedder(), gallery, SURE)
    assert result == Match(MOSSLING, None, uncertain=False)
    assert len(vision.asked) == 1


@pytest.mark.parametrize(("pebble", "picks"), [(0.56, False), (0.57, True)])
def test_the_gate_is_the_margin_threshold_passed_in(
    gallery: Dex, pebble: float, picks: bool
) -> None:
    # Mossling at 0.6 and Pebble just under or just over 0.6 - MARGIN.
    frame = between((0, 0.6), (2, pebble), (4, math.sqrt(1 - 0.36 - pebble * pebble)))
    vision = scripted(answer("Mossling"), pick(1))
    assert scan(vision, FakeEmbedder(), gallery, frame) == Match(MOSSLING, None, False)
    assert len(vision.asked) == (2 if picks else 1)


def test_the_margin_is_over_another_species_not_another_form(gallery: Dex) -> None:
    # Mossling and its Frostian Form are almost tied, but no other Species is close.
    frame = between((1, 1.0), (0, 0.99))
    result = scan(scripted(answer(None)), FakeEmbedder(), gallery, frame)
    assert result == Match(MOSSLING, FROSTIAN, uncertain=False)


def test_a_question_finding_no_species_does_not_veto_a_sure_search(gallery: Dex) -> None:
    result = scan(scripted(answer(None)), FakeEmbedder(), gallery, SURE)
    assert result == Match(MOSSLING, None, uncertain=False)


def test_no_species_and_an_unsure_search_is_no_match_without_a_pick(gallery: Dex) -> None:
    vision = scripted(answer(None))
    assert scan(vision, FakeEmbedder(), gallery, UNSURE) == NoMatch()
    assert len(vision.asked) == 1


# --- The pick ---------------------------------------------------------------------


def test_the_pick_shows_named_references_first_and_the_frame_last(gallery: Dex) -> None:
    vision = scripted(answer("Mossling"), pick(1))
    scan(vision, FakeEmbedder(), gallery, UNSURE)
    parts = vision.asked[1]
    assert parts[-3:] == ("Photo:", FRAME, PICK)
    shown = references(parts)
    # Mossling's Forms first (the question named it), then the closest Forms.
    assert shown == [
        ("Reference 1: Mossling", reference_jpeg(MOSSLING, None)),
        ("Reference 2: Frostian Mossling", reference_jpeg(MOSSLING, FROSTIAN)),
        (f"Reference 3: {blobbit_name(PEBBLE, None)}", reference_jpeg(PEBBLE, None)),
        (f"Reference 4: {blobbit_name(CRAG, None)}", reference_jpeg(CRAG, None)),
    ]
    assert len(parts) == 2 * len(shown) + 3


def test_a_pick_of_the_first_forms_species_is_a_plain_match(gallery: Dex) -> None:
    result = scan(scripted(answer("Mossling"), pick(2)), FakeEmbedder(), gallery, UNSURE)
    assert result == Match(MOSSLING, FROSTIAN, uncertain=False)  # another Form, same Species


def test_a_pick_of_another_species_is_an_uncertain_match(gallery: Dex) -> None:
    result = scan(scripted(answer("Mossling"), pick(3)), FakeEmbedder(), gallery, UNSURE)
    assert result == Match(PEBBLE, None, uncertain=True)


def test_a_pick_of_null_is_no_match(gallery: Dex) -> None:
    assert scan(scripted(answer("Mossling"), pick(None)), FakeEmbedder(), gallery, UNSURE) == (
        NoMatch()
    )


@pytest.mark.parametrize(
    "error", [VisionError(None, "TimeoutError", timed_out=True), TimeoutError("read")]
)
def test_a_pick_that_times_out_is_an_uncertain_match_on_the_first_form(
    gallery: Dex, error: Exception
) -> None:
    result = scan(scripted(answer("Mossling"), error), FakeEmbedder(), gallery, UNSURE)
    assert result == Match(MOSSLING, None, uncertain=True)


@pytest.mark.parametrize(
    ("error", "cause"),
    [
        (VisionError(429, "quota"), Cause.QUOTA),
        (VisionError(None, "ConnectionResetError"), Cause.NETWORK),
        (ConnectionResetError("dropped"), Cause.NETWORK),
    ],
)
def test_any_other_pick_error_is_a_scan_failure(
    gallery: Dex, error: Exception, cause: Cause
) -> None:
    with pytest.raises(ScanFailure) as raised:
        scan(scripted(answer("Mossling"), error), FakeEmbedder(), gallery, UNSURE)
    assert raised.value.cause == cause


@pytest.mark.parametrize("reply", [pick(0), pick(5), pick(1.5), pick(True), pick("one"), "{}"])
def test_a_pick_that_is_not_one_of_the_references_is_an_unknown_failure(
    gallery: Dex, reply: str
) -> None:
    with pytest.raises(ScanFailure) as raised:
        scan(scripted(answer("Mossling"), reply), FakeEmbedder(), gallery, UNSURE)
    assert raised.value.cause == Cause.UNKNOWN


def test_the_models_confidence_plays_no_part(gallery: Dex) -> None:
    low = json.dumps({"species": "Mossling", "form": None, "confidence": 0.01})
    assert scan(scripted(low), FakeEmbedder(), gallery, SURE) == Match(MOSSLING, None, False)


def test_a_species_the_dex_cannot_resolve_still_gets_a_pick(gallery: Dex) -> None:
    vision = scripted(answer("Unheardof"), pick(1))
    assert scan(vision, FakeEmbedder(), gallery, UNSURE) == Match(MOSSLING, None, False)
    assert [c for c, _ in references(vision.asked[1])][0] == "Reference 1: Mossling"


# --- The candidates --------------------------------------------------------------


@pytest.fixture
def big_gallery(tmp_path: Path) -> Dex:
    """Ten Blobbits (axes 0-9), the last with four Forms besides its Default (axes 10-13)."""
    looks: dict[tuple[int, str | None], list[float]] = {
        (100 + i, None): axis(i, 16) for i in range(10)
    }
    for j, form in enumerate(("north", "south", "east", "west")):
        looks[(109, form)] = axis(10 + j, 16)
    return seed_gallery(tmp_path / "data", looks)


def test_candidates_are_three_forms_of_the_named_species_then_the_closest_at_most_eight(
    big_gallery: Dex,
) -> None:
    # Closest first: Blobbits 100..104 (weights 1.0 down), then Blobbit 109's Forms.
    weights = [1.0, 0.99, 0.98, 0.97, 0.96, 0.5, 0.4, 0.3, 0.2, 0.0, 0.15, 0.14, 0.13, 0.12, 0, 0]
    vision = scripted(answer(blobbit_name(109, None)), pick(None))
    scan(vision, FakeEmbedder(), big_gallery, weights)
    captions = [c.partition(": ")[2] for c, _ in references(vision.asked[1])]
    assert captions == [
        blobbit_name(109, "north"),  # the named Species' 3 closest Forms…
        blobbit_name(109, "south"),
        blobbit_name(109, "east"),
        *(blobbit_name(100 + i, None) for i in range(5)),  # …then the 5 closest Forms
    ]


def test_a_candidate_is_never_shown_twice(gallery: Dex) -> None:
    vision = scripted(answer("Mossling"), pick(None))
    scan(vision, FakeEmbedder(), gallery, UNSURE)
    shown = references(vision.asked[1])
    assert len(shown) == len(set(shown))


# --- The boxed Subject -------------------------------------------------------------


def jpeg(size: tuple[int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, "#8899aa").save(buffer, format="JPEG")
    return buffer.getvalue()


def test_the_boxed_subject_is_embedded_and_averaged_with_the_frame(gallery: Dex) -> None:
    camera = FakeCamera()
    camera.frame = jpeg((200, 100))
    embedder = FakeEmbedder()
    embedder.default = axis(0)  # the cut-out Subject looks like Mossling…
    # …while the whole Frame leans a little more towards Pebble: alone it would be unsure.
    box = [250, 250, 750, 750]  # top, left, bottom, right, from 0 to 1000
    vision = scripted(answer("Mossling", box=box))
    result = scan(vision, embedder, gallery, between((2, 1.0), (0, 0.98)), camera=camera)
    assert result == Match(MOSSLING, None, uncertain=False)
    frame, subject = embedder.embedded
    assert frame == camera.frame
    with Image.open(io.BytesIO(subject)) as cut:
        # The box, grown by 5 % of the Frame on each side: x 40-160, y 20-80.
        assert cut.size == (120, 60)


@pytest.mark.parametrize(
    "box",
    [None, [1, 2, 3], ["a", 0, 1000, 1000], [500, 500, 502, 502], [True, 0, 1000, 1000]],
)
def test_an_unusable_box_leaves_the_frame_alone(gallery: Dex, box: object) -> None:
    camera = FakeCamera()
    camera.frame = jpeg((200, 100))
    embedder = FakeEmbedder()
    scan(scripted(answer("Mossling", box=box)), embedder, gallery, SURE, camera=camera)
    assert embedder.embedded == [camera.frame]


# --- Failures --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "cause"),
    [
        (VisionError(401, "refused"), Cause.KEY),
        (VisionError(429, "quota"), Cause.QUOTA),
        (VisionError(None, "TimeoutError", timed_out=True), Cause.NETWORK),
        (OSError("dropped"), Cause.NETWORK),
    ],
)
def test_an_embedder_error_is_a_scan_failure_with_its_cause(
    gallery: Dex, error: Exception, cause: Cause
) -> None:
    embedder = FakeEmbedder()
    embedder.failure = error
    with pytest.raises(ScanFailure) as raised:
        scan(scripted(answer("Mossling")), embedder, gallery, SURE)
    assert raised.value.cause == cause


def test_a_question_that_fails_is_the_scan_failure(gallery: Dex) -> None:
    with pytest.raises(ScanFailure) as raised:
        scan(scripted(VisionError(429, "quota")), FakeEmbedder(), gallery, SURE)
    assert raised.value.cause == Cause.QUOTA


# --- Without embeddings -----------------------------------------------------------


def test_a_dex_without_embeddings_is_recognised_by_the_question_alone(dex: Dex) -> None:
    vision = scripted(json.dumps({"species": "Mossling", "form": None, "confidence": 0.3}))
    embedder = FakeEmbedder()
    result = scan(vision, embedder, dex, SURE)
    assert result == Match(MOSSLING, None, uncertain=True)  # Confidence below 0.6
    assert embedder.embedded == []
