"""Prefetch: filling the Dex from an invented, fake PokeAPI."""

import io
import json
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from pokedex import dex as dex_module
from pokedex.config import Config
from pokedex.dex import ARTWORK_DIR, DEX_FILE, Dex, DexError, DexWriter, EntryType
from pokedex.language import Language
from pokedex.ports import VisionError
from pokedex.prefetch import (
    PACE_S,
    REFERENCE,
    ProgressBar,
    choose_description,
    clean_text,
    form_label,
    prefetch,
)
from pokedex.recognition import FORM_WORDS, Match, recognise
from pokedex.screens import ARTWORK
from tests.fakes import (
    WAIT_S,
    FakeCamera,
    FakeEmbedder,
    FakePokeAPI,
    FakePorts,
    FakeVision,
    sentences,
)
from tests.harness import boot_to_idle, press, running
from tests.pokeapi_fixtures import (
    MOSSLING,
    PEBBLET,
    SPECIES_COUNT,
    SPROUTLE,
    VERSION_GROUP_OF,
    VERSION_GROUPS,
    fake_pokeapi,
)


class InstantClock:
    """A Clock whose ``sleep`` returns at once and only records the pause."""

    def __init__(self) -> None:
        self.slept: list[float] = []

    def now(self) -> float:
        return 0.0

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)


def run(api: FakePokeAPI, data_dir: Path) -> None:
    prefetch(api, data_dir, InstantClock())


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "data"


# The app can scan against what Prefetch builds


def test_the_app_scans_against_a_prefetched_dex(
    config: Config, fakes: FakePorts, data_dir: Path
) -> None:
    run(fake_pokeapi(), data_dir)
    dex = Dex(data_dir)
    fakes.vision.replies.append('{"species": "Mossling", "form": null, "confidence": 0.9}')
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        press(fakes)
        # Starting up, Idle twice, "Hold still…", "Looking…", Card reading, Card.
        fakes.display.wait_for(7)
    assert fakes.speaker.played == sentences("It naps on warm rocks. Moss grows on its back.")


def test_each_species_has_an_entry_in_every_language(data_dir: Path) -> None:
    run(fake_pokeapi(), data_dir)
    dex = Dex(data_dir)
    assert dex.find("Mossling") == MOSSLING
    assert dex.find("Pebblet") == PEBBLET
    entry = dex.entry(MOSSLING, None, Language.FR)
    assert entry.name == "Moussinet"
    assert entry.types == (EntryType("grass", "Feuille"), EntryType("rock", "Pierre"))
    assert entry.description == (
        "Il fait la sieste sur les rochers chauds. De la mousse pousse sur son dos."
    )


def test_a_missing_name_in_a_language_falls_back_to_english(data_dir: Path) -> None:
    run(fake_pokeapi(), data_dir)
    assert Dex(data_dir).entry(SPROUTLE, None, Language.IT).name == "Sproutle"


