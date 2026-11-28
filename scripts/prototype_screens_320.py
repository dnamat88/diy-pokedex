"""PROTOTYPE for #81, throwaway: every screen at the panel's 320×240, in three layouts.

Question: which layout should the screens use at 320×240 (and where does #48's
scrolling Description go on the Card)?

Run:   .venv/bin/python scripts/prototype_screens_320.py [out_dir]
Out:   one PNG per screen per variant, and index.html to compare them (← → or the
       bar at the bottom switch variant). Default out_dir: build/prototype-screens-320

Not production code: no tests, no error handling, lives only on the
prototype/screens-320 branch. Content is invented (Mossling from
tests/dex_fixtures.py, a made-up Description, code-drawn Preview pictures).
"""

import base64
import io
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw, ImageFilter

from pokedex import screens as s
from pokedex.dex import Entry, EntryType
from pokedex.language import Language, next_language
from pokedex.recognition import Cause
from pokedex.strings import PROJECT_NAME, STRINGS
from tests.dex_fixtures import artwork_png

W, H = 320, 240
TOP, FOOT = 24, 26
LANG = Language.IT
T = STRINGS[LANG]
font = s._font
wrap = s._wrap

SHORT = "Sonnecchia sulle rocce calde. Sul dorso gli cresce il muschio."
LONG = (
    "Sonnecchia sulle rocce calde per ore. Il muschio che gli cresce sul dorso "
    "trattiene la rugiada del mattino, e nelle giornate secche la beve a piccoli sorsi. "
    "Quando si spaventa si appallottola e sembra un sasso coperto di verde, così "
    "chi passa non lo nota."
)
TYPES = (EntryType("grass", "Foglia"), EntryType("rock", "Pietra"))


def entry(description: str) -> Entry:
    return Entry(42, "Muschietto", TYPES, description, artwork_png())


# ---- the screens to draw, the same list for every variant ----


@dataclass(frozen=True)
class Spec:
    key: str
    caption: str
    kind: str  # starting idle capture looking card nomatch failure shutdown
    description: str = SHORT
    scroll: float = 0.0  # 0 = top of the Description, 1 = end
    footer: str = "back"  # back | reading | loading (Card only)
    uncertain: bool = False
    overlay: str | None = None  # hold | toast
    busy: bool = False


SPECS = [
    Spec("01-avvio", "Avvio", "starting"),
    Spec("02-idle", "Idle sopra la Preview", "idle"),
    Spec("03-fermo", "Scan: «Tienilo fermo…»", "capture"),
    Spec("04-cerco", "Scan: «Cerco…»", "looking"),
    Spec("05-card-corta", "Card, descrizione che sta tutta", "card", SHORT, footer="reading"),
    Spec("06-card-lunga-inizio", "Card, descrizione lunga: inizio", "card", LONG, 0.0, "reading"),
    Spec("07-card-lunga-meta", "Card, descrizione lunga: a metà", "card", LONG, 0.5, "reading"),
    Spec("08-card-lunga-fine", "Card, lettura finita: resta alla fine", "card", LONG, 1.0, "back"),
    Spec(
        "09-card-voce", "Card, voce in caricamento", "card", LONG, 0.0, "loading", busy=True
    ),
    Spec("10-incerta", "Uncertain match (il «?»)", "card", LONG, 0.0, "reading", True),
    Spec("11-nomatch", "No match sopra la Preview", "nomatch"),
    Spec("12-errore", "Scan failure (rete)", "failure"),
    Spec("13-hold", "Hold sulla Card (60 % verso lo spegnimento)", "card", LONG, overlay="hold"),
    Spec("14-toast", "Lingua cambiata (toast)", "card", LONG, overlay="toast"),
    Spec("15-spegnimento", "Spegnimento", "shutdown"),
]


# ---- small layout kit: items are (height, draw(draw, y)) stacked in a box ----

type Item = tuple[int, Callable[[ImageDraw.ImageDraw, int], None]]


def line_height(f) -> int:
    ascent, descent = f.getmetrics()
    return ascent + descent


def text_lines(
    d, x0, x1, y, text, f, fill, align="c", question=False, edge=False, draw_it=True
) -> int:
    lines = wrap(f"{text} ?" if question else text, f, x1 - x0)
    lh = line_height(f)
    if draw_it:
        stroke = {"stroke_width": 2, "stroke_fill": s.BACKGROUND} if edge else {}
        for i, line in enumerate(lines):
            last = question and i == len(lines) - 1
            head = line[:-1] if last else line
            x = x0 if align == "l" else (x0 + x1) / 2 - f.getlength(line) / 2
            d.text((x, y + i * lh), head, font=f, fill=fill, anchor="la", **stroke)
            if last:
                d.text((x + f.getlength(head), y + i * lh), "?", font=f, fill=s.AMBER, **stroke)
    return lh * len(lines)


def text(x0, x1, value, f, fill, align="c", **kw) -> Item:
    height = text_lines(None, x0, x1, 0, value, f, fill, align, kw.get("question", False), draw_it=False)
    return height, lambda d, y: text_lines(d, x0, x1, y, value, f, fill, align, **kw)


