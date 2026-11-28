"""Screens: draws one screen state as an image the size of the panel.

Pure: same input, same pixels. Rendering is deterministic because the font is
committed (``pokedex/fonts``, OFL), Pillow is pinned, and text uses Pillow's
basic layout engine (no system libraries).

Every screen is a red handheld gadget (#81, #47): a red shell with a round blue
lens and three status LEDs along the top, a dark glass in the middle where the
screen's content is drawn, and a darker strip along the bottom with the hint
and a speaker grille. Generic gadget cues only: no brand symbols, logos or
official fonts.

- One LED is lit, for the state: green ready (Starting up, Idle, a Card), amber
  a Scan in progress or No match, red a Scan failure, Shutdown or the Hold.
- The top of the shell has the Active Language chip on the right, with "…"
  while a Voice loads; on a Card, the Dex number left of it.
- The bottom strip has the hint on the left ("Press to…", or "Reading…" with a
  loudspeaker).
- A Card has the Artwork on the left, the name and type badges on the right,
  and under them the Description on a pale green LCD strip: the lines that
  fit, the last one ending in "…" when it is cut.

The layout follows the panel's size: the reference panel is 320×240 (``PANEL``),
and a 240×240 panel gets the same design, narrower.

An Overlay can sit on top of any screen: the Hold overlay inside the glass, or
the toast after a Language change, which turns the chip green and puts the
new Language's name in the hint's place. Shutdown has two screens of its own:
"Turning off…", then black.

Idle and No match can be drawn over a Preview picture the size of the glass
(``preview_size``). Their shell, and their reticle and text in a transparent
layer, are drawn once per input and kept; each picture then costs a composite
and two pastes on a Pi 3B+, not a full redraw. The reticle and text have a dark
edge so they stay readable over any picture. No match is always that layer,
over the plain glass when there is no picture, so it looks the same either way.
"""

import io
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from pokedex.dex import Entry, EntryType
from pokedex.language import Language
from pokedex.recognition import Cause
from pokedex.strings import PROJECT_NAME, STRINGS, UiText

type Panel = tuple[int, int]  # width, height
PANEL: Panel = (320, 240)  # the reference panel

# The shell around the glass.
SHELL_TOP = 40
SHELL_BOTTOM = 30
SHELL_SIDE = 8

BACKGROUND = "#0d1117"  # the glass
INK = "#e6edf3"
DIM = "#8b949e"
CHIP = "#30363d"
PANEL_FILL = "#161b22"
GREEN = "#2ea043"
AMBER = "#d29922"
RED = "#f85149"
OFF = "#000000"
WHITE = "#ffffff"

SHELL = "#b8262f"
SHELL_DARK = "#7d151c"
SHELL_INK = "#ffe9ea"
GRILLE = "#4d0d12"
GLASS_EDGE = "#1a0507"
LENS_RIM = "#f2f2f2"
LENS = "#3c9be0"
LENS_SHINE = "#d8eeff"
LCD = "#b9cf8e"
LCD_INK = "#1d3417"
LCD_TRACK = "#9db574"  # the scrollbar's track on the LCD strip

# The three LEDs, left to right: (lit, unlit).
LEDS = (("#ff4d4d", "#5a1418"), ("#ffc93c", "#5a4114"), ("#5ee36a", "#1d4a22"))
RED_LED, AMBER_LED, GREEN_LED = 0, 1, 2

ARTWORK = 120  # the biggest the Card ever draws the Artwork; Prefetch stores it this size

# Badge colour per type, by PokeAPI's type key. A key not listed gets OTHER_TYPE.
TYPE_COLOURS = {
    "normal": "#9fa19f",
    "fire": "#e62829",
    "water": "#2980ef",
    "electric": "#fac000",
    "grass": "#3fa129",
    "ice": "#3dcef3",
    "fighting": "#ff8000",
    "poison": "#9141cb",
    "ground": "#915121",
    "flying": "#81b9ef",
    "psychic": "#ef4179",
    "bug": "#91a119",
    "rock": "#afa981",
    "ghost": "#704170",
    "dragon": "#5060e1",
    "dark": "#000000",
    "steel": "#60a1b8",
    "fairy": "#ef70ef",
}
OTHER_TYPE = "#68a090"
# A badge too close to the glass gets an outline, or it would vanish.
TYPE_OUTLINES = {"dark": DIM}
DARK_TEXT = "#141414"

