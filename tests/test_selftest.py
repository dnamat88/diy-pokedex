"""Self-test on fakes: each check reports ✔ or ✘, and a failure never stops the rest."""

import io
from collections.abc import Callable
from dataclasses import replace

import pytest
from PIL import Image

from pokedex.config import Config
from pokedex.ports import ButtonEdge, Ports
from pokedex.selftest import GESTURE_WINDOW_S, STARTUP_BUDGET_S, Result, pattern_screen, selftest
from tests.fakes import FakePorts

CHECKS = ["Startup", "Screen", "Camera", "Voice en", "Voice fr", "Voice it", "Button"]


class SteppingClock:
    """Each ``now()`` is 0.1 s after the last, so timed loops end on their own."""

    def __init__(self) -> None:
        self._now = 0.0

    def now(self) -> float:
        self._now += 0.1
        return self._now

    def sleep(self, seconds: float) -> None:
        self._now += seconds


class ScriptedButton:
    """Pushes the given edges as soon as someone listens."""

    def __init__(self, edges: list[tuple[bool, float]]) -> None:
        self._edges = edges

    def listen(self, on_edge: Callable[[ButtonEdge], None]) -> None:
        for pressed, at in self._edges:
            on_edge(ButtonEdge(pressed, at))


@pytest.fixture
def ports(fakes: FakePorts) -> Ports:
    fakes.camera.report_ready()  # the fake camera starts at once
    fakes.camera.give_preview(Image.new("RGB", (240, 240), "#4a7bd0"))  # and has a picture
    fakes.synth.loading.open()  # and Voices load at once
    return replace(fakes.ports(), clock=SteppingClock())


def run(
    config: Config, ports: Ports, *, interactive: bool = False, startup_s: float = 1.5, **kw
) -> tuple[list[Result], str]:
    out = io.StringIO()
    results = selftest(
        config,
        ports,
        startup_time=lambda: startup_s,
        interactive=interactive,
        out=out,
        gesture_window_s=1.0,
        **kw,
    )
    return results, out.getvalue()


def test_every_check_passes_on_working_hardware(
    config: Config, ports: Ports, fakes: FakePorts
) -> None:
    results, out = run(config, ports)
    assert [r.name for r in results] == CHECKS
    assert all(r.ok for r in results), out
    assert out.splitlines()[-1] == f"Self-test: {len(CHECKS)}/{len(CHECKS)} ✔"
    assert "1.50 s (budget 5 s)" in out


def test_it_shows_the_pattern_and_speaks_one_sentence_per_voice(
    config: Config, ports: Ports, fakes: FakePorts
) -> None:
    run(config, ports)
    assert fakes.display.shown[0].tobytes() == pattern_screen(config.display.size).tobytes()
    assert [model for model, _ in fakes.synth.loads] == [
        config.language.voices[lang].model for lang in config.language.voices
    ]
    assert "Questo è l'autotest del Pokédex" in fakes.speaker.played


def test_a_slow_startup_fails_its_check(config: Config, ports: Ports) -> None:
    results, out = run(config, ports, startup_s=STARTUP_BUDGET_S + 1)
    assert not results[0].ok
    assert "✘ Startup: 6.00 s, over the 5 s budget" in out


def test_a_broken_camera_fails_only_its_check(
    config: Config, ports: Ports, fakes: FakePorts
) -> None:
    fakes.camera.broken = OSError("invented: no camera found")
    results, out = run(config, ports)
    failed = [r.name for r in results if not r.ok]
    assert failed == ["Camera"]
    assert "✘ Camera: OSError: invented: no camera found" in out
    assert out.splitlines()[-1] == f"Self-test: {len(CHECKS) - 1}/{len(CHECKS)} ✔"


def test_interactive_asks_about_the_screen(config: Config, ports: Ports) -> None:
    results, _ = run(config, ports, interactive=True, ask=lambda question: "n")
    screen = next(r for r in results if r.name == "Screen")
    assert not screen.ok and "rotation and invert" in screen.detail


def test_interactive_reports_the_gestures_made(config: Config, ports: Ports) -> None:
    push = ScriptedButton([(True, 0.0), (False, 0.2)])  # a short push: a Press
    results, out = run(
        config, replace(ports, button=push), interactive=True, ask=lambda question: "y"
    )
    button = next(r for r in results if r.name == "Button")
    assert button.ok and button.detail == "Press"
    assert "  Press (0.2 s)\n" in out


def test_interactive_shows_how_long_each_push_lasted(config: Config, ports: Ports) -> None:
    # Hold from 1 s, Long hold from 4 s (config.example.toml); a bounce does not restart it.
    edges = [(True, 0.0), (False, 0.2), (True, 1.0), (True, 1.01), (False, 3.7)]
    edges += [(True, 5.0), (False, 9.5)]
    push = ScriptedButton(edges)
    results, out = run(
        config, replace(ports, button=push), interactive=True, ask=lambda question: "y"
    )
    button = next(r for r in results if r.name == "Button")
    assert button.detail == "Press, Hold, LongHold"
    assert "  Press (0.2 s)\n  Hold (2.7 s)\n  LongHold (4.5 s)\n" in out


def test_the_button_check_listens_for_20_s() -> None:
    assert GESTURE_WINDOW_S == 20.0


def test_interactive_with_no_push_fails_the_button_check(config: Config, ports: Ports) -> None:
    results, _ = run(
        config, replace(ports, button=ScriptedButton([])), interactive=True, ask=lambda q: "y"
    )
    assert not results[-1].ok and "no push seen" in results[-1].detail
