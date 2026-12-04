"""Recognition: take a Frame, and say which Species (and Form) its Subject is.

``recognise(*, camera, vision, embedder, dex, threshold, margin_threshold, on_captured)
-> Match | NoMatch`` does the Capture, then the Recognition. Once the camera has
given the Frame it calls ``on_captured()``, once (the app posts ``Captured`` from
it, so the screen can move on to "Looking…").

**The question.** The Frame goes through the Vision port with a prompt asking for
structured JSON: English Species name, Form label, Confidence and the box around
the Subject. Only the last JSON object in the reply counts: where the model
"corrects itself", the correction wins. A short Form word is spelled out the way
the Dex stores it ("galar" → galarian, "gmax" → gigantamax). A Form prefix on
the Species name (regional, Mega or Gigantamax) is stripped and becomes the Form
("Alolan Mossling" → Species Mossling, Form alolan; "Mega Mossling X" → Form
mega x). A Form label the Dex does not store for that Species stands for the
first stored Form holding all its words ("galarian" → galarian standard), if any.
The model's Dex number, if it sends one, is never trusted: the Dex number always
comes from the Dex.

**With an Embedder and a Dex holding embeddings** (the Free preset):

1. The question and the Frame's embedding are asked at the same time.
2. The boxed Subject, cut from the Frame, is embedded too; the search goes by
   the mean of both. Without a usable box it goes by the Frame alone.
3. The embedding search ranks every Form in the Dex. The margin is the 1st
   Form's similarity minus the best similarity of a Form of another Species.
   At or above ``margin_threshold`` the 1st Form is the Match, and the model is
   asked nothing more.
4. Below it, a question that found no Species (null) is a No match. Otherwise
   the candidates are up to 3 Forms of the Species the question named (closest
   first) and the 5 closest Forms, at most 8, none twice. The model sees each
   candidate's Reference after its number and English name, then the Frame last,
   and picks one (``PICK``): multi-image models look least at the first pictures.
5. The pick is a Match; an Uncertain match when its Species is not the 1st
   Form's. A pick of null is a No match. A pick that times out is an Uncertain
   match on the 1st Form.

The model's Confidence plays no part there: it reports 1 on wrong answers.

**Without them** (the Paid preset, or a Dex filled without an Embedder), the
question decides alone: a Species name the Dex cannot resolve is a No match, and
a Match whose Confidence is below ``threshold`` is an Uncertain match.

Every failure raises ``ScanFailure`` with its cause: a Capture that fails is
``CAMERA`` (and ``on_captured`` is not called); a reply that cannot be
understood is ``UNKNOWN``; an error from the Vision port or the Embedder is the
cause it points to (network, quota, key or unknown), except the pick's timeout.
"""

import io
import json
import logging
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from PIL import Image

from pokedex.dex import Dex, Similar, unit
from pokedex.language import Language
from pokedex.ports import Camera, Embedder, Vision, VisionError

log = logging.getLogger(__name__)

PROMPT = """\
Look at the most prominent subject in this picture. It may be a toy, a trading \
card, a drawing or a picture on a screen.

If it shows a Pokémon, name its species in English, without any regional \
prefix (put that in the form). If it is not a Pokémon \
(for example a real animal or a look-alike), say so with null.

Reply with JSON only, no other text, in exactly this shape:
{"species": "<English species name, or null>", \
"form": "<form label such as alolan, galarian, mega or gigantamax, or null for the default form>", \
"confidence": <how sure you are, from 0 to 1>, \
"box": [ymin, xmin, ymax, xmax] of the subject (the Pokémon itself, or the picture of it \
on a card or sticker), each from 0 to 1000}
"""

PICK = (
    "Above are numbered reference pictures, each of a different Pokémon or form, with its "
    "name. The last image is a photo. It may show a toy, a plush, a trading card, a sticker, "
    "a drawing or a picture on a screen. On a card, look at the Pokémon drawn on it; its "
    "printed name may help.\n\n"
    "Which reference shows the same Pokémon, in the same form (colours, shape, features), as "
    "the main subject of the photo? Toys and plushes may differ a little in colour and "
    "proportions. If none does, or the photo shows no Pokémon, answer null.\n\n"
    'Reply with JSON only: {"reference": <the number, or null>}'
)

# The candidates for the pick: the closest Forms of the Species the question named,
# then the closest Forms of all.
NAMED_SPECIES_FORMS = 3
CLOSEST_FORMS = 5
MAX_CANDIDATES = 8

