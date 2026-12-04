"""Setup: everything after the bash bootstrap (``./setup.sh``). ``python -m pokedex setup``.

``setup.sh`` checks the prerequisites, installs apt packages and the venv, then
hands off here. This module runs the phases in order, each printed ✔ or ✘ with
its time, and ends with a summary:

- **Interfaces**: SPI, camera and the I2S amplifier on, through
  ``raspi-config nonint`` and ``/boot/firmware/config.txt``; onboard and HDMI
  sound off, so the amplifier is the only sound card (otherwise HDMI can take
  card 0 at boot and the device is mute). A change needs a reboot: setup says
  so and stops; it never reboots on its own. Also Wi-Fi power saving off (on
  the Pi's ``brcmfmac`` it can drop the device off Wi-Fi for good): a
  NetworkManager drop-in for every later connection, and ``iw`` for the
  current one, so it needs no reboot and keeps an SSH session up. No Wi-Fi
  device, or no NetworkManager, skips it.
- **Terms**: the IP disclaimer and "Your API account, your terms", accepted
  by typing ``yes`` (or ``--accept-terms``) and remembered.
- **Settings**: the preset (Free offered first, no default) and the boot
  Language, written to ``config.toml``.
- **Credentials**: the preset's secrets, checked with one real call carrying
  a generated solid-colour image, then saved to the env file (mode 600).
- **Voices**: the three Piper Voices from ``rhasspy/piper-voices`` at a
  pinned revision, each file checked against its sha256.
- **Prefetch**: the full, blocking, resumable Prefetch, with embeddings when
  the preset has an Embedder (the Free preset). A Dex of another schema, or
  without the embeddings now wanted, is rebuilt; a complete one is kept. The
  Reading cache is never touched.
- **Service**: ``pokedex.service`` (enabled at boot, running as the cloner),
  the groups the hardware needs, and a polkit rule allowing power-off only.
- **Self-test**: the non-interactive self-test, with the service stopped.
- **Start**: the service (re)started and checked ``active``. It is never
  started before Prefetch completes.

Every phase checks whether it is already done and skips it. ``config.toml``
and the env file are never overwritten, except by ``--reconfigure``. So
``git pull && ./setup.sh`` is also the upgrade.

``--uninstall`` removes the service, the polkit rule, the env file and, after
asking, the data directory. Apt packages, interfaces, the Wi-Fi setting, groups
and the clone stay.

Secrets go only to the env file: never to ``config.toml``, ``setup.log`` or
the terminal (any secret that reaches a message is masked). ``setup.log`` in
the data directory gets the phases, times and errors, and on failure its last
line names the phase and the command to retry.
"""

import hashlib
import io
import os
import re
import shutil
import textwrap
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import NamedTuple, Protocol, TextIO
from urllib.parse import urlsplit

from PIL import Image

from pokedex import config as config_module
from pokedex import dex as dex_module
from pokedex import prefetch as prefetch_module
from pokedex.adapters.synth import VOICES_DIR
from pokedex.config import Config, VisionPreset
from pokedex.language import Language
from pokedex.ports import Clock, Embedder, PokeAPI, Vision, VisionError

CLONE = Path(__file__).resolve().parent.parent  # the git clone setup runs from
ENV_FILE = Path("~/.config/pokedex/env").expanduser()
BOOT_CONFIG = Path("/boot/firmware/config.txt")
SERVICE = "pokedex.service"
SERVICE_FILE = Path("/etc/systemd/system") / SERVICE
POLKIT_RULE = Path("/etc/polkit-1/rules.d/50-pokedex-poweroff.rules")
WIFI_CONFIG = Path("/etc/NetworkManager/conf.d/50-pokedex-wifi-powersave.conf")
GROUPS = ("gpio", "spi", "video", "audio")  # button, display, camera, sound
START_SETTLE_S = 3.0  # wait this long after starting the service, then check it is still up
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

