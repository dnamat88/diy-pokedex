"""Behaviour: the Card matches the Form held up, and says so when unsure.

Read the golden PNGs next to these tests to see each Card:
tests/goldens/card_form-en.png (the invented Frostian Form: its own name, types
and Artwork), tests/goldens/card_uncertain-en.png (an amber "?" after the name)
and tests/goldens/card_form_unknown-<language>.png (the Default Form Card with
a small "Form unknown" note).
"""

import json
from dataclasses import replace
from typing import Any

import pytest
from PIL import Image

from pokedex.config import Config
from pokedex.dex import Dex
from pokedex.language import Language
from tests.conftest import Golden
from tests.fakes import FakePorts
from tests.harness import boot_to_idle, press, running

CARD = 4  # index into what the display showed: Starting up, Idle, Hold still, Looking, Card


def scan(
    config: Config,
    fakes: FakePorts,
    dex: Dex,
    reply: dict[str, Any],
    language: Language = Language.EN,
) -> Image.Image:
    """Boot, Press once with ``reply`` from the model, and return the Card shown."""
    fakes.vision.replies.append(json.dumps(reply))
    with running(config, fakes, dex, boot=language):
        boot_to_idle(fakes)
        press(fakes)
        return fakes.display.wait_for(CARD + 1)[CARD]


def test_a_form_match_shows_the_forms_name_and_artwork(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    # The model puts the regional prefix in the name too; it is stripped to find the Species.
    reply = {"species": "Frostian Mossling", "form": "frostian", "confidence": 0.9}
    golden(scan(config, fakes, dex, reply), "card_form-en")


@pytest.mark.parametrize("language", list(Language))
def test_a_form_the_dex_does_not_know_shows_the_default_form_with_form_unknown(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden, language: Language
) -> None:
    reply = {"species": "Mossling", "form": "gigantic", "confidence": 0.9}
    golden(scan(config, fakes, dex, reply, language), f"card_form_unknown-{language}")


def test_a_confidence_below_the_threshold_is_an_uncertain_match(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    assert config.recognition.confidence_threshold == 0.6
    reply = {"species": "Mossling", "form": None, "confidence": 0.59}
    # Still a Match: the Card is shown, with an amber "?" after the name.
    golden(scan(config, fakes, dex, reply), "card_uncertain-en")


def test_a_confidence_at_the_threshold_is_a_plain_match(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    reply = {"species": "Mossling", "form": None, "confidence": 0.6}
    golden(scan(config, fakes, dex, reply), "card-en")


def test_the_threshold_comes_from_config(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    config = replace(config, recognition=replace(config.recognition, confidence_threshold=0.95))
    reply = {"species": "Mossling", "form": None, "confidence": 0.93}
    golden(scan(config, fakes, dex, reply), "card_uncertain-en")
