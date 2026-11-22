"""Dex: name lookup, Entries per Language, and the schema version."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from pokedex.dex import DEX_FILE, Dex, DexError, EntryType
from pokedex.language import Language
from tests.dex_fixtures import LEAF, MOSSLING, STONE, artwork_png, seed_dex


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


def test_a_missing_dex_says_to_run_setup(tmp_path: Path) -> None:
    with pytest.raises(DexError, match="setup"):
        Dex(tmp_path)


def test_another_schema_version_is_refused(tmp_path: Path) -> None:
    seed_dex(tmp_path)
    with closing(sqlite3.connect(tmp_path / DEX_FILE)) as db, db:
        db.execute("UPDATE meta SET value = '0' WHERE key = 'schema_version'")
    with pytest.raises(DexError, match="schema version 0"):
        Dex(tmp_path)