Full text: README, "Credits & Legal" and "Before you build":
https://github.com/dnamat88/diy-pokedex#credits--legal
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
KMS_OVERLAY = "dtoverlay=vc4-kms-v3d"  # the display driver; it also makes an HDMI sound card
HDMI_AUDIO_OFF = "noaudio"  # its parameter that leaves that card out

# NetworkManager's default for every connection that leaves it to the system: 2 = off.
WIFI_POWERSAVE_OFF = """\
# Written by diy-pokedex setup. Wi-Fi power saving can drop the Pi off Wi-Fi for good.
[connection]
wifi.powersave = 2
"""


@dataclass(frozen=True)
class VoiceDownload:
    """One Piper Voice: its two files in ``rhasspy/piper-voices``, their sha256, its credit."""

    model: str  # also the file names: <model>.onnx and <model>.onnx.json
    folder: str  # in the Hugging Face repository
    onnx_sha256: str
    json_sha256: str
    credit: str

    def files(self) -> list[tuple[str, str]]:
        """``(file name, sha256)`` for each file."""
        return [
            (f"{self.model}.onnx", self.onnx_sha256),
            (f"{self.model}.onnx.json", self.json_sha256),
        ]


# The tested Voices, pinned to one commit of the repository. To change one, update the
# revision and every sha256 together (Hugging Face shows them per file).
VOICES_REVISION = "e9c8a39444359388adaa94255becb37a5a2b8e51"
VOICES_URL = f"https://huggingface.co/rhasspy/piper-voices/resolve/{VOICES_REVISION}"
VOICES = (
    VoiceDownload(
        "en_US-joe-medium",
        "en/en_US/joe/medium",
        "abf4b998e34045cbd00eaf050de2de620f81ded6eb8b85a24b022a1c2b3f08d2",
        "9b91a652090ffa8a49e36569afa9acc8ead2b3a22a950e8e6ca11914f3e85d56",
        "dataset by OHF-Voice, CC0",
    ),
    VoiceDownload(
        "fr_FR-upmc-medium",
        "fr/fr_FR/upmc/medium",
        "9abb3800c199148897a9ed64e100d224f3de83579f100044174ad19418f1786f",
        "e8636ec15dfd5d72db37a02cb5320a20f2b8d339f2a0e4337da64c58a33a5868",
        "speaker pierre, UPMC Pierre dataset (github.com/marytts/upmc-pierre-data), CC BY-SA 4.0",
    ),
    VoiceDownload(
        "it_IT-riccardo-x_low",
        "it/it_IT/riccardo/x_low",
        "1368de15f123275a7ef951c9e5e30be0f58a032daa14a0da44037443c1d1d21b",
        "146ab9c634afe524e9fb7530f2510df7a42fb1db56b52658ca1fb3d98001a62a",
        "M-AILABS Speech Dataset (caito.de), BSD-style licence",
    ),
)

# Phases that are mostly waiting for the network: their time is totalled apart.
DOWNLOAD_PHASES = ("Packages", "Python", "Voices", "Prefetch")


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

    def user(self) -> str:
        """The name of the user running setup: the service runs as them."""
        ...


type DownloadProgress = Callable[[int, int], None]  # (bytes so far, bytes in all or 0)


class Downloader(Protocol):
    """Fetches a file over HTTPS. Real: ``adapters.download``."""

    def download(self, url: str, target: Path, on_progress: DownloadProgress | None) -> None:
        """Write what ``url`` serves to ``target``. Raises ``OSError`` on network failure."""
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
    uninstall: bool = False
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
    service_file: Path = SERVICE_FILE
    polkit_rule: Path = POLKIT_RULE
    wifi_config: Path = WIFI_CONFIG
    clone: Path = CLONE  # the service runs <clone>/.venv/bin/python

    @property
    def python(self) -> Path:
        return self.clone / ".venv" / "bin" / "python"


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
type EmbedderFactory = Callable[[VisionPreset, Mapping[str, str]], Embedder | None]


