"""Privacy scan: nothing private reaches `main` (ADR 0002).

Looks for generic private patterns (private IP addresses, home directory
paths, personal email addresses) and for the maintainer's private terms,
which live outside the repo: in the PRIVACY_TERMS environment variable (an
Actions secret in CI) or in the git-ignored `.privacy-terms` file (pre-commit).
Secrets such as API keys are gitleaks' job; see docs/privacy-scan.md.

A finding is reported as `source:line: rule`. The matched text is never
printed, because CI logs become public with the repo.

Usage:
    privacy_scan.py [PATH ...]           scan these files
    privacy_scan.py --tracked            scan every tracked file (CI)
    privacy_scan.py --staged             scan the staged version of staged files (pre-commit)
    privacy_scan.py --commits BASE..HEAD scan the messages of these commits (CI)
    privacy_scan.py --message-file PATH  scan a commit message (commit-msg hook)
    privacy_scan.py --env NAME           scan the text in env variable NAME (CI: PR title/body)
"""

from __future__ import annotations

import argparse
import ipaddress
import os
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TERMS_FILE_NAME = ".privacy-terms"
TERMS_ENV = "PRIVACY_TERMS"


def _network(first: int, second: int, prefix: int) -> ipaddress.IPv4Network:
    # Built from octets: written dotted, these would be findings in this very file.
    return ipaddress.IPv4Network((first << 24 | second << 16, prefix))


# RFC 1918 private ranges, and the CGNAT range that Tailscale addresses use.
PRIVATE_NETWORKS = [_network(10, 0, 8), _network(172, 16, 12), _network(192, 168, 16)]
PRIVATE_NETWORKS.append(_network(100, 64, 10))
IPV4 = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?!\.?\d)")
HOME_PATH = re.compile(r"/(?:home|Users)/[A-Za-z_][\w.-]*")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
# Addresses that identify nobody: no-reply senders, git remotes, reserved domains.
PUBLIC_EMAIL_LOCALS = {"noreply", "no-reply", "git"}
PUBLIC_EMAIL_DOMAINS = {"example.com", "example.org", "example.net", "users.noreply.github.com"}
RESERVED_TLDS = {"test", "example", "invalid", "localhost"}


@dataclass(frozen=True)
class Finding:
    source: str
    line: int
    rule: str

    def __str__(self) -> str:
        return f"{self.source}:{self.line}: {self.rule}"


def parse_terms(text: str) -> list[str]:
    """One term per line; blank lines and `#` comments are ignored."""
    terms = (line.strip() for line in text.splitlines())
    return [t for t in terms if t and not t.startswith("#")]


def load_terms(env: dict[str, str], terms_file: Path) -> list[str]:
    if env.get(TERMS_ENV, "").strip():
        return parse_terms(env[TERMS_ENV])
    if terms_file.is_file():
        return parse_terms(terms_file.read_text(encoding="utf-8"))
    return []


def term_pattern(terms: list[str]) -> re.Pattern[str] | None:
    if not terms:
        return None
    alternatives = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
    # A term matches as a whole word: not inside a longer run of letters/digits.
    return re.compile(rf"(?<![^\W_])(?:{alternatives})(?![^\W_])", re.IGNORECASE)


def _is_private_ip(text: str) -> bool:
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    return any(address in network for network in PRIVATE_NETWORKS)


def _is_personal_email(match: re.Match[str]) -> bool:
    local = match.group(0).split("@", 1)[0].lower()
    domain = match.group(1).lower()
    if local in PUBLIC_EMAIL_LOCALS or domain in PUBLIC_EMAIL_DOMAINS:
        return False
    if domain.endswith(".users.noreply.github.com"):
        return False
    return domain.rsplit(".", 1)[-1] not in RESERVED_TLDS


def scan_line(line: str, terms: re.Pattern[str] | None) -> list[str]:
    """The rules this line breaks, at most once each."""
    rules = []
    if terms is not None and terms.search(line):
        rules.append("private term")
    if any(_is_private_ip(m.group(0)) for m in IPV4.finditer(line)):
        rules.append("private IP address")
    if HOME_PATH.search(line):
        rules.append("home directory path")
    if any(_is_personal_email(m) for m in EMAIL.finditer(line)):
        rules.append("email address")
    return rules


def scan_text(source: str, text: str, terms: re.Pattern[str] | None) -> list[Finding]:
    return [
        Finding(source, number, rule)
        for number, line in enumerate(text.splitlines(), start=1)
        for rule in scan_line(line, terms)
    ]


def scan_bytes(source: str, data: bytes, terms: re.Pattern[str] | None) -> list[Finding]:
    findings = []
    if Path(source).name == TERMS_FILE_NAME:
        findings.append(Finding(source, 1, "the private terms file must never be committed"))
    if b"\0" in data:  # binary: gitleaks covers secrets, there is no text to read
        return findings
    return findings + scan_text(source, data.decode("utf-8", errors="replace"), terms)


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def tracked_files() -> Iterator[tuple[str, bytes]]:
    for name in _git("ls-files", "-z").decode().split("\0"):
        if name and Path(name).is_file():
            yield name, Path(name).read_bytes()


def staged_files() -> Iterator[tuple[str, bytes]]:
    names = _git("diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR")
    for name in names.decode().split("\0"):
        if name:
            yield name, _git("show", f":{name}")


def commit_messages(revision_range: str) -> Iterator[tuple[str, bytes]]:
    log = _git("log", "--format=%H%x00%B%x00", revision_range).decode()
    fields = log.split("\0")
    for sha, message in zip(fields[0::2], fields[1::2], strict=False):
        yield f"commit {sha.strip()[:12]}", message.encode()


def sources(args: argparse.Namespace, env: dict[str, str]) -> Iterable[tuple[str, bytes]]:
    for path in args.paths:
        yield path, Path(path).read_bytes()
    if args.tracked:
        yield from tracked_files()
    if args.staged:
        yield from staged_files()
    for revision_range in args.commits:
        yield from commit_messages(revision_range)
    for path in args.message_file:
        yield "commit message", Path(path).read_bytes()
    for name in args.env:
        yield name, env.get(name, "").encode()


def main(argv: list[str] | None = None, env: dict[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("paths", nargs="*", help="files to scan")
    parser.add_argument("--tracked", action="store_true", help="scan every tracked file")
    parser.add_argument("--staged", action="store_true", help="scan staged files")
    parser.add_argument("--commits", action="append", default=[], metavar="RANGE")
    parser.add_argument("--message-file", action="append", default=[], metavar="PATH")
    parser.add_argument("--env", action="append", default=[], metavar="NAME")
    args = parser.parse_args(argv)
    env = dict(os.environ) if env is None else env

    terms = load_terms(env, ROOT / TERMS_FILE_NAME)
    if not terms:
        print("privacy scan: no private terms set, generic patterns only", file=sys.stderr)
    pattern = term_pattern(terms)

    findings = [f for source, data in sources(args, env) for f in scan_bytes(source, data, pattern)]
    for finding in findings:
        print(finding)
    if findings:
        print(
            f"privacy scan: {len(findings)} finding(s); see docs/privacy-scan.md",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
