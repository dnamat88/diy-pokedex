"""The device configuration, loaded once at startup from ``config.toml``.

This is the only module that reads configuration. Everything else receives
the parts of ``Config`` it needs as arguments. Secrets (API key, Cloudflare
token, Account ID) never live here: they come from the environment, through
the env file that systemd loads.
"""

import re
import tomllib
from dataclasses import MISSING, dataclass
from pathlib import Path
from typing import Any

from pokedex.language import Language

# Margin above which the embedding search alone decides a Scan (see recognition.py).
# Measured: no non-Pokémon photo reached 0.032, so 0.035 leaves a little headroom.
DEFAULT_MARGIN_THRESHOLD = 0.035

# The panel takes about 30 ms per picture on a Pi 3B+; more than this only queues up.
MAX_PREVIEW_FPS = 20


class ConfigError(ValueError):
    """``config.toml`` is missing a setting, has an unknown one, or a bad value."""


@dataclass(frozen=True)
class VoiceConfig:
    model: str
    speaker: str | None = None


@dataclass(frozen=True)
class LanguageConfig:
    boot: Language
    voices: dict[Language, VoiceConfig]


@dataclass(frozen=True)
class GestureConfig:
    hold_s: float
    long_hold_s: float


@dataclass(frozen=True)
class VisionPreset:
    base_url: str
    model: str
    api_key_env: str
    account_id_env: str | None = None  # set when ``base_url`` has an ``{account_id}``
    # Send "chat_template_kwargs": {"enable_thinking": false}. Workers AI needs it:
    # without it the reply comes back empty within the token limit.
    disable_thinking: bool = False


@dataclass(frozen=True)
class RecognitionConfig:
    preset: str
    confidence_threshold: float  # only without an embedding search (no Embedder)
    presets: dict[str, VisionPreset]
    # Optional: a config.toml from before the embedding search has none (setup keeps it).
    margin_threshold: float = DEFAULT_MARGIN_THRESHOLD


@dataclass(frozen=True)
class PathsConfig:
    data_dir: Path


@dataclass(frozen=True)
class ReadingConfig:
    cache_cap_mb: int


@dataclass(frozen=True)
class ButtonConfig:
    gpio_pin: int


@dataclass(frozen=True)
class DisplayConfig:
    """The ST7789 panel. The screens are drawn at its size."""

    width: int
    height: int
    rotation: int
    invert: bool
    spi_port: int
    spi_cs: int
    spi_speed_hz: int
    dc_pin: int  # BCM numbering, like every pin here
    reset_pin: int
    backlight_pin: int

    @property
    def size(self) -> tuple[int, int]:
        return self.width, self.height


@dataclass(frozen=True)
class AudioConfig:
    device: str


@dataclass(frozen=True)
class CameraConfig:
    preview_fps: float = 10.0  # Preview pictures/s on Idle and No match; 0 turns it off


@dataclass(frozen=True)
class TimingConfig:
    tick_s: float
    message_timeout_s: float  # Scan failure
    toast_s: float
    turning_off_s: float
    no_match_s: float = 3.0  # No match; short, as the Preview shows under it


@dataclass(frozen=True)
class Config:
    language: LanguageConfig
    gestures: GestureConfig
    recognition: RecognitionConfig
    paths: PathsConfig
    reading: ReadingConfig
    button: ButtonConfig
    display: DisplayConfig
    audio: AudioConfig
    timing: TimingConfig
    camera: CameraConfig = CameraConfig()


def load(path: Path) -> Config:
    """Read and validate ``config.toml``. Raises ``ConfigError`` on any problem."""
    try:
        with path.open("rb") as f:
            raw = tomllib.load(f)
    except FileNotFoundError as e:
        raise ConfigError(f"{path} not found; copy config.example.toml to start") from e
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from e
    return parse(raw)


def loads(text: str) -> Config:
    """Parse and validate ``config.toml`` text. Raises ``ConfigError`` on any problem."""
    try:
        raw = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(str(e)) from e
    return parse(raw)


def with_choices(text: str, *, preset: str, boot: Language) -> str:
    """``config.toml`` text with the preset and boot Language that setup asks for.

    Only those two values change: comments and hand edits stay. Raises
    ``ConfigError`` if either line is not there exactly once, or the result is invalid.
    """
    for key, value in (("preset", preset), ("boot", str(boot))):
        pattern = re.compile(rf'^({key}\s*=\s*)"[^"\n]*"', re.MULTILINE)
        text, count = pattern.subn(lambda m, v=value: f'{m.group(1)}"{v}"', text)
        if count != 1:
            raise ConfigError(f'expected one {key} = "…" line, found {count}')
    loads(text)
    return text