def test_artwork_is_shrunk_to_fit_the_card(data_dir: Path) -> None:
    run(fake_pokeapi(), data_dir)
    entry = Dex(data_dir).entry(MOSSLING, None, Language.EN)
    with Image.open(io.BytesIO(entry.artwork)) as art:
        assert max(art.size) == ARTWORK
        assert art.size == (ARTWORK, ARTWORK * 300 // 400)  # proportions kept


def test_a_species_without_artwork_gets_a_blank_square(data_dir: Path) -> None:
    run(fake_pokeapi(), data_dir)
    entry = Dex(data_dir).entry(SPROUTLE, None, Language.EN)
    with Image.open(io.BytesIO(entry.artwork)) as art:
        assert art.size == (ARTWORK, ARTWORK)
        assert art.getextrema()[3] == (0, 0)  # fully transparent


# Forms


def test_a_form_has_its_own_name_types_and_artwork_and_its_species_description(
    data_dir: Path,
) -> None:
    run(fake_pokeapi(), data_dir)
    dex = Dex(data_dir)
    species = dex.entry(MOSSLING, None, Language.EN)
    form = dex.entry(MOSSLING, "frostian", Language.EN)
    assert form.name == "Frostian Mossling"
    assert form.types == (EntryType("ice", "Frost"), EntryType("rock", "Stone"))
    assert form.artwork != species.artwork
    assert form.description == species.description
    assert not form.form_unknown


def test_a_form_name_falls_back_to_species_name_plus_form_name_then_species_name(
    data_dir: Path,
) -> None:
    run(fake_pokeapi(), data_dir)
    dex = Dex(data_dir)
    assert dex.entry(MOSSLING, "frostian", Language.IT).name == "Muschietto (Forma Gelida)"
    assert dex.entry(MOSSLING, "mega x", Language.FR).name == "Moussinet"


def test_cosmetic_variants_collapse_to_the_default_form(data_dir: Path) -> None:
    api = fake_pokeapi()
    run(api, data_dir)
    dex = Dex(data_dir)
    for label in ("party cap", "totem"):
        entry = dex.entry(MOSSLING, label, Language.EN)
        assert entry.form_unknown
        assert entry.name == "Mossling"
    # Never even fetched.
    assert not [r for r in api.requests if "party-cap" in r or "totem" in r]


@pytest.mark.parametrize(
    ("variety", "label"),
    [
        ("blob-alola", "alolan"),
        ("blob-galar", "galarian"),
        ("blob-hisui", "hisuian"),
        ("blob-paldea", "paldean"),
        ("blob-gmax", "gigantamax"),
        ("blob-mega", "mega"),
        ("blob-mega-x", "mega x"),
        ("blob-galar-zen", "galarian zen"),
        ("blob-origin", "origin"),
        ("blob-blue-striped", "blue striped"),  # an alternate Form, not a colour variant
    ],
)
def test_form_labels_use_recognitions_words(variety: str, label: str) -> None:
    assert form_label("blob", variety) == label


def test_form_words_change_only_with_a_dex_schema_bump() -> None:
    # Prefetch spells stored Form labels out with FORM_WORDS, and a complete Dex is
    # never refilled: a change to the table leaves devices with the old labels unless
    # SCHEMA_VERSION goes up too. Update both pinned values together.
    assert (FORM_WORDS, dex_module.SCHEMA_VERSION) == (
        {
            "alola": "alolan",
            "galar": "galarian",
            "hisui": "hisuian",
            "paldea": "paldean",
            "gmax": "gigantamax",
        },
        3,
    ), "FORM_WORDS changed: bump dex.SCHEMA_VERSION so devices refill their Dex"


@pytest.mark.parametrize(
    "variety",
    [
        "blob-world-cap",
        "blob-rock-star",
        "blob-totem",
        "blob-totem-alola",
        "blob-starter",
        "blob-red-meteor",
        "blob-blue",
        "blob-battle-bond",
        "blob-10-power-construct",
        "blob-small",
        "blob-female",
        "blob-yellow-plumage",
        "blob-sprinting-build",
        "blob-drive-mode",
    ],
)
def test_cosmetic_variety_suffixes_have_no_form_label(variety: str) -> None:
    assert form_label("blob", variety) is None


def test_recognition_finds_a_form_written_with_a_hyphen(data_dir: Path) -> None:
    run(fake_pokeapi(), data_dir)
    vision = FakeVision()
    vision.replies.append('{"species": "Mossling", "form": "Mega-X", "confidence": 0.9}')
    result = recognise(
        camera=FakeCamera(),
        vision=vision,
        embedder=None,
        dex=Dex(data_dir),
        threshold=0.6,
        margin_threshold=0.035,
        on_captured=lambda: None,
    )
    assert result == Match(dex_number=MOSSLING, form="mega x", uncertain=False)


# Description choice


def _order(version: str) -> int:
    return VERSION_GROUPS[VERSION_GROUP_OF[version]]


def _flavor(*items: tuple[str, str, str]) -> list[dict[str, object]]:
    return [
        {"flavor_text": text, "language": {"name": lang}, "version": {"name": version}}
        for lang, version, text in items
    ]


def test_the_description_is_from_the_most_recent_version_in_that_language() -> None:
    flavor = _flavor(
        ("en", "tide", "Newest English."),  # tide is the newest version
        ("en", "dawn", "Oldest English."),
        ("fr", "dawn", "Le plus ancien."),
        ("fr", "ember", "Le plus récent en français."),  # no French in tide
    )
    assert choose_description(flavor, Language.EN, _order) == "Newest English."
    assert choose_description(flavor, Language.FR, _order) == "Le plus récent en français."
    assert choose_description(flavor, Language.IT, _order) is None


def test_between_two_versions_of_the_same_release_the_later_entry_wins() -> None:
    flavor = _flavor(("it", "dawn", "Prima."), ("it", "dusk", "Dopo."))
    assert choose_description(flavor, Language.IT, _order) == "Dopo."


def test_description_text_loses_the_games_line_and_page_breaks() -> None:
    assert clean_text("It naps\non warm\frocks.  Mo\N{SOFT HYPHEN}\nss grows.\n") == (
        "It naps on warm rocks. Moss grows."
    )


def test_prefetch_stores_the_chosen_descriptions(data_dir: Path) -> None:
    run(fake_pokeapi(), data_dir)
    dex = Dex(data_dir)
    assert dex.entry(MOSSLING, None, Language.EN).description == (
        "It naps on warm rocks. Moss grows on its back."
    )
    assert dex.entry(MOSSLING, None, Language.IT).description == (
        "Sul dorso gli cresce il muschio."
    )
    assert dex.entry(PEBBLET, None, Language.FR).description == ""  # none in French


# Resume and idempotence


def test_an_interrupted_prefetch_leaves_a_dex_the_app_will_not_open(data_dir: Path) -> None:
    api = fake_pokeapi()
    api.drop_at = "pokemon/mossling-frostian"
    with pytest.raises(OSError):
        run(api, data_dir)
    with pytest.raises(DexError, match="partly filled"):
        Dex(data_dir)


def test_a_rerun_resumes_without_refetching_finished_species(data_dir: Path) -> None:
    api = fake_pokeapi()
    api.drop_at = "pokemon/mossling-frostian"  # in the middle of the last Species
    with pytest.raises(OSError):
        run(api, data_dir)

    api.drop_at = None
    api.requests.clear()
    run(api, data_dir)

    assert "pokemon-species/1" not in api.requests
    assert "pokemon-species/2" not in api.requests
    assert "pokemon-species/3" in api.requests
    dex = Dex(data_dir)
    assert dex.entry(MOSSLING, "frostian", Language.EN).name == "Frostian Mossling"
    assert dex.entry(PEBBLET, None, Language.EN).name == "Pebblet"


def test_rerunning_a_complete_prefetch_does_nothing(data_dir: Path) -> None:
    api = fake_pokeapi()
    run(api, data_dir)
    before = (data_dir / DEX_FILE).read_bytes()

    api.requests.clear()
    run(api, data_dir)

    assert api.requests == []
    assert (data_dir / DEX_FILE).read_bytes() == before


def test_a_schema_version_change_rebuilds_the_dex_from_scratch(data_dir: Path) -> None:
    with DexWriter(data_dir) as old:
        old.add_species(99, "Leftover")
        old.mark_complete()
    with closing(sqlite3.connect(data_dir / DEX_FILE)) as db, db:
        db.execute("UPDATE meta SET value = '1' WHERE key = 'schema_version'")
    stale_art = data_dir / ARTWORK_DIR / "stale.png"
    stale_art.write_bytes(b"old")
    reading = data_dir / "readings" / "kept.wav"
    reading.parent.mkdir()
    reading.write_bytes(b"audio")

    api = fake_pokeapi()
    run(api, data_dir)

    assert "pokemon-species/1" in api.requests
    dex = Dex(data_dir)
    assert dex.find("Leftover") is None
    assert dex.find("Mossling") == MOSSLING
    assert dex_module.stored_version(data_dir) == dex_module.SCHEMA_VERSION
    assert not stale_art.exists()
    assert reading.read_bytes() == b"audio"  # the Reading cache is not the Dex


def test_a_damaged_dex_file_is_rebuilt(data_dir: Path) -> None:
    data_dir.mkdir()
    (data_dir / DEX_FILE).write_bytes(b"this is not a database")
    run(fake_pokeapi(), data_dir)
    assert Dex(data_dir).find("Pebblet") == PEBBLET


# Pacing and progress


def test_every_request_waits_for_a_pause(data_dir: Path) -> None:
    api = fake_pokeapi()
    clock = InstantClock()
    prefetch(api, data_dir, clock)
    assert clock.slept == [PACE_S] * len(api.requests)


def test_species_are_fetched_at_the_same_time(data_dir: Path) -> None:
    api = fake_pokeapi()
    both_asked = threading.Barrier(2, timeout=WAIT_S)  # one at a time would wait forever
    fetch = api.resource

    def resource(path: str) -> dict[str, Any]:
        if path in ("pokemon-species/1", "pokemon-species/2"):
            both_asked.wait()
        return fetch(path)

    api.resource = resource  # type: ignore[method-assign]
    run(api, data_dir)
    assert Dex(data_dir).find("Pebblet") == PEBBLET


def test_the_pause_is_shared_so_requests_start_one_at_a_time(data_dir: Path) -> None:
    class OverlapClock(InstantClock):
        """Records how many threads were pausing at once."""

        def __init__(self) -> None:
            super().__init__()
            self._lock = threading.Lock()
            self.pausing = 0
            self.most_at_once = 0

        def sleep(self, seconds: float) -> None:
            with self._lock:
                self.slept.append(seconds)
                self.pausing += 1
                self.most_at_once = max(self.most_at_once, self.pausing)
            time.sleep(0.002)  # real time, so an overlap would show
            with self._lock:
                self.pausing -= 1

    clock = OverlapClock()
    prefetch(fake_pokeapi(), data_dir, clock)
    assert clock.most_at_once == 1
    assert len(clock.slept) > SPECIES_COUNT


def test_shared_lookups_are_fetched_once(data_dir: Path) -> None:
    api = fake_pokeapi()
    run(api, data_dir)
    assert api.requests.count("type/rock") == 1
    assert api.requests.count("version/dawn") == 1
    assert api.requests.count("version-group/dawn-dusk") == 1


def test_progress_is_reported_per_species(data_dir: Path) -> None:
    progress: list[tuple[int, int]] = []
    prefetch(fake_pokeapi(), data_dir, InstantClock(), on_progress=lambda *p: progress.append(p))
    assert progress == [(n, SPECIES_COUNT) for n in range(SPECIES_COUNT + 1)]


def test_progress_after_a_resume_starts_from_the_species_already_in(data_dir: Path) -> None:
    api = fake_pokeapi()
    api.drop_at = "pokemon-species/3"
    with pytest.raises(OSError):
        run(api, data_dir)
    api.drop_at = None
    progress: list[tuple[int, int]] = []
    prefetch(api, data_dir, InstantClock(), on_progress=lambda *p: progress.append(p))
    assert progress == [(2, 3), (3, 3)]


def test_the_progress_bar_draws_on_one_line_and_ends_it_when_done() -> None:
    out = io.StringIO()
    bar = ProgressBar(out, width=10)
    bar(0, 4)
    bar(2, 4)
    bar(4, 4)
    assert out.getvalue() == (
        "\r[..........] 0/4 Species\r[#####.....] 2/4 Species\r[##########] 4/4 Species\n"
    )


def test_nothing_from_the_fixtures_is_real_pokeapi_data() -> None:
    """A guard on the fixtures themselves: every URL points at an invented host."""
    api = fake_pokeapi()
    assert all(url.startswith("https://art.example/") for url in api.artworks)
    assert "pokeapi.co" not in json.dumps(api.resources)


# Embeddings (#110)


def run_embedding(api: FakePokeAPI, data_dir: Path, embedder: FakeEmbedder) -> None:
    prefetch(api, data_dir, InstantClock(), embedder=embedder)


def stored_forms(dex: Dex) -> set[tuple[int, str | None]]:
    return {(s.dex_number, s.form) for s in dex.search([0.0, 0.0, 1.0])}


def test_with_an_embedder_each_form_with_artwork_gets_a_reference_and_its_embedding(
    data_dir: Path,
) -> None:
    embedder = FakeEmbedder()
    run_embedding(fake_pokeapi(), data_dir, embedder)
    dex = Dex(data_dir)
    assert dex.has_embeddings()
    # Sproutle has no Artwork, so nothing to embed; cosmetic variants are not Forms.
    assert stored_forms(dex) == {
        (PEBBLET, None),
        (MOSSLING, None),
        (MOSSLING, "frostian"),
        (MOSSLING, "mega x"),
    }
    references = [dex.reference(n, form) for n, form in sorted(stored_forms(dex), key=str)]
    assert sorted(embedder.embedded) == sorted(references)  # each Reference was embedded


def test_a_reference_is_the_artwork_on_a_white_square(data_dir: Path) -> None:
    run_embedding(fake_pokeapi(), data_dir, FakeEmbedder())
    with Image.open(io.BytesIO(Dex(data_dir).reference(MOSSLING, "frostian"))) as reference:
        assert reference.format == "JPEG"
        assert reference.size == (REFERENCE, REFERENCE)
        rgb = reference.convert("RGB")
        assert all(channel > 245 for channel in rgb.getpixel((2, 2)))  # a white corner
        r, g, b = rgb.getpixel((REFERENCE // 2, REFERENCE // 2))  # the frosted blob
        assert b > r + 40


def test_embeddings_are_stored_at_unit_length(data_dir: Path) -> None:
    run_embedding(fake_pokeapi(), data_dir, FakeEmbedder(default=(3.0, 0.0, 4.0)))
    [similarity] = {round(s.similarity, 6) for s in Dex(data_dir).search([0.6, 0.0, 0.8])}
    assert similarity == 1.0


def test_without_an_embedder_the_dex_has_no_embeddings(data_dir: Path) -> None:
    run(fake_pokeapi(), data_dir)
    dex = Dex(data_dir)
    assert not dex.has_embeddings()
    assert dex.search([1.0]) == []


def test_a_complete_dex_without_embeddings_is_refilled_once_an_embedder_is_there(
    data_dir: Path,
) -> None:
    run(fake_pokeapi(), data_dir)
    api = fake_pokeapi()
    run_embedding(api, data_dir, FakeEmbedder())
    assert api.requests  # fetched again
    assert len(stored_forms(Dex(data_dir))) == 4


def test_a_complete_dex_with_embeddings_is_kept_without_an_embedder(data_dir: Path) -> None:
    run_embedding(fake_pokeapi(), data_dir, FakeEmbedder())
    api = fake_pokeapi()
    run(api, data_dir)
    assert api.requests == []
    assert Dex(data_dir).has_embeddings()


def test_a_half_filled_dex_is_not_resumed_with_or_without_embeddings_it_lacks(
    data_dir: Path,
) -> None:
    api = fake_pokeapi()
    api.drop_at = "pokemon-species/2"
    with pytest.raises(OSError):
        run(api, data_dir)  # some Species stored, without embeddings
    run_embedding(fake_pokeapi(), data_dir, FakeEmbedder())
    assert len(stored_forms(Dex(data_dir))) == 4  # every Species embedded, none left out


def test_an_embedder_failure_stops_prefetch_and_a_rerun_resumes(data_dir: Path) -> None:
    embedder = FakeEmbedder()
    embedder.failure = VisionError(429, "quota")
    with pytest.raises(VisionError):
        run_embedding(fake_pokeapi(), data_dir, embedder)
    assert not dex_module.is_complete(data_dir)
    embedder.failure = None
    run_embedding(fake_pokeapi(), data_dir, embedder)
    assert len(stored_forms(Dex(data_dir))) == 4
