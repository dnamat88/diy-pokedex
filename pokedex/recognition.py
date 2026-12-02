"""Recognition: take a Frame, and say which Species (and Form) its Subject is.

``recognise(*, camera, vision, dex, threshold, on_captured) -> Match | NoMatch``
does the Capture, then the Recognition. Once the camera has given the Frame it
calls ``on_captured()``, once (the app posts ``Captured`` from it, so the screen
can move on to "Looking…"). It then sends the Frame and a prompt asking for
structured JSON (English Species name, Form label, Confidence) through the
Vision port, validates the reply and resolves the Species by name in the Dex.
Only the last JSON object in the reply counts: where the model "corrects
itself", the correction wins. A short Form word is spelled out the way the Dex
stores it ("galar" → galarian, "gmax" → gigantamax). A regional prefix on the
Species name is stripped and becomes the Form
("Alolan Mossling" → Species Mossling, Form alolan). The model's Dex number, if
it sends one, is never trusted: the Dex number always comes from the Dex. A
Species name the Dex cannot resolve is a No match. A Match whose Confidence is
below ``threshold`` is an Uncertain match (``Match.uncertain``): still a Match.

Every failure raises ``ScanFailure`` with its cause: a Capture that fails is
``CAMERA`` (and ``on_captured`` is not called); a reply that cannot be
understood is ``UNKNOWN``; an error from the Vision port is the cause it points
to (network, quota, key or unknown).
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pokedex.dex import Dex
from pokedex.ports import Camera, Vision, VisionError

PROMPT = """\
Look at the most prominent subject in this picture. It may be a toy, a trading \
card, a drawing or a picture on a screen.

If it shows a Pokémon, name its species in English, without any regional \
prefix (put that in the form). If it is not a Pokémon \
(for example a real animal or a look-alike), say so with null.

Reply with JSON only, no other text, in exactly this shape:
{"species": "<English species name, or null>", \
"form": "<form label such as alolan, galarian, mega or gigantamax, or null for the default form>", \
"confidence": <how sure you are, from 0 to 1>}
"""

# "null" and "none" too: some models write JSON null as text.
_DEFAULT_FORM_LABELS = {"", "default", "normal", "null", "none"}

# Words a model may put in front of a Species name to name a regional Form.
# The Form label is the word itself, in lower case.
REGIONAL_PREFIXES = frozenset({"alolan", "galarian", "hisuian", "paldean"})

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
    uncertain: bool  # Confidence below the threshold: an Uncertain match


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
    dex: Dex,
    threshold: float,
    on_captured: Callable[[], None],
) -> Match | NoMatch:
    frame = _capture(camera)
    on_captured()
    reply = _parse(_ask(vision, frame))
    species = reply.get("species")
    form = reply.get("form")
    confidence = reply.get("confidence")
    if species is not None and not isinstance(species, str):
        raise ScanFailure(Cause.UNKNOWN, "species is not text")
    if form is not None and not isinstance(form, str):
        raise ScanFailure(Cause.UNKNOWN, "form is not text")
    if isinstance(confidence, bool) or not isinstance(confidence, int | float):
        raise ScanFailure(Cause.UNKNOWN, "confidence is not a number")
    if not 0 <= confidence <= 1:
        raise ScanFailure(Cause.UNKNOWN, "confidence is not between 0 and 1")
    if not species or not species.strip():
        return NoMatch()
    form = _form(form)
    dex_number = dex.find(species)
    if dex_number is None:
        species, form = strip_prefix(species, form)
        dex_number = dex.find(species)
    if dex_number is None:
        return NoMatch()
    return Match(
        dex_number=dex_number,
        form=form,
        uncertain=confidence < threshold,
    )


def strip_prefix(species: str, form: str | None) -> tuple[str, str | None]:
    """Split a Form prefix off a Species: ``("Alolan Mossling", None) -> ("Mossling", "alolan")``.

    The prefix is a regional one, short or not (``"Alola Mossling"`` gives Form
    alolan too), or the Form label the model gave (``("Alolan Mossling", "alolan")``
    strips it too). A Form label the model gave wins over the prefix. A name with
    no such prefix comes back unchanged.
    """
    first, _, rest = species.strip().partition(" ")
    prefix = first.casefold()
    prefix = FORM_WORDS.get(prefix, prefix)
    if not rest.strip() or (prefix not in REGIONAL_PREFIXES and prefix != form):
        return species, form
    return rest.strip(), form or prefix


def _capture(camera: Camera) -> bytes:
    """The Frame, or a ``ScanFailure(CAMERA)``: whatever the camera raises means no Frame."""
    try:
        return camera.capture()
    except Exception as e:
        raise ScanFailure(Cause.CAMERA, f"{type(e).__name__}: {e}") from e


def _ask(vision: Vision, frame: bytes) -> str:
    """The model's reply text, or a ``ScanFailure`` naming why there is none.

    The failure's detail never carries the response body: it may echo the request.
    """
    try:
        return vision.ask(frame, PROMPT)
    except VisionError as e:
        detail = "no response" if e.status is None else f"HTTP {e.status}"
        raise ScanFailure(_cause(e.status), detail) from e
    except OSError as e:
        raise ScanFailure(Cause.NETWORK, type(e).__name__) from e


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
