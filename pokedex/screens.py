"""Screens: draws one screen state as a 240×240 image.

Pure: same input, same pixels. Rendering is deterministic because the font is
committed (``pokedex/fonts``, OFL), Pillow is pinned, and text uses Pillow's
basic layout engine (no system libraries).

Every screen has a top bar (Dex number when a Card is shown, Active Language
chip on the right, with "…" while a Voice loads) and an optional footer hint.
An Overlay can sit on top of any screen: the Hold overlay while the button is
held, or the toast after a Language change. Shutdown has two screens of its
own: "Turning off…", then black.

Idle and No match can be drawn over a Preview picture instead of the plain
background. Their reticle, text, bar and footer are then drawn once per
Language into a transparent layer and laid over each picture (about 3 ms
instead of about 80 ms on a Pi 3B+), with dark bands under the bar, the footer
and No match's message and a dark edge around the reticle and Idle's text, so
they stay readable over any picture. No match is always that layer, over the
plain background when there is no picture, so it looks the same either way.
"""

import io
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from functools import cache, partial
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from pokedex.dex import Entry, EntryType
from pokedex.language import Language
from pokedex.recognition import Cause
from pokedex.strings import PROJECT_NAME, STRINGS

SIZE = 240
TOP_BAR = 24
FOOTER = 26
MARGIN = 10

BACKGROUND = "#0d1117"
INK = "#e6edf3"
DIM = "#8b949e"
RULE = "#21262d"
CHIP = "#30363d"
PANEL = "#161b22"
GREEN = "#2ea043"
AMBER = "#d29922"
RED = "#f85149"
OFF = "#000000"

ARTWORK = 120  # the Card's Artwork fits in a square this size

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
# A badge too close to the background gets an outline, or it would vanish.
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

    While its Reading is in progress the footer says so ("Loading voice…" while
    the Voice loads, "Reading…" after), then "Press to go back" (to Idle).
    """

    entries: Mapping[Language, Entry]
    uncertain: bool = False
    reading: bool = False


@dataclass(frozen=True)
class NoMatchMessage:
    """No match: the Scan found no Species. "?" in amber."""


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
    """Just after a Hold: the new Active Language's name, over the footer."""


type Overlay = HoldOverlay | LanguageToast


