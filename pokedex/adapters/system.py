"""System adapter for setup: runs commands (``sudo raspi-config …``), reads the boot id
and the user name.

Thin: setup decides what to run. ``sudo`` asks for a password on the terminal
itself when it needs one, so capturing the output does not hide the prompt.
"""

import getpass
import subprocess
from pathlib import Path

from pokedex.setup import Completed

BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
NOT_FOUND = 127  # what a shell returns for a missing command


class SubprocessSystem:
    def run(self, argv: list[str], *, input: str | None = None) -> Completed:
        try:
            done = subprocess.run(argv, input=input, capture_output=True, text=True, check=False)
        except FileNotFoundError:
            return Completed(NOT_FOUND, "", f"{argv[0]}: command not found")
        return Completed(done.returncode, done.stdout, done.stderr)

    def boot_id(self) -> str:
        return BOOT_ID.read_text().strip()

    def user(self) -> str:
        return getpass.getuser()