# The boxed Subject: the box grows by BOX_PAD of the Frame on each side; a box
# smaller than BOX_MIN_PX either way is not used.
BOX_PAD = 0.05
BOX_MIN_PX = 20
BOX_SCALE = 1000  # the box's numbers go from 0 to this
BOX_QUALITY = 88

# "null" and "none" too: some models write JSON null as text.
_DEFAULT_FORM_LABELS = {"", "default", "normal", "null", "none"}

# Words a model may put in front of a Species name to name a regional Form.
# The Form label is the word itself, in lower case.
REGIONAL_PREFIXES = frozenset({"alolan", "galarian", "hisuian", "paldean"})

# Words a model may put in front of a Species name to name a Mega or Gigantamax Form.
# A Mega Form's letter, if any, comes after the name ("Mega Mossling X").
FORM_PREFIXES = REGIONAL_PREFIXES | {"mega", "gigantamax"}
_MEGA_LETTERS = {"x", "y"}

# Short words for a Form (PokeAPI's, and some models'), as the Form label spells them out.
# Prefetch writes the Dex's Form labels with this table too, and a complete Dex is never
# refilled: a change here needs a dex.SCHEMA_VERSION bump, or devices keep the old labels.
FORM_WORDS = {
    "alola": "alolan",
    "galar": "galarian",
    "hisui": "hisuian",
    "paldea": "paldean",
    "gmax": "gigantamax",
}

# HTTP statuses of a Vision error response, by the Scan failure cause they point to.
_QUOTA_STATUSES = {402, 429}  # payment required; too many requests / daily allocation used up
_KEY_STATUSES = {401, 403}  # the API key (or Account ID) is missing, wrong or not allowed


@dataclass(frozen=True)
class Match:
    dex_number: int  # from the Dex, never from the model
    form: str | None  # a Form label, or None for the Default Form
    uncertain: bool  # an Uncertain match (see the module docstring for when)


@dataclass(frozen=True)
class NoMatch:
    pass


class Cause(StrEnum):
    """Why a Scan could not complete."""

    NETWORK = "network"
    QUOTA = "quota"
    KEY = "key"
    CAMERA = "camera"
    UNKNOWN = "unknown"


class ScanFailure(Exception):
    def __init__(self, cause: Cause, detail: str = "") -> None:
        super().__init__(f"{cause}: {detail}" if detail else str(cause))
        self.cause = cause


def recognise(
    *,
    camera: Camera,
    vision: Vision,
    embedder: Embedder | None,
    dex: Dex,
    threshold: float,
    margin_threshold: float,
    on_captured: Callable[[], None],
) -> Match | NoMatch:
    frame = _capture(camera)
    on_captured()
    if embedder is None or not dex.has_embeddings():
        return _answer(_parse(_ask(vision, [PROMPT, frame])), dex, threshold)
    with ThreadPoolExecutor(2, thread_name_prefix="recognise") as pool:
        asked = pool.submit(_ask, vision, [PROMPT, frame])
        embedded = pool.submit(_embed, embedder, frame)
        reply = _parse(asked.result())
        query = embedded.result()
    species, form = _named(reply)
    boxed = _boxed(frame, reply.get("box"))
    if boxed is not None:
        query = unit([a + b for a, b in zip(query, _embed(embedder, boxed), strict=True)])
    ranked = dex.search(query)
    first = ranked[0]
    gap = margin(ranked)
    if gap >= margin_threshold:
        log.info("embedding search: margin %.3f, no pick", gap)
        return Match(first.dex_number, first.form, uncertain=False)
    if not species:
        log.info("embedding search: margin %.3f, no Species named: No match", gap)
        return NoMatch()
    named = _resolve(species, form, dex)
    candidates = _candidates(ranked, named[0] if named else None)
    log.info("embedding search: margin %.3f, pick among %d", gap, len(candidates))
    try:
        picked = _pick(vision, frame, candidates, dex)
    except _PickTimedOut:
        log.info("the pick timed out: Uncertain match on the 1st Form")
        return Match(first.dex_number, first.form, uncertain=True)
    if picked is None:
        return NoMatch()
    return Match(picked.dex_number, picked.form, uncertain=picked.dex_number != first.dex_number)


def margin(ranked: Sequence[Similar]) -> float:
    """How far the 1st Form is ahead of the closest Form of another Species."""
    first = ranked[0]
    other = next((s.similarity for s in ranked if s.dex_number != first.dex_number), -1.0)
    return first.similarity - other


