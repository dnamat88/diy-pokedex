"""An invented PokeAPI for Prefetch tests, shaped like the real REST resources.

Every name, text, game version and image here is made up or drawn in code.
Nothing comes from PokeAPI, Nintendo or TPC.

Three Species: Pebblet (1) and Sproutle (2) are plain; Mossling (3) has a
regional Form, a Mega Form and two cosmetic variants, and Descriptions from
several invented game versions.
"""

import io
from typing import Any

from PIL import Image, ImageDraw

from tests.fakes import FakePokeAPI

PEBBLET, SPROUTLE, MOSSLING = 1, 2, 3
SPECIES_COUNT = 3

# Invented game versions. Groups are listed newest first on purpose: release order
# comes from each group's ``order``, never from list position.
VERSION_GROUPS = {"tide": 3, "ember": 2, "dawn-dusk": 1}
VERSION_GROUP_OF = {"tide": "tide", "ember": "ember", "dawn": "dawn-dusk", "dusk": "dawn-dusk"}

# Descriptions as PokeAPI stores them: with the games' line and page breaks.
MOSSLING_FLAVOR = [
    ("en", "tide", "It naps on warm rocks.\nMoss grows\fon its back."),
    ("en", "dawn", "An old line nobody reads."),
    ("fr", "ember", "Il fait la sieste sur les rochers chauds.\nDe la mousse pousse sur son dos."),
    ("fr", "dawn", "Une vieille ligne."),
    ("it", "dawn", "Sonnecchia sulle rocce calde."),
    ("it", "dusk", "Sul dorso gli cresce il muschio."),
    ("de", "tide", "Kein Text in unseren Sprachen."),
]

TYPES = {
    "grass": {"en": "Leaf", "fr": "Feuille", "it": "Foglia"},
    "rock": {"en": "Stone", "fr": "Pierre", "it": "Pietra"},
    "ice": {"en": "Frost", "fr": "Givre", "it": "Gelo"},
}

ARTWORK_SIZE = (400, 300)  # bigger than the Card, so Prefetch has to shrink it


def artwork_url(variety: str) -> str:
    return f"https://art.example/{variety}.png"


def artwork_png(colour: str) -> bytes:
    """A large blob in ``colour``, drawn in code."""
    image = Image.new("RGBA", ARTWORK_SIZE, (0, 0, 0, 0))
    ImageDraw.Draw(image).ellipse([(50, 40), (350, 280)], fill=colour, outline="#222222", width=6)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _names(**by_language: str) -> list[dict[str, Any]]:
    return [{"language": {"name": lang}, "name": name} for lang, name in by_language.items()]


def _species(
    number: int,
    name: str,
    names: list[dict[str, Any]],
    flavor: list[tuple[str, str, str]],
    varieties: list[tuple[str, bool]],
) -> dict[str, Any]:
    return {
        "id": number,
        "name": name,
        "names": names,
        "flavor_text_entries": [
            {"flavor_text": text, "language": {"name": lang}, "version": {"name": version}}
            for lang, version, text in flavor
        ],
        "varieties": [
            {"is_default": default, "pokemon": {"name": variety}} for variety, default in varieties
        ],
    }


def _pokemon(variety: str, types: list[str], *, artwork: str | None) -> dict[str, Any]:
    return {
        "name": variety,
        # Slots listed out of order on purpose: the Card shows slot 1 first.
        "types": [
            {"slot": slot, "type": {"name": key}}
            for slot, key in reversed(list(enumerate(types, 1)))
        ],
        "sprites": {
            "front_default": None,
            "other": {"official-artwork": {"front_default": artwork}},
        },
        "forms": [{"name": variety}],
    }


def fake_pokeapi() -> FakePokeAPI:
    api = FakePokeAPI()
    r = api.resources
    r["pokemon-species?limit=1"] = {"count": SPECIES_COUNT, "results": []}

    r["pokemon-species/1"] = _species(
        PEBBLET,
        "pebblet",
        _names(en="Pebblet", fr="Caillouné", it="Sassolino"),
        [("en", "ember", "It rolls downhill for fun.")],
        [("pebblet", True)],
    )
    r["pokemon/pebblet"] = _pokemon("pebblet", ["rock"], artwork=artwork_url("pebblet"))
    api.artworks[artwork_url("pebblet")] = artwork_png("#9e9e9e")

    # Sproutle has no Italian name and no Artwork at all.
    r["pokemon-species/2"] = _species(
        SPROUTLE,
        "sproutle",
        _names(en="Sproutle", fr="Pousson"),
        [("en", "dawn", "It sleeps in flower pots.")],
        [("sproutle", True)],
    )
    r["pokemon/sproutle"] = _pokemon("sproutle", ["grass"], artwork=None)

    r["pokemon-species/3"] = _species(
        MOSSLING,
        "mossling",
        _names(en="Mossling", fr="Moussinet", it="Muschietto"),
        MOSSLING_FLAVOR,
        [
            ("mossling", True),
            ("mossling-frostian", False),
            ("mossling-party-cap", False),  # cosmetic: a costume
            ("mossling-totem", False),  # cosmetic: just bigger
            ("mossling-mega-x", False),
        ],
    )
    for variety, types, colour in [
        ("mossling", ["grass", "rock"], "#6b8f3a"),
        ("mossling-frostian", ["ice", "rock"], "#7fb3d5"),
        ("mossling-party-cap", ["grass", "rock"], "#ff00ff"),
        ("mossling-totem", ["grass", "rock"], "#ff00ff"),
        ("mossling-mega-x", ["grass"], "#2e7d32"),
    ]:
        r[f"pokemon/{variety}"] = _pokemon(variety, types, artwork=artwork_url(variety))
        api.artworks[artwork_url(variety)] = artwork_png(colour)
    # The Frostian Form has its own name in English and French only, and a Form name in
    # Italian; the Mega Form has no names at all.
    r["pokemon-form/mossling-frostian"] = {
        "names": _names(en="Frostian Mossling", fr="Moussinet de Givre"),
        "form_names": _names(en="Frostian Form", it="Forma Gelida"),
    }
    r["pokemon-form/mossling-mega-x"] = {"names": [], "form_names": []}

    for key, names in TYPES.items():
        r[f"type/{key}"] = {"names": _names(**names)}
    for version, group in VERSION_GROUP_OF.items():
        r[f"version/{version}"] = {"version_group": {"name": group}}
    for group, order in VERSION_GROUPS.items():
        r[f"version-group/{group}"] = {"order": order}
    return api
