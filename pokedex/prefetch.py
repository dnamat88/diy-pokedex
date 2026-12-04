"""Prefetch: fill the Dex from PokeAPI REST. Setup runs it; the app never does.

For every Species (``pokemon-species/1`` up to the count PokeAPI reports), it
fetches the names and Descriptions in each Language, then each Form: types,
official Artwork (shrunk to fit the Card) and the Form's own names. Purely
cosmetic variants collapse to the Default Form, so they are skipped.

With an Embedder (the Free preset) it also makes each Form's Reference, the
official Artwork on white as the model will see it when it picks, and stores
the Reference's embedding: one call per Form, about 0.04 Neurons each. A Dex
filled without embeddings is thrown away and refilled once an Embedder is
there; a Dex with them is kept without one (the Paid preset ignores them).

Each Species is committed to the Dex as one unit. An interrupted Prefetch
(dropped connection, power cut, Ctrl-C) leaves only whole Species behind,
and a rerun skips them. Once every Species is in, the Dex is marked complete
and a rerun does nothing at all. A Dex with another schema version is thrown
away and rebuilt from scratch, never migrated.

A few Species are fetched at once (``WORKERS``), because the time goes on
waiting for PokeAPI, not on the Pi's CPU. Workers fetch and shrink; only the
calling thread writes to the Dex, in whatever order Species finish, and resume
goes by which Species are stored. The first failure stops the run: Species
already fetched are still committed, the rest are not started.

To stay polite to a free service, every request first waits for a short
pause that all workers share, so requests start one at a time, at most one
every ``PACE_S``, the same ceiling as fetching one Species at a time.
"""

import io
import re
import sys
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, TextIO

from PIL import Image

from pokedex import dex as dex_module
from pokedex.dex import DexWriter, EntryType
from pokedex.language import Language
from pokedex.ports import Clock, Embedder, PokeAPI
from pokedex.recognition import FORM_WORDS
from pokedex.screens import ARTWORK

PACE_S = 0.1  # pause before every request, shared by all workers
WORKERS = 4  # Species fetched at once
# A Reference: the Artwork shrunk to fit REFERENCE_ART, centred on a white square
# REFERENCE wide. The sizes, colour and JPEG quality are the ones measured in #110.
REFERENCE = 448
REFERENCE_ART = 384
REFERENCE_QUALITY = 85

# Suffixes of PokeAPI variety names (the part after the Species name) that are only
# cosmetic: costumes, colours, sizes, totem sizes, ability or battle-mode twins.
# They collapse to the Default Form. Regional, alternate, Mega and Gigantamax stay.
COSMETIC_SUFFIXES = (
    "*-cap",
    "belle",
    "cosplay",
    "libre",
    "phd",
    "pop-star",
    "rock-star",
    "starter",
    "totem*",
    "battle-bond",
    "*power-construct",
    "own-tempo",
    "busted",
    "original",
    "original-mega",
    "*-meteor",
    "red",
    "orange",
    "yellow",
    "green",
    "blue",
    "indigo",
    "violet",
    "*-plumage",
    "droopy*",
    "stretchy*",
    "three-segment",
    "family-of-three",
    "small",
    "large",
    "super",
    "female",
    "female-mega",
    "*-build",
    "*-mode",
)

type Progress = Callable[[int, int], None]  # (Species done, Species in all)


def prefetch(
    pokeapi: PokeAPI,
    data_dir: Path,
    clock: Clock,
    *,
    embedder: Embedder | None = None,
    on_progress: Progress | None = None,
) -> None:
    """Fill the Dex in ``data_dir``, resuming where an earlier run stopped.

    Raises whatever the PokeAPI port raises (``OSError``), or the Embedder
    (``VisionError``), and stops there: rerun to resume.
    """
    if is_done(data_dir, embeddings=embedder is not None):
        return
    if _must_discard(data_dir, embeddings=embedder is not None):
        dex_module.discard(data_dir)  # rebuild, never migrate
    data_dir.mkdir(parents=True, exist_ok=True)
    api = _PacedAPI(pokeapi, clock)
    with DexWriter(data_dir, embeddings=embedder is not None) as writer:
        total = api.resource("pokemon-species?limit=1")["count"]
        done = writer.species_numbers()
        if on_progress:
            on_progress(len(done), total)
        todo = [n for n in range(1, total + 1) if n not in done]
        failure: BaseException | None = None
        with ThreadPoolExecutor(WORKERS, thread_name_prefix="prefetch") as pool:
            futures: list[Future[_Species]] = [
                pool.submit(_fetch_species, api, embedder, n) for n in todo
            ]
            try:
                for future in as_completed(futures):
                    if future.cancelled():
                        continue
                    if (error := future.exception()) is not None:
                        if failure is None:  # stop: start no more, keep what finishes
                            failure = error
                            for pending in futures:
                                pending.cancel()
                        continue
                    species = future.result()
                    _write_species(writer, species)
                    writer.commit()
                    done.add(species.dex_number)
                    if on_progress:
                        on_progress(len(done), total)
            finally:  # Ctrl-C included: start no more Species
                for pending in futures:
                    pending.cancel()
        if failure is not None:
            raise failure
        writer.mark_complete()