def setup(
    options: Options,
    paths: Paths,
    *,
    system: System,
    vision_for: VisionFactory,
    embedder_for: EmbedderFactory,
    downloader: Downloader,
    pokeapi: PokeAPI,
    clock: Clock,
    terminal: Terminal,
    env: Mapping[str, str],
    started_at: str,
    voices: Sequence[VoiceDownload] = VOICES,
) -> int:
    """Run every phase in order; return ``OK``, ``FAILED`` or ``REBOOT_NEEDED``.

    With ``options.uninstall`` it removes what setup installed instead.
    """
    if options.uninstall:
        return uninstall(options, paths, system=system, terminal=terminal)
    data_dir = _data_dir(paths)
    data_dir.mkdir(parents=True, exist_ok=True)
    log = SetupLog(data_dir / LOG_NAME, terminal.out)
    log.note(f"=== setup started {started_at}: {options.retry_command()}")
    run = _Run(
        options,
        paths,
        data_dir,
        log,
        system=system,
        vision_for=vision_for,
        embedder_for=embedder_for,
        downloader=downloader,
        pokeapi=pokeapi,
        clock=clock,
        terminal=terminal,
        env=env,
        voices=voices,
    )
    phases = [(name, partial(step, run)) for name, step in STEPS]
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
    _credits(log, voices)
    log.say("\nPress the button and point at a Pokémon")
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
    """Each phase with its time; download phases totalled apart from the rest."""
    width = max([len("Downloads"), *(len(r.name) for r in results), *(len(n) for n in not_run)])
    log.say("\nSetup summary")
    for r in results:
        tag = "  download" if r.name in DOWNLOAD_PHASES else ""
        log.say(f"  {_mark(r)} {r.name:<{width}}  {_duration(r.seconds):>10}{tag}")
    for name in not_run:
        log.say(f"  · {name:<{width}}  {'not run':>10}")
    downloads = sum(r.seconds for r in results if r.name in DOWNLOAD_PHASES)
    rest = sum(r.seconds for r in results) - downloads
    log.say(f"  {'Total':<{width + 2}}  {_duration(rest):>10}  without downloads")
    log.say(
        f"  {'Downloads':<{width + 2}}  {_duration(downloads):>10}  {', '.join(DOWNLOAD_PHASES)}"
    )


