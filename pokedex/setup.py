"""Setup: everything after the bash bootstrap (``./setup.sh``). ``python -m pokedex setup``.

``setup.sh`` checks the prerequisites, installs apt packages and the venv, then
hands off here. This module runs the phases in order, each printed ✔ or ✘ with
its time, and ends with a summary:

- **Interfaces**: SPI, camera and the I2S amplifier on, through
  ``raspi-config nonint`` and ``/boot/firmware/config.txt``. A change needs a
  reboot: setup says so and stops; it never reboots on its own.
- **Terms**: the IP disclaimer and "Your API account, your terms", accepted
  by typing ``yes`` (or ``--accept-terms``) and remembered.
- **Settings**: the preset (Free offered first, no default) and the boot
  Language, written to ``config.toml``.
- **Credentials**: the preset's secrets, checked with one real call carrying
  a generated solid-colour image, then saved to the env file (mode 600).

Every phase checks whether it is already done and skips it. ``config.toml``
and the env file are never overwritten, except by ``--reconfigure``.

Secrets go only to the env file: never to ``config.toml``, ``setup.log`` or
the terminal (any secret that reaches a message is masked). ``setup.log`` in
the data directory gets the phases, times and errors, and on failure its last
line names the phase and the command to retry.
"""

import io
import os
import re
import textwrap
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple, Protocol, TextIO
from urllib.parse import urlsplit

from PIL import Image

from pokedex import config as config_module
from pokedex.config import Config, VisionPreset
from pokedex.language import Language
from pokedex.ports import Clock, Vision, VisionError

ENV_FILE = Path("~/.config/pokedex/env").expanduser()
BOOT_CONFIG = Path("/boot/firmware/config.txt")
LOG_NAME = "setup.log"
TERMS_NAME = "terms-accepted"  # in the data directory
REBOOT_NAME = "reboot-pending"  # in the data directory: the boot id that still needs a reboot

# Exit codes of ``python -m pokedex setup`` (and so of ``./setup.sh``).
OK, FAILED, REBOOT_NEEDED = 0, 1, 2

# Bump when the terms text changes in substance: everyone is asked again.
TERMS_VERSION = "1"
TERMS = """\
Before you go on, read this and type yes to accept it.

1. Pokémon and Pokémon character names are trademarks of Nintendo. This project
   is not affiliated with or endorsed by Nintendo, Creatures Inc., GAME FREAK Inc.
   or The Pokémon Company. Names, Descriptions and Artwork are downloaded from
   PokeAPI onto this device for your private use; this project never ships them.
   You use it at your own risk.

2. Your API account, your terms. Each Scan sends one photo to an online AI service
   (Cloudflare or OpenAI) through an account that you hold. You confirm that you
   are an adult, that you accept that service's terms, and that as parent or
   guardian you consent to a child using this device under your supervision.
   This project promises no compliance with any service's terms.
"""

# One line each on cost, daily limit and data use, shown when choosing a preset.
PRESET_LINES = {
    "free": "Cloudflare Workers AI. No cost; 10,000 Neurons a day (about 2,000 Scans), "
    "reset at 00:00 UTC. Cloudflare does not train on your photos.",
    "paid": "OpenAI gpt-5-mini. Paid per Scan from prepaid credit (a fraction of a cent); "
    "no daily limit but your credit. OpenAI does not train on API photos.",
}
PRESET_ORDER = ("free", "paid")  # Free is offered first

LANGUAGE_NAMES = {Language.EN: "English", Language.FR: "Français", Language.IT: "Italiano"}

# How each secret is asked for, by the name of its environment variable.
SECRET_LABELS = {
    "CLOUDFLARE_API_TOKEN": "Cloudflare API token",
    "CLOUDFLARE_ACCOUNT_ID": "Cloudflare Account ID",
    "OPENAI_API_KEY": "OpenAI API key",
}

CHECK_PROMPT = "What colour is this picture? Reply with one word."
ACCOUNT_ID = re.compile(r"[0-9a-f]{32}")  # Cloudflare Account IDs: 32 lower-case hex digits

