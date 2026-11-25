"""The hardware adapters, on a PC, against stand-ins for their libraries.

The real libraries (st7789, piper, aplay) are replaced by small fakes that
record how they were called. That proves the wiring from config to library;
whether the hardware then behaves is for the device trial and ``selftest``.
"""

import stat
import subprocess
import sys
import threading
import types
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from pokedex.adapters.display import St7789Display
from pokedex.adapters.power import SystemdPower
from pokedex.adapters.speaker import AplaySpeaker
from pokedex.adapters.synth import PiperSynth
from pokedex.config import Config
from pokedex.ports import AudioChunk
from pokedex.screens import fit_to_panel
from tests.fakes import WAIT_S, wait_until

# --- fit_to_panel ----------------------------------------------------------------


def screen() -> Image.Image:
    """A 240×240 screen: red, with a white square in the top-left corner."""
    image = Image.new("RGB", (240, 240), "red")
    image.paste("white", (0, 0, 10, 10))
    return image


def test_a_screen_is_centred_on_a_wider_panel_with_black_bands() -> None:
    panel = fit_to_panel(screen(), 320, 240)
    assert panel.size == (320, 240)
    assert panel.getpixel((0, 120)) == panel.getpixel((319, 120)) == (0, 0, 0)
    assert panel.getpixel((39, 120)) == (0, 0, 0)
    assert panel.getpixel((40, 0)) == (255, 255, 255)  # the screen's corner, 40 px in
    assert panel.getpixel((279, 239)) == (255, 0, 0)  # the screen's last pixel


def test_a_screen_the_size_of_the_panel_is_unchanged() -> None:
    image = screen()
    assert fit_to_panel(image, 240, 240) is image


def test_a_smaller_panel_shows_the_centre_of_the_screen() -> None:
    panel = fit_to_panel(screen(), 200, 200)
    assert panel.size == (200, 200)
    assert panel.getcolors() == [(200 * 200, (255, 0, 0))]  # the white corner is cut off


# --- Display ---------------------------------------------------------------------


class FakePanel:
    made: list["FakePanel"] = []
    events: list[str] = []  # shared with FakeLines: the order things happen in

    def __init__(self, **settings: Any) -> None:
        self.settings = settings
        self.backlight: bool | None = None
        self.images: list[Image.Image] = []
        FakePanel.made.append(self)
        FakePanel.events.append("panel init")

    def set_backlight(self, on: bool) -> None:
        self.backlight = on

    def display(self, image: Image.Image) -> None:
        self.images.append(image)

    # What the adapter's fast path uses after the first image.
    _dc = 25

    def image_to_data(self, image: Image.Image, rotation: int) -> bytes:
        return bytes(2 * image.width * image.height)  # RGB565: two bytes a pixel

    def set_window(self, x0: int, y0: int, x1: int, y1: int) -> None:
        self.window = (x0, y0, x1, y1)

    def set_pin(self, pin: int, value: bool) -> None:
        self.pins = (pin, value)

    @property
    def _spi(self) -> "FakePanel":
        return self

    def writebytes2(self, data: bytes) -> None:
        self.written = len(data)


class FakeLines:
    """A gpiod line request: records each value the reset pin is driven to."""

    def __init__(self, pin: int, settings: dict[str, Any]) -> None:
        self.pin = pin
        FakePanel.events.append(f"rst {settings['output_value']}")

    def set_value(self, offset: int, value: str) -> None:
        assert offset == self.pin
        FakePanel.events.append(f"rst {value}")


@pytest.fixture
def fake_st7789(monkeypatch: pytest.MonkeyPatch) -> type[FakePanel]:
    FakePanel.made = []
    FakePanel.events = []
    monkeypatch.setitem(sys.modules, "st7789", types.SimpleNamespace(ST7789=FakePanel))
    line = types.SimpleNamespace(
        Direction=types.SimpleNamespace(OUTPUT="output"),
        Value=types.SimpleNamespace(ACTIVE="high", INACTIVE="low"),
    )
    monkeypatch.setitem(sys.modules, "gpiod", types.SimpleNamespace(LineSettings=dict, line=line))
    monkeypatch.setitem(sys.modules, "gpiod.line", line)
    monkeypatch.setitem(
        sys.modules,
        "gpiodevice",
        types.SimpleNamespace(get_pin=lambda pin, label, s: (FakeLines(pin, s), pin)),
    )
    return FakePanel


