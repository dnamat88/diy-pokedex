"""Docs test: the README covers every setup phase and everything that can go wrong.

Each Scan failure cause and each setup phase is read from the code, so a new
cause or phase without a README row, or a phase missing from the install
steps, fails this test.
"""

import re
from pathlib import Path

import pytest

from pokedex import setup
from pokedex.language import Language
from pokedex.recognition import Cause
from pokedex.strings import STRINGS

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"


def _section(text: str, heading: str) -> str:
    """The text under a ``###`` heading, up to the next heading of level 2 or 3."""
    match = re.search(rf"^### {re.escape(heading)}\n(.*?)(?=^##)", text + "\n##", re.M | re.S)
    assert match, f"README has no '### {heading}' section"
    return match.group(1)


def _first_cells(section: str) -> list[str]:
    """The first cell of every body row of the Markdown tables in a section."""
    cells = []
    for line in section.splitlines():
        if not line.startswith("|") or set(line) <= set("|-: "):
            continue
        cells.append(line.strip("|").split("|")[0].strip())
    return cells[1:]  # the first row is the header


def _bootstrap_phases() -> list[str]:
    """The phases ``setup.sh`` runs before handing off to ``python -m pokedex setup``."""
    return re.findall(r"^start (\w[\w-]*)$", (ROOT / "setup.sh").read_text(), re.M)


def _setup_phases() -> list[str]:
    return [*_bootstrap_phases(), *setup.PHASES]


def test_setup_phases_are_read_from_the_code():
    # A guard on the parsing itself: an empty list would make the test below pass trivially.
    phases = _setup_phases()
    assert "Prerequisites" in phases
    assert "Credentials" in phases
    assert set(setup.DOWNLOAD_PHASES) <= set(phases)


@pytest.mark.parametrize("phase", _setup_phases())
def test_every_setup_phase_has_a_troubleshooting_row(phase):
    rows = _first_cells(_section(README.read_text(), "When setup stops with ✘"))
    assert phase in rows, f"README troubleshooting has no row for setup phase {phase}"


def _bold_in_numbered_list(section: str) -> list[str]:
    """Every **bold** word of the numbered list items in a section, in order."""
    items = [line for line in section.splitlines() if re.match(r"\d+\. ", line)]
    return [bold for item in items for bold in re.findall(r"\*\*(.+?)\*\*", item)]


def test_install_steps_name_every_setup_phase_in_order():
    named = _bold_in_numbered_list(_section(README.read_text(), "4. Get the code and run setup"))
    phases = _setup_phases()
    assert [name for name in named if name in phases] == phases, (
        "README install steps must name every setup phase in bold, in the order setup runs them"
    )


@pytest.mark.parametrize("cause", list(Cause))
def test_every_scan_failure_cause_has_a_troubleshooting_row(cause):
    shown = STRINGS[Language.EN].failures[cause].cause  # the words on the "!" screen
    rows = _first_cells(_section(README.read_text(), 'When the screen shows "!"'))
    assert any(shown in row for row in rows), (
        f'README troubleshooting has no row for the "!" cause {cause} ("{shown}")'
    )


@pytest.mark.parametrize("voice", [voice.model for voice in setup.VOICES])
def test_every_pinned_voice_is_credited(voice):
    assert voice in (ROOT / "CREDITS.md").read_text(), f"CREDITS.md does not credit {voice}"
