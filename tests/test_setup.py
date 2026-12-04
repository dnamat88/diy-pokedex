"""Setup (``python -m pokedex setup``) against fakes: phases, questions, files, secrets,
downloads, the service, upgrades and uninstall."""

import hashlib
import io
import re
import sqlite3
import stat
from collections.abc import Mapping
from pathlib import Path

import pytest

from pokedex import config as config_module
from pokedex import dex as dex_module
from pokedex import setup as pokedex_setup
from pokedex.config import VisionPreset
from pokedex.language import Language
from pokedex.ports import VisionError
from pokedex.setup import FAILED, OK, REBOOT_NEEDED, Options, Paths, Terminal, VoiceDownload
from tests.conftest import ROOT
from tests.fakes import FakeDownloader, FakeEmbedder, FakeSystem, FakeVision, StepClock
from tests.pokeapi_fixtures import SPECIES_COUNT, fake_pokeapi

# Invented secrets, distinctive enough to search for in every file.
TOKEN = "invented-token-" * 3
ACCOUNT = "0123456789abcdef0123456789abcdef"
OPENAI_KEY = "sk-" + "invented-key-" * 3
FREE_ENV = {"CLOUDFLARE_API_TOKEN": TOKEN, "CLOUDFLARE_ACCOUNT_ID": ACCOUNT}

BOOT_CONFIG = """\
# An invented config.txt, shaped like Raspberry Pi OS's.
dtparam=audio=on
camera_auto_detect=1
dtoverlay=vc4-kms-v3d

[all]
"""


# Two invented Voices: their "model files" are a few made-up bytes.
VOICE_BYTES = {
    "xx_XX-alpha-medium.onnx": b"invented model alpha",
    "xx_XX-alpha-medium.onnx.json": b'{"invented": "alpha"}',
    "yy_YY-beta-low.onnx": b"invented model beta",
    "yy_YY-beta-low.onnx.json": b'{"invented": "beta"}',
}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


VOICES = tuple(
    VoiceDownload(
        model,
        f"xx/{model}",
        _sha256(VOICE_BYTES[f"{model}.onnx"]),
        _sha256(VOICE_BYTES[f"{model}.onnx.json"]),
        f"invented credit for {model}",
    )
    for model in ("xx_XX-alpha-medium", "yy_YY-beta-low")
)


def voice_url(name: str) -> str:
    model = name.removesuffix(".json").removesuffix(".onnx")
    return f"{pokedex_setup.VOICES_URL}/xx/{model}/{name}"


class NoMoreAnswers(AssertionError):
    pass