def _credits(log: SetupLog, voices: Sequence[VoiceDownload]) -> None:
    log.say("\nVoice credits. The Voices come from rhasspy/piper-voices on Hugging Face")
    log.say("and speak through Piper (GPL-3.0, installed separately):")
    for voice in voices:
        log.say(f"  {voice.model}: {voice.credit}")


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
        log: SetupLog,
        *,
        system: System,
        vision_for: VisionFactory,
        embedder_for: EmbedderFactory,
        downloader: Downloader,
        pokeapi: PokeAPI,
        clock: Clock,
        terminal: Terminal,
        env: Mapping[str, str],
        voices: Sequence[VoiceDownload],
    ) -> None:
        self.options = options
        self.paths = paths
        self.data_dir = data_dir
        self.log = log
        self.system = system
        self.vision_for = vision_for
        self.embedder_for = embedder_for
        self.downloader = downloader
        self.pokeapi = pokeapi
        self.clock = clock
        self.terminal = terminal
        self.env = env
        self.voices = voices

    # ── Interfaces ────────────────────────────────────────────────────────────

    def interfaces(self) -> str:
        wifi = self._wifi_power_saving_off()
        turned_on = [
            name
            for name, interface in (("SPI", "spi"), ("camera", "camera"))
            if self._raspi_config_on(interface)
        ]
        if self._amplifier_on():
            turned_on.append("I2S amplifier as the only sound card")
        marker = self.data_dir / REBOOT_NAME
        boot_id = self.system.boot_id()
        if turned_on:
            marker.write_text(boot_id + "\n")
            raise RebootNeeded(f"set up {', '.join(turned_on)}; they work after a reboot. {wifi}")
        if marker.exists():
            if marker.read_text().strip() == boot_id:
                raise RebootNeeded(
                    f"interfaces were set up, but the device has not rebooted yet. {wifi}"
                )
            marker.unlink()
            return f"SPI, camera and I2S amplifier on (rebooted since). {wifi}"
        return f"SPI, camera and I2S amplifier already on. {wifi}"

    def _wifi_power_saving_off(self) -> str:
        """Turn Wi-Fi power saving off, now and for later connections; say what was done."""
        listed = self.system.run(["nmcli", "-t", "-f", "DEVICE,TYPE", "device"])
        if listed.returncode != 0:  # not installed (127), or not running
            return "No NetworkManager: Wi-Fi power saving left as it is"
        devices = [
            device
            for device, _, kind in (line.rpartition(":") for line in listed.stdout.splitlines())
            if kind == "wifi"
        ]
        if not devices:
            return "No Wi-Fi device: power saving step skipped"
        changed = self._install(self.paths.wifi_config, WIFI_POWERSAVE_OFF)
        if changed:
            self._sudo(["nmcli", "general", "reload", "conf"])
        for device in devices:
            state = self._sudo(["iw", "dev", device, "get", "power_save"])
            if state.strip() != "Power save: off":
                self._sudo(["iw", "dev", device, "set", "power_save", "off"])
                changed = True
        return "Wi-Fi power saving turned off" if changed else "Wi-Fi power saving already off"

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
        return _sudo(self.system, argv, input=input)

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
            self.vision_for(preset, values).ask([CHECK_PROMPT, solid_jpeg()])
        except VisionError as e:
            return credential_problem(name, preset, e.status)
        except OSError as e:
            return credential_problem(name, preset, None, type(e).__name__)
        return None

    # ── Voices ────────────────────────────────────────────────────────────────

    def download_voices(self) -> str:
        folder = self.data_dir / VOICES_DIR
        folder.mkdir(parents=True, exist_ok=True)
        fetched = 0
        for voice in self.voices:
            for name, sha256 in voice.files():
                target = folder / name
                if target.exists() and file_sha256(target) == sha256:
                    continue  # downloaded and verified before
                fetched += self._download(f"{VOICES_URL}/{voice.folder}/{name}", target, sha256)
        count = f"{len(self.voices)} Voices"
        if not fetched:
            return f"{count} already downloaded and verified"
        return f"{count} verified; {_megabytes(fetched)} downloaded"

    def _download(self, url: str, target: Path, sha256: str) -> int:
        """Download to ``<name>.part``, check the sha256, then move it in place. Returns bytes."""
        name = target.name
        partial = target.with_name(f"{name}.part")
        progress = _ByteProgress(self.terminal.out, name)
        try:
            self.downloader.download(url, partial, progress)
        except OSError as e:
            partial.unlink(missing_ok=True)
            raise PhaseFailed(
                f"could not download {name} ({type(e).__name__}): check the internet, then rerun"
            ) from None
        finally:
            progress.clear()
        got = file_sha256(partial)
        if got != sha256:
            partial.unlink()
            raise PhaseFailed(
                f"{name}: checksum mismatch (sha256 {got[:12]}…, expected {sha256[:12]}…): "
                "the download is damaged or the file changed; rerun to download it again"
            )
        size = partial.stat().st_size
        os.replace(partial, target)
        self.log.say(f"  ✔ {name}: {_megabytes(size)}, sha256 verified")
        return size

    # ── Prefetch ──────────────────────────────────────────────────────────────

    def prefetch(self) -> str:
        config = _load(self.paths.config)
        name = config.recognition.preset
        preset = config.recognition.presets[name]
        embedder = self.embedder_for(preset, read_env_file(self.paths.env_file))
        embeddings = embedder is not None
        if prefetch_module.is_done(self.data_dir, embeddings=embeddings):
            return "Dex complete, kept"
        if self._service_active():  # an upgrade: the old app must not read a Dex being rebuilt
            self._sudo(["systemctl", "stop", SERVICE])
            self.log.say(f"  {SERVICE} stopped until the Dex is complete")
        version = dex_module.stored_version(self.data_dir)
        if version is None:
            how = "Dex filled"
        elif version != dex_module.SCHEMA_VERSION:
            how = f"Dex rebuilt (schema {version} → {dex_module.SCHEMA_VERSION})"
        elif dex_module.has_embeddings(self.data_dir) != embeddings:
            how = f"Dex rebuilt {'with' if embeddings else 'without'} embeddings"
        else:
            how = "Dex resumed and completed"
        bar = prefetch_module.ProgressBar(self.terminal.out)
        species = 0

        def progress(done: int, total: int) -> None:
            nonlocal species
            species = total
            bar(done, total)

        try:
            prefetch_module.prefetch(
                self.pokeapi,
                self.data_dir,
                self.clock,
                embedder=embedder,
                on_progress=progress,
            )
        except OSError as e:
            raise PhaseFailed(
                f"PokeAPI stopped answering ({type(e).__name__}): rerun to resume where it stopped"
            ) from None
        except VisionError as e:
            problem = credential_problem(name, preset, e.status, str(e))
            raise PhaseFailed(
                f"the embeddings stopped ({problem}): rerun to resume where it stopped"
            ) from None
        return f"{how}: {species} Species{', with embeddings' if embeddings else ''}"

    # ── Service ───────────────────────────────────────────────────────────────

    def service(self) -> str:
        user = self.system.user()
        done: list[str] = []
        unit_changed = self._install(self.paths.service_file, service_unit(self.paths, user))
        if unit_changed:
            done.append(f"{SERVICE} written")
        if self._install(self.paths.polkit_rule, polkit_rule(user)):
            done.append("polkit rule written (power-off only)")
        groups = self.system.run(["id", "-nG", user]).stdout.split()
        missing = [group for group in GROUPS if group not in groups]
        if missing:
            self._sudo(["usermod", "-aG", ",".join(missing), user])
            done.append(f"added to {', '.join(missing)}")
        if unit_changed:
            self._sudo(["systemctl", "daemon-reload"])
        if self._systemctl("is-enabled") != "enabled":
            self._sudo(["systemctl", "enable", SERVICE])
            done.append("enabled at boot")
        return "; ".join(done) if done else f"{SERVICE} and polkit rule already in place"

    def _install(self, path: Path, text: str) -> bool:
        """Write a root-owned file through sudo, unless it already holds ``text``."""
        current = self.system.run(["sudo", "cat", str(path)])
        if current.returncode == 0 and current.stdout == text:
            return False
        self._sudo(["tee", str(path)], input=text)
        return True

    def _systemctl(self, query: str) -> str:
        """``is-active`` or ``is-enabled``, as one word (no sudo needed)."""
        return self.system.run(["systemctl", query, SERVICE]).stdout.strip()

    def _service_active(self) -> bool:
        return self._systemctl("is-active") == "active"

    # ── Self-test and Start ───────────────────────────────────────────────────

    def selftest(self) -> str:
        if self._service_active():  # the display and the button pin have only one user
            self._sudo(["systemctl", "stop", SERVICE])
        self.log.show("  Running the self-test (about a minute: each Voice loads and speaks)…")
        # Through sudo -u: a fresh login, so groups added a moment ago already apply.
        argv = [str(self.paths.python), "-m", "pokedex", "--config", str(self.paths.config)]
        done = self.system.run(
            ["sudo", "-u", self.system.user(), "--", *argv, "selftest", "--non-interactive"]
        )
        lines = done.stdout.strip().splitlines()
        for line in lines:
            self.log.say(f"  {line}")
        if done.returncode != 0:
            failed = [line[2:].partition(":")[0] for line in lines if line.startswith("✘ ")]
            if failed:
                raise PhaseFailed(f"✘ {', '.join(failed)}: see the lines above")
            last = (done.stderr.strip().splitlines() or [f"exit code {done.returncode}"])[-1]
            raise PhaseFailed(f"the self-test did not run: {last}")
        return lines[-1].removeprefix("Self-test: ") if lines else "passed"

    def start(self) -> str:
        self._sudo(["systemctl", "restart", SERVICE])
        self.clock.sleep(START_SETTLE_S)  # a crash at startup shows up within this
        state = self._systemctl("is-active")
        if state != "active":
            raise PhaseFailed(
                f"{SERVICE} is {state or 'not running'} after starting: "
                "see why with journalctl -u pokedex -b"
            )
        return f"{SERVICE} started and active"

    def _need_interactive(self, flag: str) -> None:
        if not self.options.interactive:
            raise PhaseFailed(f"non-interactive: pass {flag}")