_FONTS = Path(__file__).parent / "fonts"


class ScanStep(StrEnum):
    CAPTURE = "capture"  # "Hold still…"
    RECOGNITION = "recognition"  # "Looking…"


@dataclass(frozen=True)
class StartingUp:
    pass


@dataclass(frozen=True)
class Idle:
    pass


@dataclass(frozen=True)
class ScanInProgress:
    step: ScanStep


@dataclass(frozen=True)
class Card:
    """An Entry on screen. Holds the Entry in every Language, so a Language change
    re-renders it without looking anything up.

    An Uncertain match has an amber "?" after the name. An Entry whose Form the
    Dex did not know has a small "Form unknown" note under the types.

    While its Reading is in progress the hint says so ("Loading voice…" while
    the Voice loads, "Reading…" after), then "Press to go back" (to Idle).

    ``scroll``: how many pixels the Description has moved up its LCD strip, from 0
    (the top) to ``description_overflow`` (the end); Device moves it (#48).
    """

    entries: Mapping[Language, Entry]
    uncertain: bool = False
    reading: bool = False
    scroll: int = 0


@dataclass(frozen=True)
class NoMatchMessage:
    """No match: the Scan found no Species."""


@dataclass(frozen=True)
class ScanFailureMessage:
    """Scan failure: the Scan could not complete. "!" in red, then the cause and a hint."""

    cause: Cause


@dataclass(frozen=True)
class ShuttingDown:
    """Shutdown has started: "Turning off…"."""


@dataclass(frozen=True)
class Off:
    """The last screen before the power goes: all black."""


type Message = NoMatchMessage | ScanFailureMessage
type ScreenState = StartingUp | Idle | ScanInProgress | Card | Message | ShuttingDown | Off


@dataclass(frozen=True)
class HoldOverlay:
    """The button is held past the Press threshold: "Release for <next Language>",
    and a red bar filling up towards Shutdown, ``percent`` full."""

    next_language: Language
    percent: int = 0


@dataclass(frozen=True)
class LanguageToast:
    """Just after a Hold: the new Active Language's name, in the hint's place."""


type Overlay = HoldOverlay | LanguageToast


def glass(panel: Panel = PANEL) -> tuple[int, int, int, int]:
    """The glass's box on the panel: left, top, right, bottom (right and bottom excluded)."""
    width, height = panel
    return SHELL_SIDE, SHELL_TOP, width - SHELL_SIDE, height - SHELL_BOTTOM


def preview_size(panel: Panel = PANEL) -> tuple[int, int]:
    """The size of a Preview picture: the glass's."""
    left, top, right, bottom = glass(panel)
    return right - left, bottom - top


def render(
    state: ScreenState,
    language: Language,
    overlay: Overlay | None = None,
    voice_loading: bool = False,
    preview: Image.Image | None = None,
    panel: Panel = PANEL,
) -> Image.Image:
    """``preview``, a picture of ``preview_size(panel)``, is drawn under Idle and No match
    when there is no Overlay; every other screen ignores it. A picture of another size
    is cropped and scaled to fit."""
    if isinstance(state, Off):
        return Image.new("RGB", panel, OFF)
    text = STRINGS[language]
    toast = isinstance(overlay, LanguageToast)
    dex_number = state.entries[language].dex_number if isinstance(state, Card) else None
    shell = _shell(
        panel,
        language,
        led=RED_LED if isinstance(overlay, HoldOverlay) else _led(state),
        busy=voice_loading,
        dex_number=dex_number,
        hint=None if toast else _hint(state, text, voice_loading),
        toast=toast,
    )
    image = shell.copy()
    left, top, _, _ = glass(panel)
    size = preview_size(panel)
    match state:
        case Idle() | NoMatchMessage() if preview is not None and overlay is None:
            picture = _fit(preview, size).convert("RGBA")
            image.paste(Image.alpha_composite(picture, _layer(state, language, size)), (left, top))
            return image
        case NoMatchMessage():
            content = Image.new("RGBA", size, BACKGROUND)
            content.alpha_composite(_layer(state, language, size))
            content = content.convert("RGB")
        case _:
            content = Image.new("RGB", size, BACKGROUND)
            _content(content, state, language, text)
    if isinstance(overlay, HoldOverlay):
        _hold(content, overlay, text)
    image.paste(content, (left, top))
    return image