AMPLIFIER_OVERLAY = "dtoverlay=max98357a"  # I2S: BCLK 18, LRC 19, DIN 21
ONBOARD_AUDIO_ON = "dtparam=audio=on"
ONBOARD_AUDIO_OFF = "dtparam=audio=off"  # so ALSA's ``default`` is the amplifier


class Completed(NamedTuple):
    returncode: int
    stdout: str
    stderr: str


class System(Protocol):
    """The operating system, as setup needs it. Real: ``adapters.system``."""

    def run(self, argv: list[str], *, input: str | None = None) -> Completed:
        """Run a command to completion and capture its output. A missing command is 127."""
        ...

    def boot_id(self) -> str:
        """A text that changes at every boot."""
        ...


@dataclass(frozen=True)
class Terminal:
    """Where setup talks to the person: questions, hidden questions, output."""

    ask: Callable[[str], str]
    ask_secret: Callable[[str], str]
    out: TextIO


@dataclass(frozen=True)
class Options:
    """The command-line flags. None means "not given"."""

    accept_terms: bool = False
    preset: str | None = None
    language: Language | None = None
    reconfigure: bool = False
    interactive: bool = True
    # Phases setup.sh ran before handing off, with their times: shown in the summary.
    bootstrap: tuple[tuple[str, float], ...] = ()

    def retry_command(self) -> str:
        """The command that reruns setup with the same choices. Never holds a secret."""
        parts = ["./setup.sh"]
        if self.accept_terms:
            parts.append("--accept-terms")
        if self.preset:
            parts += ["--preset", self.preset]
        if self.language:
            parts += ["--language", str(self.language)]
        if self.reconfigure:
            parts.append("--reconfigure")
        if not self.interactive:
            parts.append("--non-interactive")
        return " ".join(parts)


@dataclass(frozen=True)
class Paths:
    config: Path  # config.toml, written by setup
    example: Path  # config.example.toml, its starting point
    env_file: Path = ENV_FILE
    boot_config: Path = BOOT_CONFIG


class PhaseFailed(Exception):
    """A phase could not finish; the message says why and what to do."""


class RebootNeeded(Exception):
    """Interfaces changed: the device must reboot before setup can go on."""


@dataclass(frozen=True)
class PhaseResult:
    name: str
    ok: bool
    seconds: float
    detail: str


type VisionFactory = Callable[[VisionPreset, Mapping[str, str]], Vision]


def setup(
    options: Options,
    paths: Paths,
    *,
    system: System,
    vision_for: VisionFactory,
    clock: Clock,
    terminal: Terminal,
    env: Mapping[str, str],
    started_at: str,
) -> int:
    """Run every phase in order; return ``OK``, ``FAILED`` or ``REBOOT_NEEDED``."""
    data_dir = _load(paths.config if paths.config.exists() else paths.example).paths.data_dir
    data_dir.mkdir(parents=True, exist_ok=True)
    log = SetupLog(data_dir / LOG_NAME, terminal.out)
    log.note(f"=== setup started {started_at}: {options.retry_command()}")
    run = _Run(options, paths, data_dir, system, vision_for, terminal, env, log)
    phases: list[tuple[str, Callable[[], str]]] = [
        ("Interfaces", run.interfaces),
        ("Terms", run.terms),
        ("Settings", run.settings),
        ("Credentials", run.credentials),
    ]
    results = [PhaseResult(name, True, seconds, "setup.sh") for name, seconds in options.bootstrap]
    for index, (name, phase) in enumerate(phases):
        log.say(f"\n── {name}")
        started = clock.now()
        stop: int | None = None
        try:
            detail, ok = phase(), True
        except RebootNeeded as e:
            detail, ok, stop = str(e), True, REBOOT_NEEDED
        except PhaseFailed as e:
            detail, ok, stop = str(e), False, FAILED
        except (KeyboardInterrupt, EOFError):  # Ctrl-C, or Ctrl-D at a question
            detail, ok, stop = "interrupted", False, FAILED
        except Exception as e:  # an unexpected bug: still a clean ✘ and a retry line
            detail, ok, stop = f"{type(e).__name__}: {e}", False, FAILED
        result = PhaseResult(name, ok, clock.now() - started, detail)
        results.append(result)
        log.say(f"{_mark(result)} {name} ({result.seconds:.1f} s): {detail}")
        if stop is not None:
            _summary(log, results, [later for later, _ in phases[index + 1 :]])
            if stop == REBOOT_NEEDED:
                retry = options.retry_command()
                log.say(f"Reboot needed. Run: sudo reboot   then, once it is back: {retry}")
            else:
                log.say(
                    f"Setup stopped in phase {name}. Fix the cause above, then run: "
                    f"{options.retry_command()}"
                )
            return stop
    _summary(log, results, [])
    log.say("Setup part 1 done: settings and credentials are in place.")
    return OK


