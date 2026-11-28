"""An invented Dex for tests: made-up Species, text and code-generated Artwork.

Nothing here is Nintendo/TPC content, and nothing comes from PokeAPI.
"""

import io
from pathlib import Path

from PIL import Image, ImageDraw

from pokedex.dex import Dex, DexWriter, Entry, EntryType
from pokedex.language import Language

MOSSLING = 42  # an invented Species, at an invented Dex number

# Type keys are PokeAPI's generic words, so the Card can colour the badges;
# the names shown are invented.
LEAF, STONE, FROST = "grass", "rock", "ice"

# An invented regional Form of Mossling, with its own name, types and Artwork
# but no Description of its own: it uses Mossling's.
FROSTIAN = "frostian"

MOSSLING_ENTRIES = {
    Language.EN: (
        "Mossling",
        (EntryType(LEAF, "Leaf"), EntryType(STONE, "Stone")),
        "It naps on warm rocks. Moss grows on its back.",
    ),
    Language.FR: (
        "Moussinet",
        (EntryType(LEAF, "Feuille"), EntryType(STONE, "Pierre")),
        "Il fait la sieste sur les rochers chauds. De la mousse pousse sur son dos.",
    ),
    Language.IT: (
        "Muschietto",
        (EntryType(LEAF, "Foglia"), EntryType(STONE, "Pietra")),
        "Sonnecchia sulle rocce calde. Sul dorso gli cresce il muschio.",
    ),
}


FROSTIAN_ENTRIES = {
    Language.EN: ("Frostian Mossling", (EntryType(FROST, "Frost"), EntryType(STONE, "Stone"))),
    Language.FR: ("Moussinet de Givre", (EntryType(FROST, "Givre"), EntryType(STONE, "Pierre"))),
    Language.IT: ("Muschietto Gelido", (EntryType(FROST, "Gelo"), EntryType(STONE, "Pietra"))),
}


# Long enough not to fit on the LCD strip, in every Language.
LONG_DESCRIPTIONS = {
    Language.EN: (
        "It naps on warm rocks for hours. The moss on its back holds the morning dew, "
        "and on dry days it sips it slowly. When scared it curls up and looks like a "
        "green stone, so nobody walking by notices it."
    ),
    Language.FR: (
        "Il fait la sieste sur les rochers chauds pendant des heures. La mousse de son "
        "dos garde la rosée du matin, et les jours secs il la boit à petites gorgées. "
        "Effrayé, il se roule en boule et ressemble à une pierre verte."
    ),
    Language.IT: (
        "Sonnecchia sulle rocce calde per ore. Il muschio che gli cresce sul dorso "
        "trattiene la rugiada del mattino, e nelle giornate secche la beve a piccoli "
        "sorsi. Quando si spaventa si appallottola e sembra un sasso verde."
    ),
}
LONG_NAMES = {Language.EN: "Mossling", Language.FR: "Moussinet", Language.IT: "Muschietto"}
LONG_TYPE_NAMES = {
    Language.EN: ("Leaf", "Stone"),
    Language.FR: ("Feuille", "Pierre"),
    Language.IT: ("Foglia", "Pietra"),
}


def long_mossling_entries() -> dict[Language, Entry]:
    """Mossling with a Description too long for the Card's LCD strip, in every Language."""
    return {
        language: Entry(
            MOSSLING,
            LONG_NAMES[language],
            (
                EntryType(LEAF, LONG_TYPE_NAMES[language][0]),
                EntryType(STONE, LONG_TYPE_NAMES[language][1]),
            ),
            LONG_DESCRIPTIONS[language],
            artwork_png(),
        )
        for language in Language
    }


def artwork_png() -> bytes:
    """A small green blob with a leaf on top, drawn in code."""
    return _blob(body="#6b8f3a", outline="#2f4a16", leaf="#9acd32")


def frostian_artwork_png() -> bytes:
    """The same blob, frosted blue."""
    return _blob(body="#7fb3d5", outline="#1f3a5a", leaf="#d6eaf8")


def _blob(*, body: str, outline: str, leaf: str) -> bytes:
    image = Image.new("RGBA", (120, 120), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse([(14, 34), (106, 112)], fill=body, outline=outline, width=3)
    draw.ellipse([(38, 58), (50, 70)], fill="#f5f5dc")
    draw.ellipse([(70, 58), (82, 70)], fill="#f5f5dc")
    draw.polygon([(60, 6), (80, 36), (60, 44), (40, 36)], fill=leaf, outline=outline)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def seed_dex(data_dir: Path) -> Dex:
    art = artwork_png()
    with DexWriter(data_dir) as dex:
        dex.add_species(MOSSLING, "Mossling")
        for language, (name, types, description) in MOSSLING_ENTRIES.items():
            dex.add_entry(
                MOSSLING,
                None,
                language,
                name=name,
                types=types,
                description=description,
                artwork_png=art,
            )
        frost_art = frostian_artwork_png()
        for language, (name, types) in FROSTIAN_ENTRIES.items():
            dex.add_entry(
                MOSSLING,
                FROSTIAN,
                language,
                name=name,
                types=types,
                description=None,
                artwork_png=frost_art,
            )
        dex.mark_complete()
    return Dex(data_dir)