# ---- the shell ----


def _led(state: ScreenState) -> int:
    match state:
        case ScanInProgress() | NoMatchMessage():
            return AMBER_LED
        case ScanFailureMessage() | ShuttingDown():
            return RED_LED
        case _:
            return GREEN_LED


type _Hint = tuple[str, str | None]  # the words, and "speaking" / "quiet" for a loudspeaker


def _hint(state: ScreenState, text: UiText, voice_loading: bool) -> _Hint | None:
    match state:
        case Idle():
            return text.press_to_scan, None
        case NoMatchMessage() | ScanFailureMessage():
            return text.press_to_try_again, None
        case Card(reading=False):
            return text.press_to_go_back, None
        case Card() if voice_loading:
            return text.loading_voice, "quiet"
        case Card():
            return text.reading, "speaking"
        case _:
            return None


@cache
def _shell(
    panel: Panel,
    language: Language,
    *,
    led: int,
    busy: bool,
    dex_number: int | None,
    hint: _Hint | None,
    toast: bool,
) -> Image.Image:
    """Everything but the glass's content. Drawn once per input."""
    width, height = panel
    image = Image.new("RGB", panel, SHELL)
    draw = ImageDraw.Draw(image)
    strip = height - SHELL_BOTTOM
    draw.rectangle([(0, strip), (width, height)], fill=SHELL_DARK)

    # The lens, with a highlight, and the LEDs beside it.
    draw.ellipse([(8, 5), (38, 35)], fill=LENS_RIM)
    draw.ellipse([(11, 8), (35, 32)], fill=LENS)
    draw.ellipse([(16, 12), (24, 20)], fill=LENS_SHINE)
    for i, (lit, unlit) in enumerate(LEDS):
        x = 52 + i * 16
        draw.ellipse(
            [(x - 5, 15), (x + 5, 25)], fill=lit if i == led else unlit, outline=SHELL_DARK
        )

    # The Language chip, and the Dex number left of it.
    font = _font(14, bold=True)
    label = f"{language.upper()} …" if busy else language.upper()
    chip_width = font.getlength(label) + 14
    right = width - 10
    draw.rounded_rectangle(
        [(right - chip_width, 10), (right, 30)], radius=4, fill=GREEN if toast else SHELL_DARK
    )
    draw.text((right - chip_width / 2, 20), label, font=font, fill=WHITE, anchor="mm")
    if dex_number is not None:
        number = f"N° {dex_number:03d}"
        draw.text((right - chip_width - 10, 20), number, font=font, fill=WHITE, anchor="rm")

    # The glass's dark edge.
    left, top, glass_right, bottom = glass(panel)
    draw.rounded_rectangle(
        [(left - 3, top - 3), (glass_right + 2, bottom + 2)], radius=8, fill=GLASS_EDGE
    )

    # The bottom strip: a speaker grille on the right, the hint or the toast on the left.
    grille = width - 52
    for i in range(4):
        x = grille + i * 10
        draw.rounded_rectangle([(x, height - 22), (x + 5, height - 8)], radius=2, fill=GRILLE)
    middle = height - SHELL_BOTTOM // 2
    room = grille - 10 - 14
    if toast:
        name = STRINGS[language].language_name
        font = _font_to_fit(name, room - 20)
        pill = font.getlength(name) + 20
        draw.rounded_rectangle([(10, middle - 11), (10 + pill, middle + 11)], radius=11, fill=GREEN)
        draw.text((20, middle), name, font=font, fill=WHITE, anchor="lm")
    elif hint is not None:
        words, speaker = hint
        x = 14
        if speaker is not None:
            icon = _speaker(waves=speaker == "speaking", colour=WHITE)
            icon.draw(draw, x, middle)
            x += 24
        font = _font_to_fit(words, grille - 10 - x)
        draw.text((x, middle), words, font=font, fill=SHELL_INK, anchor="lm")
    return image