class SetupLog:
    """Writes to the terminal and to ``setup.log``, masking every secret it was told about."""

    def __init__(self, path: Path, out: TextIO) -> None:
        self._path = path
        self._out = out
        self._secrets: set[str] = set()

    def hide(self, secret: str) -> None:
        if secret:
            self._secrets.add(secret)

    def mask(self, text: str) -> str:
        """Secrets become ``***``; the home directory becomes ``~`` (it names the user)."""
        for secret in sorted(self._secrets, key=len, reverse=True):
            text = text.replace(secret, "***")
        return text.replace(str(Path.home()), "~")

    def say(self, text: str) -> None:
        """Terminal and log."""
        text = self.mask(text)
        self._out.write(text + "\n")
        self._out.flush()
        self._append(text)

    def show(self, text: str) -> None:
        """Terminal only: question text, long explanations."""
        self._out.write(self.mask(text) + "\n")
        self._out.flush()

    def note(self, text: str) -> None:
        """Log only."""
        self._append(self.mask(text))

    def _append(self, text: str) -> None:
        with self._path.open("a", encoding="utf-8") as f:
            f.write(text.strip("\n") + "\n")


def _mark(result: PhaseResult) -> str:
    return "✔" if result.ok else "✘"


def _summary(log: SetupLog, results: list[PhaseResult], not_run: list[str]) -> None:
    width = max(len(r.name) for r in results) if results else 0
    width = max([width, *(len(n) for n in not_run)])
    log.say("\nSetup summary")
    for r in results:
        log.say(f"  {_mark(r)} {r.name:<{width}}  {_duration(r.seconds):>7}")
    for name in not_run:
        log.say(f"  · {name:<{width}}  not run")
    total = _duration(sum(r.seconds for r in results))
    log.say(f"  {'Total':<{width + 2}}  {total:>7}")


def _duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes} min {rest:02d} s"


