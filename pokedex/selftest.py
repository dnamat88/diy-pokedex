"""Self-test: checks the real hardware directly, bypassing Device.

Startup time, a test screen, one Capture, one sentence per Voice and the
button, each reported ✔ or ✘. Interactive (over SSH) it asks what you see
and reports 20 s of Gestures, each with how long its push lasted; setup runs
it with ``--non-interactive``.

The display and the button pin can have only one user: stop the service first
(``sudo systemctl stop pokedex``), or those checks fail as busy.
"""

import io
import queue
from collections.abc import Callable
from dataclasses import dataclass
from typing import TextIO

from PIL import Image, ImageDraw

from pokedex.config import Config
from pokedex.gestures import GestureDetector, Hold, LongHold, Press
from pokedex.language import Language
from pokedex.ports import ButtonEdge, Ports

STARTUP_BUDGET_S = 5.0
GESTURE_WINDOW_S = 20.0

# Invented sentences, one per Language.
SENTENCES = {
    Language.EN: "This is the Pokédex self-test. Can you hear me?",
    Language.FR: "Ceci est l'autotest du Pokédex. Vous m'entendez ?",
    Language.IT: "Questo è l'autotest del Pokédex. Mi senti?",
}

TEST_BARS = ("#ff0000", "#00ff00", "#0000ff", "#ffffff")


class CheckFailed(Exception):
    """A check ran but its result is wrong; the message says how."""


@dataclass(frozen=True)
class Result:
    name: str
    ok: bool
    detail: str


def selftest(
    config: Config,
    ports: Ports,
    *,
    startup_time: Callable[[], float],
    interactive: bool,
    out: TextIO,
    ask: Callable[[str], str] = input,
    gesture_window_s: float = GESTURE_WINDOW_S,
) -> list[Result]:
    """Run every check in order, printing each result as it comes; return them all.

    ``startup_time`` measures ``run`` to its first screen; it goes first, while
    this process has not yet claimed the display.
    """
    results: list[Result] = []

    def check(name: str, run: Callable[[], str]) -> None:
        try:
            result = Result(name, True, run())
        except CheckFailed as e:
            result = Result(name, False, str(e))
        except Exception as e:
            result = Result(name, False, f"{type(e).__name__}: {e}")
        results.append(result)
        out.write(f"{'✔' if result.ok else '✘'} {name}: {result.detail}\n")
        out.flush()

    def startup() -> str:
        seconds = startup_time()
        if seconds > STARTUP_BUDGET_S:
            raise CheckFailed(f"{seconds:.2f} s, over the {STARTUP_BUDGET_S:g} s budget")
        return f"{seconds:.2f} s (budget {STARTUP_BUDGET_S:g} s)"

    def screen() -> str:
        ports.display.show(pattern_screen(config.display.size))
        if not interactive:
            return "test pattern shown (not checked by eye)"
        answer = ask("Do you see red, green, blue and white bars, with TOP at the top? [y/n] ")
        if not answer.strip().lower().startswith("y"):
            raise CheckFailed("not seen as expected: check wiring, rotation and invert")
        return "test pattern seen"

    def camera() -> str:
        ports.camera.start()
        frame = ports.camera.capture()
        with Image.open(io.BytesIO(frame)) as image:
            if image.format != "JPEG":
                raise CheckFailed(f"the Frame is {image.format}, not JPEG")
            width, height = image.size
        picture = ports.camera.preview()
        return (
            f"one {width}×{height} Frame, {len(frame) // 1024} KB; "
            f"a {picture.width}×{picture.height} Preview picture"
        )

    def voice(language: Language) -> Callable[[], str]:
        def run() -> str:
            settings = config.language.voices[language]
            clock = ports.clock
            started = clock.now()
            ports.synth.load(settings.model, settings.speaker)
            loaded_s = clock.now() - started
            audio_s = 0.0
            for chunk in ports.synth.synthesize(SENTENCES[language]):
                ports.speaker.play(chunk)
                audio_s += len(chunk.pcm) / 2 / chunk.sample_rate
            if not audio_s:
                raise CheckFailed(f"{settings.model}: no audio")
            return f"{settings.model}: loaded in {loaded_s:.1f} s, {audio_s:.1f} s of audio"

        return run

    def button() -> str:
        edges: queue.Queue[ButtonEdge] = queue.Queue()
        ports.button.listen(edges.put)
        if not interactive:
            return f"listening on GPIO {config.button.gpio_pin} (not pushed: non-interactive)"
        out.write(f"Use the button now, for {gesture_window_s:g} s: press, hold, long hold.\n")
        out.flush()
        seen = report_gestures(config, ports, edges, gesture_window_s, out)
        if not seen:
            raise CheckFailed(f"no push seen in {gesture_window_s:g} s")
        return ", ".join(seen)

    check("Startup", startup)
    check("Screen", screen)
    check("Camera", camera)
    for language in Language:
        check(f"Voice {language}", voice(language))
    check("Button", button)
    passed = sum(r.ok for r in results)
    out.write(f"Self-test: {passed}/{len(results)} ✔\n")
    return results


def report_gestures(
    config: Config, ports: Ports, edges: "queue.Queue[ButtonEdge]", window_s: float, out: TextIO
) -> list[str]:
    """Print every Gesture made within ``window_s`` with how long its push lasted
    (until the release, or until the Long hold was reached); return their names."""
    detector = GestureDetector(
        hold_s=config.gestures.hold_s, long_hold_s=config.gestures.long_hold_s
    )
    clock = ports.clock
    end = clock.now() + window_s
    seen: list[str] = []
    while (now := clock.now()) < end:
        try:
            edge = edges.get(timeout=0.05)
        except queue.Empty:
            down_at = detector.down_at
            detector, gestures = detector.tick(now)
            at = now
        else:
            down_at = detector.down_at
            detector, gestures = detector.edge(edge)
            at = edge.at
        for gesture in gestures:
            if isinstance(gesture, Press | Hold | LongHold) and down_at is not None:
                name = type(gesture).__name__
                seen.append(name)
                out.write(f"  {name} ({at - down_at:.1f} s)\n")
                out.flush()
    return seen


def pattern_screen(panel: tuple[int, int]) -> Image.Image:
    """Four colour bars and "TOP" at the top, filling the panel: wrong colours mean
    ``invert``, "TOP" anywhere else means ``rotation``."""
    width, height = panel
    image = Image.new("RGB", panel, "black")
    draw = ImageDraw.Draw(image)
    bar = width // len(TEST_BARS)
    for i, colour in enumerate(TEST_BARS):
        draw.rectangle([(i * bar, 40), ((i + 1) * bar - 1, height - 1)], fill=colour)
    draw.text((width // 2, 20), "TOP", fill="white", anchor="mm", font_size=28)
    return image