def test_the_display_opens_the_panel_with_the_configured_wiring(
    config: Config, fake_st7789: type[FakePanel]
) -> None:
    display = St7789Display(config.display)
    assert fake_st7789.made == []  # nothing happens before the first screen
    display.show(screen())
    (panel,) = fake_st7789.made
    d = config.display
    assert panel.settings == {
        "port": d.spi_port,
        "cs": d.spi_cs,
        "dc": d.dc_pin,
        "rst": None,  # the adapter owns the reset pin
        "backlight": d.backlight_pin,
        "width": d.width,
        "height": d.height,
        "rotation": d.rotation,
        "invert": d.invert,
        "spi_speed_hz": d.spi_speed_hz,
    }
    assert panel.backlight is True


def test_the_panel_is_brought_out_of_reset_before_the_driver_sets_it_up(
    config: Config, fake_st7789: type[FakePanel]
) -> None:
    # Found on the device: the driver claims RST low and never raises it, so the
    # panel ignores its setup and shows only the backlight.
    St7789Display(config.display).show(screen())
    assert fake_st7789.events == ["rst low", "rst high", "panel init"]


def test_the_display_shows_each_screen_fitted_to_the_panel_and_opens_it_once(
    config: Config, fake_st7789: type[FakePanel]
) -> None:
    display = St7789Display(config.display)
    display.show(screen())
    display.show(screen())
    (panel,) = fake_st7789.made
    # The first image fills the whole panel, black bands included.
    assert [image.size for image in panel.images] == [(320, 240)]
    # After that only the centred 240×240 screen is sent, as pixel data (DC high).
    assert panel.window == (40, 0, 279, 239)
    assert panel.pins == (25, True)
    assert panel.written == 240 * 240 * 2


# --- Synth -----------------------------------------------------------------------


class FakeSession:
    """An onnxruntime InferenceSession: records the model and the options it was made with."""

    made: list["FakeSession"] = []

    def __init__(self, path: str, sess_options: Any, providers: list[str]) -> None:
        self.path = path
        self.options = sess_options
        self.providers = providers
        FakeSession.made.append(self)


class FakeVoice:
    def __init__(self, session: FakeSession, config: Any) -> None:
        self.session = session
        self.config = config

    def synthesize(self, text: str, syn_config: Any) -> Any:
        for sentence in text.split(". "):
            pcm = f"{sentence}|{syn_config.speaker_id}".encode()
            yield types.SimpleNamespace(audio_int16_bytes=pcm, sample_rate=22050)


@pytest.fixture
def fake_piper(monkeypatch: pytest.MonkeyPatch) -> type[FakeSession]:
    FakeSession.made = []
    monkeypatch.setitem(
        sys.modules,
        "onnxruntime",
        types.SimpleNamespace(SessionOptions=types.SimpleNamespace, InferenceSession=FakeSession),
    )
    module = types.SimpleNamespace(
        PiperConfig=types.SimpleNamespace(
            from_dict=lambda d: types.SimpleNamespace(speaker_id_map=d["speaker_id_map"])
        ),
        PiperVoice=FakeVoice,
        SynthesisConfig=lambda speaker_id: types.SimpleNamespace(speaker_id=speaker_id),
    )
    monkeypatch.setitem(sys.modules, "piper", module)
    return FakeSession


def voice_files(folder: Path, *models: str) -> Path:
    """Write each model's ``.onnx.json`` (the ``.onnx`` itself is never read by the fakes)."""
    folder.mkdir(parents=True, exist_ok=True)
    for model in models:
        (folder / f"{model}.onnx.json").write_text('{"speaker_id_map": {"alpha": 0, "beta": 3}}')
    return folder


def test_the_synth_loads_a_voice_from_the_voices_directory(
    tmp_path: Path, fake_piper: type[FakeSession]
) -> None:
    synth = PiperSynth(voice_files(tmp_path / "voices", "xx_XX-invented-medium"))
    synth.load("xx_XX-invented-medium", None)
    (session,) = fake_piper.made
    assert session.path == str(tmp_path / "voices" / "xx_XX-invented-medium.onnx")
    assert session.providers == ["CPUExecutionProvider"]


