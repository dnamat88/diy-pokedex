"""Opt-in contract tests against the real services. Never run in CI.

Run them before a release with ``.venv/bin/pytest -m live``. They check only
the shape of each response, never its content, and send a generated image.
A Vision preset's tests are skipped when its secrets are not in the
environment; the Embedder and the pick need the Free preset's. PokeAPI needs
no key; its test makes a handful of calls.
"""

import io
import os

import pytest
from PIL import Image, ImageDraw

from pokedex import config as config_module
from pokedex.adapters.pokeapi import HttpPokeAPI
from pokedex.adapters.vision import HttpVision, embedder_for
from pokedex.config import VisionPreset
from pokedex.recognition import PICK, PROMPT
from tests.conftest import ROOT

pytestmark = pytest.mark.live


def generated_frame(fill: str = "#6b8f3a", size: tuple[int, int] = (320, 240)) -> bytes:
    """A drawn shape, so no real Frame (or person) is ever sent."""
    image = Image.new("RGB", size, "#dde8f0")
    draw = ImageDraw.Draw(image)
    w, h = size
    box = [(w // 3, h // 4), (2 * w // 3, 3 * h // 4)]
    draw.ellipse(box, fill=fill, outline="#2f4a16", width=4)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG")
    return buffer.getvalue()


def preset_with_secrets(name: str) -> VisionPreset:
    """A shipped preset; skips the test when its secrets are not in the environment."""
    preset = config_module.load(ROOT / "config.example.toml").recognition.presets[name]
    needed = [preset.api_key_env] + ([preset.account_id_env] if preset.account_id_env else [])
    missing = [env for env in needed if not os.environ.get(env)]
    if missing:
        pytest.skip(f"set {', '.join(missing)} to run")
    return preset


@pytest.mark.parametrize("name", ["free", "paid"])
def test_vision_preset_replies_with_text(name: str) -> None:
    preset = preset_with_secrets(name)
    reply = HttpVision(preset, os.environ).ask([PROMPT, generated_frame()])
    assert isinstance(reply, str) and reply.strip()


def test_the_free_presets_embedder_gives_one_number_list_per_picture() -> None:
    embedder = embedder_for(preset_with_secrets("free"), os.environ)
    assert embedder is not None
    green = embedder.embed(generated_frame())
    blue = embedder.embed(generated_frame("#3a6b8f", (448, 448)))
    assert len(green) == len(blue) >= 128  # the same model, whatever the picture's size
    assert all(isinstance(x, float) for x in green)


def test_the_free_preset_answers_a_pick_among_several_pictures() -> None:
    preset = preset_with_secrets("free")
    parts: list[str | bytes] = [
        "Reference 1: Green blob",
        generated_frame("#6b8f3a", (448, 448)),
        "Reference 2: Blue blob",
        generated_frame("#3a6b8f", (448, 448)),
        "Photo:",
        generated_frame(),
        PICK,
    ]
    reply = HttpVision(preset, os.environ).ask(parts)
    assert isinstance(reply, str) and "reference" in reply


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
