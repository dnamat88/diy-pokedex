# Can Piper speak fast enough on a Pi 3B+?

> **Historical snapshot** from 2026-11-20, research for [#3](https://github.com/dnamat88/diy-pokedex/issues/3). The speed estimates here are superseded by measurements on the real device in [#10](https://github.com/dnamat88/diy-pokedex/issues/10) and [#17](https://github.com/dnamat88/diy-pokedex/issues/17); the Voices chosen and their licences are in [CREDITS.md](../../CREDITS.md). Kept for the reasoning: why a 64-bit OS, and how to check a Voice's licence chain.

Research for issue #3. Facts and sources only, no decision. Sources were checked on 2026-11-20.

## TL;DR

- **Project state.** Piper now lives at `OHF-Voice/piper1-gpl` (GPL-3.0-or-later, latest release v1.8.0, 2026-09-04). The old `rhasspy/piper` repo (MIT) is archived. [1][2]
- **Install path on a Pi 3B+.** `pip install piper-tts` ships prebuilt wheels for **aarch64 only**, and onnxruntime 1.32.0 also ships aarch64 wheels only (no armv7). That fits Raspberry Pi OS Lite **64-bit**, which officially supports the 3B+ (Debian 13). On 32-bit OS the only prebuilt option is the archived `rhasspy/piper` v1.2.0 `piper_armv7` binary. [2][3][4][5]
- **Speed.** I found **no primary Pi 3/3B+ benchmark**. The only first-party Pi numbers are on a **Pi 4** (onnx, 2023): RTF 0.494 for low quality, 0.803 for medium and 5.307 for high. Home Assistant's docs say medium is "usable" on a Pi 4. The Pi 3B+ has a slower core (Cortex-A53 at 1.4 GHz vs the Pi 4's A72), so expect worse numbers there. The real figure has to be **measured on the device**. [6][7][8]
- **Licenses.** The Piper engine is GPL-3.0-or-later. Piper makes **no license grant over voices**: each voice's `MODEL_CARD` is the only licensing information, and it covers only that voice's own dataset. You have to walk the "Finetuned from" chain back to the base. Voices whose whole chain allows commercial use exist for IT (`paola`, `serena`), FR (`siwis`, medium only) and EN (several) at **medium** quality. Most **low / x_low** options descend from lessac or ryan (non-commercial), or have an unreviewed license. [9][10][11]
- **Latency levers documented upstream:** keep the model loaded (the CLI reloads it on every call), sentence-level streaming in the Python API, and encoder/decoder split streaming in `libpiper` (C API) for sub-second first audio. [12][13][14]

## Hardware baseline

| | Pi 3B+ | Pi 4 (where the only Piper Pi benchmarks come from) |
|---|---|---|
| SoC | BCM2837B0, Cortex-A53 (ARMv8) 64-bit @ 1.4 GHz [7] | Cortex-A72 |
| RAM | 1 GB LPDDR2 [7] | the benchmark used a 4 GB board [6] |

Raspberry Pi OS Lite (64-bit), released 6 Oct 2026 on Debian 13 "trixie", lists the 3B, 3B+ and 3A+ as compatible. [5]

## Piper: where it lives, license, packaging

- `OHF-Voice/piper1-gpl`: active (last push 2026-11-20), license GPL-3.0, releases v1.6.1 → v1.7.0 → v1.8.0 (2026-09-04). The README says the Open Home Foundation is "looking for maintainers". [1]
- `rhasspy/piper`: **archived**, MIT. Its README reads "Development has moved: https://github.com/OHF-Voice/piper1-gpl". [2]
- PyPI `piper-tts` 1.8.0: license `GPL-3.0-or-later`, `requires_python >=3.9`, runtime dependency `onnxruntime>=1,<2`. [3]
- v1.8.0 release wheels: macOS x86_64/arm64, `manylinux aarch64`, `manylinux x86_64`, win_amd64, plus an sdist. There is **no armv7 wheel**. [1]
- PyPI `onnxruntime` 1.32.0 ARM Linux wheels: `manylinux_2_28_aarch64` for cp311 to cp314 only, **no armv7**. [4]
- Legacy 32-bit route: the piper1-gpl CLI docs still link prebuilt binaries from the archived repo, v1.2.0: `piper_armv7.tar.gz`, described as "32-bit Raspberry Pi 3/4". Maintainer's earlier note: "Microsoft does not provide 32-bit builds of their ONNX runtime". [12][15]
- GPL interaction with an MIT project (from the FSF GPL FAQ, not legal advice): "If modules are designed to run linked together in a shared address space, that almost surely means combining them into one program. By contrast, pipes, sockets and command-line arguments are communication mechanisms normally used between two separate programs." In practice, importing `piper` in-process and calling the `piper` CLI or HTTP server as a separate process fall on different sides of that line. [16]

## Speed: what is published

