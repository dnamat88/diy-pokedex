"""Dex: name lookup, Entries per Language, and the schema version."""

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from pokedex.dex import DEX_FILE, Dex, DexError, DexWriter, EntryType
from pokedex.language import Language
from tests.dex_fixtures import (
    FROST,
    FROSTIAN,
    LEAF,
    MOSSLING,
    STONE,
    artwork_png,
    frostian_artwork_png,
    seed_dex,
)


def test_finds_a_species_by_english_name_ignoring_case_and_spacing(tmp_path: Path) -> None:
    dex = seed_dex(tmp_path)
    assert dex.find("Mossling") == MOSSLING
    assert dex.find("  mOSSling ") == MOSSLING
    assert dex.find("Nothingmon") is None


def test_an_entry_is_in_the_language_asked_for(tmp_path: Path) -> None:
    dex = seed_dex(tmp_path)
    entry = dex.entry(MOSSLING, None, Language.FR)
    assert entry.dex_number == MOSSLING
    assert entry.name == "Moussinet"
    assert entry.types == (EntryType(LEAF, "Feuille"), EntryType(STONE, "Pierre"))
    assert entry.description.startswith("Il fait la sieste")
    assert entry.artwork == artwork_png()


def test_a_form_entry_has_the_forms_own_name_types_and_artwork(tmp_path: Path) -> None:
    dex = seed_dex(tmp_path)
    entry = dex.entry(MOSSLING, FROSTIAN, Language.IT)
    assert entry.dex_number == MOSSLING
    assert entry.name == "Muschietto Gelido"
    assert entry.types == (EntryType(FROST, "Gelo"), EntryType(STONE, "Pietra"))
    assert entry.artwork == frostian_artwork_png()
    assert not entry.form_unknown


@pytest.mark.parametrize("language", list(Language))
def test_a_form_without_its_own_description_gets_its_species_description(
    tmp_path: Path, language: Language
) -> None:
    dex = seed_dex(tmp_path)
    species = dex.entry(MOSSLING, None, language)
    assert dex.entry(MOSSLING, FROSTIAN, language).description == species.description


def test_a_form_with_its_own_description_keeps_it(tmp_path: Path) -> None:
    seed_dex(tmp_path)
    with DexWriter(tmp_path) as writer:
        writer.add_entry(
            MOSSLING,
            "lofty",
            Language.EN,
            name="Lofty Mossling",
            types=(EntryType(LEAF, "Leaf"),),
            description="It floats above the treetops.",
            artwork_png=artwork_png(),
        )
    assert Dex(tmp_path).entry(MOSSLING, "lofty", Language.EN).description == (
        "It floats above the treetops."
    )


def test_a_form_the_dex_does_not_know_is_the_default_form_flagged_unknown(tmp_path: Path) -> None:
    dex = seed_dex(tmp_path)
    entry = dex.entry(MOSSLING, "mega", Language.EN)
    assert entry.form_unknown
    assert entry == replace(dex.entry(MOSSLING, None, Language.EN), form_unknown=True)


def test_the_default_form_is_never_flagged_unknown(tmp_path: Path) -> None:
    dex = seed_dex(tmp_path)
    assert not dex.entry(MOSSLING, None, Language.EN).form_unknown


def test_a_missing_dex_says_to_run_setup(tmp_path: Path) -> None:
    with pytest.raises(DexError, match="setup"):
        Dex(tmp_path)


def test_another_schema_version_is_refused(tmp_path: Path) -> None:
    seed_dex(tmp_path)
    with closing(sqlite3.connect(tmp_path / DEX_FILE)) as db, db:
        db.execute("UPDATE meta SET value = '0' WHERE key = 'schema_version'")
    with pytest.raises(DexError, match="schema version 0"):
        Dex(tmp_path)


def test_a_species_forms_are_its_stored_labels_in_the_order_prefetch_stored_them(
    tmp_path: Path,
) -> None:
    seed_dex(tmp_path)
    with DexWriter(tmp_path) as writer:
        for label in ("frostian wild", "frostian calm"):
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
    assert Dex(tmp_path).forms(MOSSLING) == [FROSTIAN, "frostian wild", "frostian calm"]


def test_a_species_with_only_its_default_form_has_no_forms(tmp_path: Path) -> None:
    dex = seed_dex(tmp_path)
    assert dex.forms(MOSSLING + 1) == []