class _Run:
    """The phases, sharing the options, paths and ports of one setup run."""

    def __init__(
        self,
        options: Options,
        paths: Paths,
        data_dir: Path,
        system: System,
        vision_for: VisionFactory,
        terminal: Terminal,
        env: Mapping[str, str],
        log: SetupLog,
    ) -> None:
        self.options = options
        self.paths = paths
        self.data_dir = data_dir
        self.system = system
        self.vision_for = vision_for
        self.terminal = terminal
        self.env = env
        self.log = log

    # ── Interfaces ────────────────────────────────────────────────────────────

    def interfaces(self) -> str:
        turned_on = [
            name
            for name, interface in (("SPI", "spi"), ("camera", "camera"))
            if self._raspi_config_on(interface)
        ]
        if self._amplifier_on():
            turned_on.append("I2S amplifier")
        marker = self.data_dir / REBOOT_NAME
        boot_id = self.system.boot_id()
        if turned_on:
            marker.write_text(boot_id + "\n")
            raise RebootNeeded(f"turned on {', '.join(turned_on)}; they work after a reboot")
        if marker.exists():
            if marker.read_text().strip() == boot_id:
                raise RebootNeeded("interfaces were turned on, but the device has not rebooted yet")
            marker.unlink()
            return "SPI, camera and I2S amplifier on (rebooted since)"
        return "SPI, camera and I2S amplifier already on"

    def _raspi_config_on(self, interface: str) -> bool:
        """Turn an interface on if it is off; True if it changed. raspi-config: 0 means on."""
        state = self._sudo(["raspi-config", "nonint", f"get_{interface}"])
        if state.strip() == "0":
            return False
        self._sudo(["raspi-config", "nonint", f"do_{interface}", "0"])
        return True

    def _amplifier_on(self) -> bool:
        """Point audio at the I2S amplifier in config.txt; True if it changed."""
        try:
            text = self.paths.boot_config.read_text()
        except OSError as e:
            raise PhaseFailed(f"cannot read {self.paths.boot_config}: {e.strerror}") from None
        wanted = amplifier_config(text)
        if wanted == text:
            return False
        backup = f"{self.paths.boot_config}.pokedex-backup"
        self._sudo(["cp", "-n", str(self.paths.boot_config), backup])
        self._sudo(["tee", str(self.paths.boot_config)], input=wanted)
        return True

    def _sudo(self, argv: list[str], *, input: str | None = None) -> str:
        done = self.system.run(["sudo", *argv], input=input)
        if done.returncode == 127 or "command not found" in done.stderr:
            raise PhaseFailed(f"{argv[0]} not found: setup runs on Raspberry Pi OS")
        if done.returncode != 0:
            last = (done.stderr.strip().splitlines() or [f"exit code {done.returncode}"])[-1]
            raise PhaseFailed(f"sudo {' '.join(argv[:3])} failed: {last}")
        return done.stdout

    # ── Terms ─────────────────────────────────────────────────────────────────

    def terms(self) -> str:
        stored = self.data_dir / TERMS_NAME
        if stored.exists() and stored.read_text().strip() == TERMS_VERSION:
            return "accepted before"
        if self.options.accept_terms:
            how = "accepted with --accept-terms"
        else:
            self._need_interactive("--accept-terms")
            self.log.show(TERMS)
            if self.terminal.ask("Type yes to accept: ").strip().lower() != "yes":
                raise PhaseFailed("terms not accepted: setup cannot go on without them")
            how = "accepted"
        stored.write_text(TERMS_VERSION + "\n")
        return how

    # ── Settings ──────────────────────────────────────────────────────────────

    def settings(self) -> str:
        exists = self.paths.config.exists()
        if exists and not self.options.reconfigure:
            current = _load(self.paths.config)
            ignored = [
                flag
                for flag, given, now in (
                    ("--preset", self.options.preset, current.recognition.preset),
                    ("--language", self.options.language, current.language.boot),
                )
                if given is not None and given != now
            ]
            if ignored:
                raise PhaseFailed(
                    f"config.toml exists, so {' and '.join(ignored)} would be ignored: "
                    "add --reconfigure to change it"
                )
            return (
                f"config.toml kept: preset {current.recognition.preset}, "
                f"Language {current.language.boot} (change with --reconfigure)"
            )
        source = self.paths.config if exists else self.paths.example
        text = source.read_text()
        base = _load(source)
        current_preset = base.recognition.preset if exists else None
        preset = self._choose_preset(base, current_preset)
        language = self._choose_language(base.language.boot)
        try:
            text = config_module.with_choices(text, preset=preset, boot=language)
        except config_module.ConfigError as e:
            raise PhaseFailed(f"config.toml: {e}") from None
        _write_atomic(self.paths.config, text, mode=0o644)
        done = "updated" if exists else "written"
        return f"config.toml {done}: preset {preset}, Language {language}"

    def _choose_preset(self, base: Config, current: str | None) -> str:
        names = sorted(
            base.recognition.presets,
            key=lambda n: (PRESET_ORDER.index(n) if n in PRESET_ORDER else len(PRESET_ORDER), n),
        )
        if self.options.preset is not None:
            if self.options.preset not in names:
                raise PhaseFailed(f"--preset {self.options.preset}: choose one of {names}")
            return self.options.preset
        if not self.options.interactive:
            if current is not None:
                return current
            self._need_interactive("--preset free or --preset paid")
        self.log.show("Choose how Scans are recognised:")
        for name in names:
            line = PRESET_LINES.get(name, "configured by hand in config.toml")
            indent = " " * (len(name) + 4)
            self.log.show(
                textwrap.fill(line, 80, initial_indent=f"  {name}: ", subsequent_indent=indent)
            )
        keep = f", Enter keeps {current}" if current else ""
        while True:
            answer = self.terminal.ask(f"Preset [{'/'.join(names)}{keep}]: ").strip().lower()
            if not answer and current:
                return current
            if answer in names:
                return answer
            self.log.show(f"Type one of: {', '.join(names)}.")

    def _choose_language(self, current: Language) -> Language:
        if self.options.language is not None:
            return self.options.language
        if not self.options.interactive:
            return current
        self.log.show("Language at boot (a Hold switches it on the device):")
        for language in Language:
            self.log.show(f"  {language}: {LANGUAGE_NAMES[language]}")
        codes = [str(language) for language in Language]
        while True:
            answer = (
                self.terminal.ask(f"Language [{'/'.join(codes)}, Enter for {current}]: ")
                .strip()
                .lower()
            )
            if not answer:
                return current
            if answer in codes:
                return Language(answer)
            self.log.show(f"Type one of: {', '.join(codes)}.")

    # ── Credentials ───────────────────────────────────────────────────────────

    def credentials(self) -> str:
        config = _load(self.paths.config)
        name = config.recognition.preset
        preset = config.recognition.presets[name]
        needed = [preset.api_key_env] + ([preset.account_id_env] if preset.account_id_env else [])
        saved = read_env_file(self.paths.env_file)
        for value in saved.values():
            self.log.hide(value)
        if self.paths.env_file.exists() and not self.options.reconfigure:
            missing = [n for n in needed if not saved.get(n)]
            if missing:
                raise PhaseFailed(
                    f"{_home(self.paths.env_file)} has no {', '.join(missing)} for preset "
                    f"{name}: run ./setup.sh --reconfigure"
                )
            return f"{_home(self.paths.env_file)} kept (change with --reconfigure)"
        typed: dict[str, str] = {}
        first = True
        while True:
            values = self._gather(needed, saved, typed, from_env=first)
            first = False
            problem = self._check(name, preset, values)
            if problem is None:
                break
            if not self.options.interactive:
                raise PhaseFailed(problem)
            self.log.say(f"✘ {problem}")
            self.log.show("Try again (Enter keeps what you typed last).")
            typed = values
        _write_atomic(self.paths.env_file, env_file_text(values), mode=0o600)
        return f"checked with one call to {_host(preset)}; saved to {_home(self.paths.env_file)}"

    def _gather(
        self, needed: list[str], saved: dict[str, str], typed: dict[str, str], *, from_env: bool
    ) -> dict[str, str]:
        """One value per secret: environment first, then the person, then what was saved."""
        values: dict[str, str] = {}
        for env_name in needed:
            label = SECRET_LABELS.get(env_name, env_name)
            value = self.env.get(env_name, "").strip() if from_env else ""
            if not value and self.options.interactive:
                keep = typed.get(env_name) or saved.get(env_name, "")
                hint = " (Enter keeps the current one)" if keep else ""
                value = self.terminal.ask_secret(f"{label}{hint}: ").strip() or keep
            if not value and not self.options.interactive:
                value = saved.get(env_name, "")
            if not value:
                if self.options.interactive:
                    raise PhaseFailed(f"no {label} given")
                raise PhaseFailed(f"{env_name} is not set: export it, then rerun")
            self.log.hide(value)
            values[env_name] = value
        return values

    def _check(self, name: str, preset: VisionPreset, values: dict[str, str]) -> str | None:
        """One real call with a generated image. None if it worked, else the cause in words."""
        for env_name, value in values.items():
            if any(c.isspace() or c in "\"'\\" for c in value):
                return f"the {SECRET_LABELS.get(env_name, env_name)} has spaces or quotes"
        if preset.account_id_env:
            account_id = values[preset.account_id_env]
            if not ACCOUNT_ID.fullmatch(account_id):
                return (
                    "the Account ID does not look right: it is 32 characters, 0-9 and a-f, "
                    "shown in the Cloudflare dashboard"
                )
        self.log.show(f"Checking with one call to {_host(preset)}…")
        try:
            self.vision_for(preset, values).ask(solid_jpeg(), CHECK_PROMPT)
        except VisionError as e:
            return credential_problem(name, preset, e.status)
        except OSError as e:
            return credential_problem(name, preset, None, type(e).__name__)
        return None

    def _need_interactive(self, flag: str) -> None:
        if not self.options.interactive:
            raise PhaseFailed(f"non-interactive: pass {flag}")


