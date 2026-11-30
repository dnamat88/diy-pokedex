"""The Preview: what the camera sees, live under Idle and No match (#68).

When a picture is asked for and which ones are drawn is Core's to decide, so
those rules are checked on Core: items in, Commands out, no threads. The app is
run only to check what needs its threads: the pace end to end, and a camera
that fails.

Pictures are code-generated gradients, never real photos.
"""

import json
from dataclasses import replace

import pytest
from PIL import Image

from pokedex import screens
from pokedex.config import CameraConfig, Config
from pokedex.core import AskPreview, Draw, PreviewPicture
from pokedex.device import Captured, Recognised, Render, ScanFailed, State, Tick, VoiceReady, step
from pokedex.dex import Dex
from pokedex.gestures import HoldProgress, Press
from pokedex.language import Language
from pokedex.recognition import Cause
from pokedex.screens import (
    Idle,
    NoMatchMessage,
    ScanFailureMessage,
    ScanInProgress,
    ScanStep,
    preview_from_yuv420,
    preview_size,
)
from tests.conftest import Golden
from tests.dex_fixtures import MOSSLING
from tests.fakes import FakePorts
from tests.harness import TIMING, boot_to_idle, press, running
from tests.test_core import draws, idle, scan
from tests.test_scan import CARD

MOSSLING_REPLY = json.dumps(
    {"species": "Mossling", "form": None, "confidence": 0.93, "dex_number": MOSSLING}
)


def picture() -> Image.Image:
    """A busy, bright picture the size of the glass: the worst case for reading text over it."""
    size = preview_size()
    across = Image.linear_gradient("L").rotate(90).resize(size)
    down = Image.linear_gradient("L").resize(size)
    return Image.merge("RGB", (across, down, Image.new("L", size, 230)))


def drawn(config: Config, draw: Draw) -> Image.Image:
    """``draw`` as the app shows it."""
    render = draw.render
    return screens.render(
        render.screen,
        render.language,
        render.overlay,
        render.voice_loading,
        preview=draw.picture,
        panel=config.display.size,
    )


def booted(config: Config, language: Language) -> Config:
    return replace(config, language=replace(config.language, boot=language))


# ---- Core: which pictures are drawn, and when one is asked for ----


@pytest.mark.parametrize("language", list(Language))
def test_idle_shows_what_the_camera_sees_under_the_reticle(
    config: Config, golden: Golden, language: Language
) -> None:
    config = booted(config, language)
    core = idle(config)
    assert core.handle(Tick(0.05)) == [AskPreview()]

    [draw] = core.handle(PreviewPicture(picture(), at=0.06))

    # The picture, with the reticle, "Point at a Pokémon", the bar and the footer
    # still readable over it.
    golden(drawn(config, draw), f"idle_preview-{language}")


def test_a_redraw_under_the_preview_keeps_the_last_picture(config: Config, golden: Golden) -> None:
    core = idle(config, voice_ready=False)  # Idle, "…" in the chip
    core.handle(Tick(0.05))
    given = picture()
    core.handle(PreviewPicture(given, at=0.06))

    # The Voice is ready: Idle is drawn again without "…", over the same picture,
    # not over the plain background until the next one.
    [draw] = core.handle(VoiceReady(Language.EN))
    assert draw.picture is given
    golden(drawn(config, draw), "idle_preview-en")


@pytest.mark.parametrize("language", list(Language))
def test_no_match_shows_over_what_the_camera_sees(
    config: Config, golden: Golden, language: Language
) -> None:
    config = booted(config, language)
    core = idle(config)
    core.handle(Recognised(scan(core, at=0.0), None))

    assert core.handle(Tick(0.05)) == [AskPreview()]  # the child can aim again at once
    [draw] = core.handle(PreviewPicture(picture(), at=0.06))

    # The picture, an amber reticle and "No Pokémon found" on a dark band,
    # with "Press to try again" in the footer.
    golden(drawn(config, draw), f"no_match_preview-{language}")