def gap(height: int) -> Item:
    return height, lambda d, y: None


def stack(d, items: list[Item], y0: int, y1: int) -> list[int]:
    y = y0 + (y1 - y0 - sum(h for h, _ in items)) // 2
    tops = []
    for height, draw_item in items:
        draw_item(d, y)
        tops.append(y)
        y += height
    return tops


def reticle(cx, colour, radius=34, edge=False) -> Item:
    def draw_it(d, y):
        cy, dot = y + radius, max(2, radius // 8)
        if edge:
            d.ellipse([cx - radius - 1, cy - radius - 1, cx + radius + 1, cy + radius + 1], outline=s.BACKGROUND, width=5)
        d.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], outline=colour, width=3)
        d.ellipse([cx - dot, cy - dot, cx + dot, cy + dot], fill=colour)

    return 2 * radius + 1, draw_it


def dots(cx, colour, radius=6, spacing=24) -> Item:
    def draw_it(d, y):
        for i in (-1, 0, 1):
            x = cx + i * spacing
            d.ellipse([x - radius, y, x + radius, y + 2 * radius], fill=colour)

    return 2 * radius + 1, draw_it


def sign(cx, glyph, colour, radius=34) -> Item:
    def draw_it(d, y):
        cy = y + radius
        d.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=colour)
        d.text((cx, cy), glyph, font=font(int(radius * 1.3), bold=True), fill=s.BACKGROUND, anchor="mm")

    return 2 * radius + 1, draw_it


