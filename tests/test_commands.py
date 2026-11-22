"""The commands in ``python -m pokedex``: run, selftest, prefetch."""

import logging
import subprocess
import sys
from pathlib import Path

import pytest

from pokedex import __main__ as commands
from pokedex import screens
from pokedex.config import Config
from pokedex.ports import Ports
from tests.conftest import ROOT
from tests.dex_fixtures import seed_dex
from tests.fakes import FakePorts

# Everything heavy or Pi-only; none may be imported before the first screen.
HEAVY = [
    "gpiod",
    "gpiodevice",
    "gpiozero",
    "lgpio",
    "numpy",
    "onnxruntime",
    "picamera2",
    "piper",
    "spidev",
    "st7789",
]


def test_the_entry_point_and_every_adapter_import_nothing_heavy() -> None:
    modules = ["pokedex.__main__"] + [
        f"pokedex.adapters.{name}"
        for name in ("button", "camera", "clock", "display", "pokeapi", "power", "speaker")
        + ("synth", "vision")
    ]
    script = (
        "import importlib, sys\n"
        f"for m in {modules!r}: importlib.import_module(m)\n"
        f"print(sorted(m for m in {HEAVY!r} if m in sys.modules))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "[]"


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch, config: Config, fakes: FakePorts) -> list[str]:
    """``run`` on fakes: the display and ``real_ports`` are replaced; returns what happened."""
    happened: list[str] = []

    def real_ports(config: Config, display: object) -> Ports:
        happened.append(f"ports built after {len(fakes.display.shown)} screen(s)")
        return fakes.ports()

    monkeypatch.setattr(commands, "St7789Display", lambda display_config: fakes.display)
    monkeypatch.setattr(commands, "real_ports", real_ports)
    seed_dex(config.paths.data_dir)
    return happened


def starting_up(config: Config) -> bytes:
    image = screens.render(screens.StartingUp(), config.language.boot, voice_loading=True)
    return image.tobytes()


def test_run_draws_starting_up_before_building_the_adapters(
    config: Config, fakes: FakePorts, wired: list[str]
) -> None:
    fakes.camera.start = _crash  # type: ignore[method-assign]  # so run() returns
    with pytest.raises(RuntimeError):
        commands.run(config)
    assert wired == ["ports built after 1 screen(s)"]
    assert fakes.display.shown[0].tobytes() == starting_up(config)


def test_first_screen_only_prints_the_startup_time_and_builds_nothing(
    config: Config, fakes: FakePorts, wired: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert commands.run(config, first_screen_only=True) == 0
    assert wired == []
    assert len(fakes.display.shown) == 1
    assert float(capsys.readouterr().out) >= 0


def test_an_exception_in_the_main_loop_ends_run(
    config: Config, fakes: FakePorts, wired: list[str]
) -> None:
    fakes.camera.start = _crash  # type: ignore[method-assign]  # a worker crash reaches the loop
    with pytest.raises(RuntimeError, match="invented camera fault"):
        commands.run(config)


def test_main_logs_the_error_and_exits_with_code_1(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken_run(config: Config, *, first_screen_only: bool) -> int:
        raise RuntimeError("invented main loop fault")

    monkeypatch.setattr(commands, "run", broken_run)
    code = commands.main(["--config", str(ROOT / "config.example.toml"), "run"])
    assert code == 1
    (record,) = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert record.exc_info and "invented main loop fault" in str(record.exc_info[1])


def test_a_missing_dex_stops_run_with_code_1(
    monkeypatch: pytest.MonkeyPatch, config: Config, fakes: FakePorts, tmp_path: Path
) -> None:
    monkeypatch.setattr(commands, "St7789Display", lambda display_config: fakes.display)
    monkeypatch.setattr(commands, "real_ports", lambda config, display: fakes.ports())
    monkeypatch.setattr(commands.config_module, "load", lambda path: config)
    assert commands.main(["run"]) == 1  # no Dex in the data directory
    assert len(fakes.display.shown) == 1  # Starting up was still drawn


def test_a_bad_config_exits_with_code_1(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text("[language]\nboot = 'xx'\n")
    assert commands.main(["--config", str(tmp_path / "config.toml"), "run"]) == 1


def test_selftest_measures_startup_with_the_given_config_first(
    monkeypatch: pytest.MonkeyPatch, config: Config, fakes: FakePorts
) -> None:
    calls: list[list[str]] = []

    class Done:
        returncode = 0
        stdout = "INFO ... \n1.234\n"
        stderr = ""

    def fake_run(args: list[str], **kw: object) -> Done:
        calls.append(args)
        return Done()

    seen: list[float] = []

    def fake_selftest(config: Config, ports: Ports, *, startup_time, **kw: object) -> list:
        seen.append(startup_time())
        return []

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr("pokedex.selftest.selftest", fake_selftest)
    monkeypatch.setattr(commands, "real_ports", lambda config, display: fakes.ports())
    assert commands.selftest(config, Path("/invented/config.toml"), interactive=False) == 0
    assert calls[0][1:] == [
        "-m",
        "pokedex",
        "--config",
        "/invented/config.toml",
        "run",
        "--first-screen-only",
    ]
    assert seen == [1.234]


def _crash() -> None:
    raise RuntimeError("invented camera fault")


# --- since_process_start ------------------------------------------------------------

# /proc/self/stat for a process named with spaces and ")", started 1234 ticks after boot.
STAT = "4242 (py (x) y) S " + " ".join(["0"] * 18) + " 1234 0 0"


def test_since_process_start_reads_proc(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(commands.os, "sysconf", lambda name: 100)
    assert commands.since_process_start(STAT, "15.84 99.0\n") == pytest.approx(3.5)


def test_since_process_start_is_none_without_proc() -> None:
    assert commands.since_process_start("garbage", "15.0") is None


def test_since_process_start_on_this_machine_is_a_small_positive_number() -> None:
    elapsed = commands.since_process_start()
    if elapsed is None:
        pytest.skip("no /proc here")
    assert 0 <= elapsed < 24 * 3600