def _answer(reply: dict[str, Any], dex: Dex, threshold: float) -> Match | NoMatch:
    """The question's answer alone: its Species and Form, Uncertain below ``threshold``."""
    species, form = _named(reply)
    confidence = reply.get("confidence")
    if isinstance(confidence, bool) or not isinstance(confidence, int | float):
        raise ScanFailure(Cause.UNKNOWN, "confidence is not a number")
    if not 0 <= confidence <= 1:
        raise ScanFailure(Cause.UNKNOWN, "confidence is not between 0 and 1")
    if not species:
        return NoMatch()
    named = _resolve(species, form, dex)
    if named is None:
        return NoMatch()
    return Match(dex_number=named[0], form=named[1], uncertain=confidence < threshold)


def _named(reply: dict[str, Any]) -> tuple[str | None, str | None]:
    """The Species name (None or blank: no Species) and Form label the question gave."""
    species = reply.get("species")
    form = reply.get("form")
    if species is not None and not isinstance(species, str):
        raise ScanFailure(Cause.UNKNOWN, "species is not text")
    if form is not None and not isinstance(form, str):
        raise ScanFailure(Cause.UNKNOWN, "form is not text")
    if species is None or not species.strip():
        return None, None
    return species, _form(form)


def _resolve(species: str, form: str | None, dex: Dex) -> tuple[int, str | None] | None:
    """The Dex number and Form of a named Species, the prefix stripped if need be; or None."""
    dex_number = dex.find(species)
    if dex_number is None:
        species, form = strip_prefix(species, form)
        dex_number = dex.find(species)
    if dex_number is None:
        return None
    return dex_number, _stored_form(form, dex.forms(dex_number))


def _stored_form(form: str | None, stored: Sequence[str]) -> str | None:
    """The stored Form a label names: the label itself if stored, else the first
    stored Form holding all its words, else the label unchanged (the Dex then shows
    the Default Form, flagged ``form_unknown``)."""
    if form is None or form in stored:
        return form
    words = set(form.split())
    return next((label for label in stored if words <= set(label.split())), form)


def _candidates(ranked: Sequence[Similar], named: int | None) -> list[Similar]:
    """The Forms the model picks from, in the order it is shown them."""
    same = [s for s in ranked if s.dex_number == named][:NAMED_SPECIES_FORMS]
    candidates: list[Similar] = []
    for s in [*same, *ranked[:CLOSEST_FORMS]]:
        if s not in candidates:
            candidates.append(s)
    return candidates[:MAX_CANDIDATES]


class _PickTimedOut(Exception):
    pass


def _pick(vision: Vision, frame: bytes, candidates: Sequence[Similar], dex: Dex) -> Similar | None:
    """The candidate the model picks, or None. Raises ``_PickTimedOut`` on a timeout."""
    parts: list[str | bytes] = []
    for number, candidate in enumerate(candidates, 1):
        name = dex.entry(candidate.dex_number, candidate.form, Language.EN).name
        parts += [
            f"Reference {number}: {name}",
            dex.reference(candidate.dex_number, candidate.form),
        ]
    parts += ["Photo:", frame, PICK]
    try:
        text = vision.ask(parts)
    except VisionError as e:
        if e.timed_out:
            raise _PickTimedOut from e
        raise _vision_failure(e) from e
    except TimeoutError as e:
        raise _PickTimedOut from e
    except OSError as e:
        raise ScanFailure(Cause.NETWORK, type(e).__name__) from e
    reply = _parse(text)
    if "reference" not in reply:
        raise ScanFailure(Cause.UNKNOWN, "the pick has no reference")
    reference = reply["reference"]
    if reference is None:
        return None
    if (
        isinstance(reference, bool)
        or not isinstance(reference, int | float)
        or reference != int(reference)
        or not 1 <= reference <= len(candidates)
    ):
        raise ScanFailure(Cause.UNKNOWN, "the pick is not one of the references")
    return candidates[int(reference) - 1]


def _boxed(frame: bytes, box: Any) -> bytes | None:
    """The Subject cut out of the Frame by the question's box, as a JPEG; None if unusable."""
    if (
        not isinstance(box, list)
        or len(box) != 4
        or not all(isinstance(v, int | float) and not isinstance(v, bool) for v in box)
    ):
        return None
    top, left, bottom, right = (v / BOX_SCALE for v in box)
    try:
        with Image.open(io.BytesIO(frame)) as image:
            width, height = image.size
            area = (
                max(0.0, left - BOX_PAD) * width,
                max(0.0, top - BOX_PAD) * height,
                min(1.0, right + BOX_PAD) * width,
                min(1.0, bottom + BOX_PAD) * height,
            )
            if area[2] - area[0] < BOX_MIN_PX or area[3] - area[1] < BOX_MIN_PX:
                return None
            subject = image.convert("RGB").crop(tuple(int(v) for v in area))
    except (OSError, ValueError):  # not a picture PIL can read
        return None
    buffer = io.BytesIO()
    subject.save(buffer, format="JPEG", quality=BOX_QUALITY)
    return buffer.getvalue()


