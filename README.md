<h1 align="center">
  <img src="docs/images/banner.svg" alt="diy-pokedex: a red handheld device with a blue lens and three lights, its screen showing the Card of an invented creature" width="100%">
</h1>

<p align="center">
  <a href="https://github.com/dnamat88/diy-pokedex/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/dnamat88/diy-pokedex/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/dnamat88/diy-pokedex/actions/workflows/privacy.yml"><img alt="Privacy scan" src="https://github.com/dnamat88/diy-pokedex/actions/workflows/privacy.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="Licence: MIT" src="https://img.shields.io/badge/licence-MIT-blue"></a>
  <img alt="Python 3.13" src="https://img.shields.io/badge/python-3.13-3776ab?logo=python&amp;logoColor=white">
  <img alt="Raspberry Pi 3B+" src="https://img.shields.io/badge/Raspberry%20Pi-3B%2B-c51a4a?logo=raspberrypi&amp;logoColor=white">
  <img alt="Languages: English, French, Italian" src="https://img.shields.io/badge/voices-EN%20%C2%B7%20FR%20%C2%B7%20IT-2ea043">
</p>

<p align="center">
  <b>A handheld Pokédex you build with a Raspberry Pi.</b><br>
  Point it at a toy, a trading card or a drawing, press the button,<br>
  and it shows the Pokémon and reads its Entry aloud.
</p>

<p align="center">
  <a href="#how-it-works">How it works</a> ·
  <a href="#what-you-need">Parts</a> ·
  <a href="#install">Install</a> ·
  <a href="#use-it">Use it</a> ·
  <a href="#troubleshooting">Troubleshooting</a>
</p>

<table>
  <tr>
    <td rowspan="2" width="52%"><img src="docs/images/device-front.jpg" width="100%" alt="The finished device held in a hand: a red plastic box with the screen showing the start screen, six speaker holes and a yellow button"></td>
    <td><img src="docs/images/device-camera.jpg" width="100%" alt="The end of the box, with the camera module behind a hand-cut window"></td>
  </tr>
  <tr>
    <td><img src="docs/images/device-side.jpg" width="100%" alt="The device from the side, with the power cable coming out of the box"></td>
  </tr>
</table>

<sub>The reference build: a plastic box, cut by hand. Any box works if the Pi and its wires fit inside. The camera looks out of the end under the screen.</sub>

It started with a question from my seven-year-old: *"Dad, can we build a Pokédex?"* An old Raspberry Pi from a drawer, an electrician's junction box drilled by hand and painted red, and one summer later he and his sister walk around the house scanning plush toys and cards. The device is nice, but the best part was building it together, and hearing at the end: *"Dad, you're my hero."*