def test_a_picture_asked_for_before_a_scan_is_not_drawn_under_its_no_match(
    config: Config,
) -> None:
    core = idle(config)
    assert core.handle(Tick(0.05)) == [AskPreview()]  # a slow camera: still on its way
    core.handle(Recognised(scan(core, at=0.1), None))

    # Taken before the Scan: stale, so dropped. The next is asked for once a period
    # has passed since the last ask.
    assert core.handle(PreviewPicture(picture(), at=0.12)) == []
    assert core.handle(Tick(0.2)) == [AskPreview()]


def test_pictures_are_asked_for_no_faster_than_preview_fps(config: Config) -> None:
    core = idle(replace(config, camera=CameraConfig(preview_fps=4)))  # a period of 0.25 s
    assert core.handle(Tick(1.0)) == [AskPreview()]
    # Right after a picture, only if a period has passed: not yet.
    assert AskPreview() not in core.handle(PreviewPicture(picture(), at=1.1))
    assert core.handle(Tick(1.125)) == []
    assert core.handle(Tick(1.25)) == [AskPreview()]


def test_one_picture_at_most_is_on_its_way_and_the_next_is_asked_for_as_it_arrives(
    config: Config,
) -> None:
    core = idle(config)
    assert core.handle(Tick(1.0)) == [AskPreview()]
    assert core.handle(Tick(2.0)) == []  # a slow camera: the first is still on its way

    # It arrives: drawn, and the next is asked for at once, without waiting for a Tick.
    [draw, ask] = core.handle(PreviewPicture(picture(), at=2.01))
    assert draw.render.screen == Idle()
    assert ask == AskPreview()


def test_a_picture_that_arrives_once_a_scan_started_is_not_drawn(config: Config, dex: Dex) -> None:
    core = idle(config)
    core.handle(Tick(0.05))
    scan_id = scan(core, at=0.1)  # "Hold still…" is on screen

    assert core.handle(PreviewPicture(picture(), at=0.11)) == []  # too late

    entries = {lang: dex.entry(MOSSLING, None, lang) for lang in Language}
    core.handle(Captured(scan_id))
    [card] = draws(core.handle(Recognised(scan_id, entries)))
    assert not card.preview
    # The Card stays a minute: the Preview is not asked for under it.
    for second in range(1, 61):
        assert AskPreview() not in core.handle(Tick(float(second)))


def test_a_screen_without_the_preview_forgets_the_last_picture(config: Config) -> None:
    core = idle(config)
    core.handle(Tick(0.05))
    core.handle(PreviewPicture(picture(), at=0.06))
    core.handle(ScanFailed(scan(core, at=0.1), Cause.CAMERA))

    # Back to Idle: drawn plain until a new picture comes, not over one from before.
    [draw, _] = core.handle(Tick(10.1))
    assert draw == Draw(Render(Idle(), Language.EN, preview=True), None)


def test_preview_fps_0_turns_the_preview_off(config: Config) -> None:
    core = idle(replace(config, camera=CameraConfig(preview_fps=0)))
    assert not core.preview_on
    for tick in range(1, 21):
        assert core.handle(Tick(tick * 0.05)) == []


# ---- the app: the pace end to end, and a failing camera ----


def test_pictures_come_no_faster_than_preview_fps(
    config: Config, fakes: FakePorts, dex: Dex
) -> None:
    # Two Ticks per Preview period, in steps a float adds up exactly (0.05 + 0.05 may not
    # reach 0.1 and would make the app wait one Tick more).
    config = replace(
        config,
        timing=replace(config.timing, tick_s=0.125),
        camera=replace(config.camera, preview_fps=4),
    )
    for _ in range(100):
        fakes.camera.give_preview(picture())
    periods = 12
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        for asked in range(1, periods + 1):
            # One period at a time, waiting for the app: advance() returns once a Tick is
            # queued, not handled, and Ticks queued back to back count as one.
            fakes.clock.advance(config.timing.tick_s)  # a period has passed: it asks
            fakes.camera.wait_for_previews(asked)  # it keeps going
            fakes.clock.advance(config.timing.tick_s)  # half a period: too early
        # Not on every Tick nor right after every picture: with the Clock still, no more.
        fakes.camera.watch_previews_stay_at(periods)


