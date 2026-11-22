"""Lint as a test: Pi-only and heavy libraries stay out of the core.

Importing them at startup made v1 slow, and importing them outside the
adapters would make the core untestable on a PC. ruff enforces both; these
tests prove the ruff configuration in pyproject.toml really does.
"""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent

MODULE_LEVEL = "import picamera2\n"
LAZY = "def start():\n    import picamera2\n\n    return picamera2\n"


def ruff(source: str, as_file: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--no-cache", "--stdin-filename", as_file, "-"],
        input=source,
        capture_output=True,
        text=True,
        cwd=ROOT,
    )


@pytest.mark.parametrize("source", [MODULE_LEVEL, LAZY], ids=["module-level", "lazy"])
def test_the_core_may_not_import_a_pi_only_library(source: str) -> None:
    result = ruff(source, "pokedex/device.py")
    assert result.returncode == 1
    assert "TID251" in result.stdout


def test_an_adapter_may_not_import_a_pi_only_library_at_module_level() -> None:
    result = ruff(MODULE_LEVEL, "pokedex/adapters/camera.py")
    assert result.returncode == 1
    assert "TID253" in result.stdout


def test_an_adapter_may_import_a_pi_only_library_inside_a_function() -> None:
    result = ruff(LAZY, "pokedex/adapters/camera.py")
    assert result.returncode == 0, result.stdout