def render(
    state: ScreenState,
    language: Language,
    overlay: Overlay | None = None,
    voice_loading: bool = False,
    preview: Image.Image | None = None,
) -> Image.Image:
    """``preview``, a ``SIZE``×``SIZE`` picture, is drawn under Idle and No match when
    there is no Overlay; every other screen ignores it."""
    if preview is not None and overlay is None:
        match state:
            case Idle():
                layer = _idle_layer(language, voice_loading)
                return Image.alpha_composite(preview.convert("RGBA"), layer).convert("RGB")
            case NoMatchMessage():
                layer = _no_match_layer(language, voice_loading)
                return Image.alpha_composite(preview.convert("RGBA"), layer).convert("RGB")
    text = STRINGS[language]
    image = Image.new("RGB", (SIZE, SIZE), BACKGROUND)
    draw = ImageDraw.Draw(image)
    top_bar = partial(_top_bar, draw, language, busy=voice_loading)
    match state:
        case StartingUp():
            top_bar()
            _body(
                draw,
                [
                    _text(PROJECT_NAME, _font(22, bold=True), INK),
                    _gap(10),
                    _text(text.starting, _font(18), INK),
                    _gap(14),
                    _text(text.recognition_online, _font(14), DIM),
                ],
            )
        case Idle():
            top_bar()
            _body(
                draw,
                [
                    _reticle(GREEN),
                    _gap(16),
                    _text(text.point_at, _font(20, bold=True), INK),
                ],
            )
            _footer(draw, text.press_to_scan)
        case ScanInProgress(ScanStep.CAPTURE):
            top_bar()
            _body(
                draw,
                [
                    _reticle(AMBER),
                    _gap(16),
                    _text(text.hold_still, _font(20, bold=True), INK),
                ],
            )
        case ScanInProgress(ScanStep.RECOGNITION):
            top_bar()
            _body(
                draw,
                [
                    _dots(AMBER),
                    _gap(16),
                    _text(text.looking, _font(20, bold=True), INK),
                ],
            )
        case Card(entries, uncertain, reading):
            entry = entries[language]
            note = [_gap(4), _text(text.form_unknown, _font(12), DIM)] if entry.form_unknown else []
            top_bar(dex_number=entry.dex_number)
            _body(
                draw,
                [
                    # Smaller Artwork when there is a note, so everything fits.
                    _artwork(image, entry.artwork, ARTWORK - 20 if note else ARTWORK),
                    _gap(4),
                    _text(
                        entry.name,
                        _font(20, bold=True),
                        INK,
                        suffix=("?", AMBER) if uncertain else None,
                    ),
                    _gap(4),
                    _badges(entry.types),
                    *note,
                ],
            )
            if not reading:
                _footer(draw, text.press_to_go_back)
            elif voice_loading:
                _footer(draw, text.loading_voice, icon=_speaker(waves=False))
            else:
                _footer(draw, text.reading, icon=_speaker(waves=True))
        case NoMatchMessage():
            layer = _no_match_layer(language, voice_loading)
            image.paste(layer, (0, 0), layer)
        case ScanFailureMessage(cause):
            failure = text.failures[cause]
            top_bar()
            _body(
                draw,
                [
                    _sign("!", RED),
                    _gap(12),
                    _text(failure.cause, _font(20, bold=True), INK),
                    _gap(6),
                    _text(failure.hint, _font(15), DIM),
                ],
            )
            _footer(draw, text.press_to_try_again)
        case ShuttingDown():
            top_bar()
            _body(draw, [_text(text.turning_off, _font(20, bold=True), INK)])
        case Off():
            draw.rectangle([(0, 0), (SIZE, SIZE)], fill=OFF)
    match overlay:
        case HoldOverlay(next_language, percent):
            _panel(
                draw,
                [
                    _text(text.release_for, _font(15), DIM),
                    _gap(4),
                    _text(STRINGS[next_language].language_name, _font(24, bold=True), INK),
                    _gap(16),
                    _bar(percent, RED),
                    _gap(8),
                    _text(text.keep_holding, _font(13), DIM),
                ],
            )
        case LanguageToast():
            _toast(draw, text.language_name)
    return image


# ---- Preview ----

SCRIM = (13, 17, 23, 210)  # BACKGROUND, mostly opaque: the bands under text over a picture


def _layer(language: Language, busy: bool) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    """A transparent screen with the top bar and dark bands under it and the footer."""
    layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.rectangle([(0, 0), (SIZE, TOP_BAR - 1)], fill=SCRIM)
    draw.rectangle([(0, SIZE - FOOTER), (SIZE, SIZE)], fill=SCRIM)
    _top_bar(draw, language, busy=busy)
    return layer, draw


@cache
def _idle_layer(language: Language, busy: bool) -> Image.Image:
    """Idle without its background, to lay over a Preview picture. Drawn once per input."""
    text = STRINGS[language]
    layer, draw = _layer(language, busy)
    _body(
        draw,
        [
            _reticle(GREEN, edge=True),
            _gap(16),
            _text(text.point_at, _font(20, bold=True), INK, edge=True),
        ],
    )
    _footer(draw, text.press_to_scan)
    return layer