def bar(cx, percent, width=200, height=8, colour=s.RED) -> Item:
    def draw_it(d, y):
        left = cx - width // 2
        d.rounded_rectangle([left, y, left + width, y + height], radius=height // 2, fill=s.CHIP)
        filled = round(width * percent / 100)
        d.rounded_rectangle([left, y, left + max(filled, height), y + height], radius=height // 2, fill=colour)

    return height + 1, draw_it


def type_colours(entry_type: EntryType) -> tuple[str, str]:
    colour = s.TYPE_COLOURS.get(entry_type.key, s.OTHER_TYPE)
    return colour, s.DARK_TEXT if s._luminance(colour) > 150 else "#ffffff"


def badges(x0, x1, types, align="c", vertical=False) -> Item:
    f = font(12, bold=True)
    height, pad, spacing = 20, 10, 6
    widths = [int(f.getlength(t.name)) + 2 * pad for t in types]

    def one(d, x, y, entry_type, width):
        colour, ink = type_colours(entry_type)
        d.rounded_rectangle([x, y, x + width, y + height], radius=height // 2, fill=colour)
        d.text((x + width // 2, y + height // 2), entry_type.name, font=f, fill=ink, anchor="mm")

    if vertical:
        def draw_it(d, y):
            for i, (t, w) in enumerate(zip(types, widths)):
                one(d, (x0 + x1 - w) // 2, y + i * (height + spacing), t, w)

        return len(types) * (height + spacing) - spacing + 1, draw_it

    def draw_it(d, y):
        total = sum(widths) + spacing * (len(types) - 1)
        x = x0 if align == "l" else (x0 + x1 - total) // 2
        for t, w in zip(types, widths):
            one(d, x, y, t, w)
            x += w + spacing

    return height + 1, draw_it


def artwork(image, cx, size) -> Item:
    art = Image.open(io.BytesIO(artwork_png())).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)

    def draw_it(d, y):
        image.paste(art, (cx - size // 2, y), art)

    return size, draw_it


def description(image, box, value, scroll, f=None, background=s.BACKGROUND, ink=s.INK, bar_colours=(s.RULE, s.DIM)) -> None:
    """The Description wrapped into ``box``, scrolled ``scroll`` (0..1) of the way down,
    with a thin scrollbar on the right when it does not fit."""
    f = f or font(14)
    x0, y0, x1, y1 = box
    scrollbar = 6
    lines = wrap(value, f, x1 - x0 - scrollbar - 4)
    lh = line_height(f)
    total, view = lh * len(lines), y1 - y0
    offset = round(max(0, total - view) * scroll)
    panel = Image.new("RGB", (x1 - x0, view), background)
    pd = ImageDraw.Draw(panel)
    for i, line in enumerate(lines):
        pd.text((0, i * lh - offset), line, font=f, fill=ink)
    if total > view:
        track = view - 4
        thumb = max(16, track * view // total)
        top = 2 + round((track - thumb) * scroll)
        pd.rounded_rectangle([x1 - x0 - 3, 2, x1 - x0 - 1, 2 + track], radius=1, fill=bar_colours[0])
        pd.rounded_rectangle([x1 - x0 - 4, top, x1 - x0, top + thumb], radius=2, fill=bar_colours[1])
    image.paste(panel, (x0, y0))


def top_bar(d, x0, x1, dex=None, busy=False) -> None:
    f = font(13)
    d.line([(x0, TOP - 1), (x1, TOP - 1)], fill=s.RULE)
    if dex is None:
        d.text((x0 + 8, TOP // 2), "DEX", font=f, fill=s.DIM, anchor="lm")
    else:
        d.text((x0 + 8, TOP // 2), f"#{dex:04d}", font=font(13, bold=True), fill=s.INK, anchor="lm")
    chip(d, x1 - 6, TOP // 2, busy)


def chip(d, right, middle, busy, fill=None, f=None) -> None:
    f = f or font(13)
    label = f"{LANG.upper()} …" if busy else LANG.upper()
    width = d.textlength(label, font=f)
    half = (f.size + 6) // 2
    d.rounded_rectangle([right - width - 10, middle - half, right, middle + half], radius=3, outline=s.CHIP, fill=fill)
    d.text((right - 5, middle), label, font=f, fill=s.INK, anchor="rm")


def footer(d, x0, x1, hint, icon=None, line=True) -> None:
    top = H - FOOT
    if line:
        d.line([(x0, top), (x1, top)], fill=s.RULE)
    f = font(14)
    middle = top + FOOT // 2
    cx = (x0 + x1) // 2
    if icon is None:
        d.text((cx, middle), hint, font=f, fill=s.DIM, anchor="mm")
        return
    left = cx - (icon.width + 6 + f.getlength(hint)) / 2
    icon.draw(d, round(left), middle)
    d.text((left + icon.width + 6, middle), hint, font=f, fill=s.DIM, anchor="lm")


def card_footer(d, x0, x1, spec: Spec, line=True) -> None:
    if spec.footer == "back":
        footer(d, x0, x1, T.press_to_go_back, line=line)
    elif spec.footer == "loading":
        footer(d, x0, x1, T.loading_voice, s._speaker(waves=False), line=line)
    else:
        footer(d, x0, x1, T.reading, s._speaker(waves=True), line=line)


def toast(d, x0, x1, top=H - FOOT + 3, bottom=H - 3) -> None:
    f = font(14, bold=True)
    width = f.getlength(T.language_name) + 28
    left = (x0 + x1 - width) / 2
    d.rounded_rectangle([left, top, left + width, bottom], radius=(bottom - top) // 2, fill=s.GREEN)
    d.text(((x0 + x1) // 2, (top + bottom) // 2), T.language_name, font=f, fill="#ffffff", anchor="mm")


def hold_items(x0, x1, cx, bar_width=200) -> list[Item]:
    return [
        text(x0, x1, T.release_for, font(15), s.DIM),
        gap(4),
        text(x0, x1, STRINGS[next_language(LANG)].language_name, font(24, bold=True), s.INK),
        gap(16),
        bar(cx, 60, bar_width),
        gap(8),
        text(x0, x1, T.keep_holding, font(13), s.DIM),
    ]


def preview(width, height) -> Image.Image:
    """A code-drawn stand-in for the camera: a wall, a table, a toy on it, a bit blurred."""
    image = Image.new("RGB", (width, height))
    d = ImageDraw.Draw(image)
    horizon = int(height * 0.62)
    for y in range(height):
        if y < horizon:
            c = 150 - y * 40 // horizon
            d.line([(0, y), (width, y)], fill=(c, c - 8, c - 20))
        else:
            c = 140 - (y - horizon) * 50 // (height - horizon)
            d.line([(0, y), (width, y)], fill=(c, c * 3 // 4, c // 2))
    d.rectangle([width - 70, 20, width - 20, 90], fill=(70, 90, 140))  # a picture on the wall
    toy = Image.open(io.BytesIO(artwork_png())).convert("RGBA").resize((130, 130))
    image.paste(toy, (width // 2 - 60, horizon - 95), toy)
    return image.filter(ImageFilter.GaussianBlur(1.2))


def scrim_rect(image, box) -> None:
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rectangle(box, fill=s.SCRIM)
    image.paste(Image.alpha_composite(image.convert("RGBA"), layer).convert("RGB"))


def message(kind) -> tuple[Callable[[int], Item] | None, str, str | None]:
    """(icon maker taking cx, title, subtitle) for the plain message screens."""
    failure = T.failures[Cause.NETWORK]
    return {
        "starting": (None, PROJECT_NAME, T.starting),
        "capture": (lambda cx: reticle(cx, s.AMBER), T.hold_still, None),
        "looking": (lambda cx: dots(cx, s.AMBER), T.looking, None),
        "failure": (lambda cx: sign(cx, "!", s.RED), failure.cause, failure.hint),
        "shutdown": (None, T.turning_off, None),
    }[kind]


# ---- variants ----


@dataclass
class Variant:
    key: str
    name: str
    summary: str
    draw: Callable[[Spec], Image.Image] = field(repr=False)


def today(spec: Spec) -> Image.Image:
    """What ships now: the 240×240 screens centred on the panel."""
    state = {
        "starting": s.StartingUp(),
        "idle": s.Idle(),
        "capture": s.ScanInProgress(s.ScanStep.CAPTURE),
        "looking": s.ScanInProgress(s.ScanStep.RECOGNITION),
        "nomatch": s.NoMatchMessage(),
        "failure": s.ScanFailureMessage(Cause.NETWORK),
        "shutdown": s.ShuttingDown(),
    }.get(spec.kind)
    if spec.kind == "card":
        state = s.Card({LANG: entry(spec.description)}, spec.uncertain, spec.footer != "back")
    overlay = {"hold": s.HoldOverlay(next_language(LANG), 60), "toast": s.LanguageToast()}.get(
        spec.overlay or ""
    )
    pic = preview(s.SIZE, s.SIZE) if spec.kind in ("idle", "nomatch") else None
    image = s.render(state, LANG, overlay, voice_loading=spec.busy, preview=pic)
    return s.fit_to_panel(image, W, H)


def variant_a(spec: Spec) -> Image.Image:
    """Two columns: today's bars at full width; Card = Artwork left, words right."""
    if spec.kind in ("idle", "nomatch"):
        image = preview(W, H)
        scrim_rect(image, [0, 0, W, TOP - 1])
        scrim_rect(image, [0, H - FOOT, W, H])
    else:
        image = Image.new("RGB", (W, H), s.BACKGROUND)
    d = ImageDraw.Draw(image)
    top_bar(d, 0, W, dex=42 if spec.kind == "card" else None, busy=spec.busy)
    body = (TOP, H - FOOT)
    if spec.kind == "idle":
        stack(d, [reticle(W // 2, s.GREEN, edge=True), gap(16), text(10, W - 10, T.point_at, font(20, bold=True), s.INK, edge=True)], *body)
        footer(d, 0, W, T.press_to_scan)
    elif spec.kind == "nomatch":
        tops = stack(d, [reticle(W // 2, s.AMBER, edge=True), gap(16), gap(28)], *body)
        scrim_rect(image, [0, tops[2] - 4, W, tops[2] + 32])
        d = ImageDraw.Draw(image)
        text_lines(d, 10, W - 10, tops[2], T.no_pokemon_found, font(20, bold=True), s.INK)
        footer(d, 0, W, T.press_to_try_again)
    elif spec.kind == "card":
        stack(d, [artwork(image, 76, 128)], *body)
        x0, x1 = 150, W - 10
        name_h, draw_name = text(x0, x1, "Muschietto", font(22, bold=True), s.INK, "l", question=spec.uncertain)
        draw_name(d, TOP + 8)
        badges(x0, x1, TYPES, "l")[1](d, TOP + 12 + name_h)
        description(image, (x0, TOP + 44 + name_h, x1, H - FOOT - 8), spec.description, spec.scroll)
        card_footer(d, 0, W, spec)
    else:
        icon, title, sub = message(spec.kind)
        items = ([icon(W // 2), gap(14)] if icon else []) + [text(20, W - 20, title, font(22 if spec.kind == "starting" else 20, bold=True), s.INK)]
        if sub:
            items += [gap(8), text(30, W - 30, sub, font(15), s.DIM)]
        stack(d, items, *body)
        if spec.kind == "failure":
            footer(d, 0, W, T.press_to_try_again)
    if spec.overlay == "hold":
        d.rounded_rectangle([40, TOP + 8, W - 40, H - FOOT - 8], radius=10, fill=s.PANEL, outline=s.AMBER, width=2)
        stack(d, hold_items(50, W - 50, W // 2), *body)
    elif spec.overlay == "toast":
        d.rectangle([0, H - FOOT + 1, W, H], fill=s.BACKGROUND)
        toast(d, 0, W)
    return image


BANNER = 48


def variant_b(spec: Spec) -> Image.Image:
    """Banner: the Card's name on a band in its first type's colour; messages are
    horizontal (sign left, words right); the Hold is a sheet from the bottom."""
    if spec.kind in ("idle", "nomatch"):
        image = preview(W, H)
        scrim_rect(image, [0, 0, W, TOP - 1])
        scrim_rect(image, [0, H - FOOT - 44, W, H])
    else:
        image = Image.new("RGB", (W, H), s.BACKGROUND)
    d = ImageDraw.Draw(image)
    if spec.kind == "card":
        colour, ink = type_colours(TYPES[0])
        d.rectangle([0, 0, W, BANNER], fill=colour)
        d.text((10, 5), "#0042", font=font(12, bold=True), fill=ink)
        text_lines(d, 10, W - 60, 18, "Muschietto", font(20, bold=True), ink, "l", spec.uncertain)
        if spec.overlay != "toast":
            chip(d, W - 8, BANNER // 2, spec.busy, fill=s.BACKGROUND)
        # Artwork and types on the left, the Description on a panel on the right.
        stack(d, [artwork(image, 58, 96), gap(10), badges(0, 116, TYPES, vertical=True)], BANNER, H - FOOT)
        d.rounded_rectangle([118, BANNER + 8, W - 8, H - FOOT - 8], radius=8, fill=s.PANEL)
        description(image, (128, BANNER + 14, W - 14, H - FOOT - 14), spec.description, spec.scroll, font(15), s.PANEL)
        card_footer(d, 0, W, spec)
    else:
        top_bar(d, 0, W, busy=spec.busy)
        if spec.kind == "idle":
            stack(d, [reticle(W // 2, s.GREEN, edge=True)], TOP, H - FOOT - 44)
            text_lines(d, 10, W - 10, H - FOOT - 38, T.point_at, font(20, bold=True), s.INK)
            footer(d, 0, W, T.press_to_scan)
        elif spec.kind == "nomatch":
            stack(d, [reticle(W // 2, s.AMBER, edge=True)], TOP, H - FOOT - 44)
            text_lines(d, 10, W - 10, H - FOOT - 38, T.no_pokemon_found, font(20, bold=True), s.INK)
            footer(d, 0, W, T.press_to_try_again)
        else:
            icon, title, sub = message(spec.kind)
            if spec.kind == "starting":
                icon = lambda cx: reticle(cx, s.DIM, radius=30)  # noqa: E731
            x0 = 150 if icon else 20
            align = "l" if icon else "c"
            if icon:
                stack(d, [icon(76)], TOP, H - FOOT)
                d.line([(130, TOP + 40), (130, H - FOOT - 40)], fill=s.RULE)
            items = [text(x0, W - 14, title, font(22 if spec.kind == "starting" else 20, bold=True), s.INK, align)]
            if sub:
                items += [gap(8), text(x0, W - 14, sub, font(15), s.DIM, align)]
            stack(d, items, TOP, H - FOOT)
            if spec.kind == "failure":
                footer(d, 0, W, T.press_to_try_again)
    if spec.overlay == "hold":
        d.rounded_rectangle([0, 92, W, H + 10], radius=14, fill=s.PANEL, outline=s.AMBER, width=2)
        stack(d, hold_items(20, W - 20, W // 2, 260), 96, H - 4)
    elif spec.overlay == "toast":
        # The toast sits on the banner, where the Language chip is.
        f = font(14, bold=True)
        width = f.getlength(T.language_name) + 28
        d.rounded_rectangle([W - 8 - width, 12, W - 8, BANNER - 12], radius=12, fill=s.GREEN)
        d.text((W - 8 - width / 2, BANNER // 2), T.language_name, font=f, fill="#ffffff", anchor="mm")
    return image


RAIL = 64


def variant_c(spec: Spec) -> Image.Image:
    """Side rail: a fixed column on the left with the Language, a status sign and the
    Dex number; no top bar, the rest of the screen is the content."""
    if spec.kind in ("idle", "nomatch"):
        image = Image.new("RGB", (W, H), s.BACKGROUND)
        image.paste(preview(W - RAIL, H), (RAIL, 0))
        scrim_rect(image, [RAIL, H - FOOT, W, H])
    else:
        image = Image.new("RGB", (W, H), s.BACKGROUND)
    d = ImageDraw.Draw(image)
    # The rail.
    d.rectangle([0, 0, RAIL - 1, H], fill=s.PANEL)
    d.line([(RAIL - 1, 0), (RAIL - 1, H)], fill=s.RULE)
    if spec.overlay == "toast":
        d.rounded_rectangle([8, 8, RAIL - 9, 34], radius=6, fill=s.GREEN)
        d.text((RAIL // 2, 21), LANG.upper(), font=font(15, bold=True), fill="#ffffff", anchor="mm")
    else:
        chip(d, RAIL - 12, 21, spec.busy, f=font(14))
    rail_cx, rail_mid = RAIL // 2, H // 2
    status = {
        "idle": lambda: reticle(rail_cx, s.GREEN, 16),
        "capture": lambda: reticle(rail_cx, s.AMBER, 16),
        "looking": lambda: dots(rail_cx, s.AMBER, 4, 12),
        "nomatch": lambda: sign(rail_cx, "?", s.AMBER, 16),
        "failure": lambda: sign(rail_cx, "!", s.RED, 16),
    }.get(spec.kind)
    if status:
        height, draw_it = status()
        draw_it(d, rail_mid - height // 2)
    if spec.kind == "card":
        speaker = s._speaker(waves=spec.footer == "reading")
        speaker.draw(d, rail_cx - speaker.width // 2, rail_mid)
        d.text((rail_cx, H - 18), "#0042", font=font(13, bold=True), fill=s.INK, anchor="mm")
    else:
        d.text((rail_cx, H - 18), "DEX", font=font(13), fill=s.DIM, anchor="mm")
    if spec.overlay == "hold":
        # The rail's status becomes a vertical bar filling up towards Shutdown.
        d.rectangle([4, 44, RAIL - 5, H - 34], fill=s.PANEL)
        d.rounded_rectangle([rail_cx - 5, 50, rail_cx + 5, H - 40], radius=5, fill=s.CHIP)
        d.rounded_rectangle([rail_cx - 5, H - 40 - round((H - 90) * 0.6), rail_cx + 5, H - 40], radius=5, fill=s.RED)
    x0, x1 = RAIL, W
    cx = (x0 + x1) // 2
    if spec.kind == "idle":
        stack(d, [reticle(cx, s.GREEN, edge=True), gap(16), text(x0 + 8, x1 - 8, T.point_at, font(20, bold=True), s.INK, edge=True)], 0, H - FOOT)
        footer(d, x0, x1, T.press_to_scan, line=False)
    elif spec.kind == "nomatch":
        msg_h = text(x0 + 8, x1 - 8, T.no_pokemon_found, font(20, bold=True), s.INK)[0]
        tops = stack(d, [reticle(cx, s.AMBER, edge=True), gap(16), gap(msg_h)], 0, H - FOOT)
        scrim_rect(image, [x0, tops[2] - 4, x1, tops[2] + msg_h + 4])
        d = ImageDraw.Draw(image)
        text_lines(d, x0 + 8, x1 - 8, tops[2], T.no_pokemon_found, font(20, bold=True), s.INK)
        footer(d, x0, x1, T.press_to_try_again, line=False)
    elif spec.kind == "card":
        artwork(image, x0 + 52, 88)[1](d, 8)
        nx = x0 + 104
        name_h, draw_name = text(nx, x1 - 8, "Muschietto", font(20, bold=True), s.INK, "l", question=spec.uncertain)
        draw_name(d, 18)
        badges(nx, x1 - 8, TYPES, "l")[1](d, 26 + name_h)
        d.line([(x0 + 10, 104), (x1 - 10, 104)], fill=s.RULE)
        description(image, (x0 + 12, 112, x1 - 8, H - FOOT - 6), spec.description, spec.scroll)
        if spec.footer == "back":
            footer(d, x0, x1, T.press_to_go_back)
        else:
            footer(d, x0, x1, T.loading_voice if spec.footer == "loading" else T.reading)
    else:
        _, title, sub = message(spec.kind)
        items = [text(x0 + 16, x1 - 16, title, font(24 if spec.kind != "failure" else 22, bold=True), s.INK)]
        if sub:
            items += [gap(10), text(x0 + 20, x1 - 20, sub, font(16), s.DIM)]
        stack(d, items, 0, H - (FOOT if spec.kind == "failure" else 0))
        if spec.kind == "failure":
            footer(d, x0, x1, T.press_to_try_again)
    if spec.overlay == "hold":
        d.rounded_rectangle([x0 + 8, 8, x1 - 8, H - 8], radius=10, fill=s.PANEL, outline=s.AMBER, width=2)
        stack(d, [it for it in hold_items(x0 + 16, x1 - 16, cx) if it[0] != 9], 0, H)
    return image


# ---- D: a red handheld gadget. Generic gadget cues (red shell, a round lens, status
# LEDs, an LCD panel), no brand symbols, logos or official fonts. ----

SHELL = "#b8262f"
SHELL_DARK = "#7d151c"
LENS = "#3c9be0"
LCD = "#b9cf8e"
LCD_INK = "#1d3417"
GLASS = (8, 40, W - 8, H - 30)  # the "screen" inside the shell


def variant_d(spec: Spec) -> Image.Image:
    image = Image.new("RGB", (W, H), SHELL)
    d = ImageDraw.Draw(image)
    d.rectangle([0, H - 30, W, H], fill=SHELL_DARK)
    # The lens, with a highlight.
    d.ellipse([8, 5, 38, 35], fill="#f2f2f2")
    d.ellipse([11, 8, 35, 32], fill=LENS)
    d.ellipse([16, 12, 24, 20], fill="#d8eeff")
    # Three status LEDs: only the one for the state is lit.
    lit = {
        "idle": 2, "card": 2, "starting": 2,
        "capture": 1, "looking": 1, "nomatch": 1,
        "failure": 0, "shutdown": 0,
    }[spec.kind]
    if spec.overlay == "hold":
        lit = 0
    for i, (on, off) in enumerate([("#ff4d4d", "#5a1418"), ("#ffc93c", "#5a4114"), ("#5ee36a", "#1d4a22")]):
        x = 52 + i * 16
        d.ellipse([x - 5, 15, x + 5, 25], fill=on if i == lit else off, outline=SHELL_DARK)
    # Language chip, inset in the shell.
    f = font(14, bold=True)
    label = f"{LANG.upper()} …" if spec.busy else LANG.upper()
    width = f.getlength(label) + 14
    chip_fill = s.GREEN if spec.overlay == "toast" else SHELL_DARK
    d.rounded_rectangle([W - 10 - width, 10, W - 10, 30], radius=4, fill=chip_fill)
    d.text((W - 10 - width / 2, 20), label, font=f, fill="#ffffff", anchor="mm")
    if spec.kind == "card":
        d.text((W - 20 - width, 20), "N° 042", font=font(14, bold=True), fill="#ffffff", anchor="rm")
    # The glass.
    gx0, gy0, gx1, gy1 = GLASS
    d.rounded_rectangle([gx0 - 3, gy0 - 3, gx1 + 3, gy1 + 3], radius=8, fill="#1a0507")
    if spec.kind in ("idle", "nomatch"):
        image.paste(preview(gx1 - gx0, gy1 - gy0), (gx0, gy0))
    else:
        d.rectangle([gx0, gy0, gx1 - 1, gy1 - 1], fill=s.BACKGROUND)
    cx = (gx0 + gx1) // 2
    hint = None
    if spec.kind == "idle":
        stack(d, [reticle(cx, s.GREEN, 30, edge=True), gap(10), text(gx0 + 8, gx1 - 8, T.point_at, font(19, bold=True), s.INK, edge=True)], gy0, gy1)
        hint = T.press_to_scan
    elif spec.kind == "nomatch":
        stack(d, [reticle(cx, s.AMBER, 30, edge=True), gap(10), text(gx0 + 8, gx1 - 8, T.no_pokemon_found, font(19, bold=True), s.INK, edge=True)], gy0, gy1)
        hint = T.press_to_try_again
    elif spec.kind == "card":
        artwork(image, gx0 + 50, 84)[1](d, gy0 + 4)
        nx = gx0 + 102
        name_h, draw_name = text(nx, gx1 - 8, "Muschietto", font(21, bold=True), s.INK, "l", question=spec.uncertain)
        draw_name(d, gy0 + 12)
        badges(nx, gx1 - 8, TYPES, "l")[1](d, gy0 + 20 + name_h)
        # The Description on an LCD strip.
        lx0, ly0, lx1, ly1 = gx0 + 6, gy0 + 92, gx1 - 6, gy1 - 6
        d.rounded_rectangle([lx0, ly0, lx1, ly1], radius=4, fill=LCD)
        description(image, (lx0 + 8, ly0 + 5, lx1 - 5, ly1 - 4), spec.description, spec.scroll, font(14, bold=True), LCD, LCD_INK, ("#9db574", LCD_INK))
        hint = {"back": T.press_to_go_back, "loading": T.loading_voice, "reading": T.reading}[spec.footer]
    else:
        icon, title, sub = message(spec.kind)
        items = ([icon(cx), gap(12)] if icon else []) + [text(gx0 + 12, gx1 - 12, title, font(20, bold=True), s.INK)]
        if sub:
            items += [gap(6), text(gx0 + 16, gx1 - 16, sub, font(15), s.DIM)]
        stack(d, items, gy0, gy1)
        if spec.kind == "failure":
            hint = T.press_to_try_again
    if spec.overlay == "hold":
        d.rounded_rectangle([gx0 + 20, gy0 + 10, gx1 - 20, gy1 - 10], radius=10, fill=s.PANEL, outline=s.AMBER, width=2)
        stack(d, hold_items(gx0 + 30, gx1 - 30, cx, 200), gy0, gy1)
    # The bottom of the shell: a speaker grille and the hint.
    for i in range(4):
        d.rounded_rectangle([W - 52 + i * 10, H - 22, W - 47 + i * 10, H - 8], radius=2, fill="#4d0d12")
    if hint and spec.overlay != "toast":
        icon = None
        if spec.kind == "card" and spec.footer != "back":
            icon = s._speaker(waves=spec.footer == "reading")
        f = font(14, bold=True)
        left = 14
        if icon:
            # The speaker icon draws in DIM; on the shell it is drawn white by hand.
            d.rectangle([left, H - 17, left + 3, H - 13], fill="#ffffff")
            d.polygon([(left + 3, H - 17), (left + 8, H - 21), (left + 8, H - 9), (left + 3, H - 13)], fill="#ffffff")
            if spec.footer == "reading":
                for r in (4, 8):
                    d.arc([left + 8 - r, H - 15 - r, left + 8 + r, H - 15 + r], -45, 45, fill="#ffffff", width=2)
            left += 24
        d.text((left, H - 15), hint, font=f, fill="#ffe9ea", anchor="lm")
    if spec.overlay == "toast":
        d.rounded_rectangle([10, H - 26, 30 + font(14, bold=True).getlength(T.language_name), H - 4], radius=11, fill=s.GREEN)
        d.text((20, H - 15), T.language_name, font=font(14, bold=True), fill="#ffffff", anchor="lm")
    return image


VARIANTS = [
    Variant("oggi", "Oggi (240×240 con bande)", "Quello che c'è adesso: le schermate da 240×240 centrate, con due bande nere da 40 px. La Card non mostra la descrizione.", today),
    Variant("a", "A · Due colonne", "Le barre in alto e in basso di oggi, larghe 320. La Card mette l'Artwork grande a sinistra e nome, tipi e descrizione a destra. I messaggi restano centrati.", variant_a),
    Variant("b", "B · Fascia colorata", "Sulla Card il nome sta in una fascia del colore del primo tipo. Sotto: Artwork piccola e tipi a sinistra, descrizione grande su un riquadro a destra. I messaggi hanno l'icona a sinistra e il testo a destra. Lo spegnimento sale dal basso come un foglio.", variant_b),
    Variant("c", "C · Barra laterale", "Una colonna fissa a sinistra con lingua, segno di stato e numero del Dex. Niente barra in alto: il resto è tutto contenuto. Durante la Hold la colonna diventa una barra verticale che si riempie.", variant_c),
    Variant("d", "D · Gadget rosso", "Uno stile che richiama un gadget da esploratore senza copiarlo: guscio rosso, una lente tonda azzurra, tre LED di stato (verde pronto, ambra Scan, rosso errore o Hold) e la descrizione su una striscia verde tipo display LCD. Niente loghi, simboli o font di marchi.", variant_d),
]


# ---- output ----


def png_data(image: Image.Image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return base64.b64encode(buffer.getvalue()).decode()


PAGE = """<title>Schermate 320×240</title>
<meta name="claude:viewport-fit-sides" content="cover">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600&family=Space+Grotesk:wght@500;700&display=swap">
<style>
/* Layout: a header naming the variant, then every screen of it in a grid; a pill at the bottom switches variant. */
:root {
  --bg: #f3f5f7; --fg: #17202a; --muted: #5b6672; --line: #d5dbe1; --surface: #ffffff;
  --accent: #c8323a; --pill: #17202a; --pill-fg: #f3f5f7;
  --display: "Space Grotesk", system-ui, sans-serif; --text: "Inter", system-ui, sans-serif;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --bg: #0b0f14; --fg: #e6edf3; --muted: #8b949e; --line: #262d36; --surface: #141a21;
  --accent: #f0646b; --pill: #e6edf3; --pill-fg: #0b0f14; color-scheme: dark } }
:root[data-theme="dark"] {
  --bg: #0b0f14; --fg: #e6edf3; --muted: #8b949e; --line: #262d36; --surface: #141a21;
  --accent: #f0646b; --pill: #e6edf3; --pill-fg: #0b0f14; color-scheme: dark }
body { background: var(--bg); color: var(--fg); font-family: var(--text); line-height: 1.5; }
main { max-width: 1180px; margin: 0 auto; padding-block: 28px 110px;
  padding-left: max(16px, env(safe-area-inset-left, 0px)); padding-right: max(16px, env(safe-area-inset-right, 0px)); }
.eyebrow { font: 600 12px/1 var(--text); letter-spacing: .08em; text-transform: uppercase; color: var(--accent); }
h1 { font: 700 clamp(26px, 4vw, 36px)/1.15 var(--display); margin: 8px 0 6px; text-wrap: balance; }
.summary { max-width: 68ch; color: var(--muted); margin: 0 0 22px; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 22px 18px; }
figure { margin: 0; display: grid; gap: 8px; min-width: 0; }
figure img { width: 100%; max-width: 480px; aspect-ratio: 4 / 3; image-rendering: pixelated;
  border-radius: 6px; border: 1px solid var(--line); background: #000; }
figcaption { font-size: 13px; color: var(--muted); }
figcaption b { color: var(--fg); font-weight: 600; font-variant-numeric: tabular-nums; margin-right: 6px; }
.switcher { position: fixed; left: 50%; transform: translateX(-50%);
  bottom: calc(16px + env(safe-area-inset-bottom, 0px)); display: flex; align-items: center; gap: 4px;
  background: var(--pill); color: var(--pill-fg); border-radius: 999px; padding: 6px;
  box-shadow: 0 6px 24px rgb(0 0 0 / .25); max-width: calc(100vw - 32px); }
.switcher button { all: unset; cursor: pointer; width: 36px; height: 36px; border-radius: 50%;
  display: grid; place-items: center; font-size: 18px; }
.switcher button:hover { background: rgb(127 127 127 / .25); }
.switcher button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.switcher span { font: 600 14px/1 var(--text); padding: 0 10px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
<main>
  <div class="eyebrow">Prototipo #81 · da buttare dopo la scelta</div>
  <h1 id="name"></h1>
  <p class="summary" id="summary"></p>
  <div class="grid" id="grid"></div>
</main>
<nav class="switcher" aria-label="Variante">
  <button id="prev" aria-label="Variante precedente">←</button>
  <span id="label"></span>
  <button id="next" aria-label="Variante successiva">→</button>
</nav>
<script>
const VARIANTS = __DATA__;
const keys = VARIANTS.map(v => v.key);
function current() { const k = location.hash.slice(1); return keys.includes(k) ? k : "a"; }
function show() {
  const v = VARIANTS[keys.indexOf(current())];
  document.getElementById("name").textContent = v.name;
  document.getElementById("summary").textContent = v.summary;
  document.getElementById("label").textContent = v.name;
  const grid = document.getElementById("grid");
  grid.replaceChildren(...v.screens.map(([caption, data], i) => {
    const f = document.createElement("figure");
    const img = new Image(); img.src = "data:image/png;base64," + data; img.alt = caption;
    const c = document.createElement("figcaption");
    const n = document.createElement("b"); n.textContent = String(i + 1).padStart(2, "0");
    c.append(n, caption); f.append(img, c); return f;
  }));
}
function go(step) { const i = keys.indexOf(current()); location.hash = keys[(i + step + keys.length) % keys.length]; }
document.getElementById("prev").onclick = () => go(-1);
document.getElementById("next").onclick = () => go(1);
addEventListener("keydown", e => {
  if (e.target.closest("input, textarea, [contenteditable]")) return;
  if (e.key === "ArrowLeft") go(-1); if (e.key === "ArrowRight") go(1);
});
addEventListener("hashchange", show);
show();
</script>
"""


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "build/prototype-screens-320")
    out.mkdir(parents=True, exist_ok=True)
    data = []
    for variant in VARIANTS:
        screens = []
        for spec in SPECS:
            image = variant.draw(spec)
            assert image.size == (W, H), (variant.key, spec.key, image.size)
            image.save(out / f"{variant.key}-{spec.key}.png")
            screens.append([spec.caption, png_data(image)])
        data.append({"key": variant.key, "name": variant.name, "summary": variant.summary, "screens": screens})
    import json

    (out / "index.html").write_text(PAGE.replace("__DATA__", json.dumps(data)), encoding="utf-8")
    print(f"{len(VARIANTS)} variants × {len(SPECS)} screens → {out}/index.html")


if __name__ == "__main__":
    main()
