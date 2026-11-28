# Hardware guide

The **reference hardware**: the only build that is tested. For anything else, see [porting.md](porting.md).

## Parts

Buy them wherever you like: they are listed by generic spec, not by shop. Prices are rough, in euros, in late 2026, and vary a lot between shops and countries.

| Part | What to look for | Rough price |
|---|---|---|
| Raspberry Pi 3B+ | The reference board. 1 GB RAM (memory) is enough | 40 EUR |
| microSD card | 16 GB or more, "A1" speed class or better | 8 EUR |
| Power supply | 5.1 V, at least 2.5 A, micro-USB, with its cable attached (the official Pi 3 supply is a safe pick). A phone charger or a long, thin USB cable gives too little at the moments the Pi works hardest | 10 EUR |
| Pi camera | Raspberry Pi Camera Module 3 (a v2 or a compatible one also works), with the ribbon cable for the CSI camera port | 15–30 EUR |
| Display | ST7789 SPI display, 2-inch IPS, 320×240, with pins labelled GND, VCC, SCL, SDA, RES, DC, CS, BL. A 240×240 ST7789 also works with a one-line config change | 10–15 EUR |
| Amplifier | I2S class-D mono amplifier breakout board, MAX98357A, about 3 W | 5–8 EUR |
| Speaker | Small enclosed speaker (in its own box, so it sounds fuller), 4 Ω (ohm), about 3 W, around 70 mm long | 3–8 EUR |
| Push button | One momentary push button (it springs back when released). A 12×12 mm tactile switch with a cap is easy to press; they are often sold in packs | 1–8 EUR |
| Wires | Female-to-female jumper wires, 10–20 cm (sold as a 40-wire ribbon you can peel apart), or a soldering iron and hook-up wire | 5 EUR |

Total: about 100–120 EUR, less if you already have a Pi. A Pi 3B+ "starter kit" (board, power supply and microSD card in one box) can cost less than the three parts bought apart: check it includes a 2.5 A supply.

**A 4-leg button?** Most tactile switches have four legs, joined inside in two pairs. Use two legs on **opposite corners** (diagonally): they are always on different sides of the switch, so the button connects them only while pressed.

**Optional:**

- **A battery**, to carry the device around: a USB power bank that delivers **5 V at 2.5 A or more** steadily. A weaker one makes the Pi slow down or reboot while it speaks (see [Random restarts or SD card errors](../README.md#random-restarts-or-sd-card-errors)). The device has no battery monitor, so it cannot warn you when the battery is low.
- **A case**, printed or bought. It needs openings for the camera lens, the display, the button and the speaker, and some air flow: the Pi 3B+ gets warm while it speaks.

## Wiring

**Unplug the Pi before you connect or move any wire.**

Pin numbers below are **physical** numbers on the Pi's 40-pin header: pin 1 is at the end of the header farthest from the USB ports, nearest the SD card slot, and it is the only pin with a **square** solder pad (turn the board over to see it); odd pins are on the inner row, even pins on the outer row (the board edge). Each GPIO (general-purpose input/output) pin also has a "BCM" number, the one `config.toml` uses.

![Wiring diagram: the Pi header pins wired to the button, the ST7789 display and the MAX98357A amplifier, which drives the speaker](wiring.svg)

| Part | Its pin | Pi physical pin | Pi function | `config.toml` setting |
|---|---|---|---|---|
| Button | leg 1 | 11 | GPIO 17 | `[button] gpio_pin = 17` |
| Button | leg 2 | 9 | GND (ground) | |
| Display | VCC | 17 | 3.3 V power | |
| Display | GND | 20 | GND | |
| Display | SCL (clock) | 23 | GPIO 11, SPI clock | `[display] spi_port = 0` |
| Display | SDA (data) | 19 | GPIO 10, SPI MOSI (data out) | `[display] spi_port = 0` |
| Display | CS (chip select) | 24 | GPIO 8, SPI CE0 | `[display] spi_cs = 0` |
| Display | DC (data/command) | 22 | GPIO 25 | `[display] dc_pin = 25` |
| Display | RES (reset) | 13 | GPIO 27 | `[display] reset_pin = 27` |
| Display | BL (backlight) | 18 | GPIO 24 | `[display] backlight_pin = 24` |
| Amplifier | VIN | 2 | 5 V power | |
| Amplifier | GND | 6 | GND | |
| Amplifier | BCLK (bit clock) | 12 | GPIO 18, I2S clock | fixed by the `max98357a` overlay |
| Amplifier | LRC (left/right clock) | 35 | GPIO 19, I2S frame | fixed by the `max98357a` overlay |
| Amplifier | DIN (data in) | 40 | GPIO 21, I2S data | fixed by the `max98357a` overlay |
| Amplifier | GAIN, SD | not connected | | |
| Speaker | + and − | amplifier's output terminals | | |
| Camera | ribbon cable | CAMERA (CSI) connector | | |

Notes:

- The button has no polarity: either leg can go to pin 11. When pressed it connects GPIO 17 to ground; the Pi's own pull-up resistor keeps the pin high otherwise, so no resistor is needed.
- The backlight is on GPIO 24, not 18 as many display tutorials say: GPIO 18, 19 and 21 belong to the amplifier.
- Setup turns on SPI, the camera and the amplifier (it adds `dtoverlay=max98357a` and turns the Pi's own audio off in `/boot/firmware/config.txt`), then asks you to reboot.

## The camera ribbon

1. Gently pull up the plastic latch of the CAMERA connector on the Pi (between the HDMI port and the audio jack on a 3B+).
2. Slide the ribbon in with its **metal contacts facing the HDMI port**, all the way in and straight.
3. Push the latch back down. Do the same at the camera's end if the cable came loose there.

A ribbon in the wrong way round shows up as "Camera problem" on the screen and as ✘ Camera in the self-test.

## Assembly tips

- Mount the display and the camera on the same side, so the child sees the screen while pointing the camera.
- Put the button where a thumb rests naturally while holding the device.
- Keep the camera ribbon away from sharp edges and tight folds.
- Check every wire against the table before the first power-on, then run `./setup.sh` (see the [README](../README.md#install)). Its **Self-test** phase checks the startup time, the screen, the camera, each Voice and the button.

## Checking the hardware later

With the service stopped, the self-test checks each part and asks what you see and hear:

```sh
sudo systemctl stop pokedex
.venv/bin/python -m pokedex selftest
sudo systemctl start pokedex
```

It reports ✔ or ✘ for the startup time, the screen, the camera, each Voice and the button (Press, Hold and Long hold it during the 20 seconds it listens, each shown with how long the push lasted; the Long hold does not turn the device off here).