def test_the_synth_loads_a_voice_without_memory_reuse(
    tmp_path: Path, fake_piper: type[FakeSession]
) -> None:
    # Planning memory reuse is what made a Voice load take 10-20 s on a Pi 3B+ (#66).
    PiperSynth(voice_files(tmp_path, "single")).load("single", None)
    (session,) = fake_piper.made
    assert session.options.enable_mem_reuse is False


def test_the_synth_yields_one_chunk_per_sentence_with_the_speaker_id(
    tmp_path: Path, fake_piper: type[FakeSession]
) -> None:
    synth = PiperSynth(voice_files(tmp_path, "multi"))
    synth.load("multi", "beta")
    chunks = list(synth.synthesize("One. Two"))
    assert chunks == [AudioChunk(b"One|3", 22050), AudioChunk(b"Two|3", 22050)]


def test_the_synth_without_a_speaker_uses_the_voices_default(
    tmp_path: Path, fake_piper: type[FakeSession]
) -> None:
    synth = PiperSynth(voice_files(tmp_path, "single"))
    synth.load("single", None)
    assert [c.pcm for c in synth.synthesize("One")] == [b"One|None"]


def test_a_failed_load_leaves_no_voice_in_memory(
    tmp_path: Path, fake_piper: type[FakeSession]
) -> None:
    synth = PiperSynth(voice_files(tmp_path, "single"))  # no files for "missing"
    synth.load("single", None)
    with pytest.raises(FileNotFoundError):
        synth.load("missing", None)
    with pytest.raises(RuntimeError, match="no Voice loaded"):
        list(synth.synthesize("One"))


# --- Speaker (a fake aplay on disk) ------------------------------------------------


def fake_aplay(tmp_path: Path, body: str) -> str:
    """A shell script standing in for aplay; it writes its arguments to ``args``."""
    script = tmp_path / "aplay"
    script.write_text(f'#!/bin/sh\necho "$@" > "{tmp_path}/args"\n{body}\n')
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return str(script)


def test_the_speaker_pipes_raw_pcm_to_aplay_on_the_configured_device(tmp_path: Path) -> None:
    command = fake_aplay(tmp_path, f'cat > "{tmp_path}/pcm"')
    AplaySpeaker("hw:7,0", command=command).play(AudioChunk(b"\x01\x02\x03\x04", 16000))
    assert (tmp_path / "pcm").read_bytes() == b"\x01\x02\x03\x04"
    args = (tmp_path / "args").read_text().split()
    assert "--device=hw:7,0" in args
    assert {"--file-type=raw", "--format=S16_LE", "--channels=1", "--rate=16000"} <= set(args)


def test_stop_ends_a_chunk_at_once_without_an_error(tmp_path: Path) -> None:
    command = fake_aplay(tmp_path, "exec sleep 30")  # exec: no child left holding the pipes
    speaker = AplaySpeaker("default", command=command)
    done = threading.Event()

    def play() -> None:
        speaker.play(AudioChunk(b"\x00\x00" * 8000, 16000))
        done.set()

    threading.Thread(target=play, daemon=True).start()
    wait_until(lambda: (tmp_path / "args").exists(), "aplay started")
    speaker.stop()
    assert done.wait(WAIT_S), "play() did not return after stop()"


def test_stop_with_nothing_playing_does_nothing(tmp_path: Path) -> None:
    AplaySpeaker("default", command=fake_aplay(tmp_path, "true")).stop()


def test_an_aplay_failure_is_an_oserror_with_its_message(tmp_path: Path) -> None:
    command = fake_aplay(tmp_path, 'cat > /dev/null; echo "no such device" >&2; exit 1')
    with pytest.raises(OSError, match="no such device"):
        AplaySpeaker("nope", command=command).play(AudioChunk(b"\x00\x00", 16000))


# --- Power -------------------------------------------------------------------------


def test_power_off_asks_systemd(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(subprocess, "run", lambda args, check: calls.append(args))
    SystemdPower().poweroff()
    assert calls == [["systemctl", "poweroff"]]
