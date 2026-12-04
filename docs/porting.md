# Porting guide

Porting here means building the device on other hardware. It is not the same as a **port** below, which is one of the interfaces in `pokedex/ports.py`.

**Only the reference hardware is tested** (Raspberry Pi 3B+, ST7789 SPI display, Pi camera, one button on GPIO 17, MAX98357A I2S amplifier: see [hardware.md](hardware.md)). **Other builds are untested.** This page lists what you would change and what code you would write; it promises nothing about whether the result works.

There is one code path for all hardware. A different part is supported in one of two ways:

1. **Settings**: the part works like the reference one, only wired or sized differently. Change `config.toml`.
2. **An adapter**: the part needs different code. Write a new adapter for its port (below).

## 1. Settings in `config.toml`

Setup copies `config.example.toml` to `config.toml` the first time. Edit `config.toml` (never the example), then restart with `sudo systemctl restart pokedex`. Setup never overwrites it, except `./setup.sh --reconfigure`, which changes only the preset and the Language.

| Setting | Default | Change it when |
|---|---|---|
| `[button] gpio_pin` | `17` | The button is on another GPIO pin (BCM number). It must connect the pin to ground when pressed |
| `[display] width`, `height` | `320`, `240` | Your ST7789 has another size. A 240×240 panel: `width = height = 240`. The screens are drawn at the panel's size: same design, narrower on a square panel |
| `[display] rotation` | `180` | The picture is upside down: `0` or `180`. `90` and `270` only on a square panel |
| `[display] invert` | `true` | Colours look like a photo negative: flip it |
| `[display] spi_port`, `spi_cs` | `0`, `0` | The display is on another SPI bus or chip-select line |
| `[display] spi_speed_hz` | `60_000_000` | The picture is garbled or flickers: try a lower speed, such as `40_000_000` |
| `[display] dc_pin`, `reset_pin`, `backlight_pin` | `25`, `27`, `24` | You wired them to other GPIO pins (BCM numbers). Avoid 18, 19 and 21 while the I2S amplifier is in use |
| `[audio] device` | `"default"` | The sound should go to another ALSA (Linux sound system) device; list them with `aplay -L` |
| `[gestures] hold_s`, `long_hold_s` | `1.0`, `4.0` | The Press / Hold / Long hold timings feel wrong on your button |
| `[recognition] margin_threshold` | `0.035` | Free preset: the AI is asked to choose too often (Neurons run out) or too rarely (wrong names without a "?"). Lower it with care: no non-Pokémon photo reached 0.032 in the tests |
| `[recognition] confidence_threshold` | `0.6` | Paid preset: too many or too few "?" after names |
| `[reading] cache_cap_mb` | `500` | Your SD card is small or large: the space kept for the Reading cache |

A different sound output (USB speaker, HDMI, the headphone jack) also means undoing what setup did for the amplifier in `/boot/firmware/config.txt`: setup adds `dtoverlay=max98357a` and `dtparam=audio=off`, adds `noaudio` to the `dtoverlay=vc4-kms-v3d` line (no HDMI sound), and keeps a backup next to it as `config.txt.pokedex-backup`. Setup adds them again on every run, so this is a change to `pokedex/setup.py` too.

## 2. Writing an adapter

Hardware, network and time reach the code only through ten **ports**: small interfaces in [`pokedex/ports.py`](../pokedex/ports.py). Each has one **adapter**, the real code for the reference hardware, in [`pokedex/adapters/`](../pokedex/adapters/). Another build writes a new adapter for the same interface and nothing else: the rest of the code does not know which adapter it talks to.

The four hardware ports:

| Port | What it must do | Reference adapter | Another build would write, for example |
|---|---|---|---|
| Camera | `start()` gets the camera ready; `capture()` returns one Frame (the picture of one Capture) as JPEG bytes; `preview()` returns the next picture for the Preview, the size of the screens' glass (`screens.preview_size`), and may run while a Capture runs | `PiCamera` in `adapters/camera.py` (picamera2) | A USB webcam adapter (e.g. with OpenCV) |
| Display | `show(image)` puts a Pillow image the size of the panel on the screen | `St7789Display` in `adapters/display.py` (ST7789 over SPI) | An ILI9341 or a framebuffer (`/dev/fb1`) adapter |
| Button | `listen(on_edge)` reports each raw press and release with its time; no timing logic | `GpioButton` in `adapters/button.py` (libgpiod) | An adapter for a button on an I/O expander or a USB keypad |
| Speaker | `play(chunk)` plays raw 16-bit mono audio and blocks; `stop()` stops at once | `AplaySpeaker` in `adapters/speaker.py` (ALSA `aplay`) | Usually not needed: change `[audio] device` instead |

The other six (Synth, Vision, Embedder, PokeAPI, Clock, Power) do not depend on the board.

Steps:

1. Write the adapter class in `pokedex/adapters/`, with the same methods as the port. Import the hardware library **inside** the methods, never at the top of the file: startup must stay under 5 seconds, and the lint check (`ruff`) refuses heavy imports at module level.
2. Choose it in `real_ports()` in [`pokedex/__main__.py`](../pokedex/__main__.py), from a new `config.toml` setting read in [`pokedex/config.py`](../pokedex/config.py) (the only module that reads the config file).
3. Keep it thin: no decisions, only calls to the library. The tests do not run real adapters, so any logic in one is untested.
4. Test it on the device with `python -m pokedex selftest` (stop the service first) and the [smoke checklist](smoke-checklist.md).

The fakes in [`tests/fakes.py`](../tests/fakes.py) (`FakeCamera`, `FakeDisplay`, `FakeButton`, `FakeSpeaker`…) are the model of what each port must do: they are what the whole test suite runs against. Read [AGENTS.md](../AGENTS.md) before you change code.

## Known alternatives, untested

Facts about other boards and parts, not promises. Nobody has tried them with this project.

| Alternative | What is known | What would change |
|---|---|---|
| Raspberry Pi 4 or 5 | Same 40-pin header and the same Raspberry Pi OS. More memory and a faster CPU, so the Voice should be quicker | Probably nothing in `config.toml`. The Pi 5 has a different camera connector (it needs a different ribbon cable) |
| Raspberry Pi Zero 2 W | Same header, 512 MB of memory against the 3B+'s 1 GB. One Voice takes about 240 MB | Probably the same settings. Memory may run out while a Voice loads |
| ST7789 240×240 panel | Same driver chip, square | `width = 240`, `height = 240`; any `rotation` |
| ST7789 240×320 or 320×240 of another make | Same driver chip | `width`, `height`, `rotation`, `invert` |
| USB speaker or headphone jack instead of I2S | ALSA can play to them | `[audio] device`, and undoing setup's amplifier lines (see above) |
| USB webcam | Not reachable through picamera2 | A new Camera adapter |
| 32-bit Raspberry Pi OS | Setup stops: it checks for 64-bit | Not supported |
