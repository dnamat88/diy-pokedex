"""Behaviour: switching the device on, from Starting up to Idle.

Read the golden PNGs next to these tests to see what each screen looks like:
tests/goldens/starting_up-<language>.png, tests/goldens/idle_voice_loading-<language>.png
and tests/goldens/idle-<language>.png.
"""

import pytest

from pokedex.config import Config
from pokedex.dex import Dex
from pokedex.language import Language
from tests.conftest import Golden
from tests.fakes import WAIT_S, FakePorts
from tests.harness import running


@pytest.mark.parametrize("language", list(Language))
def test_shows_starting_up_then_idle_once_the_camera_is_ready(
    config: Config, fakes: FakePorts, dex: Dex, golden: Golden, language: Language
) -> None:
    with running(config, fakes, dex, boot=language):
        # The first screen: project name, "Starting…", "Recognition by AI (online)".
        # The chip shows "…": the Active Language's Voice is loading.
        [starting_up] = fakes.display.wait_for(1)
        golden(starting_up, f"starting_up-{language}")

        # The camera is still warming up, and time passes: still Starting up.
        assert fakes.camera.starting.wait(WAIT_S)
        fakes.clock.advance(3.0)
        assert len(fakes.display.shown) == 1

        # Camera ready: Idle, with the reticle, "Point at a Pokémon", footer "Press to scan".
        # The Voice takes longer than the camera, so the chip still shows "…".
        fakes.camera.report_ready()
        golden(fakes.display.wait_for(2)[1], f"idle_voice_loading-{language}")

        # Voice ready: the "…" goes.
        fakes.synth.loading.open()
        golden(fakes.display.wait_for(3)[2], f"idle-{language}")


def test_the_active_languages_voice_loads_at_startup(
    config: Config, fakes: FakePorts, dex: Dex
) -> None:
    with running(config, fakes, dex, boot=Language.FR):
        fakes.synth.loading.open()
        fakes.display.wait_for(2)  # Starting up, then again without the "…"
    assert fakes.synth.loads == [("fr_FR-upmc-medium", "pierre")]
