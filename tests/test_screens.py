"""Screens drawn straight from ``render``: the panel's size, the status LED, the
Description on the LCD strip, and the same design on a 240×240 panel.

Read the golden PNGs next to these tests to see each screen:
tests/goldens/card_long_description-<language>.png (the Description cut with "…"),
tests/goldens/panel_240-<screen>.png (the 240×240 panel).
Text is invented; pictures are code-generated.
"""

import pytest
from PIL import Image

from pokedex.dex import Entry, EntryType
from pokedex.language import Language
from pokedex.recognition import Cause
from pokedex.screens import (
    LEDS,
    PANEL,
    Card,
    HoldOverlay,
    Idle,
    LanguageToast,
    NoMatchMessage,
    Off,
    ScanFailureMessage,
    ScanInProgress,
    ScanStep,
    ScreenState,
    ShuttingDown,
    StartingUp,
    preview_size,
    render,
)
from tests.conftest import Golden
from tests.dex_fixtures import LEAF, MOSSLING, STONE, artwork_png

SQUARE = (240, 240)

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
NAMES = {Language.EN: "Mossling", Language.FR: "Moussinet", Language.IT: "Muschietto"}
TYPE_NAMES = {
    Language.EN: ("Leaf", "Stone"),
    Language.FR: ("Feuille", "Pierre"),
    Language.IT: ("Foglia", "Pietra"),
}


def long_card(uncertain: bool = False, reading: bool = False) -> Card:
    return Card(
        {
            language: Entry(
                MOSSLING,
                NAMES[language],
                (
                    EntryType(LEAF, TYPE_NAMES[language][0]),
                    EntryType(STONE, TYPE_NAMES[language][1]),
                ),
                LONG_DESCRIPTIONS[language],
                artwork_png(),
            )
            for language in Language
        },
        uncertain=uncertain,
        reading=reading,
    )


def picture(size: tuple[int, int]) -> Image.Image:
    across = Image.linear_gradient("L").rotate(90).resize(size)
    down = Image.linear_gradient("L").resize(size)
    return Image.merge("RGB", (across, down, Image.new("L", size, 230)))


EVERY_SCREEN: list[ScreenState] = [
    StartingUp(),
    Idle(),
    ScanInProgress(ScanStep.CAPTURE),
    ScanInProgress(ScanStep.RECOGNITION),
    long_card(),
    NoMatchMessage(),
    ScanFailureMessage(Cause.NETWORK),
    ShuttingDown(),
    Off(),
]


@pytest.mark.parametrize("panel", [PANEL, SQUARE])
@pytest.mark.parametrize("state", EVERY_SCREEN, ids=lambda s: type(s).__name__)
def test_every_screen_is_the_size_of_the_panel(state: ScreenState, panel: tuple[int, int]) -> None:
    assert render(state, Language.EN, panel=panel).size == panel


def lit_led(image: Image.Image) -> int | None:
    """Which LED is lit, by its centre pixel: 0 red, 1 amber, 2 green."""
    lit = [
        i
        for i, (colour, _) in enumerate(LEDS)
        if image.getpixel((52 + i * 16, 20)) == tuple(int(colour[j : j + 2], 16) for j in (1, 3, 5))
    ]
    assert len(lit) <= 1
    return lit[0] if lit else None


@pytest.mark.parametrize(
    ("state", "overlay", "led"),
    [
        (StartingUp(), None, 2),
        (Idle(), None, 2),
        (long_card(), None, 2),
        (ScanInProgress(ScanStep.CAPTURE), None, 1),
        (ScanInProgress(ScanStep.RECOGNITION), None, 1),
        (NoMatchMessage(), None, 1),
        (ScanFailureMessage(Cause.CAMERA), None, 0),
        (ShuttingDown(), None, 0),
        (Idle(), HoldOverlay(Language.FR, 30), 0),
        (Idle(), LanguageToast(), 2),
    ],
    ids=lambda v: type(v).__name__ if not isinstance(v, int) else str(v),
)
def test_one_led_shows_the_state(
    state: ScreenState, overlay: HoldOverlay | LanguageToast | None, led: int
) -> None:
    assert lit_led(render(state, Language.EN, overlay)) == led


@pytest.mark.parametrize("language", list(Language))
def test_a_long_description_is_cut_with_an_ellipsis_on_the_lcd_strip(
    golden: Golden, language: Language
) -> None:
    golden(render(long_card(reading=True), language), f"card_long_description-{language}")


def test_a_preview_picture_of_another_size_is_cropped_to_fit_the_glass() -> None:
    fitted = render(Idle(), Language.EN, preview=picture(preview_size()))
    other = render(Idle(), Language.EN, preview=picture((400, 300)))
    assert other.size == fitted.size == PANEL


@pytest.mark.parametrize(
    ("name", "state", "overlay", "preview"),
    [
        ("starting_up", StartingUp(), None, False),
        ("idle_preview", Idle(), None, True),
        ("card", long_card(), None, False),
        ("card_uncertain_reading", long_card(uncertain=True, reading=True), None, False),
        ("no_match_preview", NoMatchMessage(), None, True),
        ("scan_failure", ScanFailureMessage(Cause.QUOTA), None, False),
        ("hold_overlay", long_card(), HoldOverlay(Language.IT, 60), False),
        ("language_toast", long_card(), LanguageToast(), False),
    ],
)
def test_a_240_panel_gets_the_same_design_narrower(
    golden: Golden,
    name: str,
    state: ScreenState,
    overlay: HoldOverlay | LanguageToast | None,
    preview: bool,
) -> None:
    picture_ = picture(preview_size(SQUARE)) if preview else None
    image = render(state, Language.FR, overlay, preview=picture_, panel=SQUARE)
    golden(image, f"panel_240-{name}")