@dataclass(frozen=True)
class _Icon:
    width: int
    draw: Callable[[ImageDraw.ImageDraw, int, int], None]  # gets the left x and the middle y


def _speaker(waves: bool, colour: str) -> _Icon:
    """A small loudspeaker; with sound waves while it speaks."""

    def draw_speaker(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
        draw.rectangle([(x, y - 2), (x + 3, y + 2)], fill=colour)
        draw.polygon([(x + 3, y - 2), (x + 8, y - 6), (x + 8, y + 6), (x + 3, y + 2)], fill=colour)
        if waves:
            for radius in (4, 8):
                box = [(x + 8 - radius, y - radius), (x + 8 + radius, y + radius)]
                draw.arc(box, start=-45, end=45, fill=colour, width=2)

    return _Icon(17 if waves else 9, draw_speaker)


# ---- the glass's content ----


def _content(image: Image.Image, state: ScreenState, language: Language, text: UiText) -> None:
    """Draw a screen's content on ``image``, a glass-sized picture. Not Idle or No match
    over a Preview, nor Off."""
    draw = ImageDraw.Draw(image)
    width, height = image.size
    middle = width // 2
    match state:
        case StartingUp():
            _stack(
                draw,
                [
                    _text(PROJECT_NAME, _font(22, bold=True), INK, width),
                    _gap(10),
                    _text(text.starting, _font(18), INK, width),
                    _gap(12),
                    _text(text.recognition_online, _font(14), DIM, width),
                ],
                height,
            )
        case Idle():  # without a Preview picture
            image.paste(
                _layer(state, language, image.size), (0, 0), _layer(state, language, image.size)
            )
        case ScanInProgress(ScanStep.CAPTURE):
            # The reticle stays where Idle has it.
            top = _reticle_top(language, image.size)
            _reticle(middle, AMBER).draw(draw, top)
            below = top + _reticle(middle, AMBER).height + 12
            _text(text.hold_still, _font(19, bold=True), INK, width).draw(draw, below)
        case ScanInProgress(ScanStep.RECOGNITION):
            _stack(
                draw,
                [
                    _dots(middle, AMBER),
                    _gap(16),
                    _text(text.looking, _font(19, bold=True), INK, width),
                ],
                height,
            )
        case Card(entries):
            _card(image, draw, state, entries[language], text)
        case ScanFailureMessage(cause):
            failure = text.failures[cause]
            _stack(
                draw,
                [
                    _sign(middle, "!", RED),
                    _gap(10),
                    _text(failure.cause, _font(20, bold=True), INK, width),
                    _gap(6),
                    _text(failure.hint, _font(15), DIM, width),
                ],
                height,
            )
        case ShuttingDown():
            _stack(draw, [_text(text.turning_off, _font(20, bold=True), INK, width)], height)


@dataclass(frozen=True)
class _CardLayout:
    art_size: int
    pad: int
    top_height: int  # the Artwork and the name column; the LCD strip starts under it
    column: list["_Block"]
    strip: tuple[int, int, int, int] | None  # None: no Description, or no room for it
    font: ImageFont.FreeTypeFont
    lines: list[str]  # the Description, wrapped to the strip

    @property
    def overflow(self) -> int:
        """How many pixels of Description do not fit on the strip: how far it can scroll."""
        if self.strip is None:
            return 0
        _, top, _, bottom = self.strip
        return max(0, len(self.lines) * _line_height(self.font) - (bottom - top - 2 * LCD_PAD))


LCD_PAD = 4  # between the strip's edge and its text, above and below
LCD_SIDE = 8  # left and right; the scrollbar sits in the right one


def _card_layout(entry: Entry, uncertain: bool, text: UiText, size: tuple[int, int]) -> _CardLayout:
    width, height = size
    wide = width >= 280
    pad = 6
    art_size = 84 if wide else 64
    column_left = pad + art_size + 12
    column_width = width - column_left - 8
    column = [
        _text(
            entry.name,
            _font(21 if wide else 18, bold=True),
            INK,
            column_width,
            left=column_left,
            align="left",
            suffix=("?", AMBER) if uncertain else None,
        ),
        _gap(4),
        _badges(entry.types, column_left, column_width),
    ]
    if entry.form_unknown:
        column += [
            _gap(4),
            _text(text.form_unknown, _font(12), DIM, column_width, left=column_left, align="left"),
        ]
    column_height = sum(block.height for block in column)
    top_height = max(art_size + 2 * pad, column_height + 2 * pad)
    font = _font(14 if wide else 13, bold=True)
    strip = (pad, top_height, width - pad, height - pad)
    if not entry.description or strip[3] - strip[1] < 24:
        return _CardLayout(art_size, pad, top_height, column, None, font, [])
    lines = _wrap(entry.description, font, strip[2] - strip[0] - 2 * LCD_SIDE)
    return _CardLayout(art_size, pad, top_height, column, strip, font, lines)


def description_overflow(card: Card, language: Language, panel: Panel = PANEL) -> int:
    """How far, in pixels, ``card``'s Description in ``language`` can scroll on its strip:
    0 when it fits."""
    layout = _card_layout(
        card.entries[language], card.uncertain, STRINGS[language], preview_size(panel)
    )
    return layout.overflow


def _card(
    image: Image.Image, draw: ImageDraw.ImageDraw, card: Card, entry: Entry, text: UiText
) -> None:
    """Artwork left, name and types right, the Description on an LCD strip under them."""
    layout = _card_layout(entry, card.uncertain, text, image.size)
    art = Image.open(io.BytesIO(entry.artwork)).convert("RGBA")
    art.thumbnail((layout.art_size, layout.art_size))
    image.paste(
        art,
        (
            layout.pad + (layout.art_size - art.width) // 2,
            (layout.top_height - art.height) // 2,
        ),
        art,
    )
    _stack(draw, layout.column, layout.top_height)
    if layout.strip is not None:
        _lcd(image, draw, layout, card.scroll)


def _lcd(image: Image.Image, draw: ImageDraw.ImageDraw, layout: _CardLayout, scroll: int) -> None:
    """The Description on a pale green strip, ``scroll`` pixels up (0 to ``overflow``).

    At the top, a Description that does not fit ends its last whole line with "…";
    once it scrolls, lines are cut at the strip's edges. A thin bar on the right
    shows where the text is when it does not fit."""
    assert layout.strip is not None
    left, top, right, bottom = layout.strip
    font, lines, overflow = layout.font, layout.lines, layout.overflow
    draw.rounded_rectangle([(left, top), (right - 1, bottom - 1)], radius=4, fill=LCD)
    inner = right - left - 2 * LCD_SIDE
    line_height = _line_height(font)
    view = bottom - top - 2 * LCD_PAD
    scroll = max(0, min(scroll, overflow))
    if overflow and not scroll:
        fit = max(1, view // line_height)
        lines = lines[:fit]
        last = lines[-1]
        while last and font.getlength(f"{last}…") > inner:
            last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
        lines[-1] = f"{last.rstrip(' ,;:.')}…"
    # Drawn on a strip-sized picture, so lines moving out of view are cut at its edges.
    window = Image.new("RGB", (inner, view), LCD)
    window_draw = ImageDraw.Draw(window)
    for i, line in enumerate(lines):
        window_draw.text((0, 1 + i * line_height - scroll), line, font=font, fill=LCD_INK)
    image.paste(window, (left + LCD_SIDE, top + LCD_PAD))
    if overflow:
        track_top, track_bottom = top + LCD_PAD, bottom - LCD_PAD
        track = track_bottom - track_top
        thumb = max(12, track * view // (view + overflow))
        thumb_top = track_top + round((track - thumb) * scroll / overflow)
        x = right - 5
        draw.line([(x, track_top), (x, track_bottom)], fill=LCD_TRACK, width=1)
        draw.rounded_rectangle(
            [(x - 1, thumb_top), (x + 1, thumb_top + thumb)], radius=1, fill=LCD_INK
        )


def _hold(image: Image.Image, overlay: HoldOverlay, text: UiText) -> None:
    """A framed panel inside the glass, hiding the content under it."""
    draw = ImageDraw.Draw(image)
    width, height = image.size
    inset = 20 if width >= 280 else 8
    draw.rounded_rectangle(
        [(inset, 8), (width - inset - 1, height - 9)],
        radius=10,
        fill=PANEL_FILL,
        outline=AMBER,
        width=2,
    )
    room = width - 2 * inset - 16
    _stack(
        draw,
        [
            _text(text.release_for, _font(15), DIM, room, left=inset + 8),
            _gap(4),
            _text(
                STRINGS[overlay.next_language].language_name,
                _font(24, bold=True),
                INK,
                room,
                left=inset + 8,
            ),
            _gap(14),
            _bar(width // 2, min(200, room - 20), overlay.percent, RED),
            _gap(8),
            _text(text.keep_holding, _font(13), DIM, room, left=inset + 8),
        ],
        height,
    )


# ---- Preview ----


@cache
def _layer(state: Idle | NoMatchMessage, language: Language, size: tuple[int, int]) -> Image.Image:
    """Idle's or No match's content without a background, to lay over a Preview picture.
    Drawn once per input.

    No match's reticle is where Idle has it, so it does not jump when one gives way to
    the other. No "?" in No match's message: on a Card it means an Uncertain match."""
    text = STRINGS[language]
    width, _ = size
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    colour, words = (
        (GREEN, text.point_at) if isinstance(state, Idle) else (AMBER, text.no_pokemon_found)
    )
    top = _reticle_top(language, size)
    reticle = _reticle(width // 2, colour, edge=True)
    reticle.draw(draw, top)
    _text(words, _font(19, bold=True), INK, width, edge=True).draw(draw, top + reticle.height + 12)
    return layer


def _reticle_top(language: Language, size: tuple[int, int]) -> int:
    """Where Idle's reticle starts: Idle's reticle and words, centred in the glass."""
    width, height = size
    words = _text(STRINGS[language].point_at, _font(19, bold=True), INK, width)
    return (height - _reticle(width // 2, GREEN).height - 12 - words.height) // 2


def _fit(picture: Image.Image, size: tuple[int, int]) -> Image.Image:
    """``picture`` cropped to the shape of ``size``, around its centre, and scaled to it."""
    if picture.size == size:
        return picture
    return _crop_to(picture, size).resize(size, Image.Resampling.BILINEAR)


def _crop_to(picture: Image.Image, size: tuple[int, int]) -> Image.Image:
    width, height = size
    if picture.width * height > picture.height * width:  # wider than wanted
        cropped = picture.height * width // height
        left = (picture.width - cropped) // 2
        return picture.crop((left, 0, left + cropped, picture.height))
    cropped = picture.width * height // width
    top = (picture.height - cropped) // 2
    return picture.crop((0, top, picture.width, top + cropped))


def preview_from_yuv420(data: bytes, width: int, height: int, size: tuple[int, int]) -> Image.Image:
    """A Preview picture from one planar YUV420 picture (Y, then U, then V, no padding).

    Its centre, cropped to the shape of ``size`` and scaled to it, in RGB.
    """
    luma, chroma = width * height, (width // 2) * (height // 2)
    if len(data) != luma + 2 * chroma:
        raise ValueError(f"{len(data)} bytes is not one {width}×{height} YUV420 picture")
    y = Image.frombytes("L", (width, height), data[:luma])
    u, v = (
        Image.frombytes("L", (width // 2, height // 2), data[start : start + chroma]).resize(
            (width, height), Image.Resampling.BILINEAR
        )
        for start in (luma, luma + chroma)
    )
    picture = Image.merge("YCbCr", (y, u, v)).convert("RGB")
    return _fit(picture, size)


# ---- layout: a vertical stack of blocks, centred in the glass ----


@dataclass(frozen=True)
class _Block:
    height: int
    draw: Callable[[ImageDraw.ImageDraw, int], None]  # gets the block's top y


def _stack(draw: ImageDraw.ImageDraw, blocks: list[_Block], height: int) -> None:
    """Draw ``blocks`` one under the other, centred between 0 and ``height``."""
    y = (height - sum(b.height for b in blocks)) // 2
    for block in blocks:
        block.draw(draw, y)
        y += block.height


def _gap(height: int) -> _Block:
    return _Block(height, lambda draw, y: None)


def _text(
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: str,
    width: int,
    *,
    left: int = 0,
    align: str = "centre",
    suffix: tuple[str, str] | None = None,
    edge: bool = False,
) -> _Block:
    """Text wrapped to ``width`` from ``left``, centred or left-aligned. ``suffix`` is a
    (glyph, colour) drawn after the last word.

    ``edge`` puts a dark edge around the letters, for text over a Preview picture.
    """
    margin = 10 if align == "centre" else 0
    glyph, glyph_fill = suffix or ("", fill)
    lines = _wrap(f"{text} {glyph}" if glyph else text, font, width - 2 * margin)
    line_height = _line_height(font)
    stroke = {"stroke_width": 2, "stroke_fill": BACKGROUND} if edge else {}

    def draw_lines(draw: ImageDraw.ImageDraw, y: int) -> None:
        for i, line in enumerate(lines):
            top = y + i * line_height
            head = line.removesuffix(glyph) if glyph and i == len(lines) - 1 else line
            if align == "centre":
                x = left + width / 2 - font.getlength(line) / 2
            else:
                x = left
            draw.text((x, top), head, font=font, fill=fill, anchor="la", **stroke)
            if head != line:
                draw.text(
                    (x + font.getlength(head), top),
                    glyph,
                    font=font,
                    fill=glyph_fill,
                    anchor="la",
                    **stroke,
                )

    return _Block(line_height * len(lines), draw_lines)


def _reticle(middle: int, colour: str, *, edge: bool = False) -> _Block:
    """A ring with a dot. ``edge`` outlines both in dark, for a reticle over a Preview picture."""
    radius, dot = 30, 4

    def draw_reticle(draw: ImageDraw.ImageDraw, y: int) -> None:
        cx, cy = middle, y + radius
        if edge:
            draw.ellipse(
                [(cx - radius - 1, cy - radius - 1), (cx + radius + 1, cy + radius + 1)],
                outline=BACKGROUND,
                width=5,
            )
            draw.ellipse(
                [(cx - dot - 1, cy - dot - 1), (cx + dot + 1, cy + dot + 1)], fill=BACKGROUND
            )
        draw.ellipse(
            [(cx - radius, cy - radius), (cx + radius, cy + radius)], outline=colour, width=3
        )
        draw.ellipse([(cx - dot, cy - dot), (cx + dot, cy + dot)], fill=colour)

    return _Block(2 * radius + 1, draw_reticle)


def _sign(middle: int, glyph: str, colour: str) -> _Block:
    """A glyph in a filled disc, the size of the reticle: "!" for a Scan failure."""
    radius = 30

    def draw_sign(draw: ImageDraw.ImageDraw, y: int) -> None:
        cx, cy = middle, y + radius
        draw.ellipse([(cx - radius, cy - radius), (cx + radius, cy + radius)], fill=colour)
        draw.text((cx, cy), glyph, font=_font(40, bold=True), fill=BACKGROUND, anchor="mm")

    return _Block(2 * radius + 1, draw_sign)


def _dots(middle: int, colour: str) -> _Block:
    """Three dots: thinking."""
    radius, spacing = 6, 24

    def draw_dots(draw: ImageDraw.ImageDraw, y: int) -> None:
        for i in (-1, 0, 1):
            cx, cy = middle + i * spacing, y + radius
            draw.ellipse([(cx - radius, cy - radius), (cx + radius, cy + radius)], fill=colour)

    return _Block(2 * radius + 1, draw_dots)


def _bar(middle: int, width: int, percent: int, colour: str) -> _Block:
    """A horizontal bar, ``percent`` full from the left, on a dim track."""
    height = 8

    def draw_bar(draw: ImageDraw.ImageDraw, y: int) -> None:
        left = middle - width // 2
        draw.rounded_rectangle(
            [(left, y), (left + width, y + height)], radius=height // 2, fill=CHIP
        )
        filled = round(width * max(0, min(percent, 100)) / 100)
        if filled > 0:
            draw.rounded_rectangle(
                [(left, y), (left + max(filled, height), y + height)],
                radius=height // 2,
                fill=colour,
            )

    return _Block(height + 1, draw_bar)


def _badges(types: tuple[EntryType, ...], left: int, width: int) -> _Block:
    """One coloured pill per type, left-aligned, onto a second row if they do not fit.
    Text is dark on light colours."""
    font = _font(12, bold=True)
    height, pad, spacing = 20, 10, 6
    placed: list[tuple[EntryType, int, int, int]] = []  # type, x, row, width
    x, row = left, 0
    for entry_type in types:
        badge = int(font.getlength(entry_type.name)) + 2 * pad
        if x > left and x + badge > left + width:
            x, row = left, row + 1
        placed.append((entry_type, x, row, badge))
        x += badge + spacing
    rows = row + 1

    def draw_badges(draw: ImageDraw.ImageDraw, y: int) -> None:
        for entry_type, bx, brow, badge in placed:
            by = y + brow * (height + spacing)
            colour = TYPE_COLOURS.get(entry_type.key, OTHER_TYPE)
            ink = DARK_TEXT if _luminance(colour) > 150 else WHITE
            draw.rounded_rectangle(
                [(bx, by), (bx + badge, by + height)],
                radius=height // 2,
                fill=colour,
                outline=TYPE_OUTLINES.get(entry_type.key),
            )
            draw.text(
                (bx + badge // 2, by + height // 2),
                entry_type.name,
                font=font,
                fill=ink,
                anchor="mm",
            )

    return _Block(rows * (height + spacing) - spacing + 1, draw_badges)


def _luminance(colour: str) -> float:
    r, g, b = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    return 0.299 * r + 0.587 * g + 0.114 * b


def _wrap(text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        if lines and font.getlength(f"{lines[-1]} {word}") <= width:
            lines[-1] = f"{lines[-1]} {word}"
        else:
            lines.append(word)
    return lines


def _line_height(font: ImageFont.FreeTypeFont) -> int:
    ascent, descent = font.getmetrics()
    return ascent + descent


def _font_to_fit(text: str, width: float) -> ImageFont.FreeTypeFont:
    """The shell's bold font, 14 px or smaller so ``text`` fits on one line in ``width``."""
    for size in (14, 13, 12, 11):
        font = _font(size, bold=True)
        if font.getlength(text) <= width:
            return font
    return font


@cache
def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "NotoSans-Bold.ttf" if bold else "NotoSans-Regular.ttf"
    return ImageFont.truetype(_FONTS / name, size, layout_engine=ImageFont.Layout.BASIC)
