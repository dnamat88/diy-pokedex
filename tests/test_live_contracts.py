"""Opt-in contract tests against the real services. Never run in CI.

Run them before a release with ``.venv/bin/pytest -m live``. They check only
the shape of each response, never its content, and send a generated image.
A Vision preset's tests are skipped when its secrets are not in the
environment. PokeAPI needs no key; its test makes a handful of calls.
"""

import io
import os

import pytest
from PIL import Image, ImageDraw

from pokedex import config as config_module
from pokedex.adapters.pokeapi import HttpPokeAPI
from pokedex.adapters.vision import HttpVision
from pokedex.recognition import PROMPT
from tests.conftest import ROOT

pytestmark = pytest.mark.live


def generated_frame() -> bytes:
    """A drawn shape, so no real Frame (or person) is ever sent."""
    image = Image.new("RGB", (320, 240), "#dde8f0")
    draw = ImageDraw.Draw(image)
    draw.ellipse([(110, 70), (210, 170)], fill="#6b8f3a", outline="#2f4a16", width=4)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG")
    return buffer.getvalue()


@pytest.mark.parametrize("name", ["free", "paid"])
def test_vision_preset_replies_with_text(name: str) -> None:
    preset = config_module.load(ROOT / "config.example.toml").recognition.presets[name]
    needed = [preset.api_key_env] + ([preset.account_id_env] if preset.account_id_env else [])
    missing = [env for env in needed if not os.environ.get(env)]
    if missing:
        pytest.skip(f"set {', '.join(missing)} to run")
    reply = HttpVision(preset, os.environ).ask(generated_frame(), PROMPT)
    assert isinstance(reply, str) and reply.strip()


def test_pokeapi_resources_have_the_fields_prefetch_reads() -> None:
    api = HttpPokeAPI()
    assert isinstance(api.resource("pokemon-species?limit=1")["count"], int)

    species = api.resource("pokemon-species/1")
    assert {"name", "names", "flavor_text_entries", "varieties"} <= species.keys()
    entry = species["flavor_text_entries"][0]
    assert {"flavor_text", "language", "version"} <= entry.keys()
    variety = species["varieties"][0]
    assert {"is_default", "pokemon"} <= variety.keys()

    pokemon = api.resource(f"pokemon/{variety['pokemon']['name']}")
    assert {"types", "sprites", "forms"} <= pokemon.keys()
    assert {"slot", "type"} <= pokemon["types"][0].keys()
    form = api.resource(f"pokemon-form/{pokemon['forms'][0]['name']}")
    assert {"names", "form_names"} <= form.keys()

    type_names = api.resource(f"type/{pokemon['types'][0]['type']['name']}")["names"]
    assert {"language", "name"} <= type_names[0].keys()
    version = api.resource(f"version/{entry['version']['name']}")
    group = api.resource(f"version-group/{version['version_group']['name']}")
    assert isinstance(group["order"], int)

    url = pokemon["sprites"]["other"]["official-artwork"]["front_default"]
    assert api.artwork(url).startswith(b"\x89PNG")