def credential_problem(
    name: str, preset: VisionPreset, status: int | None, detail: str = ""
) -> str:
    """What a failed credential check means, naming the cause: key, Account ID, quota, network."""
    host = _host(preset)
    cloudflare = preset.account_id_env is not None
    if status is None:
        return f"could not reach {host}{f' ({detail})' if detail else ''}: check the internet"
    if status in (401, 403):
        if cloudflare:
            return (
                f"HTTP {status}: Cloudflare refused the token or the Account ID. Check the token "
                "has Workers AI Read and Edit, and that the Account ID is the one it belongs to"
            )
        return f"HTTP {status}: the API key was refused; check it, or make a new one"
    if status == 404 and cloudflare:
        return "HTTP 404: Cloudflare does not know this Account ID; copy it again"
    if status in (402, 429):
        if name == "free":
            return f"HTTP {status}: today's free allowance is used up; it resets at 00:00 UTC"
        return f"HTTP {status}: no credit left or too many requests; add prepaid credit"
    return f"HTTP {status}: unexpected answer from {host}"


def amplifier_config(text: str) -> str:
    """``config.txt`` with onboard audio off and the I2S amplifier overlay on.

    Returns ``text`` itself when nothing needs to change.
    """
    lines = [
        ONBOARD_AUDIO_OFF if line.strip() == ONBOARD_AUDIO_ON else line
        for line in text.splitlines()
    ]
    present = {line.strip() for line in lines}
    missing = [line for line in (ONBOARD_AUDIO_OFF, AMPLIFIER_OVERLAY) if line not in present]
    if missing:
        lines += ["", "# diy-pokedex: sound through the I2S amplifier", "[all]", *missing]
    if lines == text.splitlines():
        return text
    return "\n".join(lines) + "\n"


