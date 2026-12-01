# Research: what Pokémon data and media may a public repo ship or fetch?

> **Historical snapshot** from 2026-11-20, research for [#4](https://github.com/dnamat88/diy-pokedex/issues/4). What the project does with it is in the README's [Credits & Legal](../../README.md#credits--legal) and in [CREDITS.md](../../CREDITS.md): this repository ships no Pokémon names, Descriptions or Artwork. Section 7 is about Gemini, which the project no longer uses; it is kept for the record.

Ticket: #4 (map: #1). Retrieved 2026-11-20.

> **Not legal advice.** This is a fact base collected from primary sources
> (licence files, official terms, public DMCA records). It records what the
> sources say, not what this project should do. Decisions belong to the
> setup-script and README tickets.

## 1. Who owns what

| Claim | Source |
| --- | --- |
| "© 2026 Pokémon. © 1995–2026 Nintendo/Creatures Inc./GAME FREAK inc." and "Pokémon, Pokémon character names […] are trademarks of Nintendo." | [pokemon.com legal information](https://www.pokemon.com/us/legal/information) |
| The only fan-use clause on that page is about **Fan Art**: distributing it grants TPCi a licence, and "In no uncertain terms, does Pokémon's use of Fan Art constitute a grant to Fan Art's creator to use the Pokémon intellectual property or Fan Art beyond a personal, noncommercial home use." No permission process for fan software or fan sites is described. | same page |
| PokeAPI's own licence carries the line "Pokémon and Pokémon character names are trademarks of Nintendo." | [PokeAPI/pokeapi LICENSE.md](https://github.com/PokeAPI/pokeapi/blob/master/LICENSE.md) (BSD-3-Clause, for the PokeAPI code) |
| The sprites repo: "All image contents within are Copyright The Pokémon Company. This repository is distributed under CC0 1.0 Universal." | [PokeAPI/sprites LICENCE.txt](https://github.com/PokeAPI/sprites/blob/master/LICENCE.txt) |
| Some sprites in that repo are fan-made: B&W-style sprites with IDs > 650 "are thus not official" (Smogon community), and shiny variants of `official-artwork` are "custom shiny sprites" by named spriters. | [PokeAPI/sprites README](https://github.com/PokeAPI/sprites#readme) |
| `PokeAPI/api-data` (static JSON dump of the API) has no LICENSE file. | [PokeAPI/api-data](https://github.com/PokeAPI/api-data) (404 on `LICENSE.md`, none listed) |

Observed fact: the CC0 dedication in the sprites repo covers only what the
"Affirmer" owns ("to the extent that he or she is an owner of Copyright"). The
same file states the image contents are TPC's copyright, so CC0 there does not
describe a licence from TPC for the images.

Nothing found grants any third party a licence to redistribute official
artwork, sprites, names or Pokédex flavor text. PokeAPI's README says its
database is built from CSV files in `data/v2/csv`; it does not state their
origin or licence. veekun (section 6) describes its comparable CSVs as "data
extracted from the Pokémon series of video games".

## 2. PokeAPI: terms, fair use, rate limits

From [pokeapi.co/docs/v2](https://pokeapi.co/docs/v2):

- "No authentication is required to access this API […] Since the move to
  static hosting in November 2018, rate limiting has been removed entirely, but
  we still encourage you to limit the frequency of requests to limit our
  hosting costs."
- Fair Use Policy: "People not complying with the fair use policy will have
  their IP address permanently banned." "PokéAPI is primarily an educational
  tool, and we will not tolerate denial of service attacks preventing people
  from learning."
- Rules: "Locally cache resources whenever you request them." / "Be nice and
  friendly to your fellow PokéAPI developers." / report vulnerabilities
  responsibly.
- Only `GET` is allowed.

GraphQL (beta), from [pokeapi.co/docs/graphql](https://pokeapi.co/docs/graphql):
"A 100 calls/h per IP rate-limit is put in place, the instance is set to reboot
every day at 1 AM UTC with a consequent 2 minutes of downtime".

### Size of a one-time prefetch (measured 2026-11-20)

| Item | Count | Note |
| --- | --- | --- |
| `pokemon-species` | 1025 | Each species object already contains `names` and `flavor_text_entries` in all languages, including `en`, `fr`, `it` (checked on species 25). So 3 languages do **not** multiply requests. |
| `pokemon` (incl. alternate/regional forms) | 1351 | Species 25 lists 17 `varieties`. |
| Official artwork PNG | ~1025+ | Served from `raw.githubusercontent.com/PokeAPI/sprites/…`, not from pokeapi.co; species 25 artwork is ~118 KB, `cache-control: max-age=300`. |

So a full REST prefetch is on the order of 2–3k JSON GETs plus ~1–1.4k image
GETs, once per device. REST has no published numeric limit; the only stated
rules are "cache locally" and "limit the frequency". Alternatives that avoid
hitting pokeapi.co: the static JSON in `PokeAPI/api-data`, or self-hosting
(PokeAPI README documents `make build-db` / Docker / Kubernetes).

## 3. Status by kind of content

What the sources say, per item. "Ship" = committed to the public repo or a
release artifact. "Fetch" = downloaded by the user's device at setup/run time.

| Content | Owner per sources | Licence available to us | Shipped in repos found? |
| --- | --- | --- | --- |
| Species names (EN/FR/IT) | Trademarks of Nintendo | None. Trademarks protect use as a brand, not mention; no source here grants or forbids nominative use. | Yes, widely (veekun, PokeAPI, Showdown data files). |
| Pokédex flavor text | Game text, © Nintendo/Creatures/GAME FREAK (veekun: "data extracted from the Pokémon series of video games") | None | Yes in veekun/PokeAPI CSVs, each with an IP disclaimer. |
| Official artwork / sprites | "Copyright The Pokémon Company" | None (CC0 on the repo does not cover TPC's rights) | Yes in PokeAPI/sprites; these exact kinds of images are what TPCi DMCA notices targeted (section 5). |
| Fan-made sprites (Smogon, custom shinies) | Their creators; PokeAPI thanks them "for allowing us to use and serve" | Permission was given to PokeAPI, not stated as a public licence | — |
| TTS audio of flavor text | Underlying text as above; the audio is a derivative recording of it. Voice model licence also applies (section 4). | None for the text | No precedent found either way. |

Facts relevant to "cache on device vs ship": PokeAPI's own rule is to cache
locally; TPC's only stated tolerance is for "personal, noncommercial home use"
(in the Fan Art context). No source found addresses device-local caches
directly.

## 4. Piper voices (relevant to TTS audio)

Piper voices are distributed per voice, each with its own model card
([rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices); repo
metadata `license: mit` for the repo, but dataset licences vary):

| Voice | Dataset licence (from MODEL_CARD) |
| --- | --- |
| `it_IT-paola-medium` | CC0 |
| `it_IT-riccardo-x_low` | "See URL" (M-AILABS dataset) |
| `fr_FR-siwis-medium` | CC-BY 4.0 |
| `en_US-amy-medium` | "See URL" (Mycroft mimic3-voices) |
| `en_US-lessac-medium` | Blizzard 2013 Lessac licence: a "RESEARCH LICENCE AGREEMENT", granted per named licensee after manual verification |

Several recent voices are fine-tuned from `hifi_tts_92` (Hi-Fi TTS reader 92).
Whether generated audio inherits a dataset licence is not stated by these
sources.

## 5. Precedent: takedowns of Pokémon material on GitHub

All from GitHub's public [github/dmca](https://github.com/github/dmca) record.

| Date | Sender | Target | What was claimed |
| --- | --- | --- | --- |
| 2016-03-07 | TPCi paralegal | `pokereact` Chrome extension | Images of 8 Pokémon, each named in the notice, "displayed and distributed via GitHub without permission"; individual image files listed. [notice](https://github.com/github/dmca/blob/master/2016/2016-03-07-Pokemon.md) |
| 2017-03-09 | Counsel for TPCi | `pokiimap` (Pokémon GO map app) | "Third Cease and Desist Notice"; app "reproduces and displays" copyrighted Pokémon images, with US copyright registration numbers per species. [notice](https://github.com/github/dmca/blob/master/2017/2017-03-09-pokiimap.md) |
| 2018-08-27 | Counsel for Nintendo of America | `pokemon-essentials-mirror` (fan-game engine) | Content from the Pokémon games; "Removal. No other changes are acceptable." [notice](https://github.com/github/dmca/blob/master/2018/2018-08-27-Nintendo.md) |
| 2020-04-08 | Nintendo Legal | GitHub Pages GBA ROM site | Pokémon ROMs among others. [notice](https://github.com/github/dmca/blob/master/2020/04/2020-04-08-Nintendo.md) |

Pattern in these records: notices name **image files and game content
redistributed in the repo**. No notice was found targeting a repo for code
that fetches from PokeAPI at runtime, nor targeting PokeAPI/sprites or
veekun/pokedex themselves. Absence of a notice is not permission.

## 6. How comparable open-source projects word their disclaimers

- **veekun/pokedex** (MIT, [README](https://github.com/veekun/pokedex#license-and-copyright)):
  "This repository includes data extracted from the Pokémon series of video
  games. All of it is the intellectual property of Nintendo, Creatures, inc.,
  and GAME FREAK, inc. and is protected by various copyrights and trademarks.
  The author believes that the use of this intellectual property for a fan
  reference is covered by fair use […] That said, any use of this library and
  its included data is **at your own legal risk**."
- **PokeAPI** (BSD-3-Clause): one line in the licence and site footer:
  "Pokémon and Pokémon character names are trademarks of Nintendo."
- **PokeAPI/sprites**: "All image contents within are Copyright The Pokémon
  Company."
- **smogon/pokemon-showdown** (server MIT, client AGPL-3.0): README licence
  sections cover only code; no IP disclaimer found in the README.

Typical elements, by frequency in the above: (1) names are trademarks of
Nintendo; (2) images/data © The Pokémon Company / Nintendo / Creatures /
GAME FREAK; (3) not affiliated with or endorsed by them (common wording on
fan sites; not present verbatim in the four repos above); (4) code licence
applies to code only; (5) "at your own risk".

## 7. Gemini API terms relevant to camera frames

*Gemini is no longer used by this project; this section is kept for the record.*

From [Gemini API Additional Terms of Service](https://aistudio.google.com/docs/terms)
(effective March 23, 2026; `ai.google.dev/gemini-api/terms` redirects there):

- **Age:** "You must be 18 years of age or older to use the APIs." And: "You
  also will not use the Services as part of a website, application, or other
  service […] that is directed towards or is likely to be accessed by
  individuals under the age of 18."
- **Region:** "You may use only Paid Services when making API Clients available
  to users in the European Economic Area, Switzerland, or the United Kingdom."
  For users in those regions, the Paid-Services data terms apply to all
  services, including unpaid quota.
- **Unpaid Services data use:** Google may use content to "develop Google
  products and services and machine learning technologies"; "human reviewers
  may read, annotate, and process your API input and output." "Do not submit
  sensitive, confidential, or personal information to the Unpaid Services."
- **Paid Services data use:** Google "doesn't use your prompts […] or responses
  to improve our products"; it "logs prompts and responses for a limited
  period of time" for safety/legal purposes.
- **Outputs:** "Google won't claim ownership over that content." "You're
  responsible for your use of generated content".
- Also: must comply with the Prohibited Use Policy; the terms include a
  "Hardware Safety" section (not reviewed in detail here).

Facts directly relevant to camera frames: a frame of a toy or card may also
contain people, faces or a home interior, which falls under "personal
information" on Unpaid Services.

## 8. Open points not settled by primary sources

- Whether device-local caching of artwork/flavor text vs shipping it changes
  the legal position (no source addresses this).
- Whether nominative use of names in a public repo is fine in the EU/Italy
  (trademark law, not covered by any source above).
- Numeric tolerance for a REST bulk prefetch on pokeapi.co (no published
  limit).
- Whether GitHub `raw.githubusercontent.com` throttles ~1k image GETs from one
  IP (not documented in the sources checked).
