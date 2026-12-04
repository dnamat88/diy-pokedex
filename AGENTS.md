## Agent skills

### Issue tracker

Issues are tracked in this repo's GitHub Issues via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` plus `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## Talking to the maintainer

The maintainer is a beginner and this project is meant to teach. In every reply, not only when asked:

- Before a command or step, say what it does, why it is needed and what happens if it is skipped. Break commands down piece by piece.
- Expand every acronym the first time it appears in a message, e.g. "PR (pull request)", "CI (continuous integration)".
- Prefer plain words and small analogies to jargon. A short explanation the maintainer follows beats a dense summary they don't.

## Development

Python 3.13 in a venv, installed only from the hash-pinned lockfile:

```sh
python3.13 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements-dev.lock
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/pytest
.venv/bin/pytest --update-goldens   # only when a screen changes on purpose; review the PNGs
.venv/bin/pytest -m live            # opt-in: real Vision presets, PokeAPI and Piper Voices; never in CI
```

To change a dependency, edit `requirements.in` / `requirements-dev.in` and regenerate the locks with `uv pip compile <in> --universal --python-version 3.13 --generate-hashes -o <lock>`.

### Commands

`pokedex/__main__.py` holds the four commands:

- `python -m pokedex run`: what the service starts; draws the "Starting…" screen (`strings.py` `starting`, with "Recognition by AI (online)") before any heavy import.
- `selftest`: real hardware, ✔/✘ per check; stop the service first (`sudo systemctl stop pokedex`).
- `prefetch`: fills the Dex from PokeAPI; resumable.
- `setup`: what `./setup.sh` hands off to after its bash bootstrap; logic in `pokedex/setup.py`.

Device trials: `scripts/deploy-pi <branch> [setup flags]` pushes the branch, then over SSH checks out that exact commit detached in the device's clone and runs `./setup.sh`; it exits with setup's code. The host is an alias in your own `~/.ssh/config` (default `pokedex`, or `POKEDEX_HOST`); the clone is `~/diy-pokedex` (or `POKEDEX_DIR`). Never rsync; no address in the repo. Before release and after adapter, setup or service PRs, run `docs/smoke-checklist.md`.

### Modules

Each module's docstring is its spec; read it before changing the module.

- `device.py`: the pure `step(state, event) -> (state, effects)`, every screen and Gesture policy. `core.py`, the pure core around it: `Core.handle(item) -> commands` feeds Device, the GestureDetector and the Preview pacing (when to ask the camera for a Preview picture, which ones are drawn) in their order. `app.py`, the runtime, carries out the commands (one main thread, one event queue, workers that post back).
- `recognition.py` (camera → Capture + Recognition: the question, the Embedding search over `dex.py`, the Pick → `Match | NoMatch`, or `ScanFailure(Cause)`), `dex.py` (the on-device Entries), `narrator.py` + `reading_cache.py` (Readings), `gestures.py` (raw edges → Gestures), `screens.py` + `strings.py` (panel-sized images, EN/FR/IT text).
- `prefetch.py`, `selftest.py`, `setup.py`: the non-app commands.
- `language.py`: the supported Languages, in the order a Hold cycles through them.
- `config.py`: the only reader of `config.toml`; pass `Config` parts in.

### Seams

Hardware, network and time go through the ten ports in `pokedex/ports.py`; setup's system commands go through `System` and its downloads through `Downloader`, both in `pokedex/setup.py`. Fakes are in `tests/fakes.py`; tests drive the app through them and assert on the fake Display and Speaker. Real adapters live in `pokedex/adapters/`, stay thin (CI never runs them), and are the only place allowed to import Pi-only or heavy libraries, lazily (ruff TID251/TID253).

### Privacy and content rules

- Nothing private in files, commit messages or PR text (no real names, hostnames, private IPs, home paths, personal emails, keys): the privacy scan fails CI. See `docs/privacy-scan.md`.
- Tests, fixtures and images use invented text and code-generated images only: no Nintendo/TPC content (Artwork, Species names as data, Descriptions), no people.
- Logs never hold the API key, Account ID, Frames or model output beyond the Species name.

### Docs

- Domain words (Scan, Card, Entry, Form…): `GLOSSARY.md`. Hard-to-reverse decisions: `docs/adr/`.
- Cloner docs: `README.md`, `docs/hardware.md`, `docs/porting.md`, `CREDITS.md`. `tests/test_docs.py` fails when a setup phase or Scan failure cause lacks a README troubleshooting row, a setup phase is missing from the README install steps, or a pinned Voice lacks a credit: update the README or `CREDITS.md` with the change.
