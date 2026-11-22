"""Dex: the on-device copy of every Entry, built by Prefetch during setup.

Stored in the data directory, never in the repo: a stdlib SQLite file plus one
pre-resized Artwork PNG per Species or Form. The file carries a schema
version; a different version means a fresh Prefetch, never a migration.

Reading (``Dex``) is safe from any thread: each call opens its own read-only
connection. Writing (``DexWriter``) is for Prefetch and test fixtures.
"""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from pokedex.language import Language

SCHEMA_VERSION = 1
DEX_FILE = "dex.sqlite"
ARTWORK_DIR = "artwork"
DEFAULT_FORM = ""  # how the Default Form is stored

_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE species (
    dex_number INTEGER PRIMARY KEY,
    lookup_name TEXT NOT NULL UNIQUE  -- English name, normalised by lookup_key()
);
CREATE TABLE entries (
    dex_number INTEGER NOT NULL REFERENCES species (dex_number),
    form TEXT NOT NULL,      -- DEFAULT_FORM or a Form label
    language TEXT NOT NULL,
    name TEXT NOT NULL,
    types TEXT NOT NULL,     -- JSON list of [key, name in this Language]
    description TEXT NOT NULL,  -- '' for a Form that has none of its own
    artwork TEXT NOT NULL,   -- file name in the artwork directory
    PRIMARY KEY (dex_number, form, language)
);
"""


class DexError(Exception):
    """The Dex is missing, has another schema version, or lacks an Entry."""


@dataclass(frozen=True)
class EntryType:
    """One of an Entry's types: PokeAPI's key (``"fire"``), and its name in the Entry's Language."""

    key: str
    name: str


@dataclass(frozen=True)
class Entry:
    """The Pokédex content for one Species or Form in one Language."""

    dex_number: int
    name: str
    types: tuple[EntryType, ...]
    description: str
    artwork: bytes  # PNG, already sized for the Card
    form_unknown: bool = False  # a Form was asked for that the Dex does not have


def lookup_key(name: str) -> str:
    """How Species names are compared: case and spacing do not matter."""
    return " ".join(name.casefold().split())


class Dex:
    def __init__(self, data_dir: Path) -> None:
        self._dir = data_dir
        self._path = data_dir / DEX_FILE
        if not self._path.exists():
            raise DexError(f"no Dex at {self._path}; run ./setup.sh to fill it")
        with self._connect() as db:
            row = db.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        version = int(row[0]) if row else None
        if version != SCHEMA_VERSION:
            raise DexError(
                f"Dex schema version {version}, expected {SCHEMA_VERSION}; "
                "run ./setup.sh to rebuild it"
            )

    def find(self, species_name: str) -> int | None:
        """The Dex number of the Species with this English name, or None."""
        with self._connect() as db:
            row = db.execute(
                "SELECT dex_number FROM species WHERE lookup_name = ?", (lookup_key(species_name),)
            ).fetchone()
        return row[0] if row else None

    def entry(self, dex_number: int, form: str | None, language: Language) -> Entry:
        """The Entry for a Species (or one of its Forms) in a Language.

        A Form's Entry has the Form's own name, types and Artwork; a Form with no
        Description of its own gets its Species' Description. A Form the Dex does
        not know falls back to the Default Form, flagged ``form_unknown``.
        """
        with self._connect() as db:
            row = self._entry_row(db, dex_number, form, language) if form else None
            default = self._entry_row(db, dex_number, DEFAULT_FORM, language)
        form_unknown = bool(form) and row is None
        row = row or default
        if row is None:
            raise DexError(f"no Entry for Dex number {dex_number} in {language}")
        name, types, description, artwork = row
        if not description and default is not None:
            description = default[2]
        return Entry(
            dex_number=dex_number,
            name=name,
            types=tuple(EntryType(key, name) for key, name in json.loads(types)),
            description=description,
            artwork=(self._dir / ARTWORK_DIR / artwork).read_bytes(),
            form_unknown=form_unknown,
        )

    @staticmethod
    def _entry_row(
        db: sqlite3.Connection, dex_number: int, form: str, language: Language
    ) -> tuple[str, str, str, str] | None:
        return db.execute(
            "SELECT name, types, description, artwork FROM entries"
            " WHERE dex_number = ? AND form = ? AND language = ?",
            (dex_number, form, str(language)),
        ).fetchone()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(f"file:{self._path}?mode=ro", uri=True)) as db:
            yield db


class DexWriter:
    """Creates a Dex and adds Entries to it. Used by Prefetch and by test fixtures."""

    def __init__(self, data_dir: Path) -> None:
        self._dir = data_dir
        (data_dir / ARTWORK_DIR).mkdir(parents=True, exist_ok=True)
        path = data_dir / DEX_FILE
        fresh = not path.exists()
        self._db = sqlite3.connect(path)
        if fresh:
            self._db.executescript(_SCHEMA)
            self._db.execute(
                "INSERT INTO meta (key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),)
            )

    def add_species(self, dex_number: int, english_name: str) -> None:
        self._db.execute(
            "INSERT OR REPLACE INTO species (dex_number, lookup_name) VALUES (?, ?)",
            (dex_number, lookup_key(english_name)),
        )

    def add_entry(
        self,
        dex_number: int,
        form: str | None,
        language: Language,
        *,
        name: str,
        types: tuple[EntryType, ...],
        description: str | None,
        artwork_png: bytes,
    ) -> None:
        """Add one Entry. A Form with no Description of its own passes None."""
        form = form or DEFAULT_FORM
        artwork = f"{dex_number}-{form or 'default'}.png"
        (self._dir / ARTWORK_DIR / artwork).write_bytes(artwork_png)
        self._db.execute(
            "INSERT OR REPLACE INTO entries"
            " (dex_number, form, language, name, types, description, artwork)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                dex_number,
                form,
                str(language),
                name,
                json.dumps([[t.key, t.name] for t in types]),
                description or "",
                artwork,
            ),
        )

    def close(self) -> None:
        self._db.commit()
        self._db.close()

    def __enter__(self) -> "DexWriter":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
