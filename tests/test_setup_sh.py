"""``setup.sh``, the bash bootstrap: it stops with a clear message when a prerequisite fails.

The script runs from a copy in a throwaway directory, with a PATH of stub
commands plus the few real tools it needs, so nothing on this machine is
installed or changed.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.conftest import ROOT

REAL_TOOLS = ["awk", "cat", "chmod", "cut", "dirname", "grep", "mkdir", "rm", "sed", "sha256sum"]
BASH = shutil.which("bash") or "/bin/bash"

# A Raspberry Pi OS Lite 64-bit with internet, room, and none of the apt packages.
PI = {
    "id": 'echo "${FAKE_UID:-1000}"',
    "dpkg": 'echo "${FAKE_ARCH:-arm64}"',
    "python3.13": 'exit "${FAKE_INTERNET:-0}"',
    "df": 'printf "Filesystem 1024-blocks Used Available Capacity Mounted\\n'
    '/dev/root 15000000 5000000 ${FAKE_FREE_KB:-9000000} 30%% /\\n"',
    "dpkg-query": "exit 1",
    "sudo": 'echo "sudo $*" >> "$FAKE_LOG"; exit "${FAKE_SUDO:-1}"',
}


@pytest.fixture
def bootstrap(tmp_path: Path) -> Path:
    """A copy of setup.sh in a fresh directory, and a ``bin`` of stubs and real tools."""
    shutil.copy(ROOT / "setup.sh", tmp_path / "setup.sh")
    (tmp_path / "requirements.lock").write_text("# invented\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in PI.items():
        stub = bin_dir / name
        stub.write_text(f"#!{BASH}\n{body}\n")
        stub.chmod(0o755)
    for tool in REAL_TOOLS:
        real = shutil.which(tool)
        assert real, f"{tool} is needed to run this test"
        (bin_dir / tool).symlink_to(real)
    return tmp_path


def run(bootstrap: Path, *args: str, **fake: str) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": str(bootstrap / "bin"),
        "HOME": str(bootstrap),
        "FAKE_LOG": str(bootstrap / "sudo.log"),
        **{f"FAKE_{k.upper()}": v for k, v in fake.items()},
    }
    return subprocess.run(
        [BASH, str(bootstrap / "setup.sh"), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        cwd=os.sep,
    )


@pytest.mark.parametrize(
    ("fake", "message"),
    [
        ({"uid": "0"}, "run ./setup.sh as your normal user, not as root or with sudo"),
        ({"arch": "armhf"}, "this OS is armhf, not 64-bit: flash Raspberry Pi OS Lite (64-bit)"),
        ({"internet": "1"}, "no internet (pypi.org cannot be reached): check the Wi-Fi"),
        ({"free_kb": "1048576"}, "only 1024 MB free; setup needs about 2 GB"),
    ],
)
def test_a_failed_prerequisite_stops_with_a_clear_message(
    bootstrap: Path, fake: dict[str, str], message: str
) -> None:
    done = run(bootstrap, "--preset", "free", **fake)

    assert done.returncode == 1
    assert f"✘ Prerequisites: {message}" in done.stderr
    assert done.stderr.splitlines()[-1] == (
        "Setup stopped in phase Prerequisites. Fix the cause above, then run: "
        "./setup.sh --preset free"
    )
    assert not (bootstrap / "sudo.log").exists()  # stopped before any system step


def test_missing_python_3_13_stops_with_a_clear_message(bootstrap: Path) -> None:
    (bootstrap / "bin" / "python3.13").unlink()
    done = run(bootstrap)
    assert done.returncode == 1
    assert "✘ Prerequisites: Python 3.13 not found" in done.stderr
    assert done.stderr.splitlines()[-1].endswith("then run: ./setup.sh")


def test_with_every_prerequisite_met_it_installs_the_missing_packages(bootstrap: Path) -> None:
    done = run(bootstrap)  # sudo fails, so it stops at the first apt command

    assert "✔ Prerequisites" in done.stdout
    for check in ("64-bit OS", "Python 3.13", "internet", "8 GB free"):
        assert f"  ✔ {check}" in done.stdout
    assert (bootstrap / "sudo.log").read_text().splitlines() == ["sudo apt-get update"]
    assert "✘ Packages: apt-get update failed" in done.stderr
    assert done.returncode == 1


def test_help_explains_the_flags_and_checks_nothing(bootstrap: Path) -> None:
    done = run(bootstrap, "--help", uid="0")
    assert done.returncode == 0
    flags = ("--accept-terms", "--preset", "--language", "--reconfigure", "--non-interactive")
    for flag in (*flags, "--uninstall"):
        assert flag in done.stdout
    assert done.stdout.startswith("diy-pokedex setup.")


def test_a_rerun_skips_apt_and_pip_then_hands_off_with_the_same_flags(bootstrap: Path) -> None:
    bin_dir = bootstrap / "bin"
    (bin_dir / "dpkg-query").write_text(f"#!{BASH}\necho 'install ok installed'\n")
    # python3.13: answers the internet check, and makes a venv whose python and pip log.
    (bin_dir / "python3.13").write_text(
        f"""#!{BASH}
[[ $1 == -m && $2 == venv ]] || exit 0
mkdir -p .venv/bin
echo "venv $*" >> "$FAKE_LOG"
echo 'include-system-site-packages = true' > .venv/pyvenv.cfg
printf '#!{BASH}\\necho "pip $*" >> "$FAKE_LOG"\\n' > .venv/bin/pip
printf '#!{BASH}\\necho "python $* [$POKEDEX_BOOTSTRAP]" >> "$FAKE_LOG"\\n' > .venv/bin/python
chmod +x .venv/bin/pip .venv/bin/python
"""
    )

    first = run(bootstrap, "--preset", "free")
    second = run(bootstrap, "--preset", "free")

    assert first.returncode == second.returncode == 0
    assert "apt packages already installed" in first.stdout
    assert "Python packages already match requirements.lock" in second.stdout
    calls = [line.split(" [")[0] for line in (bootstrap / "sudo.log").read_text().splitlines()]
    assert calls == [
        "venv -m venv --system-site-packages .venv",
        "pip install --require-hashes --no-warn-conflicts -r requirements.lock",
        "python -m pokedex setup --preset free",
        "python -m pokedex setup --preset free",
    ]
    handed = (bootstrap / "sudo.log").read_text().splitlines()[-1]
    assert "[Prerequisites=" in handed and " Packages=" in handed and " Python=" in handed


def test_uninstall_hands_off_at_once_without_checks_or_packages(bootstrap: Path) -> None:
    venv_bin = bootstrap / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "python").write_text(f'#!{BASH}\necho "python $*" >> "$FAKE_LOG"\n')
    (venv_bin / "python").chmod(0o755)

    done = run(bootstrap, "--uninstall", internet="1", arch="armhf")  # checks would fail

    assert done.returncode == 0
    assert (bootstrap / "sudo.log").read_text().splitlines() == [
        "python -m pokedex setup --uninstall"
    ]
    assert "Prerequisites" not in done.stdout


def test_uninstall_without_a_venv_says_nothing_was_installed(bootstrap: Path) -> None:
    done = run(bootstrap, "--uninstall")
    assert done.returncode == 1
    assert "✘ Uninstall: no .venv here" in done.stderr


def test_uninstall_refuses_root(bootstrap: Path) -> None:
    done = run(bootstrap, "--uninstall", uid="0")
    assert done.returncode == 1
    assert "not as root" in done.stderr