def strip_prefix(species: str, form: str | None) -> tuple[str, str | None]:
    """Split a Form prefix off a Species: ``("Alolan Mossling", None) -> ("Mossling", "alolan")``.

    The prefix is a regional, Mega or Gigantamax one, short or not (``"Alola
    Mossling"`` gives Form alolan, ``"Gmax Mossling"`` gigantamax), or the Form
    label the model gave (``("Alolan Mossling", "alolan")`` strips it too). A Mega
    Form's letter after the name goes into the Form (``"Mega Mossling X"`` gives
    mega x). A Form label the model gave wins over the prefix, unless it is the
    prefix alone. A name with no such prefix comes back unchanged.
    """
    first, _, rest = species.strip().partition(" ")
    prefix = first.casefold()
    prefix = FORM_WORDS.get(prefix, prefix)
    rest = rest.strip()
    if not rest or (prefix not in FORM_PREFIXES and prefix != form):
        return species, form
    name, _, letter = rest.rpartition(" ")
    if prefix == "mega" and name and letter.casefold() in _MEGA_LETTERS:
        rest, prefix = name, f"mega {letter.casefold()}"
    return rest, prefix if form is None or prefix.startswith(f"{form} ") else form


def _capture(camera: Camera) -> bytes:
    """The Frame, or a ``ScanFailure(CAMERA)``: whatever the camera raises means no Frame."""
    try:
        return camera.capture()
    except Exception as e:
        raise ScanFailure(Cause.CAMERA, f"{type(e).__name__}: {e}") from e


def _ask(vision: Vision, parts: Sequence[str | bytes]) -> str:
    """The model's reply text, or a ``ScanFailure`` naming why there is none."""
    try:
        return vision.ask(parts)
    except VisionError as e:
        raise _vision_failure(e) from e
    except OSError as e:
        raise ScanFailure(Cause.NETWORK, type(e).__name__) from e


def _embed(embedder: Embedder, jpeg: bytes) -> list[float]:
    """A picture's embedding, unit length, or a ``ScanFailure`` naming why there is none."""
    try:
        return unit(embedder.embed(jpeg))
    except VisionError as e:
        raise _vision_failure(e) from e
    except OSError as e:
        raise ScanFailure(Cause.NETWORK, type(e).__name__) from e
    except ValueError as e:  # an embedding of zeros
        raise ScanFailure(Cause.UNKNOWN, "empty embedding") from e


def _vision_failure(e: VisionError) -> "ScanFailure":
    """The Scan failure a ``VisionError`` points to. Its detail never carries the
    response body: it may echo the request."""
    detail = "no response" if e.status is None else f"HTTP {e.status}"
    return ScanFailure(_cause(e.status), detail)


def _cause(status: int | None) -> Cause:
    if status is None:
        return Cause.NETWORK
    if status in _QUOTA_STATUSES:
        return Cause.QUOTA
    if status in _KEY_STATUSES:
        return Cause.KEY
    return Cause.UNKNOWN


def _parse(text: str) -> dict[str, Any]:
    """The last JSON object in a reply: where the model "corrects itself", its
    correction. Text around the objects (a code fence, prose, a stray brace) is
    skipped, and an object nested in another is part of it, not a reply."""
    if "{" not in text:
        raise ScanFailure(Cause.UNKNOWN, "reply has no JSON object")
    decoder = json.JSONDecoder()
    reply: dict[str, Any] | None = None
    start = text.find("{")
    while start != -1:
        try:
            reply, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            end = start + 1
        start = text.find("{", end)
    if reply is None:
        raise ScanFailure(Cause.UNKNOWN, "reply is not valid JSON")
    return reply


def _form(label: str | None) -> str | None:
    """A Form label as the Dex stores it: lower case, words joined by single spaces,
    short words spelled out (``"Galar"`` gives ``"galarian"``)."""
    if label is None:
        return None
    words = label.replace("-", " ").replace("_", " ").casefold().split()
    label = " ".join(FORM_WORDS.get(word, word) for word in words)
    return None if label in _DEFAULT_FORM_LABELS else label
