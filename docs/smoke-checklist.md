# Smoke checklist

The physical check on the real device, which the automated tests cannot do. Run it:

- **before each release**: all sections;
- **after a PR that touches real adapters, setup or the service** (`pokedex/adapters/`, `pokedex/setup.py`, `setup.sh`, the service unit): sections 2–5, on the PR's branch, installed with `scripts/deploy-pi <branch>`.

Copy the list into the PR or release notes and tick it. Write down the measured numbers. Never attach photos of a Card, Artwork or people: only the test screen or the No match screen.

## 1. Fresh install, timed (release only)

- [ ] Back up anything on the SD card you want to keep, then flash it fresh: Raspberry Pi OS Lite (64-bit) with Raspberry Pi Imager 2.0 or newer, from raspberrypi.com (not a Linux distribution package). Before putting the card in the Pi, check that `network-config` and `user-data` on `bootfs` hold your Wi-Fi and user, not only commented-out examples.
- [ ] Follow the [README](../README.md) **word for word**, from [Install](../README.md#install). Note every step that is unclear, wrong or out of date, and fix the README.
- [ ] Time it. Setup's summary shows the time of each phase, with the download phases (Packages, Python, Voices, Prefetch) totalled apart. **Budget: under 30 minutes** for everything else plus the time spent answering questions.
- [ ] The first run stops at Interfaces with "Reboot needed"; after `sudo reboot` the rerun continues.
- [ ] Setup ends with every phase ✔ and "Press the button and point at a Pokémon", and prints the Voice credits.
- [ ] Re-check the credential steps for **both** presets on the providers' websites; update the steps and every "checked on" date in the README. Restate or resolve the open doubts (Cloudflare payment card, OpenAI sign-up).
- [ ] Check the gpt-5-mini price on OpenAI's pricing page and the Workers AI allowance on Cloudflare's; update the README if they changed.
- [ ] Record how many Neurons one Scan uses (Cloudflare dashboard → Workers AI) and update the README's free Scans per day with the observed figure. With the Free preset, count Scans with and without a Pick apart: `journalctl -u pokedex` logs `embedding search: margin …, no pick` or `pick among N` for each Scan.
- [ ] (Free) Time a Scan from Press to Card, with and without a Pick; note the slowest. A Pick over 30 s shows an Uncertain match, not "!".

## 2. Setup behaviour

- [ ] `./setup.sh` again: every phase is skipped (already done) and the service is still active.
- [ ] `./setup.sh --reconfigure`: switching preset and Language works; the new credentials are checked with one call.
- [ ] A wrong key at the credentials question names the cause (key, Account ID, quota or network) and asks again.
- [ ] `~/.local/share/pokedex/setup.log` contains no token, key or Account ID (search it for the first characters of each).
- [ ] `ls -l ~/.config/pokedex/env` shows mode `-rw-------` (600).
- [ ] (Release) Interrupt the Prefetch with Ctrl-C, rerun: it resumes, it does not start over.

## 3. Self-test

With the service stopped (`sudo systemctl stop pokedex`), run `.venv/bin/python -m pokedex selftest`:

- [ ] **Startup** ✔ under 5 s: the self-test starts `python -m pokedex run` on its own and times it from process start to its first screen ("Starting…"). It does not go through the service; section 4 checks that. Write down the time.
- [ ] **Screen**: the test pattern is the right way up, with true colours (not a negative).
- [ ] **Camera** ✔.
- [ ] **Voice** en, fr, it: one sentence each, clearly audible, a male Voice.
- [ ] `aplay -l` lists one card, `MAX98357A`, also after a reboot.
- [ ] **Button**: Press, Hold and Long hold are each reported once, at the right time.

Then `sudo systemctl start pokedex`.

## 4. Using the device

- [ ] After a reboot, "Starting…" and "Recognition by AI (online)" appear within 5 s of the service starting, then Idle.
- [ ] Idle shows the Preview: what the camera sees, the right way up, smooth (about 10 pictures a second), with the ring and "Point at a Pokémon" readable over it, inside the dark glass of the red shell. A Press answers as fast as with the Preview off. The screens fill the panel: no black bands at the sides.
- [ ] With a Camera Module 3, the Preview comes into focus by itself on a toy 10–20 cm away.
- [ ] A hand-held Press on a toy in ordinary indoor light gives a Frame without motion blur, and the Preview is not visibly grainy.
- [ ] **Press** on a known toy or trading card: "Hold still…", "Looking…", then its Card, with the start of the Description on the green strip; the Description is read aloud. The LED at the top is amber during the Scan and green on the Card.
- [ ] On a Card with a long Description, the text on the green strip starts moving up about 2 s after the Reading starts, a little at a time, about one line every 2–3 s, and stops at the end; the Reading does not stutter while it moves. When the Reading is over, the strip shows the last lines.
- [ ] **Press during a Reading** stops it and goes back to Idle and its Preview; so does a Press on the Card after the Reading. A Press during "Looking…" is ignored.
- [ ] Pointing at something that is not a Pokémon gives "No Pokémon found" over the Preview, the ring in orange in the same place as on Idle; a Press scans again at once; otherwise it returns to Idle after 3 s.
- [ ] **Hold** (1–4 s): "Release for <Language>" while held; on release a toast with the new Language; the Card re-renders and the Reading restarts in that Language. The Language chip at the top right shows "…" while the Voice loads.
- [ ] A Reading heard before starts at once.
- [ ] Wi-Fi off (unplug the router or `sudo nmcli radio wifi off`), Press: "!" and "No Wi-Fi", back to Idle after 10 s. Wi-Fi back on.
- [ ] `sudo iw dev wlan0 get power_save` says `Power save: off`, also after a reboot. Left on and untouched for an hour (as between two games), it still answers SSH and a Press recognises.
- [ ] **Long hold**: the red bar counts down; at 4 s "Turning off…", then black; the Pi powers off (the green LED stops blinking).
- [ ] Power on again: it boots straight into the Pokédex.
- [ ] `journalctl -u pokedex -b` shows no API key, Account ID or model output beyond the Species name.

## 5. Upgrade and uninstall (release only)

- [ ] On a device with the previous release: `git pull && ./setup.sh`. The service restarts; the Reading cache is kept; the Dex is rebuilt only if its schema changed.
- [ ] `./setup.sh --uninstall`: the service, polkit rule and env file are gone; it asks before deleting `~/.local/share/pokedex`.

## 6. Opt-in live tests (release only)

On a PC with the credentials in the environment (never in a file in the repo):

- [ ] `.venv/bin/pytest -m live`: real Vision presets, PokeAPI and Piper Voices all pass.