# The phases this command runs, in order, each with its step (setup.sh runs
# Prerequisites, Packages and Python before it). Adding or moving a phase is one
# edit here. The README has a troubleshooting row for each: tests/test_docs.py.
STEPS: tuple[tuple[str, Callable[[_Run], str]], ...] = (
    ("Interfaces", _Run.interfaces),
    ("Terms", _Run.terms),
    ("Settings", _Run.settings),
    ("Credentials", _Run.credentials),
    ("Voices", _Run.download_voices),
    ("Prefetch", _Run.prefetch),
    ("Service", _Run.service),
    ("Self-test", _Run.selftest),
    ("Start", _Run.start),
)
PHASES = tuple(name for name, _ in STEPS)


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


def uninstall(options: Options, paths: Paths, *, system: System, terminal: Terminal) -> int:
    """Remove the service, the polkit rule, the env file and, if confirmed, the data directory.

    Leaves apt packages, interfaces, groups and the clone. Writes no ``setup.log``:
    it may be deleting the directory that holds it.
    """
    data_dir = _data_dir(paths)

    def say(text: str) -> None:
        terminal.out.write(text.replace(str(Path.home()), "~") + "\n")
        terminal.out.flush()

    def installed(path: Path) -> bool:
        return system.run(["sudo", "cat", str(path)]).returncode == 0

    say("── Uninstall")
    try:
        if installed(paths.service_file):
            _sudo(system, ["systemctl", "disable", "--now", SERVICE])
            _sudo(system, ["rm", "-f", str(paths.service_file)])
            _sudo(system, ["systemctl", "daemon-reload"])
            say(f"  ✔ {SERVICE} stopped and removed")
        else:
            say(f"  · no {SERVICE} installed")
        if installed(paths.polkit_rule):
            _sudo(system, ["rm", "-f", str(paths.polkit_rule)])
            say("  ✔ polkit rule removed")
        else:
            say("  · no polkit rule installed")
        if paths.env_file.exists():
            paths.env_file.unlink()
            try:
                paths.env_file.parent.rmdir()  # only if nothing else is in it
            except OSError:
                pass
            say(f"  ✔ {_home(paths.env_file)} removed")
        else:
            say(f"  · no {_home(paths.env_file)}")
        if not data_dir.exists():
            say(f"  · no {_home(data_dir)}")
        elif not options.interactive:
            say(f"  · {_home(data_dir)} kept (non-interactive): delete it with rm -r {data_dir}")
        else:
            say(f"{_home(data_dir)} holds the Dex, the Voices, the Reading cache and setup.log.")
            if terminal.ask("Type yes to delete it: ").strip().lower() == "yes":
                shutil.rmtree(data_dir)
                say(f"  ✔ {_home(data_dir)} deleted")
            else:
                say(f"  · {_home(data_dir)} kept")
    except PhaseFailed as e:
        say(f"✘ Uninstall: {e}")
        say("Fix the cause above, then run: ./setup.sh --uninstall")
        return FAILED
    except (KeyboardInterrupt, EOFError):
        say("✘ Uninstall: interrupted. Run ./setup.sh --uninstall again to finish")
        return FAILED
    say("Uninstalled. Left in place: apt packages, interfaces, groups and this clone.")
    return OK