def test_a_camera_that_fails_a_preview_leaves_idle_plain_and_scans_still_work(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    fakes.vision.replies.append(MOSSLING_REPLY)
    with running(config, fakes, dex):
        boot_to_idle(fakes)
        fakes.clock.advance(config.timing.tick_s)
        fakes.camera.wait_for_previews(1)
        fakes.camera.give_preview(RuntimeError("no lores stream"))
        for _ in range(20):
            fakes.clock.advance(config.timing.tick_s)

        press(fakes)
        golden(fakes.display.wait_for(CARD + 1)[CARD], "card-en")
    assert fakes.camera.previews == 1


# ---- Device: when the Preview shows ----


def on(screen: object, **changes: object) -> State:
    state = State(
        Idle(),
        Language.EN,
        now=1000.0,
        timing=TIMING,
        scan_id=1,
    )
    return replace(state, screen=screen, **changes)


def test_the_preview_shows_under_idle_with_no_overlay() -> None:
    state = on(ScanFailureMessage(Cause.CAMERA), message_until=1010.0)

    state, [render] = step(state, Tick(1010.0))  # the message gives way to Idle
    assert render == Render(Idle(), Language.EN, preview=True)

    _, [render] = step(state, HoldProgress(1.2, 0.1))  # the Hold overlay covers it
    assert not render.preview


def test_the_preview_shows_under_no_match_so_the_child_can_aim_again() -> None:
    _, [render] = step(on(ScanInProgress(ScanStep.RECOGNITION)), Recognised(1, None))
    assert render == Render(NoMatchMessage(), Language.EN, preview=True)


def test_the_preview_does_not_show_during_a_scan_or_a_scan_failure() -> None:
    _, [render, _] = step(on(Idle()), Press())  # and StartScan
    assert render.screen == ScanInProgress(ScanStep.CAPTURE)
    assert not render.preview

    _, [render] = step(on(ScanInProgress(ScanStep.CAPTURE)), ScanFailed(1, Cause.CAMERA))
    assert render.screen == ScanFailureMessage(Cause.CAMERA)
    assert not render.preview


# ---- the picture from the camera's YUV420 stream ----


def yuv420(image: Image.Image) -> bytes:
    """``image`` as the camera's lores stream gives it: Y, then U and V at half size."""
    y, u, v = image.convert("YCbCr").split()
    half = (image.width // 2, image.height // 2)
    return y.tobytes() + u.resize(half).tobytes() + v.resize(half).tobytes()


def test_a_yuv420_picture_becomes_its_centre_in_the_shape_asked_for_in_rgb() -> None:
    # 320×240, red in the top and bottom 40 rows, green in the middle 160.
    source = Image.new("RGB", (320, 240), (220, 30, 30))
    source.paste((30, 200, 60), (0, 40, 320, 200))

    shown = preview_from_yuv420(yuv420(source), 320, 240, (160, 80))  # wider than 4:3

    assert shown.size == (160, 80) and shown.mode == "RGB"
    for y in (3, 40, 76):  # the red top and bottom are cropped away
        pixel = shown.getpixel((80, y))
        assert all(abs(a - b) <= 6 for a, b in zip(pixel, (30, 200, 60), strict=True))


def test_a_yuv420_picture_narrower_than_asked_for_loses_its_sides() -> None:
    # 320×240, red in the left and right 40 columns, green in the middle 240.
    source = Image.new("RGB", (320, 240), (220, 30, 30))
    source.paste((30, 200, 60), (40, 0, 280, 240))

    shown = preview_from_yuv420(yuv420(source), 320, 240, (120, 120))  # square

    assert shown.size == (120, 120)
    for x in (3, 60, 116):
        pixel = shown.getpixel((x, 60))
        assert all(abs(a - b) <= 6 for a, b in zip(pixel, (30, 200, 60), strict=True))


def test_a_yuv420_picture_of_the_wrong_length_is_refused() -> None:
    with pytest.raises(ValueError, match="320×240"):
        preview_from_yuv420(bytes(100), 320, 240, (304, 170))