class World:
    """A device that has run setup.sh: example config, empty data dir, boot config, fakes."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path
        self.data_dir = tmp_path / "data"
        example = (ROOT / "config.example.toml").read_text()
        example = example.replace('"~/.local/share/pokedex"', f'"{self.data_dir}"')
        (tmp_path / "config.example.toml").write_text(example)
        self.paths = Paths(
            config=tmp_path / "config.toml",
            example=tmp_path / "config.example.toml",
            env_file=tmp_path / "home" / ".config" / "pokedex" / "env",
            boot_config=tmp_path / "config.txt",
            service_file=tmp_path / "etc" / "pokedex.service",
            polkit_rule=tmp_path / "etc" / "50-pokedex-poweroff.rules",
            wifi_config=tmp_path / "etc" / "50-pokedex-wifi-powersave.conf",
            clone=tmp_path / "clone",
        )
        self.paths.boot_config.write_text(BOOT_CONFIG)
        self.paths.service_file.parent.mkdir()
        self.system = FakeSystem(spi=True, camera=True)
        self.downloader = FakeDownloader()
        self.downloader.files = {voice_url(name): data for name, data in VOICE_BYTES.items()}
        self.pokeapi = fake_pokeapi()
        self.clock = StepClock()
        self.vision = FakeVision()
        self.vision_envs: list[dict[str, str]] = []
        self.embedder = FakeEmbedder()
        self.embedder_envs: list[dict[str, str]] = []
        self.answers: list[str] = []
        self.secrets: list[str] = []
        self.prompts: list[str] = []
        self.out = io.StringIO()
        self.env: dict[str, str] = {}

    def turn_amplifier_on(self) -> None:
        self.paths.boot_config.write_text(pokedex_setup.amplifier_config(BOOT_CONFIG))

    def run(self, **options: object) -> int:
        self.out = io.StringIO()

        def vision_for(preset: VisionPreset, env: Mapping[str, str]) -> FakeVision:
            self.vision_envs.append(dict(env))
            return self.vision

        def embedder_for(preset: VisionPreset, env: Mapping[str, str]) -> FakeEmbedder | None:
            """Like the real one: only a Cloudflare preset (with an Account ID) has an Embedder."""
            self.embedder_envs.append(dict(env))
            return self.embedder if preset.account_id_env else None

        return pokedex_setup.setup(
            Options(**options),  # type: ignore[arg-type]
            self.paths,
            system=self.system,
            vision_for=vision_for,
            embedder_for=embedder_for,
            downloader=self.downloader,
            pokeapi=self.pokeapi,
            clock=self.clock,
            terminal=Terminal(ask=self._ask, ask_secret=self._ask_secret, out=self.out),
            env=self.env,
            started_at="2026-01-01T00:00:00+00:00",
            voices=VOICES,
        )

    def _ask(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self.answers:
            raise NoMoreAnswers(f"unexpected question {prompt!r}")
        return self.answers.pop(0)

    def _ask_secret(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self.secrets:
            raise NoMoreAnswers(f"unexpected secret question {prompt!r}")
        return self.secrets.pop(0)

    def output(self) -> str:
        return self.out.getvalue()

    def log(self) -> str:
        return (self.data_dir / "setup.log").read_text()

    def config(self) -> config_module.Config:
        return config_module.load(self.paths.config)

    def env_file(self) -> dict[str, str]:
        return pokedex_setup.read_env_file(self.paths.env_file)


@pytest.fixture
def world(tmp_path: Path) -> World:
    world = World(tmp_path)
    world.turn_amplifier_on()
    return world


NON_INTERACTIVE_FREE = {
    "accept_terms": True,
    "preset": "free",
    "language": Language.IT,
    "interactive": False,
}


def install_free(world: World) -> None:
    world.env = dict(FREE_ENV)
    world.vision.replies = ["Blue"]
    assert world.run(**NON_INTERACTIVE_FREE) == OK
    world.env = {}


# ── Interfaces and reboot ────────────────────────────────────────────────────


def test_turning_interfaces_on_stops_for_a_reboot_and_never_reboots(tmp_path: Path) -> None:
    world = World(tmp_path)  # SPI, camera and amplifier off
    world.system = FakeSystem(spi=False, camera=False)

    assert world.run(**NON_INTERACTIVE_FREE) == REBOOT_NEEDED

    assert world.system.interfaces == {"spi": True, "camera": True}
    text = world.paths.boot_config.read_text()
    assert "dtparam=audio=off" in text and "dtoverlay=max98357a" in text
    assert "dtparam=audio=on" not in text
    backup = Path(f"{world.paths.boot_config}.pokedex-backup")
    assert backup.read_text() == BOOT_CONFIG
    commands = " ".join(" ".join(c) for c in world.system.commands)
    assert "reboot" not in commands and "shutdown" not in commands
    assert world.output().splitlines()[-1].startswith("Reboot needed. Run: sudo reboot")
    assert "./setup.sh --accept-terms --preset free" in world.output().splitlines()[-1]
    assert not world.paths.config.exists()  # nothing after Interfaces ran
    assert "· Terms" in world.output()


def test_a_rerun_before_the_reboot_still_stops_and_after_it_goes_on(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.system = FakeSystem(spi=False, camera=True)
    assert world.run(**NON_INTERACTIVE_FREE) == REBOOT_NEEDED
    changes = len(world.system.changes())

    assert world.run(**NON_INTERACTIVE_FREE) == REBOOT_NEEDED
    assert "not rebooted yet" in world.output()
    assert len(world.system.changes()) == changes  # nothing changed again

    world.system.reboot()
    world.env = dict(FREE_ENV)
    world.vision.replies = ["Blue"]
    assert world.run(**NON_INTERACTIVE_FREE) == OK
    assert "rebooted since" in world.output()


def test_interfaces_already_on_change_nothing(world: World) -> None:
    install_free(world)
    changes = " ".join(" ".join(c) for c in world.system.changes())
    assert "raspi-config" not in changes and str(world.paths.boot_config) not in changes
    assert "already on" in world.output()


def test_no_raspi_config_is_a_clear_failure(world: World) -> None:
    world.system.missing.add("raspi-config")
    assert world.run(**NON_INTERACTIVE_FREE) == FAILED
    assert "raspi-config not found: setup runs on Raspberry Pi OS" in world.output()


def test_wifi_power_saving_is_turned_off_now_and_for_later_connections(world: World) -> None:
    install_free(world)

    assert world.system.power_save == {"wlan0": False}  # the current connection, at once
    assert world.paths.wifi_config.read_text() == pokedex_setup.WIFI_POWERSAVE_OFF
    assert "wifi.powersave = 2" in pokedex_setup.WIFI_POWERSAVE_OFF  # 2 = off
    changes = world.system.changes()
    assert ["sudo", "nmcli", "general", "reload", "conf"] in changes
    assert ["sudo", "iw", "dev", "wlan0", "set", "power_save", "off"] in changes
    assert "Wi-Fi power saving turned off" in world.output()


def test_wifi_power_saving_already_off_changes_nothing(world: World) -> None:
    install_free(world)
    world.system.commands.clear()

    assert world.run(**NON_INTERACTIVE_FREE) == OK

    programs = {c[1] for c in world.system.changes()}  # every change runs through sudo
    assert "nmcli" not in programs and "iw" not in programs
    assert ["sudo", "tee", str(world.paths.wifi_config)] not in world.system.changes()
    assert "Wi-Fi power saving already off" in world.output()


def test_power_saving_turned_back_on_by_hand_is_turned_off_again(world: World) -> None:
    install_free(world)
    world.system.power_save["wlan0"] = True  # e.g. ``iw ... set power_save on`` by hand
    world.system.commands.clear()

    assert world.run(**NON_INTERACTIVE_FREE) == OK

    assert world.system.power_save == {"wlan0": False}
    assert ["sudo", "nmcli", "general", "reload", "conf"] not in world.system.changes()


def test_wifi_power_saving_is_done_even_when_a_reboot_is_needed(tmp_path: Path) -> None:
    world = World(tmp_path)
    world.system = FakeSystem(spi=False, camera=True)

    assert world.run(**NON_INTERACTIVE_FREE) == REBOOT_NEEDED

    assert world.system.power_save == {"wlan0": False}
    assert "they work after a reboot. Wi-Fi power saving turned off" in world.output()
    assert not any("reboot" in c for c in world.system.commands)  # still never reboots


@pytest.mark.parametrize("why", ["no Wi-Fi device", "no NetworkManager", "NetworkManager stopped"])
def test_no_wifi_skips_the_power_saving_step_without_failing(world: World, why: str) -> None:
    if why == "no Wi-Fi device":
        world.system.power_save = {}
    elif why == "no NetworkManager":
        world.system.missing.add("nmcli")
    else:
        world.system.network_manager_running = False

    install_free(world)

    assert not world.paths.wifi_config.exists()
    programs = {c[1] if c[0] == "sudo" else c[0] for c in world.system.commands}
    assert "iw" not in programs
    assert ["sudo", "nmcli", "general", "reload", "conf"] not in world.system.commands
    assert "Wi-Fi" in world.output()


def test_amplifier_config_is_idempotent_and_keeps_other_lines() -> None:
    once = pokedex_setup.amplifier_config(BOOT_CONFIG)
    assert pokedex_setup.amplifier_config(once) is once
    assert "camera_auto_detect=1" in once and "dtoverlay=vc4-kms-v3d,noaudio" in once
    assert once.splitlines()[-2:] == ["[all]", "dtoverlay=max98357a"]
    assert once.count("dtparam=audio=off") == 1


@pytest.mark.parametrize(
    ("line", "wanted"),
    [
        ("dtoverlay=vc4-kms-v3d", "dtoverlay=vc4-kms-v3d,noaudio"),
        ("dtoverlay=vc4-kms-v3d,cma-128", "dtoverlay=vc4-kms-v3d,cma-128,noaudio"),
        ("dtoverlay=vc4-kms-v3d,noaudio", "dtoverlay=vc4-kms-v3d,noaudio"),
        ("dtoverlay=vc4-kms-v3d,noaudio,cma-128", "dtoverlay=vc4-kms-v3d,noaudio,cma-128"),
        ("#dtoverlay=vc4-kms-v3d", "#dtoverlay=vc4-kms-v3d"),
        ("dtoverlay=vc4-kms-v3d-pi5", "dtoverlay=vc4-kms-v3d-pi5"),  # another overlay
    ],
)
def test_amplifier_config_turns_hdmi_sound_off(line: str, wanted: str) -> None:
    # HDMI sound is a second card that can take card 0 from the amplifier at boot.
    text = BOOT_CONFIG.replace("dtoverlay=vc4-kms-v3d", line)

    once = pokedex_setup.amplifier_config(text)

    assert wanted in once.splitlines()
    assert pokedex_setup.amplifier_config(once) is once


def test_amplifier_config_adds_no_kms_overlay_when_there_is_none() -> None:
    text = BOOT_CONFIG.replace("dtoverlay=vc4-kms-v3d\n", "")
    assert "vc4-kms-v3d" not in pokedex_setup.amplifier_config(text)


def test_an_upgrade_turns_hdmi_sound_off_with_one_reboot(world: World) -> None:
    install_free(world)
    # A device installed before HDMI sound was turned off: the amplifier lines only.
    text = world.paths.boot_config.read_text().replace(",noaudio", "")
    world.paths.boot_config.write_text(text)

    assert world.run(**NON_INTERACTIVE_FREE) == REBOOT_NEEDED
    assert "dtoverlay=vc4-kms-v3d,noaudio" in world.paths.boot_config.read_text()
    assert "set up I2S amplifier as the only sound card; they work after a reboot" in world.output()

    world.system.reboot()
    assert world.run(**NON_INTERACTIVE_FREE) == OK
    assert "rebooted since" in world.output()


# ── Questions, flags and the environment ─────────────────────────────────────


def test_everything_works_non_interactively_from_flags_and_environment(world: World) -> None:
    world.env = dict(FREE_ENV)
    world.vision.replies = ["Blue"]

    assert world.run(**NON_INTERACTIVE_FREE) == OK

    assert world.prompts == []
    config = world.config()
    assert config.recognition.preset == "free"
    assert config.language.boot == Language.IT
    assert world.env_file() == FREE_ENV
    assert world.vision_envs == [FREE_ENV]
    prompt, jpeg = world.vision.asked[0]
    assert jpeg == pokedex_setup.solid_jpeg() and prompt == pokedex_setup.CHECK_PROMPT
    assert (world.data_dir / "terms-accepted").read_text().strip() == pokedex_setup.TERMS_VERSION


def test_interactive_setup_asks_every_question_with_free_first(world: World) -> None:
    world.answers = ["yes", "", "paid", "fr"]  # Enter at the preset: no default, ask again
    world.secrets = [OPENAI_KEY]
    world.vision.replies = ["Blue"]

    assert world.run() == OK

    assert world.prompts[0] == "Type yes to accept: "
    assert world.prompts[1] == world.prompts[2] == "Preset [free/paid]: "
    assert world.prompts[3].startswith("Language [en/fr/it")
    assert world.prompts[4] == "OpenAI API key: "
    shown = world.output()
    assert shown.index("  free: Cloudflare") < shown.index("  paid: OpenAI")
    assert world.config().recognition.preset == "paid"
    assert world.config().language.boot == Language.FR
    assert world.env_file() == {"OPENAI_API_KEY": OPENAI_KEY}


def test_terms_prompt_links_to_the_readme_legal_section(world: World) -> None:
    world.answers = ["no"]
    world.run()
    link = "https://github.com/dnamat88/diy-pokedex#credits--legal"
    assert link in world.output()
    # The anchor must still exist: the README heading it points at.
    assert "\n## Credits & Legal\n" in (pokedex_setup.CLONE / "README.md").read_text()


def test_terms_not_accepted_stop_setup(world: World) -> None:
    world.answers = ["no"]
    assert world.run() == FAILED
    assert "terms not accepted" in world.output()
    assert not (world.data_dir / "terms-accepted").exists()


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"preset": "free"}, "non-interactive: pass --accept-terms"),
        ({"accept_terms": True}, "non-interactive: pass --preset free or --preset paid"),
        ({"accept_terms": True, "preset": "free"}, "CLOUDFLARE_API_TOKEN is not set"),
        ({"accept_terms": True, "preset": "cheap"}, "--preset cheap: choose one of"),
    ],
)
def test_non_interactive_setup_names_what_is_missing(
    world: World, options: dict[str, object], message: str
) -> None:
    assert world.run(interactive=False, **options) == FAILED
    assert message in world.output()
    assert world.prompts == []


def test_the_boot_language_defaults_to_the_example_when_not_given(world: World) -> None:
    world.env = dict(FREE_ENV)
    world.vision.replies = ["Blue"]
    assert world.run(accept_terms=True, preset="free", interactive=False) == OK
    assert world.config().language.boot == Language.EN


# ── Credential check ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("error", "cause"),
    [
        (VisionError(401, "Unauthorized"), "Cloudflare refused the token or the Account ID"),
        (VisionError(404, "Not Found"), "Cloudflare does not know this Account ID"),
        (VisionError(429, "Too Many Requests"), "today's free allowance is used up"),
        (VisionError(None, "URLError"), "could not reach api.cloudflare.com"),
        (OSError("down"), "could not reach api.cloudflare.com (OSError)"),
        (VisionError(200, "unexpected response shape"), "unexpected answer"),
    ],
)
def test_a_failed_check_names_the_cause_and_asks_again(
    world: World, error: Exception, cause: str
) -> None:
    world.answers = ["yes", "free", ""]
    world.secrets = [TOKEN, ACCOUNT, "", ""]  # then Enter twice: keep what was typed
    world.vision.replies = [error, "Blue"]

    assert world.run() == OK

    failed = [line for line in world.output().splitlines() if line.startswith("✘ ")]
    assert len(failed) == 1 and cause in failed[0]
    assert len(world.vision.asked) == 2
    assert world.prompts[-2:] == [
        "Cloudflare API token (Enter keeps the current one): ",
        "Cloudflare Account ID (Enter keeps the current one): ",
    ]
    assert world.env_file() == FREE_ENV


def test_a_secret_with_spaces_is_asked_again_before_any_call(world: World) -> None:
    world.answers = ["yes", "free", ""]
    world.secrets = [f"{TOKEN} x", ACCOUNT, TOKEN, ""]
    world.vision.replies = ["Blue"]

    assert world.run() == OK

    assert "the Cloudflare API token has spaces or quotes" in world.output()
    assert len(world.vision.asked) == 1
    assert world.env_file() == FREE_ENV


def test_ctrl_d_at_a_question_is_an_interruption(world: World) -> None:
    def end_of_input(prompt: str) -> str:
        raise EOFError

    world._ask = end_of_input  # type: ignore[method-assign]
    assert world.run() == FAILED
    assert "✘ Terms (0.0 s): interrupted" in world.output()


def test_the_log_writes_the_home_directory_as_a_tilde(world: World) -> None:
    world.data_dir.mkdir()
    log = pokedex_setup.SetupLog(world.data_dir / "setup.log", io.StringIO())
    log.say(f"PermissionError: {Path.home() / 'somewhere'}")
    assert world.log() == "PermissionError: ~/somewhere\n"


def test_a_malformed_account_id_is_caught_before_any_call(world: World) -> None:
    world.answers = ["yes", "free", ""]
    world.secrets = [TOKEN, "my-account", "", ACCOUNT]
    world.vision.replies = ["Blue"]

    assert world.run() == OK

    assert "the Account ID does not look right" in world.output()
    assert len(world.vision.asked) == 1


@pytest.mark.parametrize(
    ("status", "cause"),
    [(401, "the API key was refused"), (429, "add prepaid credit")],
)
def test_the_paid_preset_names_its_own_causes(world: World, status: int, cause: str) -> None:
    world.env = {"OPENAI_API_KEY": OPENAI_KEY}
    world.vision.replies = [VisionError(status)]
    assert world.run(accept_terms=True, preset="paid", interactive=False) == FAILED
    assert cause in world.output()
    assert not world.paths.env_file.exists()


# ── Secrets ──────────────────────────────────────────────────────────────────


def test_the_env_file_is_private_and_secrets_reach_no_other_file(world: World) -> None:
    world.answers = ["yes", "free", ""]
    world.secrets = [TOKEN, ACCOUNT, "", ""]
    # A failure whose message carries a secret, as a careless library might write.
    world.vision.replies = [VisionError(None, f"bad url /accounts/{ACCOUNT}"), "Blue"]

    assert world.run() == OK

    assert stat.S_IMODE(world.paths.env_file.stat().st_mode) == 0o600
    assert stat.S_IMODE(world.paths.env_file.parent.stat().st_mode) == 0o700
    for secret in (TOKEN, ACCOUNT):
        assert secret not in world.paths.config.read_text()
        assert secret not in world.log()
        assert secret not in world.output()


def test_an_unexpected_error_is_a_clean_failure_with_secrets_masked(world: World) -> None:
    world.env = dict(FREE_ENV)
    world.vision.replies = [ValueError(f"boom {TOKEN}")]

    assert world.run(**NON_INTERACTIVE_FREE) == FAILED

    assert "✘ Credentials (0.0 s): ValueError: boom ***" in world.output()
    assert TOKEN not in world.log() and TOKEN not in world.output()


def test_the_env_file_is_mode_600_even_with_a_loose_umask(world: World) -> None:
    import os

    old = os.umask(0)
    try:
        install_free(world)
    finally:
        os.umask(old)
    assert stat.S_IMODE(world.paths.env_file.stat().st_mode) == 0o600


# ── Reruns and --reconfigure ─────────────────────────────────────────────────


def test_a_rerun_skips_every_finished_step_and_overwrites_nothing(world: World) -> None:
    install_free(world)
    files = [world.paths.config, world.paths.env_file, world.data_dir / "terms-accepted"]
    before = [(f.read_bytes(), f.stat().st_mtime_ns) for f in files]

    world.system.commands.clear()

    assert world.run(interactive=True) == OK  # interactive, yet it asks nothing

    assert world.prompts == []
    assert len(world.vision.asked) == 1
    assert [(f.read_bytes(), f.stat().st_mtime_ns) for f in files] == before
    assert "config.toml kept" in world.output()
    assert world.downloader.requests == [voice_url(name) for name in VOICE_BYTES]  # first run
    assert "Dex complete, kept" in world.output()
    # Only the self-test and the restart (how an upgrade takes effect) run again.
    assert world.system.changes() == [
        ["sudo", "systemctl", "stop", "pokedex.service"],
        ["sudo", "systemctl", "restart", "pokedex.service"],
    ]


def test_a_flag_that_would_be_ignored_asks_for_reconfigure(world: World) -> None:
    install_free(world)
    before = world.paths.config.read_bytes()

    assert world.run(preset="paid", interactive=False) == FAILED

    assert "--preset would be ignored: add --reconfigure" in world.output()
    assert world.paths.config.read_bytes() == before


def test_a_hand_edited_preset_without_its_secret_asks_for_reconfigure(world: World) -> None:
    install_free(world)
    text = world.paths.config.read_text().replace('preset = "free"', 'preset = "paid"')
    world.paths.config.write_text(text)

    assert world.run(interactive=False) == FAILED

    assert "has no OPENAI_API_KEY for preset paid: run ./setup.sh --reconfigure" in world.output()
    assert world.env_file() == FREE_ENV


def test_reconfigure_changes_preset_credentials_and_language(world: World) -> None:
    install_free(world)
    world.paths.config.write_text(
        world.paths.config.read_text().replace("cache_cap_mb = 500", "cache_cap_mb = 300")
    )
    world.env = {"OPENAI_API_KEY": OPENAI_KEY}
    world.vision.replies = ["Blue"]

    result = world.run(preset="paid", language=Language.FR, reconfigure=True, interactive=False)

    assert result == OK
    config = world.config()
    assert (config.recognition.preset, config.language.boot) == ("paid", Language.FR)
    assert config.reading.cache_cap_mb == 300  # a hand edit survives
    assert world.env_file() == {"OPENAI_API_KEY": OPENAI_KEY}
    assert stat.S_IMODE(world.paths.env_file.stat().st_mode) == 0o600


def test_interactive_reconfigure_keeps_what_enter_keeps(world: World) -> None:
    install_free(world)
    world.answers = ["", "en"]  # keep the preset, change the Language
    world.secrets = ["", ""]  # keep both secrets
    world.vision.replies = ["Blue"]

    assert world.run(reconfigure=True) == OK

    assert world.prompts[0] == "Preset [free/paid, Enter keeps free]: "
    assert world.config().language.boot == Language.EN
    assert world.env_file() == FREE_ENV
    assert len(world.vision.asked) == 2  # the kept secrets are checked again


# ── Output, summary and log ──────────────────────────────────────────────────


def test_failure_output_and_log_end_with_the_phase_and_retry_command(world: World) -> None:
    world.env = dict(FREE_ENV)
    world.vision.replies = [VisionError(401)]

    assert world.run(**NON_INTERACTIVE_FREE) == FAILED

    last = (
        "Setup stopped in phase Credentials. Fix the cause above, then run: "
        "./setup.sh --accept-terms --preset free --language it --non-interactive"
    )
    assert world.output().splitlines()[-1] == last
    assert world.log().splitlines()[-1] == last
    assert "  ✘ Credentials" in world.output()


def test_the_summary_shows_every_phase_with_its_time_including_setup_sh(world: World) -> None:
    world.env = dict(FREE_ENV)
    world.vision.replies = ["Blue"]

    world.run(bootstrap=(("Prerequisites", 3.0), ("Python", 125.0)), **NON_INTERACTIVE_FREE)

    summary = world.output().split("Setup summary")[1]
    for name in ("Prerequisites", "Python", "Interfaces", "Terms", "Settings", "Credentials"):
        assert f"✔ {name}" in summary
    assert "2 min 05 s" in summary
    assert "Total" in summary


def test_the_log_records_each_run(world: World) -> None:
    install_free(world)
    world.run(interactive=False)
    log = world.log()
    assert log.count("=== setup started 2026-01-01T00:00:00+00:00") == 2
    assert "✔ Credentials" in log


# ── Voices ───────────────────────────────────────────────────────────────────


def voices_dir(world: World) -> Path:
    return world.data_dir / "voices"


def test_voices_are_downloaded_at_the_pinned_revision_and_verified(world: World) -> None:
    install_free(world)

    assert world.downloader.requests == [voice_url(name) for name in VOICE_BYTES]
    assert all(
        f"/resolve/{pokedex_setup.VOICES_REVISION}/" in url for url in world.downloader.requests
    )
    for name, data in VOICE_BYTES.items():
        assert (voices_dir(world) / name).read_bytes() == data
    assert not list(voices_dir(world).glob("*.part"))
    assert "✔ xx_XX-alpha-medium.onnx: 0.0 MB, sha256 verified" in world.output()


def test_a_checksum_mismatch_fails_the_phase_and_keeps_nothing(world: World) -> None:
    world.downloader.files[voice_url("yy_YY-beta-low.onnx")] = b"not the pinned bytes"
    world.env = dict(FREE_ENV)
    world.vision.replies = ["Blue"]

    assert world.run(**NON_INTERACTIVE_FREE) == FAILED

    assert (
        "✘ Voices" in world.output() and "yy_YY-beta-low.onnx: checksum mismatch" in world.output()
    )
    assert not (voices_dir(world) / "yy_YY-beta-low.onnx").exists()
    assert not list(voices_dir(world).glob("*.part"))
    assert "· Prefetch" in world.output() and "· Start" in world.output()


def test_a_dropped_download_is_resumed_by_a_rerun_without_fetching_twice(world: World) -> None:
    world.downloader.drop_at = voice_url("yy_YY-beta-low.onnx")
    world.env = dict(FREE_ENV)
    world.vision.replies = ["Blue"]
    assert world.run(**NON_INTERACTIVE_FREE) == FAILED
    assert "could not download yy_YY-beta-low.onnx (ConnectionResetError)" in world.output()
    assert not list(voices_dir(world).glob("*.part"))

    world.downloader.drop_at = None
    world.downloader.requests.clear()
    assert world.run(interactive=False) == OK

    assert world.downloader.requests == [
        voice_url("yy_YY-beta-low.onnx"),
        voice_url("yy_YY-beta-low.onnx.json"),
    ]


def test_a_damaged_voice_file_is_downloaded_again(world: World) -> None:
    install_free(world)
    (voices_dir(world) / "xx_XX-alpha-medium.onnx").write_bytes(b"damaged")
    world.downloader.requests.clear()

    assert world.run(interactive=False) == OK

    assert world.downloader.requests == [voice_url("xx_XX-alpha-medium.onnx")]
    assert (voices_dir(world) / "xx_XX-alpha-medium.onnx").read_bytes() == VOICE_BYTES[
        "xx_XX-alpha-medium.onnx"
    ]


def test_the_real_pins_name_the_voices_of_the_example_config() -> None:
    example = config_module.load(ROOT / "config.example.toml")
    assert [v.model for v in pokedex_setup.VOICES] == [
        example.language.voices[language].model for language in Language
    ]
    assert len(pokedex_setup.VOICES_REVISION) == 40
    for voice in pokedex_setup.VOICES:
        for name, sha256 in voice.files():
            assert name.startswith(voice.model) and len(sha256) == 64
            int(sha256, 16)  # hexadecimal
        assert voice.folder.endswith(voice.model.split("-", 1)[1].replace("-", "/"))
        assert voice.credit


# ── Prefetch ─────────────────────────────────────────────────────────────────


def test_prefetch_fills_the_dex_with_a_progress_bar(world: World) -> None:
    install_free(world)

    assert dex_module.is_complete(world.data_dir)
    assert f"{SPECIES_COUNT}/{SPECIES_COUNT} Species" in world.output()
    assert (
        "✔ Prefetch" in world.output() and f"Dex filled: {SPECIES_COUNT} Species" in world.output()
    )


def test_with_the_free_preset_prefetch_embeds_with_the_saved_secrets(world: World) -> None:
    install_free(world)

    assert dex_module.has_embeddings(world.data_dir)
    assert world.embedder.embedded  # every Form with an Artwork
    assert world.embedder_envs[-1] == FREE_ENV  # read back from the env file
    assert f"Dex filled: {SPECIES_COUNT} Species, with embeddings" in world.output()


def test_with_the_paid_preset_prefetch_embeds_nothing(world: World) -> None:
    world.env = {"OPENAI_API_KEY": OPENAI_KEY}
    world.vision.replies = ["Blue"]
    assert world.run(accept_terms=True, preset="paid", language="en", interactive=False) == OK

    assert dex_module.is_complete(world.data_dir)
    assert not dex_module.has_embeddings(world.data_dir)
    assert world.embedder.embedded == []
    assert f"Dex filled: {SPECIES_COUNT} Species" in world.output()
    assert "with embeddings" not in world.output()


def test_an_embedding_failure_names_its_cause_and_a_rerun_resumes(world: World) -> None:
    world.embedder.failure = VisionError(429, "quota")
    world.env = dict(FREE_ENV)
    world.vision.replies = ["Blue"]

    assert world.run(**NON_INTERACTIVE_FREE) == FAILED
    assert "the embeddings stopped (HTTP 429: today's free allowance is used up" in world.output()
    assert not world.system.active

    world.embedder.failure = None
    assert world.run(interactive=False) == OK
    assert dex_module.has_embeddings(world.data_dir)


def test_switching_to_the_free_preset_refills_a_dex_without_embeddings(world: World) -> None:
    world.env = {"OPENAI_API_KEY": OPENAI_KEY}
    world.vision.replies = ["Blue"]
    assert world.run(accept_terms=True, preset="paid", language="en", interactive=False) == OK
    world.env = dict(FREE_ENV)
    world.vision.replies = ["Blue"]

    assert world.run(preset="free", reconfigure=True, interactive=False) == OK

    assert "Dex rebuilt with embeddings" in world.output()
    assert dex_module.has_embeddings(world.data_dir)


def test_the_service_is_not_started_before_prefetch_completes(world: World) -> None:
    world.pokeapi.drop_at = "pokemon-species/2"
    world.env = dict(FREE_ENV)
    world.vision.replies = ["Blue"]

    assert world.run(**NON_INTERACTIVE_FREE) == FAILED

    assert "PokeAPI stopped answering (ConnectionResetError): rerun to resume" in world.output()
    systemd = [c for c in world.system.changes() if "systemctl" in c]
    assert systemd == [] and not world.paths.service_file.exists()
    assert not world.system.active and not world.system.enabled
    for later in ("Service", "Self-test", "Start"):
        assert f"· {later}" in world.output()

    world.pokeapi.drop_at = None
    assert world.run(interactive=False) == OK
    assert "Dex resumed and completed" in world.output()
    assert world.system.active


def test_an_upgrade_rebuilds_the_dex_only_on_schema_change_and_keeps_the_readings(
    world: World,
) -> None:
    install_free(world)
    reading = world.data_dir / "readings" / "invented.wav"
    reading.parent.mkdir()
    reading.write_bytes(b"invented audio")
    world.pokeapi.requests.clear()

    assert world.run(interactive=False) == OK  # same schema: nothing fetched
    assert world.pokeapi.requests == []

    with sqlite3.connect(world.data_dir / dex_module.DEX_FILE) as db:  # an older Dex
        db.execute("UPDATE meta SET value = '1' WHERE key = 'schema_version'")
    db.close()
    service_up_while_fetching = []
    resource = world.pokeapi.resource

    def watched(path: str) -> dict[str, object]:
        service_up_while_fetching.append(world.system.active)
        return resource(path)

    world.pokeapi.resource = watched  # type: ignore[method-assign]

    assert world.run(interactive=False) == OK

    assert f"Dex rebuilt (schema 1 → {dex_module.SCHEMA_VERSION})" in world.output()
    assert dex_module.stored_version(world.data_dir) == dex_module.SCHEMA_VERSION
    assert service_up_while_fetching and not any(service_up_while_fetching)
    assert reading.read_bytes() == b"invented audio"
    assert world.system.active  # restarted at the end


# ── Service, self-test and start ─────────────────────────────────────────────


def test_the_service_runs_as_the_cloner_and_restarts_on_failure(world: World) -> None:
    install_free(world)

    unit = world.paths.service_file.read_text()
    for line in (
        "User=cloner",
        "Restart=on-failure",
        f"EnvironmentFile={world.paths.env_file}",
        f"WorkingDirectory={world.paths.clone}",
        f"ExecStart={world.paths.clone}/.venv/bin/python -m pokedex"
        f" --config {world.paths.config} run",
        "WantedBy=multi-user.target",
    ):
        assert line in unit.splitlines()
    assert TOKEN not in unit and ACCOUNT not in unit  # secrets stay in the env file
    assert world.system.enabled and world.system.active
    assert ["sudo", "systemctl", "daemon-reload"] in world.system.commands


def test_the_polkit_rule_allows_the_cloner_power_off_only(world: World) -> None:
    install_free(world)

    rule = world.paths.polkit_rule.read_text()
    assert set(re.findall(r'action\.id == "([^"]+)"', rule)) == {
        "org.freedesktop.login1.power-off",
        "org.freedesktop.login1.power-off-multiple-sessions",
    }
    assert re.findall(r'subject\.user == "([^"]+)"', rule) == ["cloner"]
    assert rule.count("polkit.Result.YES") == 1 and "polkit.Result.AUTH" not in rule


def test_missing_groups_are_added_once(world: World) -> None:
    world.system.groups = {"cloner"}
    install_free(world)
    assert ["sudo", "usermod", "-aG", "gpio,spi,video,audio", "cloner"] in world.system.commands
    world.system.commands.clear()

    assert world.run(interactive=False) == OK

    assert not any("usermod" in c for c in world.system.commands)
    assert "already in place" in world.output()


def test_the_self_test_runs_with_the_service_stopped_and_shows_each_check(world: World) -> None:
    install_free(world)
    assert world.run(interactive=False) == OK  # the service is up from the first run

    assert world.system.selftest_while_active == [False, False]
    assert "  ✔ Startup: 1.20 s (budget 5 s)" in world.output()
    assert "✔ Self-test" in world.output() and "Self-test: 7/7 ✔" in world.output()


def test_a_failed_self_test_names_the_checks_and_starts_nothing(world: World) -> None:
    world.system.selftest = pokedex_setup.Completed(
        1, "✔ Startup: 1.20 s\n✘ Camera: RuntimeError: no camera\nSelf-test: 6/7 ✔\n", ""
    )
    world.env = dict(FREE_ENV)
    world.vision.replies = ["Blue"]

    assert world.run(**NON_INTERACTIVE_FREE) == FAILED

    assert "✘ Self-test" in world.output() and "✘ Camera: see the lines above" in world.output()
    assert not world.system.active
    assert world.output().splitlines()[-1].startswith("Setup stopped in phase Self-test.")


def test_a_service_that_dies_at_once_fails_the_start_phase(world: World) -> None:
    world.system.crash_on_start = True
    world.env = dict(FREE_ENV)
    world.vision.replies = ["Blue"]

    assert world.run(**NON_INTERACTIVE_FREE) == FAILED

    assert "pokedex.service is failed after starting: see why with journalctl" in world.output()
    assert pokedex_setup.START_SETTLE_S in world.clock.slept


def test_the_end_shows_times_with_downloads_apart_then_credits_then_the_invitation(
    world: World,
) -> None:
    world.env = dict(FREE_ENV)
    world.vision.replies = ["Blue"]
    bootstrap = (("Prerequisites", 3.0), ("Packages", 60.0), ("Python", 120.0))

    assert world.run(bootstrap=bootstrap, **NON_INTERACTIVE_FREE) == OK

    out = world.output()
    summary = out.split("Setup summary")[1].split("Voice credits")[0]
    rows = {line.split()[1]: line for line in summary.strip().splitlines()}
    for name in ("Packages", "Python", "Voices", "Prefetch"):
        assert rows[name].endswith("download")
    for name in ("Prerequisites", "Interfaces", "Service", "Self-test", "Start"):
        assert not rows[name].endswith("download")
    # Without downloads: Prerequisites 3 s + Start's 3 s settle; the other phases take no time.
    assert re.search(r"Total +6\.0 s  without downloads", summary)
    assert re.search(r"Downloads +3 min \d\d s  Packages, Python, Voices, Prefetch", summary)
    for voice in VOICES:
        assert f"  {voice.model}: {voice.credit}" in out
    assert out.index("Setup summary") < out.index("Voice credits")
    assert out.splitlines()[-1] == "Press the button and point at a Pokémon"
    assert world.log().splitlines()[-1] == "Press the button and point at a Pokémon"


# ── Uninstall ────────────────────────────────────────────────────────────────


def test_uninstall_removes_exactly_the_listed_items_asking_before_the_data(world: World) -> None:
    install_free(world)
    clone_files = [world.paths.config, world.paths.example, world.paths.boot_config]
    kept = [f.read_bytes() for f in clone_files]
    world.system.commands.clear()
    world.answers = ["yes"]

    assert world.run(uninstall=True) == OK

    assert world.prompts == ["Type yes to delete it: "]
    for gone in (world.paths.service_file, world.paths.polkit_rule, world.paths.env_file):
        assert not gone.exists()
    assert not world.paths.env_file.parent.exists()
    assert not world.data_dir.exists()
    assert [f.read_bytes() for f in clone_files] == kept  # the clone and config.txt stay
    assert world.system.changes() == [
        ["sudo", "systemctl", "disable", "--now", "pokedex.service"],
        ["sudo", "rm", "-f", str(world.paths.service_file)],
        ["sudo", "systemctl", "daemon-reload"],
        ["sudo", "rm", "-f", str(world.paths.polkit_rule)],
    ]
    assert {"gpio", "spi", "video", "audio"} <= world.system.groups
    assert world.output().splitlines()[-1].startswith("Uninstalled. Left in place: apt packages")


@pytest.mark.parametrize(("answers", "interactive"), [(["no"], True), ([], False)])
def test_uninstall_keeps_the_data_directory_unless_told_yes(
    world: World, answers: list[str], interactive: bool
) -> None:
    install_free(world)
    world.answers = answers

    assert world.run(uninstall=True, interactive=interactive) == OK

    assert dex_module.is_complete(world.data_dir)
    assert not world.paths.service_file.exists() and not world.paths.env_file.exists()
    assert "kept" in world.output()


def test_uninstall_on_a_device_without_an_install_changes_nothing(world: World) -> None:
    assert world.run(uninstall=True, interactive=False) == OK

    assert world.system.changes() == []
    assert "· no pokedex.service installed" in world.output()
    assert "· no polkit rule installed" in world.output()
