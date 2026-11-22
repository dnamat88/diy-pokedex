import subprocess
import sys
from pathlib import Path

import pytest

from scripts import privacy_scan

SCRIPT = Path(privacy_scan.__file__)

# Built at runtime so this file does not trip the scan it tests.
PRIVATE_IP = ".".join(["192", "168", "7", "42"])
HOME_PATH = "/" + "home" + "/zorblax/notes.txt"
EMAIL = "zorblax" + "@" + "mailhost.it"
TERM = "Quellinor"


def rules(text: str, terms: list[str] = ()) -> list[str]:
    pattern = privacy_scan.term_pattern(list(terms))
    return [f.rule for f in privacy_scan.scan_text("f", text, pattern)]


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        (f"ssh pi@{PRIVATE_IP}", "private IP address"),
        (f"open {HOME_PATH}", "home directory path"),
        (f"write to {EMAIL}", "email address"),
        (f"ask {TERM.lower()} about it", "private term"),
    ],
)
def test_each_generic_pattern_and_a_private_term_is_found(text: str, rule: str) -> None:
    assert rules(text, [TERM]) == [rule]


@pytest.mark.parametrize(
    "text",
    [
        "Co-Authored-By: Claude <noreply" + "@anthropic.com>",
        "git" + "@github.com:someone/repo.git",
        "someone" + "@example.com",
        "1234+someone" + "@users.noreply.github.com",
        "ping 8.8.8.8 or 127.0.0.1",
        "pillow==10.4.0 and version 192.168.1",
        "~/.local/share/pokedex",
        f"{TERM}ish is a longer word",
        "matrix a@b.T",
    ],
)
def test_public_text_is_clean(text: str) -> None:
    assert rules(text, [TERM]) == []


def test_terms_come_from_the_environment_before_the_local_file(tmp_path: Path) -> None:
    terms_file = tmp_path / ".privacy-terms"
    terms_file.write_text("# family\nAlpha\n\n  Beta  \n")
    assert privacy_scan.load_terms({}, terms_file) == ["Alpha", "Beta"]
    assert privacy_scan.load_terms({"PRIVACY_TERMS": "Gamma"}, terms_file) == ["Gamma"]
    assert privacy_scan.load_terms({}, tmp_path / "missing") == []


def test_the_terms_file_itself_is_a_finding() -> None:
    findings = privacy_scan.scan_bytes(".privacy-terms", b"Alpha\n", None)
    assert [f.rule for f in findings] == ["the private terms file must never be committed"]


def test_binary_files_are_skipped() -> None:
    assert privacy_scan.scan_bytes("a.png", b"\x89PNG\0" + EMAIL.encode(), None) == []


def run(args: list[str], cwd: Path, terms: str = TERM) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=cwd,
        env={"PRIVACY_TERMS": terms, "PATH": "/usr/bin:/bin", "HOME": str(cwd)},
        capture_output=True,
        text=True,
    )


def test_output_names_file_and_line_but_never_the_matched_term(tmp_path: Path) -> None:
    (tmp_path / "notes.md").write_text(f"fine\nthanks to {TERM} for the idea\n")
    result = run(["notes.md"], tmp_path)
    assert result.returncode == 1
    assert result.stdout == "notes.md:2: private term\n"
    assert TERM.lower() not in (result.stdout + result.stderr).lower()


def test_a_clean_file_passes(tmp_path: Path) -> None:
    (tmp_path / "notes.md").write_text("nothing to see\n")
    assert run(["notes.md"], tmp_path).returncode == 0


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.com")
    (tmp_path / "a.txt").write_text("hello\n")
    git("add", "a.txt")
    git("commit", "-q", "-m", "First")
    git("tag", "base")
    git("commit", "-q", "--allow-empty", "-m", f"Second\n\nWith help from {TERM}")
    (tmp_path / "b.txt").write_text(f"see {HOME_PATH}\n")
    git("add", "b.txt")
    return tmp_path


def test_staged_files_are_scanned(repo: Path) -> None:
    result = run(["--staged"], repo)
    assert result.returncode == 1
    assert result.stdout == "b.txt:1: home directory path\n"


def test_commit_messages_are_scanned(repo: Path) -> None:
    result = run(["--commits", "base..HEAD"], repo)
    assert result.returncode == 1
    assert result.stdout.endswith(":3: private term\n")
    assert result.stdout.startswith("commit ")
    assert TERM not in result.stdout + result.stderr


def test_pr_title_and_body_are_scanned_from_the_environment(
    capsys: pytest.CaptureFixture[str],
) -> None:
    env = {"PRIVACY_TERMS": TERM, "PR_TITLE": "Fix it", "PR_BODY": f"Tested\nat {PRIVATE_IP}"}
    assert privacy_scan.main(["--env", "PR_TITLE", "--env", "PR_BODY"], env) == 1
    assert capsys.readouterr().out == "PR_BODY:2: private IP address\n"


def test_the_repo_itself_is_clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(Path(privacy_scan.ROOT))
    assert privacy_scan.main(["--tracked"], {}) == 0