def service_unit(paths: Paths, user: str) -> str:
    """``pokedex.service``: the Pokédex at boot, as ``user``, restarted if it crashes."""
    return f"""\
# diy-pokedex, written by setup.sh: rerun ./setup.sh instead of editing this file.
[Unit]
Description=diy-pokedex
After=sound.target

[Service]
User={user}
WorkingDirectory={paths.clone}
EnvironmentFile={paths.env_file}
ExecStart={paths.python} -m pokedex --config {paths.config} run
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
"""


def polkit_rule(user: str) -> str:
    """Lets ``user`` power off (also while someone is logged in over SSH), and nothing else."""
    return f"""\
// diy-pokedex, written by setup.sh: {user} may power the device off, nothing more.
polkit.addRule(function (action, subject) {{
    if (subject.user == "{user}" &&
        (action.id == "org.freedesktop.login1.power-off" ||
         action.id == "org.freedesktop.login1.power-off-multiple-sessions")) {{
        return polkit.Result.YES;
    }}
}});
"""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


class _ByteProgress:
    """``  en_US-joe-medium.onnx  12/60 MB`` on one terminal line, redrawn per megabyte."""

    def __init__(self, out: TextIO, name: str) -> None:
        self._out = out
        self._name = name
        self._shown = -1
        self._width = 0

    def __call__(self, done: int, total: int) -> None:
        megabytes = done // 1_000_000
        if megabytes == self._shown:
            return
        self._shown = megabytes
        of = f"/{total // 1_000_000}" if total else ""
        line = f"  {self._name}  {megabytes}{of} MB"
        self._width = max(self._width, len(line))
        self._out.write(f"\r{line}")
        self._out.flush()

    def clear(self) -> None:
        if self._width:
            self._out.write("\r" + " " * self._width + "\r")
            self._out.flush()