*Pokémon and Pokémon character names are trademarks of Nintendo. This project is not affiliated with or endorsed by Nintendo, Creatures Inc., GAME FREAK Inc. or The Pokémon Company. Full text in [Credits & Legal](#credits--legal).*

## How it works

<table>
  <tr>
    <th>1. Aim</th>
    <th>2. Press</th>
    <th>3. Wait a moment</th>
    <th>4. Listen</th>
  </tr>
  <tr>
    <td width="25%"><img src="tests/goldens/idle_preview-en.png" width="100%" alt="The start screen: the camera picture under a green ring, 'Frame a Pokémon'"></td>
    <td width="25%"><img src="tests/goldens/scan_capture-en.png" width="100%" alt="'Hold still…' under an amber ring while the photo is taken"></td>
    <td width="25%"><img src="tests/goldens/scan_recognition-en.png" width="100%" alt="'Looking…' with three amber dots"></td>
    <td width="25%"><img src="tests/goldens/card_reading-en.png" width="100%" alt="The Card of an invented creature, with its Description and 'Reading…'"></td>
  </tr>
  <tr>
    <td>The screen shows what the camera sees. Put the Pokémon inside the ring.</td>
    <td>One press takes <b>one photo</b>.</td>
    <td>An online AI looks at the photo and names the Pokémon.</td>
    <td>Its Card appears and the Description is read aloud.</td>
  </tr>
</table>

<sub>These are the device's real screens, drawn by the code and checked pixel by pixel by the tests. The creature is invented for the tests; on the device you see the real Pokémon.</sub>

Only the photo goes online. Everything else lives on the device:

```mermaid
flowchart LR
    press(["🔘 Press"]) --> camera["📷 Camera<br/>takes one Frame"]
    camera -- "the Frame, over Wi-Fi" --> ai["☁️ Online AI<br/>(Cloudflare or OpenAI)"]
    ai -- "just the name" --> dex
    subgraph device ["On the device, offline"]
        dex[("📚 Dex<br/>names, Descriptions, Artwork")]
        dex --> card["🖥️ Card on the screen"]
        dex --> voice["🔊 Piper Voice<br/>reads it aloud"]
    end
```

### What makes it nice to have

- **One button.** Press to scan, hold to switch Language, keep holding to turn it off.
- **Three Languages.** English, French and Italian, on the screen and aloud.
- **Free to run.** The Free preset (Cloudflare Workers AI) allows about 2,000 Scans a day, with no payment card.
- **Fast.** Under 5 seconds from power on to the first screen.
- **Careful with data.** The camera picture you aim with never leaves the device. Logs never hold your key or your photos.
- **About 100 EUR of parts** and one setup script that does the rest, with ✔ or ✘ for every phase.

### Three Languages

<table>
  <tr>
    <th>English</th>
    <th>Français</th>
    <th>Italiano</th>
  </tr>
  <tr>
    <td><img src="tests/goldens/card-en.png" width="260" alt="The Card in English"></td>
    <td><img src="tests/goldens/card-fr.png" width="260" alt="The Card in French"></td>
    <td><img src="tests/goldens/card-it.png" width="260" alt="The Card in Italian"></td>
  </tr>
</table>

### How it's built

<p align="center">
  <img src="docs/images/exploded.svg" width="100%" alt="Exploded view: the red lid with the screen window, grille and button hole; under it the 2-inch display, the push button, the speaker and amplifier, the Raspberry Pi with jumper wires, the camera on the end wall, and the red case">
</p>

<p align="center">
  <img src="docs/images/build-steps.svg" width="100%" alt="Six build steps: 1 get the parts, 2 cut the lid, 3 cut the case, 4 wire it, 5 mount it, 6 close it and run setup">
</p>

Parts list and wiring: [docs/hardware.md](docs/hardware.md).

## Contents

1. [Before you build](#before-you-build)
2. [What you need](#what-you-need)
3. [Get API credentials](#get-api-credentials)
4. [Install](#install)
5. [Use it](#use-it)
6. [Update, reconfigure, uninstall](#update-reconfigure-uninstall)
7. [Troubleshooting](#troubleshooting)
8. [Other hardware](#other-hardware)
9. [Contributing](#contributing)
10. [Credits & Legal](#credits--legal)

## Before you build

Read this section before you buy anything. It explains what the device sends over the internet, what it costs and whose rules apply.

A word with a capital letter, such as Scan, Frame, Card, Entry or Voice, has one fixed meaning in this project: [GLOSSARY.md](GLOSSARY.md) lists them all.

### Recognition by AI (online)

The device does not recognise Pokémon by itself. At every Scan (one Press of the button) it takes **one photo**, called a Frame, and sends it over the internet to an online AI (artificial intelligence) service, which answers with the name of the Pokémon it sees. The boot screen says so: "Recognition by AI (online)".

With the Free preset the device also does an **embedding search**: an online model turns the Frame into a list of numbers, and the device compares them with the numbers of every official Artwork, made once during setup. When one Artwork is clearly the closest, that is the answer. When it is not, the AI is shown the few closest Artworks, each with its name, and the Frame last, and asked which one it is. So in one Scan the Frame (and a cut-out of the Pokémon in it) can go to the service up to three times. A "?" after the name means the AI and the search disagreed.

> [!IMPORTANT]
> The Frame leaves your home. Point the camera at the toy or trading card, not at people or private things.

- Before you press, the screen shows what the camera sees (the Preview). Those pictures stay on the device: they are not sent, saved or looked at by the AI.
- Without Wi-Fi the device cannot recognise anything. It shows "!" and "No Wi-Fi".
- Everything else works offline: the Entries (names, Descriptions and Artwork) are downloaded once during setup, and the speech is made on the device by Piper (a text-to-speech program) with one Voice per Language.

### Your API account, your terms

To talk to the AI service the device needs an **API account**: an account with the service, plus a secret key that lets a program use it. (API means "application programming interface": the door through which programs, not people, use a service.) This project does not give you one. **You** create it and **you** hold it.

By installing the device you confirm that:

- you are an adult and the holder of the API account;
- you have read and accept the terms of the service you choose;
- as parent or guardian, you consent to a child using the device, **always under your supervision**.

This project checked the services' terms on 2026-11-23 (links below) and picked the two whose terms allow this use and which do not train their AI on your Frames. It promises no compliance with any service's terms: they can change, and checking them is your job. Setup shows a short version of this, with a link back to this README, and asks you to type `yes`.

### Free or Paid: the two presets

Setup asks you to choose one. You can switch later with `./setup.sh --reconfigure`.

| | **Free**: Cloudflare Workers AI | **Paid**: OpenAI |
|---|---|---|
| Model | `@cf/google/gemma-4-26b-a4b-it` | `gpt-5-mini` |
| Cost | No cost within the daily allowance | Paid per Scan from prepaid credit (minimum top-up 5 USD) |
| Daily limit | 10,000 "Neurons" (Cloudflare's unit) a day, reset at 00:00 UTC. How many Scans that is: see below | None, as long as you have credit |
| Price | Free allowance only (going beyond it needs Cloudflare's Workers Paid plan, at least 5 USD a month; this project does not use it) | 0.25 USD per million input tokens, 2.00 USD per million output tokens. Our estimate: a fraction of a cent per Scan, not yet measured |
| Your Frames | Not used to train AI ([Cloudflare: Workers AI privacy](https://developers.cloudflare.com/workers-ai/platform/privacy/)) | Not used to train AI unless you opt in; kept up to 30 days for abuse monitoring ([OpenAI: enterprise privacy](https://openai.com/enterprise-privacy/)) |
| Terms | [Cloudflare terms](https://www.cloudflare.com/terms/) | [OpenAI Services Agreement](https://openai.com/policies/services-agreement/): minors only with a parent's or guardian's consent |
| Recognition | Measured on 27 photos of toys, plush, cards and stickers: about 4 in 5 right (22), every regional Form right (6 of 6), one wrong Pokémon named; the others say "not recognised" | Not measured: chosen on trust in OpenAI's vision quality. No embedding search |

**How many free Scans a day?** About **650**, at worst about **400**. The question about the Frame costs about **4.5 Neurons** (about 430 tokens in, 25 out; measured on 2026-11-28 from the token counts Workers AI returns). The embedding search adds about 0.1. About 6 Scans in 10 also need the AI to choose among the closest Artworks, with up to 9 pictures: about 20 Neurons more. That makes about **15 Neurons** a Scan on average, 24 at most: an estimate from the 2026-12 measurements behind it, not yet counted on a device. Setup also spends about 50 Neurons once, to make the numbers of every Artwork.

That is far more than a child does in a day. When the allowance runs out the device shows "!" and "Daily limit reached" until 00:00 UTC; nothing is charged.

Expect the device to recognise less well than the web-photo test above: the Pi camera takes darker, blurrier Frames, and small toys in a wide shot are often missed.

## What you need

- **The hardware**: a Raspberry Pi 3B+, an ST7789 SPI display, a Pi camera, one push button and a small speaker with an I2S amplifier, about 100 EUR in all. Parts list, wiring table and diagram: [docs/hardware.md](docs/hardware.md).

  <details>
  <summary>Show the wiring diagram</summary>

  ![Wiring diagram: the Pi header pins wired to the button, the ST7789 display and the MAX98357A amplifier, which drives the speaker](docs/wiring.svg)

  </details>

- **A microSD card** with **Raspberry Pi OS Lite (64-bit)**. The 32-bit version does not work.
- **An API account** with Cloudflare (Free) or OpenAI (Paid): next section.
- **A computer** to flash the SD card and to connect to the Pi over SSH (secure shell: typing commands on the Pi from your computer).
- About **2 GB free** on the SD card and **an hour**: setup itself takes under 30 minutes, plus the downloads.

## Get API credentials

You need these during setup. Setup hides what you type and stores it only in a private file on the device (`~/.config/pokedex/env`, readable only by you), never in `config.toml` and never in the log.

Websites change their buttons often. If a step below no longer matches, the provider's page linked at the top of each section is the source of truth.

### Free: Cloudflare Workers AI

You need two things: an **API token** (the secret) and your **Account ID** (a 32-character code that says which account to use).

Sources of truth: [Cloudflare: Workers AI REST API quickstart](https://developers.cloudflare.com/workers-ai/get-started/rest-api/), [Cloudflare: Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/). **Checked on 2026-11-28.**

1. Create an account at [dash.cloudflare.com/sign-up](https://dash.cloudflare.com/sign-up): email, password, **Create Account**. Open the confirmation email Cloudflare sends you.
2. In the dashboard, open **Workers AI** (in the left menu, under **AI**; or search for it with Ctrl+K).
3. Click **Use REST API**.
4. Click **Create a Workers AI API Token**. The form comes filled in with the right permissions (**Workers AI - Read** and **Workers AI - Edit**). Leave it as it is and click **Create API Token**.
5. Click **Copy API Token** and keep it somewhere safe for setup. **Cloudflare shows it only once**: if you lose it, make a new one.
6. On the same page, copy the **Account ID**.

If you make a token by hand instead (**My Profile** → **API Tokens** → **Create Token** → custom token), give it **both** Workers AI - Read **and** Workers AI - Edit, with your account as the resource. A read-only token does not work.

Common mistakes:

- Copying the **Zone ID** instead of the Account ID. The Account ID is on the Workers AI "Use REST API" page, or under **Workers & Pages** → **Account Details**, or by pressing Ctrl+K (Cmd+K on a Mac) in the dashboard and typing "Copy account ID".
- Turning on **IP filtering** for the token. Most home connections change address, so the token stops working. Leave it off.
- Forgetting that the daily allowance resets at 00:00 **UTC**, not at your midnight.

**No payment card needed.** A Free Cloudflare account, with no card on file, can use Workers AI within the daily allowance (checked on 2026-11-28). Requests beyond the allowance fail; they are not billed, unless you subscribe to Workers Paid.

**One risk to know about.** Cloudflare can move a model to the paid plan: in July 2026 it did so for a few models, which from then on answered Free accounts with an error (HTTP 403) ([Cloudflare changelog](https://developers.cloudflare.com/changelog/post/2026-07-28-models-require-workers-paid/)). The model this project uses was not one of them when we checked. If it ever happens, the device shows "API key not accepted": see [When the screen shows "!"](#when-the-screen-shows-).

### Paid: OpenAI

You need one thing: an **API key**, with **prepaid credit** on the account.

Sources of truth: [OpenAI: prepaid billing](https://help.openai.com/en/articles/8264644-how-can-i-set-up-prepaid-billing), [OpenAI: API keys](https://help.openai.com/en/articles/4936850-where-do-i-find-my-openai-api-key), [OpenAI: pricing](https://developers.openai.com/api/docs/pricing). **Checked on 2026-11-23.**

1. Create an account at [platform.openai.com](https://platform.openai.com). This is the developer platform, separate from a ChatGPT subscription: a ChatGPT plan does not pay for API use.
2. Add credit: open [platform.openai.com/account/billing](https://platform.openai.com/account/billing), click **Add payment details**, enter a card and an amount (the minimum is 5 USD). The form turns **auto-reload** on by default: switch it off unless you want automatic top-ups. Credit expires one year after you buy it.
3. Create the key: open [platform.openai.com/api-keys](https://platform.openai.com/api-keys) and click **Create new secret key**. Give it a name such as "pokedex"; the default permissions are fine.
4. Copy the key straight away and keep it safe for setup. **OpenAI shows it only once.**

**Open doubts.** We did not check whether sign-up asks for phone verification, or whether OpenAI requires the platform account holder to be 18 or older. The exact labels in the "create key" form may differ from the ones above.

## Install

### 1. Assemble the hardware

Follow [docs/hardware.md](docs/hardware.md). Do it with the Pi unplugged.

### 2. Flash the SD card

1. On your computer, install [Raspberry Pi Imager](https://www.raspberrypi.com/software/) **2.0 or newer**, from that page. On Linux it is an AppImage: make it executable (`chmod +x`) and run it. Do not use the `rpi-imager` package of your Linux distribution (`apt install rpi-imager` on Ubuntu): it can be too old (1.8) for the current Raspberry Pi OS, and then it writes the card but **silently skips** your Wi-Fi, user and SSH settings.
2. Choose your Pi model, then **Raspberry Pi OS (other)** → **Raspberry Pi OS Lite (64-bit)**, then your SD card.
3. When Imager offers to edit the settings, set a **user name and password**, your **Wi-Fi** network and password (the network name exactly as your phone shows it, capitals included), the **Wi-Fi country**, and turn on **SSH**. Without Wi-Fi the device cannot recognise anything; without SSH you need a keyboard and a monitor on the Pi.
4. Write the card, put it in the Pi and power it on. The first boot takes a few minutes. If after 10 minutes the Pi still does not answer in the next step, see [The Pi never shows up on the network](#the-pi-never-shows-up-on-the-network).

### 3. Connect to the Pi

From your computer, open a terminal and connect with the user name and host name you chose in Imager:

```sh
ssh <your-user>@<your-hostname>.local
```

### 4. Get the code and run setup

On the Pi, as your normal user (never with `sudo` in front, and never as root):

```sh
sudo apt-get install -y git
git clone https://github.com/dnamat88/diy-pokedex.git
cd diy-pokedex
./setup.sh
```

- `git clone` copies this project onto the Pi, into a folder called `diy-pokedex`.
- `./setup.sh` installs everything. It asks for your password when it needs `sudo` for a system step.

Setup runs in **phases** and prints ✔ or ✘ for each, with its time:

1. **Prerequisites**: checks for a 64-bit OS, Python 3.13, internet and about 2 GB free.
2. **Packages** and **Python**: installs system packages and the Python libraries (exact versions, checked by hash).
3. **Interfaces**: turns on SPI (the display), the camera and the I2S amplifier, turns the onboard and HDMI sound off so the amplifier is the only sound card, and turns Wi-Fi power saving off (with it on, the Pi can drop off Wi-Fi and never come back). The first time, it says **"Reboot needed"** and stops. Run `sudo reboot`, connect again, `cd diy-pokedex` and run `./setup.sh` again. Setup never reboots by itself.
4. **Terms**: shows the disclaimer and the "Your API account, your terms" summary. Type `yes`.
5. **Settings**: asks Free or Paid, and the Language the device starts in (English, French or Italian).
6. **Credentials**: asks for your token and Account ID (Free) or your API key (Paid). What you type is hidden. Setup then makes **one real call** with a plain coloured test picture, to check them. If something is wrong it says what (key, Account ID, quota, network) and asks again.
7. **Voices**: downloads the three Voices (English, French, Italian) and checks each file.
8. **Prefetch**: downloads every Pokémon's Entries (names, Descriptions and Artwork) from PokeAPI. With the Free preset it also asks Cloudflare for the numbers of every Artwork, for the embedding search (about 50 Neurons, once). This is the long one, with a progress bar. If it stops, run `./setup.sh` again: it carries on where it stopped.
9. **Service**: installs the Pokédex as a service that starts at boot, with permission to power off and nothing more.
10. **Self-test**: checks how fast the device starts (under 5 seconds to the first screen), the screen, the camera, each Voice and the button. You should see a test pattern and hear one sentence per Language. Under setup it runs without asking you anything, so nobody checks the screen by eye and no button presses are asked for: run `.venv/bin/python -m pokedex selftest` yourself (service stopped) for the full interactive check.
11. **Start**: starts the Pokédex.

At the end you see a summary and **"Press the button and point at a Pokémon"**.

> [!TIP]
> Every phase that is already done is skipped, so **running `./setup.sh` again is always safe**: it is the fix for an interrupted setup.

To answer the questions with flags instead (useful for a rerun), see `./setup.sh --help`:

```sh
./setup.sh --accept-terms --preset free --language en
```

With `--non-interactive`, setup asks nothing and reads the secrets from the environment variables `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` (Free) or `OPENAI_API_KEY` (Paid).

## Use it

The device has one button. How long you hold it decides what happens:

| You do | Called | What happens |
|---|---|---|
| Press and let go (under 1 second) | **Press** | Scans what the camera sees. The screen says "Hold still…" while it takes the Frame, then "Looking…". |
| Hold 1 to 4 seconds, then let go | **Hold** | Switches the Language: English → French → Italian → English. While you hold, the screen says which Language you get if you let go now. |
| Keep holding until 4 seconds | **Long hold** | Turns the device off. A red bar counts down while you hold. Wait for the black screen before you unplug it. |

<table>
  <tr>
    <th>While you hold</th>
    <th>A best guess</th>
    <th>No Pokémon found</th>
    <th>The Scan could not be done</th>
  </tr>
  <tr>
    <td width="25%"><img src="tests/goldens/hold_overlay-en.png" width="100%" alt="'Release for Français', with the red bar that counts down to turning off"></td>
    <td width="25%"><img src="tests/goldens/card_uncertain-en.png" width="100%" alt="A Card with a '?' after the name"></td>
    <td width="25%"><img src="tests/goldens/no_match_preview-en.png" width="100%" alt="'No Pokémon found' under an orange ring, over the camera picture"></td>
    <td width="25%"><img src="tests/goldens/scan_failure_network-en.png" width="100%" alt="A big '!' with 'No Wi-Fi' under it"></td>
  </tr>
</table>

Before you press, the start screen shows what the camera sees, about 10 times a second, under a green ring: this is the **Preview**. Put the Pokémon inside the ring, then press. To turn the Preview off (on a slower Pi, for example), set `preview_fps = 0` under `[camera]` in `config.toml` and restart the device.

What you see after a Scan:

- **The Pokémon's Card**: Artwork, name, types and number, and its Description is read aloud (the Reading). The Card stays until you Press: that stops the Reading, if it is still going, and goes back to the start, so you can aim at the next Pokémon.
  - A **"?" after the name**: the AI was not sure. It is a best guess.
  - **"Form unknown"**: the AI named a Form (such as a regional one) that the device does not know, so it shows the Default Form.
- **"No Pokémon found" under an orange ring**: the Frame was looked at, but no Pokémon was found. The camera picture stays on, so you can aim again at once: try another angle, more light, or get closer, then Press. It goes back to the start after 3 seconds.
- **A big "!"**: the Scan could not be done at all, for a reason written under it (no Wi-Fi, daily limit, camera problem…). This is not "no Pokémon": nothing was looked at. See [When the screen shows "!"](#when-the-screen-shows-). It goes back to the start after 10 seconds.

The first Reading in a Language can take a few seconds while its Voice loads ("Loading voice…"). A Pokémon heard before is read at once.

## Update, reconfigure, uninstall

Run these on the Pi, inside the `diy-pokedex` folder.

**Update** to the latest version:

```sh
git pull && ./setup.sh
```

`git pull` fetches the new code; `./setup.sh` installs what changed and restarts the device. The downloaded data is kept unless the new version needs it rebuilt.

**Reconfigure**: change Free/Paid, the credentials or the start-up Language:

```sh
./setup.sh --reconfigure
```

**Uninstall**:

```sh
./setup.sh --uninstall
```

This removes the service, the power-off permission and the file with your secrets. It asks before deleting the downloaded data (`~/.local/share/pokedex`). It leaves the system packages, the interfaces, Wi-Fi power saving off and the `diy-pokedex` folder; delete the folder yourself if you want. Your API account is not touched: delete the token or key on the provider's website if you no longer need it.

## Troubleshooting

> [!TIP]
> `setup.log` (in `~/.local/share/pokedex/`) records every phase, its time and its error. It never contains your token, key or Account ID, so **it is safe to paste into a public issue** when you ask for help.

### The Pi never shows up on the network

The green light on the Pi flickers, but after 10 minutes `ssh <your-user>@<your-hostname>.local` still says the name is not known, and the Pi is not in your router's list of devices. The Pi has started but has not joined your Wi-Fi.

1. Unplug the Pi and put the SD card back in your computer. Open the small `bootfs` drive and look at the files `network-config` and `user-data`.
2. If every line in them starts with `#` (only commented-out examples, no Wi-Fi name, no user), Imager did not write your settings: it is too old. Install Imager 2.0 or newer from [raspberrypi.com/software](https://www.raspberrypi.com/software/), not from your Linux distribution's packages, and write the card again.
3. If your Wi-Fi name and your user are there, the Wi-Fi name, password or country is probably mistyped. Write the card again, checking them letter by letter.

### When setup stops with ✘

The last line names the phase and the command to rerun. Fix the cause, then run that command: finished phases are skipped.

| Phase | Likely cause | What to do |
|---|---|---|
| Prerequisites | Run as root or with `sudo`; 32-bit OS; no Python 3.13; no internet; less than 2 GB free | Run `./setup.sh` as your normal user. Reflash with Raspberry Pi OS Lite **(64-bit)**. Check the Wi-Fi with `sudo nmtui`. Free some space. Then `./setup.sh` |
| Packages | No internet during `apt-get`, or the package lists are out of date | Check the internet, then `./setup.sh` |
| Python | `pip` could not download or build a package (network, or out of space) | Check the internet and free space, then `./setup.sh` |
| Interfaces | "Reboot needed" is not a failure: SPI, camera or the amplifier were just turned on, or HDMI sound turned off. A ✘ means `raspi-config`, `/boot/firmware/config.txt`, NetworkManager's settings or `iw` (Wi-Fi power saving) could not be changed (not Raspberry Pi OS?) | After "Reboot needed": `sudo reboot`, then `./setup.sh`. Otherwise check you are on Raspberry Pi OS |
| Terms | You did not type `yes`, or `--non-interactive` without `--accept-terms` | `./setup.sh` and type `yes`, or add `--accept-terms` |
| Settings | `--preset` or `--language` differ from the saved `config.toml`; a mistyped preset; `--non-interactive` without `--preset` | `./setup.sh --reconfigure` to change them, or pass `--preset free` or `--preset paid` |
| Credentials | The token, key or Account ID is wrong (HTTP 401/403/404), the daily allowance or credit is used up (402/429), or no internet. With `--non-interactive`: the environment variable is not set | Check the token has Workers AI Read **and** Edit and the Account ID is yours (not the Zone ID); for OpenAI, check the key and the credit. Then `./setup.sh --reconfigure` |
| Voices | A download failed, or a file's checksum did not match | Check the internet, then `./setup.sh` (it downloads the damaged file again) |
| Prefetch | PokeAPI stopped answering or the internet dropped; or "the embeddings stopped": Cloudflare refused, the internet dropped, or today's Neurons are used up | `./setup.sh`: it resumes where it stopped. If the Neurons are used up, wait until 00:00 UTC first |
| Service | `sudo` failed while writing the service, the polkit rule or the groups | Read the message above the ✘, then `./setup.sh` |
| Self-test | A check failed: Screen (wiring, rotation), Camera (cable), a Voice (speaker, amplifier) | Check the wiring in [docs/hardware.md](docs/hardware.md), then `./setup.sh`. To see each check: `sudo systemctl stop pokedex` then `.venv/bin/python -m pokedex selftest` |
| Start | The service crashed right after starting | See why with `journalctl -u pokedex -b`, then `./setup.sh` |

### No sound

The Card shows up but the Description is not read aloud, and `journalctl -u pokedex -b` shows `aplay` … `audio open error`.

- `aplay -l` should list one card, `MAX98357A`. If `vc4hdmi` is listed too, the sound can go to HDMI instead of the speaker on some boots: run `./setup.sh` (it turns HDMI sound off), then `sudo reboot`.
- If `MAX98357A` is missing, check the amplifier wiring in [docs/hardware.md](docs/hardware.md).

### When the screen shows "!"

The Scan could not be done. The words under the "!" say why.

| On the screen | What it means | What to do |
|---|---|---|
| No Wi-Fi | The AI service could not be reached | Check the Wi-Fi (`sudo nmtui` on the Pi) and that the router is online. Press to try again |
| Daily limit reached | Free: today's 10,000 Neurons are used up. Paid: no credit left, or too many requests | Free: wait until 00:00 UTC. Paid: add credit on the OpenAI billing page |
| API key not accepted | The service refused the token, key or Account ID (deleted, expired or mistyped). Free: if the token is fine, Cloudflare may have moved the model to its paid plan | Make a new token or key (see [Get API credentials](#get-api-credentials)), then `./setup.sh --reconfigure`. If that does not help on Free, check the [Workers AI changelog](https://developers.cloudflare.com/changelog/) for the model, or switch to Paid with `./setup.sh --reconfigure` |
| Camera problem | The Frame could not be taken | Turn the device off, check the camera ribbon cable (both ends, contacts the right way round), turn it on again |
| Something went wrong | An unexpected error, such as an answer from the AI the device could not understand | Press to try again. If it keeps happening, restart the device and look at `journalctl -u pokedex -b` |

### The device drops off Wi-Fi

After being left on and untouched for a while, the device shows "!" and "No Wi-Fi" while the router is fine, and SSH cannot reach it. Turning it off with a Long hold and on again brings Wi-Fi back.

- Check that Wi-Fi power saving is off: `sudo iw dev wlan0 get power_save` should say `Power save: off`. If it says `on`, run `./setup.sh`: it turns it off.
- If it also restarts by itself or freezes, check the power supply: see [Random restarts or SD card errors](#random-restarts-or-sd-card-errors).
- To see what happened next time, keep the system log across restarts. Raspberry Pi OS keeps it in memory only, so a restart erases it. Keeping it writes more to the SD card, which wears it a little, so turn it back off when you are done:

  ```sh
  sudo mkdir -p /etc/systemd/journald.conf.d
  printf '[Journal]\nStorage=persistent\nSystemMaxUse=50M\n' | sudo tee /etc/systemd/journald.conf.d/50-keep-log.conf
  sudo systemctl restart systemd-journald
  ```

  After the next drop and restart, `journalctl -b -1` shows the log of the boot before. To turn it off: `sudo rm /etc/systemd/journald.conf.d/50-keep-log.conf` and restart `systemd-journald` again.

### Random restarts or SD card errors

The device restarts by itself, freezes for a moment, drops off Wi-Fi often, or the log shows SD card (`mmc`) errors. The power supply may be too weak: the Pi 3B+ needs the most power while it starts, speaks and takes Frames, and a weak supply or cable sags exactly then.

- On the Pi, run `vcgencmd get_throttled`. `throttled=0x0` means the voltage has been fine since the Pi started. If the **last** digit is not 0 (for example `0x50005`), the Pi is being slowed down **right now**, for low voltage or heat. If only digits further left are set (for example `0xd0000`), it happened at some point since the start and has passed; they stay set until the next restart.
- `journalctl -k -b | grep -i voltage` shows when: each `Undervoltage detected!` is followed, a few seconds later, by `Voltage normalised`.
- A few drops of some seconds while the Pi starts or runs the self-test are normal on the Pi 3B+, even with the official supply. Drops while the device just reads a Description, or restarts, mean the supply or its cable is too weak: use the official 5.1 V, 2.5 A supply plugged straight into the Pi, with no extension or USB hub in between.

## Other hardware

Only the reference hardware above is tested. For another Pi, display, button pin or sound device, see [docs/porting.md](docs/porting.md): which settings to change in `config.toml` and which code another build would need. Other builds are untested.

## Contributing

Read [AGENTS.md](AGENTS.md): commands, the map of the code, how to test without a Pi, and the privacy rules every change must follow. It is written for people and AI assistants alike. Domain words (Scan, Card, Entry…) are defined in [GLOSSARY.md](GLOSSARY.md).

## Credits & Legal

Voices, Piper and PokeAPI, each with its licence and what it asks of you: [CREDITS.md](CREDITS.md).

**Disclaimer.** Pokémon and Pokémon character names are trademarks of Nintendo. Pokémon names, descriptions and artwork are the intellectual property of Nintendo, Creatures Inc. and GAME FREAK Inc. (© The Pokémon Company), protected by copyrights and trademarks. This project is not affiliated with, endorsed by or sponsored by Nintendo, Creatures Inc., GAME FREAK Inc. or The Pokémon Company. This repository contains no Pokémon names, descriptions or artwork as data: setup downloads them from [PokeAPI](https://pokeapi.co) onto your device, for your private, non-commercial use. You use this project at your own risk.

**Licence.** The code in this repository is under the [MIT licence](LICENSE), Copyright (c) 2026 dnamat88. It covers this repository's own code only, not the components setup installs (see [CREDITS.md](CREDITS.md)).