@cache
def _no_match_layer(language: Language, busy: bool) -> Image.Image:
    """No match without a background: an amber reticle to aim again with, and the
    message on a dark band under it. Drawn once per input.

    The reticle is where Idle has it, so it does not jump when one gives way to
    the other."""
    text = STRINGS[language]
    layer, draw = _layer(language, busy)
    idle_text = _text(text.point_at, _font(20, bold=True), INK)
    _, below_reticle, _ = _body(
        draw, [_reticle(AMBER, edge=True), _gap(16), _gap(idle_text.height)]
    )
    # No "?": on a Card it means an Uncertain match.
    message = _text(text.no_pokemon_found, _font(20, bold=True), INK)
    _band(message).draw(draw, below_reticle + 8)
    _footer(draw, text.press_to_try_again)
    return layer


def preview_from_yuv420(data: bytes, width: int, height: int) -> Image.Image:
    """A Preview picture from one planar YUV420 picture (Y, then U, then V, no padding).

    The centre square, scaled to ``SIZE``×``SIZE``, in RGB.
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
    side = min(width, height)
    left, top = (width - side) // 2, (height - side) // 2
    square = picture.crop((left, top, left + side, top + side))
    return square if side == SIZE else square.resize((SIZE, SIZE), Image.Resampling.BILINEAR)


# ---- frame ----


def _top_bar(
    draw: ImageDraw.ImageDraw,
    language: Language,
    *,
    busy: bool,
    dex_number: int | None = None,
) -> None:
    """``busy`` adds "…" to the Language chip: a Voice is loading."""
    font = _font(13)
    draw.line([(0, TOP_BAR - 1), (SIZE, TOP_BAR - 1)], fill=RULE)
    if dex_number is None:
        draw.text((8, TOP_BAR // 2), "DEX", font=font, fill=DIM, anchor="lm")
    else:
        draw.text(
            (8, TOP_BAR // 2),
            f"#{dex_number:04d}",
            font=_font(13, bold=True),
            fill=INK,
            anchor="lm",
        )
    label = f"{language.upper()} …" if busy else language.upper()
    width = draw.textlength(label, font=font)
    right = SIZE - 6
    draw.rounded_rectangle([(right - width - 10, 4), (right, TOP_BAR - 5)], radius=3, outline=CHIP)
    draw.text((right - 5, TOP_BAR // 2), label, font=font, fill=INK, anchor="rm")


def _footer(draw: ImageDraw.ImageDraw, hint: str, icon: "_Icon | None" = None) -> None:
    """The hint, centred; with an icon, the icon and the hint are centred together."""
    top = SIZE - FOOTER
    draw.line([(0, top), (SIZE, top)], fill=RULE)
    font = _font(14)
    middle = top + FOOTER // 2
    if icon is None:
        draw.text((SIZE // 2, middle), hint, font=font, fill=DIM, anchor="mm")
        return
    spacing = 6
    left = (SIZE - icon.width - spacing - font.getlength(hint)) / 2
    icon.draw(draw, round(left), middle)
    draw.text((left + icon.width + spacing, middle), hint, font=font, fill=DIM, anchor="lm")


@dataclass(frozen=True)
class _Icon:
    width: int
    draw: Callable[[ImageDraw.ImageDraw, int, int], None]  # gets the left x and the middle y


def _speaker(waves: bool) -> _Icon:
    """A small loudspeaker; with sound waves while it speaks."""

    def draw_speaker(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
        draw.rectangle([(x, y - 2), (x + 3, y + 2)], fill=DIM)
        draw.polygon([(x + 3, y - 2), (x + 8, y - 6), (x + 8, y + 6), (x + 3, y + 2)], fill=DIM)
        if waves:
            for radius in (4, 8):
                box = [(x + 8 - radius, y - radius), (x + 8 + radius, y + radius)]
                draw.arc(box, start=-45, end=45, fill=DIM, width=2)

    return _Icon(17 if waves else 9, draw_speaker)


# ---- overlays ----


def _panel(draw: ImageDraw.ImageDraw, blocks: list["_Block"]) -> None:
    """A framed panel over the whole body, hiding the screen under it, holding ``blocks``."""
    inset = 6
    draw.rounded_rectangle(
        [(inset, TOP_BAR + inset), (SIZE - inset, SIZE - FOOTER - inset)],
        radius=10,
        fill=PANEL,
        outline=AMBER,
        width=2,
    )
    _body(draw, blocks)


def _toast(draw: ImageDraw.ImageDraw, message: str) -> None:
    """A green pill in place of the footer hint."""
    font = _font(14, bold=True)
    draw.rectangle([(0, SIZE - FOOTER + 1), (SIZE, SIZE)], fill=BACKGROUND)  # hide the hint
    width = font.getlength(message) + 28
    left, top, bottom = (SIZE - width) / 2, SIZE - FOOTER + 3, SIZE - 3
    draw.rounded_rectangle(
        [(left, top), (left + width, bottom)], radius=(bottom - top) // 2, fill=GREEN
    )
    draw.text((SIZE // 2, (top + bottom) // 2), message, font=font, fill="#ffffff", anchor="mm")


# ---- body layout: a vertical stack of blocks, centred between bar and footer ----


@dataclass(frozen=True)
class _Block:
    height: int
    draw: Callable[[ImageDraw.ImageDraw, int], None]  # gets the block's top y


def _body(draw: ImageDraw.ImageDraw, blocks: list[_Block]) -> list[int]:
    """Draw ``blocks``; return the top y of each."""
    top, bottom = TOP_BAR, SIZE - FOOTER
    y = top + (bottom - top - sum(b.height for b in blocks)) // 2
    tops = []
    for block in blocks:
        block.draw(draw, y)
        tops.append(y)
        y += block.height
    return tops


def _gap(height: int) -> _Block:
    return _Block(height, lambda draw, y: None)


def _text(
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: str,
    suffix: tuple[str, str] | None = None,
    *,
    edge: bool = False,
) -> _Block:
    """Centred, wrapped text. ``suffix`` is a (glyph, colour) drawn after the last word.

    ``edge`` puts a dark edge around the letters, for text over a Preview picture.
    """
    glyph, glyph_fill = suffix or ("", fill)
    lines = _wrap(f"{text} {glyph}" if glyph else text, font, SIZE - 2 * MARGIN)
    ascent, descent = font.getmetrics()
    line_height = ascent + descent
    stroke = {"stroke_width": 2, "stroke_fill": BACKGROUND} if edge else {}

    def draw_lines(draw: ImageDraw.ImageDraw, y: int) -> None:
        for i, line in enumerate(lines):
            top = y + i * line_height
            if not glyph or i < len(lines) - 1:
                draw.text((SIZE // 2, top), line, font=font, fill=fill, anchor="ma", **stroke)
                continue
            # The last line ends with the glyph: draw it as one line, in two colours.
            head = line.removesuffix(glyph)
            left = SIZE // 2 - font.getlength(line) / 2
            draw.text((left, top), head, font=font, fill=fill, anchor="la", **stroke)
            draw.text(
                (left + font.getlength(head), top),
                glyph,
                font=font,
                fill=glyph_fill,
                anchor="la",
                **stroke,
            )

    return _Block(line_height * len(lines), draw_lines)


def _reticle(colour: str, *, edge: bool = False) -> _Block:
    """A ring with a dot. ``edge`` outlines both in dark, for a reticle over a Preview picture."""
    radius, dot = 34, 4

    def draw_reticle(draw: ImageDraw.ImageDraw, y: int) -> None:
        cx, cy = SIZE // 2, y + radius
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


def _band(block: _Block, padding: int = 6) -> _Block:
    """``block`` on a dark band across the screen, for text over a Preview picture."""

    def draw_band(draw: ImageDraw.ImageDraw, y: int) -> None:
        draw.rectangle([(0, y), (SIZE, y + block.height + 2 * padding - 1)], fill=SCRIM)
        block.draw(draw, y + padding)

    return _Block(block.height + 2 * padding, draw_band)


def _sign(glyph: str, colour: str) -> _Block:
    """A glyph in a filled disc, the size of the reticle: "!" for a Scan failure."""
    radius = 34

    def draw_sign(draw: ImageDraw.ImageDraw, y: int) -> None:
        cx, cy = SIZE // 2, y + radius
        draw.ellipse([(cx - radius, cy - radius), (cx + radius, cy + radius)], fill=colour)
        draw.text((cx, cy), glyph, font=_font(44, bold=True), fill=BACKGROUND, anchor="mm")

    return _Block(2 * radius + 1, draw_sign)


def _dots(colour: str) -> _Block:
    """Three dots: thinking."""
    radius, spacing = 6, 24

    def draw_dots(draw: ImageDraw.ImageDraw, y: int) -> None:
        for i in (-1, 0, 1):
            cx, cy = SIZE // 2 + i * spacing, y + radius
            draw.ellipse([(cx - radius, cy - radius), (cx + radius, cy + radius)], fill=colour)

    return _Block(2 * radius + 1, draw_dots)


def _bar(percent: int, colour: str) -> _Block:
    """A horizontal bar, ``percent`` full from the left, on a dim track."""
    width, height = 160, 8

    def draw_bar(draw: ImageDraw.ImageDraw, y: int) -> None:
        left = (SIZE - width) // 2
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


def _badges(types: tuple[EntryType, ...]) -> _Block:
    """One coloured pill per type, side by side, centred. Text is dark on light colours."""
    font = _font(12, bold=True)
    height, pad, spacing = 20, 10, 6
    widths = [int(font.getlength(t.name)) + 2 * pad for t in types]

    def draw_badges(draw: ImageDraw.ImageDraw, y: int) -> None:
        x = (SIZE - sum(widths) - spacing * (len(types) - 1)) // 2
        for entry_type, width in zip(types, widths, strict=True):
            colour = TYPE_COLOURS.get(entry_type.key, OTHER_TYPE)
            ink = DARK_TEXT if _luminance(colour) > 150 else "#ffffff"
            draw.rounded_rectangle(
                [(x, y), (x + width, y + height)],
                radius=height // 2,
                fill=colour,
                outline=TYPE_OUTLINES.get(entry_type.key),
            )
            draw.text(
                (x + width // 2, y + height // 2), entry_type.name, font=font, fill=ink, anchor="mm"
            )
            x += width + spacing

    return _Block(height + 1, draw_badges)


def _luminance(colour: str) -> float:
    r, g, b = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    return 0.299 * r + 0.587 * g + 0.114 * b


def _artwork(image: Image.Image, png: bytes, size: int = ARTWORK) -> _Block:
    """The Entry's Artwork, centred, scaled down to fit a ``size`` square if needed."""
    art = Image.open(io.BytesIO(png)).convert("RGBA")
    art.thumbnail((size, size))

    def paste(draw: ImageDraw.ImageDraw, y: int) -> None:
        left = (SIZE - art.width) // 2
        top = y + (size - art.height) // 2
        image.paste(art, (left, top), art)

    return _Block(size, paste)


def _wrap(text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        if lines and font.getlength(f"{lines[-1]} {word}") <= width:
            lines[-1] = f"{lines[-1]} {word}"
        else:
            lines.append(word)
    return lines


@cache
def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "NotoSans-Bold.ttf" if bold else "NotoSans-Regular.ttf"
    return ImageFont.truetype(_FONTS / name, size, layout_engine=ImageFont.Layout.BASIC)


def fit_to_panel(image: Image.Image, width: int, height: int) -> Image.Image:
    """A screen centred on a panel of another size, with black around it.

    The reference panel is 320×240, so a 240×240 screen gets a black band on
    each side. A smaller panel shows the centre of the screen.
    """
    if image.size == (width, height):
        return image
    panel = Image.new("RGB", (width, height), "black")
    panel.paste(image, ((width - image.width) // 2, (height - image.height) // 2))
    return panel
