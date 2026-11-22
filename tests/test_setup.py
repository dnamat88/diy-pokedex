"""Setup (``python -m pokedex setup``) against fakes: phases, questions, files, secrets."""

import io
import stat
from collections.abc import Mapping
from pathlib import Path

import pytest

from pokedex import config as config_module
from pokedex import setup as pokedex_setup
from pokedex.config import VisionPreset
from pokedex.language import Language
from pokedex.ports import VisionError
from pokedex.setup import FAILED, OK, REBOOT_NEEDED, Options, Paths, Terminal
from tests.conftest import ROOT
from tests.fakes import FakeClock, FakeSystem, FakeVision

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
        )
        self.paths.boot_config.write_text(BOOT_CONFIG)
        self.system = FakeSystem(spi=True, camera=True)
        self.vision = FakeVision()
        self.vision_envs: list[dict[str, str]] = []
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

        return pokedex_setup.setup(
            Options(**options),  # type: ignore[arg-type]
            self.paths,
            system=self.system,
            vision_for=vision_for,
            clock=FakeClock(),
            terminal=Terminal(ask=self._ask, ask_secret=self._ask_secret, out=self.out),
            env=self.env,
            started_at="2026-01-01T00:00:00+00:00",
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
    assert world.system.changes() == []
    assert "already on" in world.output()


def test_no_raspi_config_is_a_clear_failure(world: World) -> None:
    world.system.missing.add("raspi-config")
    assert world.run(**NON_INTERACTIVE_FREE) == FAILED
    assert "raspi-config not found: setup runs on Raspberry Pi OS" in world.output()


def test_amplifier_config_is_idempotent_and_keeps_other_lines() -> None:
    once = pokedex_setup.amplifier_config(BOOT_CONFIG)
    assert pokedex_setup.amplifier_config(once) is once
    assert "camera_auto_detect=1" in once and "dtoverlay=vc4-kms-v3d" in once
    assert once.splitlines()[-2:] == ["[all]", "dtoverlay=max98357a"]
    assert once.count("dtparam=audio=off") == 1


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
    jpeg, prompt = world.vision.asked[0]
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

    assert world.run(interactive=True) == OK  # interactive, yet it asks nothing

    assert world.prompts == []
    assert len(world.vision.asked) == 1
    assert [(f.read_bytes(), f.stat().st_mtime_ns) for f in files] == before
    assert "config.toml kept" in world.output()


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
