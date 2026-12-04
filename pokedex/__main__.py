"""Commands: ``python -m pokedex run | selftest | prefetch | setup``.

``run`` is what the service starts. Before the first screen ("Starting up")
is on the panel it imports only the standard library, Pillow and the display
driver; the camera, the Voice and everything else load after, in the
background. Any error that reaches here is logged and the process exits with
code 1; systemd restarts the service. Logs go to standard error, which
systemd sends to the journal.

``setup`` is what ``./setup.sh`` hands off to; it runs before ``config.toml``
exists, so it does not load it here.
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
from pokedex.language import Language
from pokedex.ports import Display, Ports

log = logging.getLogger("pokedex")

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config.toml"
EXAMPLE_CONFIG = ROOT / "config.example.toml"
# Set by setup.sh: the phases it ran and their seconds, e.g. "Prerequisites=2.1 Python=40".
BOOTSTRAP_ENV = "POKEDEX_BOOTSTRAP"


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "setup":
        # Setup prints its own ✔/✘ lines; adapter warnings would only repeat them.
        logging.basicConfig(level=logging.ERROR, format="%(levelname)s %(name)s: %(message)s")
        return setup(args)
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
    display.show(
        screens.render(
            screens.StartingUp(),
            config.language.boot,
            voice_loading=True,
            panel=config.display.size,
        )
    )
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


def setup(args: argparse.Namespace) -> int:
    import getpass
    from datetime import UTC, datetime

    from pokedex import setup as setup_module
    from pokedex.adapters.clock import MonotonicClock
    from pokedex.adapters.download import HttpDownloader
    from pokedex.adapters.pokeapi import HttpPokeAPI
    from pokedex.adapters.system import SubprocessSystem
    from pokedex.adapters.vision import HttpVision, embedder_for

    options = setup_module.Options(
        accept_terms=args.accept_terms,
        preset=args.preset,
        language=Language(args.language) if args.language else None,
        reconfigure=args.reconfigure,
        interactive=not args.non_interactive and sys.stdin.isatty(),
        uninstall=args.uninstall,
        bootstrap=bootstrap_phases(os.environ.get(BOOTSTRAP_ENV, "")),
    )
    return setup_module.setup(
        options,
        setup_module.Paths(config=args.config, example=EXAMPLE_CONFIG),
        system=SubprocessSystem(),
        vision_for=HttpVision,
        embedder_for=embedder_for,
        downloader=HttpDownloader(),
        pokeapi=HttpPokeAPI(),
        clock=MonotonicClock(),
        terminal=setup_module.Terminal(ask=input, ask_secret=getpass.getpass, out=sys.stdout),
        env=os.environ,
        started_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )


def bootstrap_phases(text: str) -> tuple[tuple[str, float], ...]:
    """``"Prerequisites=2.1 Python=40"`` → ``(("Prerequisites", 2.1), ("Python", 40.0))``."""
    phases = []
    for item in text.split():
        name, _, seconds = item.partition("=")
        try:
            phases.append((name, float(seconds)))
        except ValueError:
            continue  # a malformed item only loses a summary line
    return tuple(phases)


def real_ports(config: Config, display: Display) -> Ports:
    """Every real adapter. Building them is cheap: each imports its library when first used."""
    from pokedex.adapters.button import GpioButton
    from pokedex.adapters.camera import PiCamera
    from pokedex.adapters.clock import MonotonicClock
    from pokedex.adapters.pokeapi import HttpPokeAPI
    from pokedex.adapters.power import SystemdPower
    from pokedex.adapters.speaker import AplaySpeaker
    from pokedex.adapters.synth import VOICES_DIR, PiperSynth
    from pokedex.adapters.vision import embedder_from_config, vision_from_config

    clock = MonotonicClock()
    return Ports(
        camera=PiCamera(screens.preview_size(config.display.size)),
        display=display,
        button=GpioButton(config.button, clock),
        speaker=AplaySpeaker(config.audio.device),
        synth=PiperSynth(config.paths.data_dir / VOICES_DIR),
        vision=vision_from_config(config.recognition, os.environ),
        embedder=embedder_from_config(config.recognition, os.environ),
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
    setup_parser = commands.add_parser("setup", help="what ./setup.sh runs after the bootstrap")
    setup_parser.add_argument(
        "--accept-terms", action="store_true", help="accept the disclaimer and API terms"
    )
    setup_parser.add_argument("--preset", help="how Scans are recognised: free or paid")
    setup_parser.add_argument(
        "--language",
        choices=[str(language) for language in Language],
        help="the Active Language at boot",
    )
    setup_parser.add_argument(
        "--reconfigure", action="store_true", help="change the preset, credentials or Language"
    )
    setup_parser.add_argument(
        "--non-interactive",
        action="store_true",
        help="ask nothing: answers from flags, credentials from the environment",
    )
    setup_parser.add_argument(
        "--uninstall",
        action="store_true",
        help="remove the service, polkit rule, env file and (if you agree) the data directory",
    )
    return parser


if __name__ == "__main__":
    sys.exit(main())