def env_file_text(values: Mapping[str, str]) -> str:
    """The env file systemd reads with ``EnvironmentFile=``."""
    for name, value in values.items():
        if not value or any(c.isspace() or c in "\"'\\" for c in value):
            raise ValueError(f"{name}: empty, or has spaces or quotes")  # _check stops these
    lines = ["# diy-pokedex secrets, written by setup. Keep it private (mode 600)."]
    lines += [f"{name}={value}" for name, value in values.items()]
    return "\n".join(lines) + "\n"


def read_env_file(path: Path) -> dict[str, str]:
    try:
        text = path.read_text()
    except FileNotFoundError:
        return {}
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            name, _, value = line.partition("=")
            values[name.strip()] = value.strip()
    return values


def solid_jpeg() -> bytes:
    """A generated one-colour image: what the credential check sends."""
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), "#3070c0").save(buffer, format="JPEG")
    return buffer.getvalue()


def _load(path: Path) -> Config:
    try:
        return config_module.load(path)
    except config_module.ConfigError as e:
        raise PhaseFailed(f"{path.name}: {e}") from None


def _write_atomic(path: Path, text: str, *, mode: int) -> None:
    """Write a new file next to ``path``, created with ``mode``, then swap it in.

    The file never exists with looser permissions, not even for a moment.
    """
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(f".{path.name}.new")
    temporary.unlink(missing_ok=True)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(temporary, mode)  # the umask may have narrowed it
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _host(preset: VisionPreset) -> str:
    return urlsplit(preset.base_url).hostname or preset.base_url


def _home(path: Path) -> str:
    """A path with the home directory as ``~``: the user name stays out of the log."""
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)
