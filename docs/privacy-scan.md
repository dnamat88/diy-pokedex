# Privacy scan

Nothing private reaches `main`. Why the private terms live outside the repo: [ADR 0002](adr/0002-private-terms-outside-repo.md).

## What it looks for

| Layer | Finds | Where it lives |
| --- | --- | --- |
| gitleaks | API keys, tokens, other secrets | gitleaks' built-in rules |
| Generic patterns | private IPv4 addresses (RFC 1918 and the Tailscale CGNAT range), `/home/…` and `/Users/…` paths, email addresses other than no-reply ones and reserved domains (`example.com`, `.test`, …) | [`scripts/privacy_scan.py`](../scripts/privacy_scan.py) |
| Private terms | names of real people, hostnames, anything else the maintainer lists | the `PRIVACY_TERMS` Actions secret, and the git-ignored `.privacy-terms` file |

A private term matches as a whole word, ignoring case. Reports name the file (or commit, or `PR_TITLE` / `PR_BODY`) and line, never the matched text: CI logs become public with the repo. gitleaks runs with `--redact`.

## Where it runs

- **CI** ([`privacy.yml`](../.github/workflows/privacy.yml)), on every PR and push to `main`: gitleaks on the commits' changes, on their messages and on the PR title and body; the generic patterns and private terms on every tracked file (a superset of the changed ones), the commit messages and the PR title and body. Editing the PR title or body re-runs it. A fork's CI has no secret, so it runs the generic patterns only.
- **Locally**, through git hooks in [`scripts/git-hooks/`](../scripts/git-hooks/): `pre-commit` scans the staged changes, `commit-msg` the message. Same layers, with private terms from `.privacy-terms`.

## Maintainer setup

1. Install [gitleaks](https://github.com/gitleaks/gitleaks) 8.30 or later so it is on `PATH` (the hooks refuse to commit without it).
2. Turn the hooks on: `git config core.hooksPath scripts/git-hooks`
3. Write the private terms, one per line (`#` starts a comment), into `.privacy-terms` at the repo root. It is git-ignored, and the scan reports it if it is ever staged.
4. Copy the same list into the Actions secret: `gh secret set PRIVACY_TERMS < .privacy-terms`

Adding a term means updating both the file and the secret (step 4 again).

## A finding

Remove the private text, amend the commit, and push again. If it is already on `main`, it is in history: rewriting history is the only fix, so catch it locally.

A false positive from the generic patterns: prefer rewording (an `example.com` address, `~` instead of a home path, a documentation-range IP such as `192.0.2.1`). If a pattern is plainly wrong, fix it in `scripts/privacy_scan.py` with a test.

## Branch protection

Not enabled yet: it waits until the repo is public. Then, in **Settings → Branches**, add a rule for `main` that requires a pull request and requires the status checks **test** (CI) and **scan** (Privacy) to pass. With `gh`:

```sh
gh api --method PUT repos/{owner}/{repo}/branches/main/protection --input - <<'EOF'
{
  "required_status_checks": {"strict": true, "contexts": ["test", "scan"]},
  "enforce_admins": true,
  "required_pull_request_reviews": {"required_approving_review_count": 0},
  "restrictions": null
}
EOF
```
