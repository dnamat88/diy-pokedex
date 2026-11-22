"""Commands: ``python -m pokedex run | selftest | prefetch``.

``run`` is what the service starts. Before the first screen ("Starting up")
is on the panel it imports only the standard library, Pillow and the display
driver; the camera, the Voice and everything else load after, in the
background. Any error that reaches here is logged and the process exits with
code 1; systemd restarts the service. Logs go to standard error, which
systemd sends to the journal.
"""

import argparse
import logging
import os
import sys
from pathlib import Path

from pokedex import config as config_module
from pokedex import screens
from pokedex.adapters.display import St7789Display
from pokedex.config import Config
from pokedex.ports import Display, Ports

log = logging.getLogger("pokedex")

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config.toml"


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        config = config_module.load(args.config)
        match args.command:
            case "run":
                return run(config, first_screen_only=args.first_screen_only)
            case "selftest":
                return selftest(config, args.config, interactive=not args.non_interactive)
            case "prefetch":
                return prefetch(config)
    except Exception:
        log.exception("%s stopped", args.command)
        return 1
    raise AssertionError(f"unknown command {args.command}")  # argparse prevents it


def run(config: Config, *, first_screen_only: bool = False) -> int:
    """Draw Starting up at once, then wire the real adapters and run the app forever."""
    display = St7789Display(config.display)
    display.show(screens.render(screens.StartingUp(), config.language.boot, voice_loading=True))
    elapsed = since_process_start()
    shown = f"{elapsed:.2f} s" if elapsed is not None else "?"
    log.info("first screen %s after process start", shown)
    if first_screen_only:  # how selftest measures startup
        print(f"{elapsed:.3f}" if elapsed is not None else "nan")
        return 0

    from pokedex.app import App
    from pokedex.dex import Dex

    App(config, real_ports(config, display), Dex(config.paths.data_dir)).run()
    return 0


def selftest(config: Config, config_path: Path, *, interactive: bool) -> int:
    import subprocess

    from pokedex import selftest as selftest_module

    def startup_time() -> float:
        done = subprocess.run(
            [sys.executable, "-m", "pokedex", "--config", str(config_path), "run"]
            + ["--first-screen-only"],
            cwd=Path(__file__).resolve().parent.parent,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if done.returncode != 0:
            last = (done.stderr.strip().splitlines() or ["no output"])[-1]
            raise selftest_module.CheckFailed(f"run failed: {last}")
        return float(done.stdout.split()[-1])

    results = selftest_module.selftest(
        config,
        real_ports(config, St7789Display(config.display)),
        startup_time=startup_time,
        interactive=interactive,
        out=sys.stdout,
    )
    return 0 if all(r.ok for r in results) else 1


def prefetch(config: Config) -> int:
    from pokedex.adapters.clock import MonotonicClock
    from pokedex.adapters.pokeapi import HttpPokeAPI
    from pokedex.prefetch import ProgressBar
    from pokedex.prefetch import prefetch as fill_dex

    fill_dex(HttpPokeAPI(), config.paths.data_dir, MonotonicClock(), on_progress=ProgressBar())
    return 0


def real_ports(config: Config, display: Display) -> Ports:
    """Every real adapter. Building them is cheap: each imports its library when first used."""
    from pokedex.adapters.button import GpioButton
    from pokedex.adapters.camera import PiCamera
    from pokedex.adapters.clock import MonotonicClock
    from pokedex.adapters.pokeapi import HttpPokeAPI
    from pokedex.adapters.power import SystemdPower
    from pokedex.adapters.speaker import AplaySpeaker
    from pokedex.adapters.synth import VOICES_DIR, PiperSynth
    from pokedex.adapters.vision import vision_from_config

    clock = MonotonicClock()
    return Ports(
        camera=PiCamera(),
        display=display,
        button=GpioButton(config.button, clock),
        speaker=AplaySpeaker(config.audio.device),
        synth=PiperSynth(config.paths.data_dir / VOICES_DIR),
        vision=vision_from_config(config.recognition, os.environ),
        pokeapi=HttpPokeAPI(),
        clock=clock,
        power=SystemdPower(),
    )


def since_process_start(stat: str | None = None, uptime: str | None = None) -> float | None:
    """Seconds since this process started, from Linux's ``/proc``; None elsewhere.

    ``/proc/self/stat`` field 22 is the start time in clock ticks since boot;
    ``/proc/uptime`` starts with the seconds since boot.
    """
    try:
        stat = stat if stat is not None else Path("/proc/self/stat").read_text()
        uptime = uptime if uptime is not None else Path("/proc/uptime").read_text()
        started_ticks = int(stat.rpartition(")")[2].split()[19])  # fields after "(name)" start at 3
        return float(uptime.split()[0]) - started_ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m pokedex")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="config.toml to use")
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="run the Pokédex (what the service starts)")
    run_parser.add_argument("--first-screen-only", action="store_true", help=argparse.SUPPRESS)
    test_parser = commands.add_parser("selftest", help="check the hardware, ✔/✘ per check")
    test_parser.add_argument(
        "--non-interactive", action="store_true", help="ask nothing (setup runs it this way)"
    )
    commands.add_parser("prefetch", help="fill the Dex from PokeAPI (resumes if interrupted)")
    return parser


if __name__ == "__main__":
    sys.exit(main())