First-party benchmark by the Piper author (rhasspy/piper #33, 2023, CPU only, single-speaker model). RTF = synthesis time / audio duration, lower is better. [6]

| System | Framework | Quality | RTF |
|---|---|---|---|
| Pi 4 (4 GB) | onnx | low | 0.494 |
| Pi 4 (4 GB) | onnx | medium | 0.803 |
| Pi 4 (4 GB) | onnx | high | 5.307 |
| Ryzen 5950X | onnx | medium | 0.030 |

- Home Assistant Piper add-on docs: "On a Raspberry Pi 4, up to the `medium` models will run with usable speed. If audio quality is not a priority, prefer the `low` or `x-low` voices as they will be noticeably faster than `medium`." The add-on itself is built only for `amd64` and `aarch64`. [8]
- Quality tiers, from the same docs: `x_low` 16 kHz "smallest/fastest", `low` 16 kHz "fast", `medium` 22.05 kHz, `high` 22.05 kHz "slowest". [8]
- **No primary Pi 3 / 3B+ Piper benchmark was found.** I searched both Piper repos' issues and the web. Only secondary blog posts turned up, none with a reproducible Pi 3 figure. The Pi 4 numbers above are from 2023-era onnxruntime and do not transfer directly to the A53.

**Back-of-envelope only, not a measurement.** A 150–300 character Pokédex description is very roughly 10–20 s of speech. At the Pi 4's medium RTF of 0.8, that is about 8–16 s of compute for the whole text, and the Pi 3B+ would be slower than that. The value that matters for UX is the **time to first audio**, and that depends on chunking (next section).

### Suggested on-device measurement (to close the gap)

On Pi OS Lite 64-bit: `pip install piper-tts`, download one voice per language, then time `PiperVoice.load(...)` and `synthesize_wav(...)` separately on 3 real descriptions per language, for x_low/low/medium where they exist. Record wall time, audio duration (RTF), time to the first chunk, and peak RSS (`/usr/bin/time -v`).

## Memory footprint

- No first-party RAM figure is published. Model file sizes from `voices.json` [9]: medium about 63 MB; x_low about 28 MB (`it_IT-riccardo-x_low`, `fr_FR-siwis-low`); high about 114 MB; multi-speaker medium about 77 MB. `low` voices are also about 63 MB, so on disk `low` is not smaller than `medium`.
- The CLI docs say per-call loading is slow: "It can be slow, however, because it needs to load the voice model each time. For repeated use, the web server is recommended." [12]
- Peak RSS with one model loaded, and with three loaded (EN/FR/IT), on a 1 GB board is **unmeasured**. It belongs in the on-device measurement above.

## Latency levers documented upstream

- **Keep the model loaded:** use the Python API (`PiperVoice.load` once) or the HTTP server (`pip install piper-tts[http]`), not the CLI per utterance. [12][13]
- **Sentence streaming (Python):** `PiperVoice.synthesize(...)` yields audio chunks (`chunk.audio_int16_bytes`) that can be played as they arrive. [13]
- **Sub-sentence streaming (C API, `libpiper`):** by default a whole sentence is synthesized before audio is returned ("for long sentences this means waiting several seconds for the first sound"). `python3 -m piper.split_voice_for_streaming model.onnx` writes encoder/decoder files. `libpiper` then decodes in chunks "so playback can start after a fraction of a second", with output identical to non-streamed audio. The docs describe this for `libpiper`; they do not say the Python API uses it. [14]
- **Speaking rate:** `SynthesisConfig(length_scale=...)` (a larger value means slower speech, which also means more audio to synthesize). [13]

## Voice licenses (it / en / fr)

Upstream policy [10]:

- "The Piper project makes **no license grant of its own over voice models**". Each voice's `MODEL_CARD` `License` line covers "that voice's own dataset only". You must follow the `Training` line back to a voice "Trained from scratch".
- `en_US-lessac` (Blizzard 2013) limits use to "research and exploration of speech technologies" and excludes commercial use. "A large share" of voices descend from it.
- "Shipping `.onnx` files to end users is redistribution… carry the `MODEL_CARD` with each voice." The `.onnx.json` and `voices.json` carry no licensing information.
- Many voices were **retrained in late 2026** onto CC0 (`nl_BE-rdh`) or CC BY 4.0 (`en_US-hifi_tts_92`) bases while keeping the same name. An older downloaded copy may still be lessac-derived, so check the card of the copy you actually have. [11]
- Side note: the Hugging Face `rhasspy/piper-voices` repo front-matter says `license: mit` [9]. That contradicts the upstream statement that no grant is made over voices; the LICENSING page is the more specific statement.

Model cards checked for this ticket (Hugging Face `rhasspy/piper-voices`, `main`) [9][11]:

| Voice | Quality / rate | Own dataset license | Chain | On upstream "commercial use" list? |
|---|---|---|---|---|
| `it_IT-paola-medium` | medium, 22.05 kHz | CC0 | ← hifi_tts_92 (CC BY 4.0) | yes |
| `it_IT-serena-medium` | medium, 22.05 kHz | CC BY 4.0 (synthetic dataset) | trained from scratch | yes |
| `it_IT-riccardo-x_low` | x_low, 16 kHz, 28 MB | "See URL" (M-AILABS) | trained from scratch | no ("See URL" = not reviewed) |
| `fr_FR-siwis-medium` | medium, 22.05 kHz | CC BY 4.0 | ← hifi_tts_92 (CC BY 4.0) | yes |
| `fr_FR-siwis-low` | low, 16 kHz, 28 MB | CC BY 4.0 | ← ryan low (non-commercial) | no |
| `fr_FR-tom-medium` | medium, **44.1 kHz** | AGPLv3 | "See URL" | no |
| `en_US-joe-medium` | medium, 22.05 kHz | CC0 | ← rdh (CC0) | yes |
| `en_US-kathleen-medium` | medium, 22.05 kHz | CC0 | ← hifi_tts_92 (CC BY 4.0) | yes |
| `en_GB-cori-medium` | medium, 22.05 kHz | CC BY 4.0 (Hi-Fi TTS) | ← hifi_tts_92 | yes |
| `en_US-lessac-low` | low, 16 kHz | Blizzard 2013 (non-commercial) | trained from scratch | no |

Upstream also notes that for the rdh group "Only the `medium` quality of these voices is listed. Other qualities… still descend from lessac or ryan" [11]. A CC BY base (hifi_tts_92) "carries an attribution requirement into every voice fine-tuned from it" [10].

Distribution facts: if voices are **downloaded at setup** (`python3 -m piper.download_voices <name>` [12], or straight from Hugging Face), the repo itself does not redistribute `.onnx` files. Bundling them in the repo or an image is redistribution, and the `MODEL_CARD` must travel with each voice. [10]

## Cheap "robot" effect

- **SoX:** reads from stdin and writes to stdout with `-` (needs `-t` for raw input), and `play` writes to the default audio device. Relevant effects: `flanger`, `phaser`, `chorus`, `echo`, `pitch` (cents, tempo unchanged), `overdrive`, `tremolo`, `highpass`. [17]
- **FFmpeg:** the `afftfilt` docs include an explicit "robotize" example: `afftfilt="real='hypot(re,im)*sin(0)':imag='hypot(re,im)*cos(0)':win_size=512:overlap=0.75"`. FFmpeg also has `chorus`, `flanger` and `vibrato` filters. [18]
- Latency and CPU cost of either on the A53 are **not published**. Measure them alongside Piper, since a streaming pipeline (piper raw → sox → audio device) adds the effect's buffering to the time to first audio. `afftfilt` with `win_size=512` buffers at least one FFT window.

## Fallback options (not evaluated, listed for the decision ticket)

- **Lower quality tier:** x_low/low are documented as faster [8]. License availability for it/en/fr at those tiers is limited (table above).
- **Pre-render at setup on the device:** synthesize every species description × language once and cache WAV/OGG files. This makes speaking latency zero at the cost of setup time and storage. Size it as species × 3 languages × ~10–20 s of audio.
- **Lazy per-species cache:** synthesize on the first scan, then replay from cache.
- **Stream while synthesizing:** sentence chunks (Python) or `libpiper` encoder/decoder split. [13][14]
- **Remote / premium TTS** (e.g. ElevenLabs, already listed in the map as "optional premium voice") for when the network is available.

## Open questions (need device measurement)

1. Real RTF and time to first audio for it/en/fr at x_low/low/medium on a Pi 3B+ running 64-bit OS.
2. Peak RSS with 1 vs 3 voices loaded, and model load time from SD card.
3. Whether streaming from `libpiper` is reachable from the language chosen in the architecture ticket.
4. CPU and latency cost of the robot filter in a live pipe.

## Sources

1. OHF-Voice/piper1-gpl repo, README and v1.8.0 release assets: https://github.com/OHF-Voice/piper1-gpl
2. rhasspy/piper (archived): https://github.com/rhasspy/piper
3. PyPI piper-tts: https://pypi.org/project/piper-tts/
4. PyPI onnxruntime 1.32.0 files: https://pypi.org/project/onnxruntime/#files
5. Raspberry Pi OS downloads: https://www.raspberrypi.com/software/operating-systems/
6. Piper author's benchmarks, rhasspy/piper #33: https://github.com/rhasspy/piper/issues/33 (see also #235)
7. Raspberry Pi 3 Model B+ product page: https://www.raspberrypi.com/products/raspberry-pi-3-model-b-plus/
8. Home Assistant Piper add-on docs: https://github.com/home-assistant/addons/blob/master/piper/DOCS.md
9. Voices and model cards: https://huggingface.co/rhasspy/piper-voices (`voices.json`, per-voice `MODEL_CARD`)
10. Piper voice licensing: https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md
11. Piper commercial use list: https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md
12. Piper CLI docs: https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/CLI.md
13. Piper Python API: https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/API_PYTHON.md
14. Piper streaming: https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/STREAMING.md
15. ARMv7 support thread, rhasspy/piper #67: https://github.com/rhasspy/piper/issues/67
16. GNU GPL FAQ, "Mere aggregation": https://www.gnu.org/licenses/gpl-faq.html#MereAggregation
17. SoX man page: https://linux.die.net/man/1/sox
18. FFmpeg filters (`afftfilt`): https://ffmpeg.org/ffmpeg-filters.html#afftfilt
