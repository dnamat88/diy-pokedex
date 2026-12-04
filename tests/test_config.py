import ast
import tomllib
from pathlib import Path

import pytest

from pokedex import config
from pokedex.config import ConfigError
from pokedex.language import Language

ROOT = Path(__file__).parent.parent
EXAMPLE = ROOT / "config.example.toml"


def example() -> dict:
    with EXAMPLE.open("rb") as f:
        return tomllib.load(f)


def test_the_example_config_loads() -> None:
    loaded = config.load(EXAMPLE)
    assert loaded.language.boot is Language.EN
    assert loaded.language.voices[Language.FR].speaker == "pierre"
    assert loaded.language.voices[Language.EN].speaker is None
    assert loaded.gestures.hold_s == 1.0
    assert loaded.paths.data_dir == Path.home() / ".local/share/pokedex"


def test_a_missing_file_says_to_copy_the_example(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="config.example.toml"):
        config.load(tmp_path / "config.toml")


def test_an_unknown_setting_is_rejected() -> None:
    raw = example()
    raw["gestures"]["hold_seconds"] = 1.0  # a typo of hold_s
    with pytest.raises(ConfigError, match="gestures.hold_seconds"):
        config.parse(raw)


def test_a_missing_setting_is_rejected() -> None:
    raw = example()
    del raw["display"]["rotation"]
    with pytest.raises(ConfigError, match="display.rotation: missing"):
        config.parse(raw)


def test_an_unsupported_boot_language_is_rejected() -> None:
    raw = example()
    raw["language"]["boot"] = "de"
    with pytest.raises(ConfigError, match="language.boot"):
        config.parse(raw)


def test_the_preset_must_be_one_of_the_presets() -> None:
    raw = example()
    raw["recognition"]["preset"] = "other"
    with pytest.raises(ConfigError, match="recognition.preset"):
        config.parse(raw)


def test_only_the_config_module_reads_configuration() -> None:
    readers = {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "pokedex").rglob("*.py")
        if "tomllib" in _imported_modules(path)
    }
    assert readers == {"pokedex/config.py"}


def _imported_modules(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_with_choices_changes_only_the_preset_and_boot_lines() -> None:
    text = (ROOT / "config.example.toml").read_text()
    changed = config.with_choices(text, preset="paid", boot=Language.IT)
    assert config.loads(changed).recognition.preset == "paid"
    assert config.loads(changed).language.boot == Language.IT
    differ = [
        (a, b) for a, b in zip(text.splitlines(), changed.splitlines(), strict=True) if a != b
    ]
    assert [b.split("#")[0].strip() for _, b in differ] == ['boot = "it"', 'preset = "paid"']


def test_with_choices_refuses_a_file_without_the_line_or_an_unknown_preset() -> None:
    with pytest.raises(ConfigError, match="found 0"):
        config.with_choices("a = 1\n", preset="free", boot=Language.EN)
    text = (ROOT / "config.example.toml").read_text()
    with pytest.raises(ConfigError, match="recognition.preset"):
        config.with_choices(text, preset="cheap", boot=Language.EN)


def test_a_config_without_camera_gets_the_default_preview() -> None:
    raw = example()
    del raw["camera"]  # a config.toml from before the Preview; setup keeps it
    assert config.parse(raw).camera.preview_fps == 10.0


def test_a_config_without_no_match_s_gets_the_default() -> None:
    raw = example()
    del raw["timing"]["no_match_s"]  # a config.toml from before No match went over the Preview
    assert config.parse(raw).timing.no_match_s == 3.0


@pytest.mark.parametrize("seconds", [0, -1])
def test_a_no_match_s_that_is_not_positive_is_rejected(seconds: int) -> None:
    raw = example()
    raw["timing"]["no_match_s"] = seconds
    with pytest.raises(ConfigError, match="timing.no_match_s"):
        config.parse(raw)


@pytest.mark.parametrize("fps", [-1, 21])
def test_preview_fps_out_of_range_is_rejected(fps: int) -> None:
    raw = example()
    raw["camera"]["preview_fps"] = fps
    with pytest.raises(ConfigError, match="camera.preview_fps"):
        config.parse(raw)


def test_a_config_without_margin_threshold_gets_the_default() -> None:
    raw = example()
    del raw["recognition"]["margin_threshold"]  # a config.toml from before the embedding search
    assert config.parse(raw).recognition.margin_threshold == config.DEFAULT_MARGIN_THRESHOLD


def test_the_example_margin_threshold_is_the_default() -> None:
    assert example()["recognition"]["margin_threshold"] == config.DEFAULT_MARGIN_THRESHOLD


@pytest.mark.parametrize("margin", [0, -0.1, 1, 2])
def test_a_margin_threshold_out_of_range_is_rejected(margin: float) -> None:
    raw = example()
    raw["recognition"]["margin_threshold"] = margin
    with pytest.raises(ConfigError, match="recognition.margin_threshold"):
        config.parse(raw)
