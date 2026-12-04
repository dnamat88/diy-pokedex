"""Behaviour: the Card matches the Form held up, and says so when unsure.

Read the golden PNGs next to these tests to see each Card:
tests/goldens/card_form-en.png (the invented Frostian Form: its own name, types
and Artwork), tests/goldens/card_uncertain-en.png (an amber "?" after the name)
and tests/goldens/card_form_unknown-<language>.png (the Default Form Card with
a small "Form unknown" note).
"""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from pokedex.config import Config
from pokedex.dex import Dex
from pokedex.language import Language
from tests.conftest import Golden
from tests.dex_fixtures import MOSSLING, reference_jpeg, seed_gallery
from tests.fakes import FakeEmbedder, FakePorts
from tests.harness import boot_to_idle, press, running
from tests.test_scan import CARD


def scan(
    config: Config,
    fakes: FakePorts,
    dex: Dex,
    reply: dict[str, Any],
    language: Language = Language.EN,
) -> Image.Image:
    """Boot, Press once with ``reply`` from the model, and return the Card once read."""
    fakes.vision.replies.insert(0, json.dumps(reply))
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


def test_an_uncertain_match_shows_its_card_with_a_question_mark(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden
) -> None:
    # The threshold's edges are tested on Recognition itself (tests/test_recognition.py);
    # here a raised threshold also shows the app passes the one from config.
    config = replace(config, recognition=replace(config.recognition, confidence_threshold=0.95))
    reply = {"species": "Mossling", "form": None, "confidence": 0.93}
    # Still a Match: the Card is shown, with an amber "?" after the name.
    golden(scan(config, fakes, dex, reply), "card_uncertain-en")


def test_with_the_embedding_search_a_pick_of_another_species_is_uncertain(
    config: Config, fakes: FakePorts, golden: Golden, tmp_path: Path
) -> None:
    # The search ranks the invented Pebble (a Blobbit) first, by a margin the raised
    # threshold from config calls unsure; the model then picks Mossling, another Species.
    looks = {(MOSSLING, None): [1.0, 0.0], (7, None): [0.0, 1.0]}
    gallery = seed_gallery(tmp_path / "gallery", looks)
    config = replace(config, recognition=replace(config.recognition, margin_threshold=0.9))
    fakes.embedder = FakeEmbedder()
    fakes.embedder.embeddings[fakes.camera.frame] = [0.5, 1.0]
    fakes.vision.replies.append(json.dumps({"reference": 1}))  # after the question below
    reply = {"species": "Mossling", "form": None, "confidence": 1}
    card = scan(config, fakes, gallery, reply)
    # Mossling's Card, with the amber "?" after the name.
    golden(card, "card_uncertain-en")
    _, picked = fakes.vision.asked
    assert picked[:2] == ("Reference 1: Mossling", reference_jpeg(MOSSLING, None))
