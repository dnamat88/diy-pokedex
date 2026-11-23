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

- Device logic is the pure `step(state, event) -> (state, effects)` in `pokedex/device.py`; the runtime (`pokedex/app.py`) carries out effects.
- Commands live in `pokedex/__main__.py`: `python -m pokedex run` (what the service starts; draws Starting up before any heavy import), `selftest` (real hardware, ✔/✘ per check; stop the service first), `prefetch` and `setup` (what `./setup.sh` hands off to after its bash bootstrap; logic in `pokedex/setup.py`).
- Device trials: `scripts/deploy-pi <branch> [setup flags]` pushes the branch, then over SSH checks out that exact commit detached in the device's clone and runs `./setup.sh`; it exits with setup's code. The host is an alias in your own `~/.ssh/config` (default `pokedex`, or `POKEDEX_HOST`); the clone is `~/diy-pokedex` (or `POKEDEX_DIR`). Never rsync; no address in the repo.
- Hardware, network and time go through the nine ports in `pokedex/ports.py`; setup's system commands go through `System` and its downloads through `Downloader`, both in `pokedex/setup.py`. Fakes are in `tests/fakes.py`. Real adapters live in `pokedex/adapters/` and are the only place allowed to import Pi-only or heavy libraries, lazily (ruff TID251/TID253).
- Only `pokedex/config.py` reads `config.toml`; pass `Config` parts in.
- Tests and fixtures never contain Nintendo/TPC content: invented text and code-generated images only.
- Nothing private in files, commit messages or PR text (no real names, hostnames, private IPs, home paths, personal emails): the privacy scan fails CI. See `docs/privacy-scan.md`.
