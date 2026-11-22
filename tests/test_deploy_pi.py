"""``scripts/deploy-pi``: a branch reaches the device as an exact commit, then setup runs there.

Real git, in a throwaway directory: a bare ``origin`` stands in for GitHub, one
clone for the developer's PC and one for the device. A stub ``ssh`` runs the
remote command in the device clone, and the device's ``setup.sh`` is a stub
that logs its flags and exits with ``FAKE_SETUP_EXIT``.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.conftest import ROOT

BASH = shutil.which("bash") or "/bin/bash"
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Dev",
    "GIT_AUTHOR_EMAIL": "dev@example.com",
    "GIT_COMMITTER_NAME": "Dev",
    "GIT_COMMITTER_EMAIL": "dev@example.com",
}
SETUP_STUB = f"""#!{BASH}
echo "setup $*" >> "$FAKE_LOG"
echo "✔ Setup finished"
exit "${{FAKE_SETUP_EXIT:-0}}"
"""
# Logs the host, then runs the command in the device's home, as sshd would.
SSH_STUB = f"""#!{BASH}
args=("$@")
echo "ssh ${{args[*]:0:$#-1}}" >> "$FAKE_LOG"
[[ ${{args[-2]}} == "$FAKE_KNOWN_HOST" ]] || exit 255
# Someone else moves the branch between our push and the device's fetch.
[[ -z ${{FAKE_RACE:-}} ]] || git -C "$FAKE_RACE" push --quiet --force origin main:trial
cd "$FAKE_DEVICE_HOME" && exec {BASH} -c "${{args[-1]}}"
"""


def git(cwd: Path, *args: str, check: bool = True) -> str:
    done = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env={**os.environ, **GIT_ENV},
        capture_output=True,
        text=True,
        check=check,
    )
    return done.stdout.strip()


@pytest.fixture
def world(tmp_path: Path) -> Path:
    """origin, a PC clone with the script and a ``trial`` branch, and a device clone on main."""
    origin, pc, device = tmp_path / "origin.git", tmp_path / "pc", tmp_path / "home" / "diy-pokedex"
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
    git(tmp_path, "clone", "--quiet", str(origin), str(pc))
    (pc / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "deploy-pi", pc / "scripts" / "deploy-pi")
    (pc / "setup.sh").write_text(SETUP_STUB)
    (pc / "setup.sh").chmod(0o755)
    git(pc, "add", ".")
    git(pc, "commit", "--quiet", "-m", "Invented first commit")
    git(pc, "push", "--quiet", "origin", "main")
    git(tmp_path, "clone", "--quiet", str(origin), str(device))
    git(pc, "switch", "--quiet", "-c", "trial")
    (pc / "change.txt").write_text("an invented change\n")
    git(pc, "add", ".")
    git(pc, "commit", "--quiet", "-m", "Invented change")  # not pushed yet

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "ssh").write_text(SSH_STUB)
    (bin_dir / "ssh").chmod(0o755)
    return tmp_path


def deploy(
    world: Path, *args: str, env: dict[str, str] | None = None, **fake: str
) -> subprocess.CompletedProcess[str]:
    fakes = {"known_host": "pokedex", **fake}
    return subprocess.run(
        [BASH, str(world / "pc" / "scripts" / "deploy-pi"), *args],
        env={
            **os.environ,
            **GIT_ENV,
            "PATH": f"{world / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "FAKE_LOG": str(world / "log"),
            "FAKE_DEVICE_HOME": str(world / "home"),
            **{f"FAKE_{k.upper()}": v for k, v in fakes.items()},
            **(env or {}),
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
        cwd=os.sep,
    )


def log(world: Path) -> list[str]:
    path = world / "log"
    return path.read_text().splitlines() if path.exists() else []


def test_the_device_runs_setup_on_the_exact_commit_just_pushed(world: Path) -> None:
    pc, device = world / "pc", world / "home" / "diy-pokedex"
    commit = git(pc, "rev-parse", "trial")

    done = deploy(world, "trial")

    assert done.returncode == 0, done.stderr
    assert git(world / "origin.git", "rev-parse", "trial") == commit  # pushed
    assert git(device, "rev-parse", "HEAD") == commit
    assert git(device, "symbolic-ref", "--quiet", "HEAD", check=False) == ""  # detached
    assert log(world) == ["ssh pokedex", "setup "]
    assert "✔ Setup finished" in done.stdout
    assert done.stdout.splitlines()[-1] == f"✔ Deployed trial ({commit[:7]}) to pokedex"


def test_a_branch_moved_after_the_push_stops_before_setup(world: Path) -> None:
    done = deploy(world, "trial", race=str(world / "pc"))
    assert done.returncode == 1
    assert "the device checked out a different commit than the one pushed" in done.stderr
    assert log(world) == ["ssh pokedex"]  # setup never ran


def test_extra_flags_reach_setup_quoted(world: Path) -> None:
    done = deploy(world, "trial", "--language", "it", "--preset", "free; touch hacked")
    assert done.returncode == 0, done.stderr
    assert log(world)[-1] == "setup --language it --preset free; touch hacked"
    assert not (world / "home" / "diy-pokedex" / "hacked").exists()


def test_the_host_comes_from_pokedex_host(world: Path) -> None:
    done = deploy(world, "trial", env={"POKEDEX_HOST": "my-pi"}, known_host="my-pi")
    assert done.returncode == 0, done.stderr
    assert log(world)[0] == "ssh my-pi"
    assert done.stdout.splitlines()[-1].endswith("to my-pi")


def test_the_device_clone_comes_from_pokedex_dir(world: Path) -> None:
    (world / "home" / "diy-pokedex").rename(world / "home" / "dex-clone")
    done = deploy(world, "trial", env={"POKEDEX_DIR": "dex-clone"})
    assert done.returncode == 0, done.stderr


def test_the_exit_code_is_setups(world: Path) -> None:
    done = deploy(world, "trial", setup_exit="3")
    assert done.returncode == 3
    assert "✘ Deploy: trial" in done.stderr and "setup exited with 3" in done.stderr


def test_an_unknown_host_says_how_to_name_it(world: Path) -> None:
    done = deploy(world, "trial", known_host="elsewhere")
    assert done.returncode == 1
    assert "✘ Deploy: cannot reach 'pokedex'" in done.stderr
    assert "~/.ssh/config or set POKEDEX_HOST" in done.stderr


@pytest.mark.parametrize(
    ("branch", "message"),
    [("nope", "no local branch 'nope'"), ("bad..name", "'bad..name' is not a branch name")],
)
def test_a_wrong_branch_stops_before_push_and_ssh(world: Path, branch: str, message: str) -> None:
    done = deploy(world, branch)
    assert done.returncode == 1
    assert f"✘ Deploy: {message}" in done.stderr
    assert log(world) == []


def test_a_failed_push_stops_before_ssh(world: Path) -> None:
    shutil.rmtree(world / "origin.git")
    done = deploy(world, "trial")
    assert done.returncode == 1
    assert "✘ Deploy: git push of 'trial' failed" in done.stderr
    assert log(world) == []


def test_without_a_branch_it_shows_usage_and_does_nothing(world: Path) -> None:
    done = deploy(world)
    assert done.returncode == 2
    assert "scripts/deploy-pi <branch>" in done.stdout
    assert log(world) == []


def test_the_committed_script_is_executable() -> None:
    assert os.access(ROOT / "scripts" / "deploy-pi", os.X_OK)