def is_done(data_dir: Path, *, embeddings: bool) -> bool:
    """Whether the Dex in ``data_dir`` is complete, with embeddings if ``embeddings``."""
    return not _must_discard(data_dir, embeddings=embeddings) and dex_module.is_complete(data_dir)


def _must_discard(data_dir: Path, *, embeddings: bool) -> bool:
    """Whether the Dex in ``data_dir`` cannot be kept or resumed: another schema
    (or damaged), or filled without the embeddings that are now wanted. A Dex
    with embeddings is kept once complete, but not resumed without them."""
    if dex_module.stored_version(data_dir) != dex_module.SCHEMA_VERSION:
        return True  # with no Dex at all, discarding does nothing
    has = dex_module.has_embeddings(data_dir)
    if dex_module.is_complete(data_dir):
        return embeddings and not has
    return has != embeddings


def reference_picture(artwork: bytes) -> bytes:
    """A Reference: the Artwork shrunk onto a white square, as a JPEG."""
    with Image.open(io.BytesIO(artwork)) as original:
        image = original.convert("RGBA")
    image.thumbnail((REFERENCE_ART, REFERENCE_ART))
    square = Image.new("RGB", (REFERENCE, REFERENCE), "white")
    square.paste(image, ((REFERENCE - image.width) // 2, (REFERENCE - image.height) // 2), image)
    buffer = io.BytesIO()
    square.save(buffer, format="JPEG", quality=REFERENCE_QUALITY)
    return buffer.getvalue()


def form_label(species_name: str, variety_name: str) -> str | None:
    """The Form label the Dex stores for a PokeAPI variety; None if it is only cosmetic.

    ``("mossling", "mossling-alola")`` gives ``"alolan"``, the word Recognition uses;
    hyphens become spaces (``"mega-x"`` gives ``"mega x"``).
    """
    suffix = variety_name.removeprefix(f"{species_name}-")
    if any(fnmatchcase(suffix, pattern) for pattern in COSMETIC_SUFFIXES):
        return None
    # PokeAPI's short words in a variety suffix, spelled out as Recognition's Form labels say them.
    return " ".join(FORM_WORDS.get(word, word) for word in suffix.split("-"))


def choose_description(
    flavor_text_entries: list[dict[str, Any]], language: Language, order: Callable[[str], int]
) -> str | None:
    """The Description in ``language`` from the most recent game version that has one.

    ``order`` ranks a version name by release; on a tie the later entry wins.
    None if no version has a Description in that Language.
    """
    best: tuple[int, str] | None = None
    for item in flavor_text_entries:
        if item["language"]["name"] != language:
            continue
        rank = order(item["version"]["name"])
        if best is None or rank >= best[0]:
            best = (rank, item["flavor_text"])
    return clean_text(best[1]) if best else None


def clean_text(text: str) -> str:
    """Game text as one tidy line: PokeAPI keeps the games' line and page breaks."""
    soft_hyphen = "\N{SOFT HYPHEN}"  # marks a word split across two lines
    text = text.replace(f"{soft_hyphen}\n", "").replace(soft_hyphen, "")
    return re.sub(r"\s+", " ", text).strip()


class ProgressBar:
    """Draws ``[#####.....] 512/1025 Species`` on one line of a terminal."""

    def __init__(self, stream: TextIO = sys.stderr, width: int = 30) -> None:
        self._stream = stream
        self._width = width

    def __call__(self, done: int, total: int) -> None:
        filled = self._width * done // total if total else self._width
        bar = "#" * filled + "." * (self._width - filled)
        end = "\n" if done >= total else ""
        self._stream.write(f"\r[{bar}] {done}/{total} Species{end}")
        self._stream.flush()


class _PacedAPI:
    """PokeAPI with a shared pause before every request, and lookups already made kept.

    Safe to call from several workers at once.
    """

    def __init__(self, pokeapi: PokeAPI, clock: Clock) -> None:
        self._api = pokeapi
        self._clock = clock
        self._turn = threading.Lock()  # one pause at a time: requests start one by one
        self._lookups = threading.Lock()  # a shared lookup is fetched once
        self._type_names: dict[str, dict[str, str]] = {}
        self._version_group: dict[str, str] = {}
        self._group_order: dict[str, int] = {}

    def resource(self, path: str) -> dict[str, Any]:
        self._wait_turn()
        return self._api.resource(path)

    def artwork(self, url: str) -> bytes:
        self._wait_turn()
        return self._api.artwork(url)

    def _wait_turn(self) -> None:
        with self._turn:
            self._clock.sleep(PACE_S)

    def type_names(self, key: str) -> dict[str, str]:
        with self._lookups:
            if key not in self._type_names:
                self._type_names[key] = _names(self.resource(f"type/{key}")["names"])
            return self._type_names[key]

    def version_order(self, version: str) -> int:
        """When a game version came out, as PokeAPI orders version groups."""
        with self._lookups:
            if version not in self._version_group:
                version_group = self.resource(f"version/{version}")["version_group"]
                self._version_group[version] = version_group["name"]
            group = self._version_group[version]
            if group not in self._group_order:
                self._group_order[group] = self.resource(f"version-group/{group}")["order"]
            return self._group_order[group]


@dataclass(frozen=True)
class _Look:
    """A Form's Reference and its embedding."""

    form: str | None
    embedding: list[float]
    reference_jpeg: bytes


@dataclass(frozen=True)
class _Entry:
    form: str | None
    language: Language
    name: str
    types: tuple[EntryType, ...]
    description: str | None
    artwork_png: bytes


@dataclass(frozen=True)
class _Species:
    """One Species as fetched, ready to write to the Dex in one go."""

    dex_number: int
    english: str
    entries: tuple[_Entry, ...]
    looks: tuple[_Look, ...] = ()


def _write_species(writer: DexWriter, species: _Species) -> None:
    writer.add_species(species.dex_number, species.english)
    for entry in species.entries:
        writer.add_entry(
            species.dex_number,
            entry.form,
            entry.language,
            name=entry.name,
            types=entry.types,
            description=entry.description,
            artwork_png=entry.artwork_png,
        )
    for look in species.looks:
        writer.add_embedding(species.dex_number, look.form, look.embedding, look.reference_jpeg)


def _fetch_species(api: _PacedAPI, embedder: Embedder | None, dex_number: int) -> _Species:
    """Everything the Dex keeps about one Species. Runs on a worker; never touches the Dex."""
    species = api.resource(f"pokemon-species/{dex_number}")
    names = _names(species["names"])
    english = names.get(Language.EN, species["name"])
    species_names = {lang: names.get(lang, english) for lang in Language}
    descriptions = {
        lang: choose_description(species["flavor_text_entries"], lang, api.version_order)
        for lang in Language
    }
    entries: list[_Entry] = []
    looks: list[_Look] = []
    for variety in species["varieties"]:
        variety_name = variety["pokemon"]["name"]
        if variety["is_default"]:
            form = None
        else:
            form = form_label(species["name"], variety_name)
            if form is None:
                continue  # cosmetic: the Default Form stands for it
        pokemon = api.resource(f"pokemon/{variety_name}")
        types = sorted(pokemon["types"], key=lambda t: t["slot"])
        original = _artwork(api, pokemon)
        art = _card_artwork(original)
        if embedder is not None and original is not None:
            reference = reference_picture(original)
            looks.append(_Look(form, embedder.embed(reference), reference))
        entry_names = species_names if form is None else _form_names(api, pokemon, species_names)
        entries.extend(
            _Entry(
                form,
                lang,
                name=entry_names[lang],
                types=tuple(
                    EntryType(t["type"]["name"], _type_name(api, t["type"]["name"], lang))
                    for t in types
                ),
                # PokeAPI keeps Descriptions per Species: a Form gets its Species'.
                description=descriptions[lang] if form is None else None,
                artwork_png=art,
            )
            for lang in Language
        )
    return _Species(dex_number, english, tuple(entries), tuple(looks))


def _form_names(
    api: _PacedAPI, pokemon: dict[str, Any], species_names: dict[Language, str]
) -> dict[Language, str]:
    """A Form's name per Language: its own, else the Species' name with the Form's."""
    form = api.resource(f"pokemon-form/{pokemon['forms'][0]['name']}")
    own = _names(form["names"])
    form_names = _names(form["form_names"])
    result = {}
    for lang in Language:
        if lang in own:
            result[lang] = own[lang]
        elif lang in form_names:
            result[lang] = f"{species_names[lang]} ({form_names[lang]})"
        else:
            result[lang] = species_names[lang]
    return result


def _type_name(api: _PacedAPI, key: str, language: Language) -> str:
    names = api.type_names(key)
    return names.get(language) or names.get(Language.EN) or key.capitalize()


def _artwork(api: _PacedAPI, pokemon: dict[str, Any]) -> bytes | None:
    """The official Artwork file as PokeAPI serves it; None if there is none."""
    sprites = pokemon["sprites"]
    url = sprites["other"]["official-artwork"]["front_default"] or sprites["front_default"]
    return api.artwork(url) if url else None


def _card_artwork(artwork: bytes | None) -> bytes:
    """The Artwork shrunk to fit the Card; a blank square if there is none."""
    if artwork is not None:
        with Image.open(io.BytesIO(artwork)) as original:
            image = original.convert("RGBA")
        image.thumbnail((ARTWORK, ARTWORK))
    else:
        image = Image.new("RGBA", (ARTWORK, ARTWORK), (0, 0, 0, 0))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def _names(items: list[dict[str, Any]]) -> dict[Language, str]:
    """PokeAPI's ``names`` list, keeping only our Languages."""
    codes = {str(lang): lang for lang in Language}
    return {
        codes[item["language"]["name"]]: item["name"]
        for item in items
        if item["language"]["name"] in codes and item["name"]
    }