def parse(raw: dict[str, Any]) -> Config:
    t = _Table(raw, "")
    lang = t.table("language")
    voices = lang.table("voices")
    rec = t.table("recognition")
    presets = rec.table("presets")
    config = Config(
        language=LanguageConfig(
            boot=lang.language("boot"),
            voices={
                _language(code): _flat(VoiceConfig, voices.table(code)) for code in voices.keys()
            },
        ),
        gestures=_flat(GestureConfig, t.table("gestures")),
        recognition=RecognitionConfig(
            preset=rec.str("preset"),
            confidence_threshold=rec.float("confidence_threshold"),
            presets={name: _flat(VisionPreset, presets.table(name)) for name in presets.keys()},
            margin_threshold=(
                rec.float("margin_threshold")
                if "margin_threshold" in rec.keys()
                else DEFAULT_MARGIN_THRESHOLD
            ),
        ),
        paths=PathsConfig(data_dir=Path(t.table("paths").str("data_dir")).expanduser()),
        reading=_flat(ReadingConfig, t.table("reading")),
        button=_flat(ButtonConfig, t.table("button")),
        display=_flat(DisplayConfig, t.table("display")),
        audio=_flat(AudioConfig, t.table("audio")),
        timing=_flat(TimingConfig, t.table("timing")),
        # Optional: a config.toml from before the Preview has no [camera] (setup keeps it).
        camera=_flat(CameraConfig, t.table("camera")) if "camera" in t.keys() else CameraConfig(),
    )
    for table in (t, lang, voices, rec, presets):
        table.reject_unknown()
    _check(config)
    return config


def _check(config: Config) -> None:
    missing = set(Language) - set(config.language.voices)
    if missing:
        raise ConfigError(f"language.voices: no Voice for {sorted(missing)}")
    if config.recognition.preset not in config.recognition.presets:
        raise ConfigError(
            f"recognition.preset: {config.recognition.preset!r} is not one of "
            f"{sorted(config.recognition.presets)}"
        )
    if not 0 < config.recognition.margin_threshold < 1:
        raise ConfigError("recognition.margin_threshold: need more than 0 and less than 1")
    if not 0 < config.gestures.hold_s < config.gestures.long_hold_s:
        raise ConfigError("gestures: need 0 < hold_s < long_hold_s")
    if config.timing.no_match_s <= 0:
        raise ConfigError("timing.no_match_s: need more than 0 seconds")
    if not 0 <= config.camera.preview_fps <= MAX_PREVIEW_FPS:
        raise ConfigError(f"camera.preview_fps: need 0 (off) to {MAX_PREVIEW_FPS}")


def _language(code: str) -> Language:
    try:
        return Language(code)
    except ValueError:
        raise ConfigError(f"{code!r} is not one of {[str(lang) for lang in Language]}") from None


def _flat[T](cls: type[T], t: "_Table") -> T:
    """Build a dataclass whose fields are all str / int / float / bool.

    A field with a default (None for an optional str) may be left out.
    """
    values: dict[str, Any] = {}
    for name, field in cls.__dataclass_fields__.items():  # type: ignore[attr-defined]
        optional = field.default is not MISSING
        if optional and name not in t.keys():
            continue
        kind = field.type
        if kind is bool:
            values[name] = t.bool(name)
        elif kind is int:
            values[name] = t.int(name)
        elif kind is float:
            values[name] = t.float(name)
        else:
            values[name] = t.str(name)
    t.reject_unknown()
    return cls(**values)


class _Table:
    """A TOML table that remembers which keys were read, to reject unknown ones."""

    def __init__(self, raw: dict[str, Any], where: str) -> None:
        self._raw = raw
        self._where = where
        self._seen: set[str] = set()

    def keys(self) -> list[str]:
        return list(self._raw)

    def _get(self, key: str) -> Any:
        name = f"{self._where}{key}"
        if key not in self._raw:
            raise ConfigError(f"{name}: missing")
        self._seen.add(key)
        return self._raw[key]

    def table(self, key: str) -> "_Table":
        value = self._get(key)
        if not isinstance(value, dict):
            raise ConfigError(f"{self._where}{key}: expected a table")
        return _Table(value, f"{self._where}{key}.")

    def str(self, key: str) -> str:
        value = self._get(key)
        if not isinstance(value, str):
            raise ConfigError(f"{self._where}{key}: expected text")
        return value

    def bool(self, key: str) -> bool:
        value = self._get(key)
        if not isinstance(value, bool):
            raise ConfigError(f"{self._where}{key}: expected true or false")
        return value

    def int(self, key: str) -> int:
        value = self._get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{self._where}{key}: expected a whole number")
        return value

    def float(self, key: str) -> float:
        value = self._get(key)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ConfigError(f"{self._where}{key}: expected a number")
        return float(value)

    def language(self, key: str) -> Language:
        try:
            return _language(self.str(key))
        except ConfigError as e:
            raise ConfigError(f"{self._where}{key}: {e}") from None

    def reject_unknown(self) -> None:
        unknown = sorted(set(self._raw) - self._seen)
        if unknown:
            raise ConfigError(f"unknown setting(s): {', '.join(self._where + k for k in unknown)}")
