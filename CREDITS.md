# Credits

What this project uses but did not make, with each licence and what it asks of you. Facts only, not legal advice.

This repository's own code is under the [MIT licence](LICENSE). That licence covers only this repository's code: not the components below, which setup installs or downloads separately, each under its own licence.

## Voices

The three Voices are downloaded by setup from [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) at a pinned revision, each file checked against its sha256 checksum. None is stored in this repository. Setup prints these credits at the end, so they reach the device too.

| Language | Voice | Made from | Licence | What the licence asks |
|---|---|---|---|---|
| English | `en_US-joe-medium` | Dataset by OHF-Voice ([model card](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/joe/medium)) | CC0 (public domain dedication) | Nothing |
| French | `fr_FR-upmc-medium`, speaker `pierre` | UPMC Pierre dataset ([github.com/marytts/upmc-pierre-data](https://github.com/marytts/upmc-pierre-data); [model card](https://huggingface.co/rhasspy/piper-voices/tree/main/fr/fr_FR/upmc/medium)) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) | Credit the source (this row); share adaptations under the same licence |
| Italian | `it_IT-riccardo-x_low` | M-AILABS Speech Dataset ([caito.de](https://www.caito.de/); [model card](https://huggingface.co/rhasspy/piper-voices/tree/main/it/it_IT/riccardo/x_low)) | M-AILABS licence, BSD-style | Keep the copyright notice and licence text; commercial use allowed |

## Software installed by setup

| Component | Author | Licence | Note |
|---|---|---|---|
| [piper-tts](https://github.com/OHF-Voice/piper1-gpl) (Piper) | Open Home Foundation | GPL-3.0 | The speech engine that turns text into speech on the device, with the Voices above. **piper-tts is GPL-3.0 and is installed separately by setup**, from the Python package index; this repository's MIT licence covers only its own code |
| [st7789](https://github.com/pimoroni/st7789-python) | Pimoroni, based on code © 2014 Adafruit Industries | MIT | The display driver |
| [Pillow](https://python-pillow.github.io/) | Jeffrey A. Clark and contributors | MIT-CMU | Draws the screens |
| [picamera2](https://github.com/raspberrypi/picamera2) | Raspberry Pi | BSD-2-Clause | Camera library, from Raspberry Pi OS packages |

Exact versions are pinned, with hashes, in `requirements.lock`.

## In this repository

| Component | Author | Licence | What the licence asks |
|---|---|---|---|
| Noto Sans font (`pokedex/fonts/`) | © 2015-2020 Google LLC (The Noto Project Authors); Noto is a trademark of Google LLC | [SIL Open Font License 1.1](pokedex/fonts/OFL.txt) | Keep the licence file with the font; do not sell the font by itself |

## Pokémon data: PokeAPI

| Component | What it is | Licence | What it asks |
|---|---|---|---|
| [PokeAPI](https://pokeapi.co) | The free web service that setup downloads names, Descriptions and Artwork from (the Prefetch) | PokeAPI's own code: [BSD-3-Clause](https://github.com/PokeAPI/pokeapi/blob/master/LICENSE.md), © Paul Hallett and PokéAPI contributors. **The Pokémon content it serves is not licensed to anyone**: it is the property of Nintendo, Creatures Inc., GAME FREAK Inc. and The Pokémon Company | The BSD licence asks anyone who redistributes PokeAPI's code to keep its copyright notice and disclaimer, and not to use PokeAPI's name to endorse their product without permission; this project only calls the web service and ships none of its code. Its [fair use policy](https://pokeapi.co/docs/v2#fairuse): cache what you download (the device does), keep requests modest (setup paces them) |

Nothing from PokeAPI is stored in this repository: it is downloaded onto your device, for your private use. See the disclaimer in the [README](README.md#credits--legal).

## AI models (online)

Neither model is downloaded: each runs on its provider's servers, used through your own API account and under that provider's terms (see the README, [Before you build](README.md#before-you-build)).

| Preset | Model | Provider | Model licence and terms |
|---|---|---|---|
| Free | `@cf/google/gemma-4-26b-a4b-it` (Gemma 4, by Google) | [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/) | Gemma 4 is under the [Apache License 2.0](https://gemma.ai/resources/apache-2/) (the licence Cloudflare's [model page](https://developers.cloudflare.com/workers-ai/models/gemma-4-26b-a4b-it/) links to). Using it on Cloudflare: [Cloudflare's terms](https://www.cloudflare.com/terms/) and its [service-specific terms](https://www.cloudflare.com/service-specific-terms-overview/) |
| Paid | `gpt-5-mini` | [OpenAI](https://platform.openai.com) | No public licence: the model is used only as a service, under the [OpenAI Services Agreement](https://openai.com/policies/services-agreement/) (it governs API use; minors only with a parent's or guardian's consent) and the [OpenAI usage policies](https://openai.com/policies/usage-policies/) |
