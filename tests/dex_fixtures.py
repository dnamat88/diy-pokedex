"""An invented Dex for tests: made-up Species, text and code-generated Artwork.

Nothing here is Nintendo/TPC content, and nothing comes from PokeAPI.
"""

import io
from pathlib import Path

from PIL import Image, ImageDraw

from pokedex.dex import Dex, DexWriter, EntryType
from pokedex.language import Language

MOSSLING = 42  # an invented Species, at an invented Dex number

# Type keys are PokeAPI's generic words, so the Card can colour the badges;
# the names shown are invented.
LEAF, STONE = "grass", "rock"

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


def artwork_png() -> bytes:
    """A small blob with a leaf on top, drawn in code."""
    image = Image.new("RGBA", (120, 120), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse([(14, 34), (106, 112)], fill="#6b8f3a", outline="#2f4a16", width=3)
    draw.ellipse([(38, 58), (50, 70)], fill="#f5f5dc")
    draw.ellipse([(70, 58), (82, 70)], fill="#f5f5dc")
    draw.polygon([(60, 6), (80, 36), (60, 44), (40, 36)], fill="#9acd32", outline="#2f4a16")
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
    return Dex(data_dir)