def _megabytes(size: int) -> str:
    return f"{size / 1_000_000:.1f} MB"


def _sudo(system: System, argv: list[str], *, input: str | None = None) -> str:
    """Run ``sudo <argv>``; a failure becomes ``PhaseFailed`` naming the command."""
    done = system.run(["sudo", *argv], input=input)
    if done.returncode == 127 or "command not found" in done.stderr:
        raise PhaseFailed(f"{argv[0]} not found: setup runs on Raspberry Pi OS")
    if done.returncode != 0:
        last = (done.stderr.strip().splitlines() or [f"exit code {done.returncode}"])[-1]
        raise PhaseFailed(f"sudo {' '.join(argv[:3])} failed: {last}")
    return done.stdout


def _data_dir(paths: Paths) -> Path:
    return _load(paths.config if paths.config.exists() else paths.example).paths.data_dir


def amplifier_config(text: str) -> str:
    """``config.txt`` with onboard and HDMI audio off and the I2S amplifier overlay on.

    HDMI audio goes off through ``noaudio`` on the KMS overlay line, kept if it
    has other parameters; without that line nothing is added for it. Returns
    ``text`` itself when nothing needs to change.
    """
    lines = [_sound_off(line) for line in text.splitlines()]
    present = {line.strip() for line in lines}
    missing = [line for line in (ONBOARD_AUDIO_OFF, AMPLIFIER_OVERLAY) if line not in present]
    if missing:
        lines += ["", "# diy-pokedex: sound through the I2S amplifier", "[all]", *missing]
    if lines == text.splitlines():
        return text
    return "\n".join(lines) + "\n"


def _sound_off(line: str) -> str:
    """One ``config.txt`` line with onboard or HDMI sound off; other lines as they are."""
    if line.strip() == ONBOARD_AUDIO_ON:
        return ONBOARD_AUDIO_OFF
    overlay, *parameters = line.strip().split(",")
    if overlay == KMS_OVERLAY and HDMI_AUDIO_OFF not in parameters:
        return f"{line.rstrip()},{HDMI_AUDIO_OFF}"
    return line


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
