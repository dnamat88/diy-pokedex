# Private terms for the privacy scan live outside the repo

This repo will go public, so every PR is scanned for things that must never be published: API keys, private IP addresses, personal paths, non-noreply email addresses, and the names of real people (family members, hostnames). Generic patterns (keys via `gitleaks`, IP ranges, `/home/<user>` paths, email addresses) live in the repo. The *specific* private terms cannot: a denylist that names them would publish exactly what it guards. They therefore live in two places outside the repo, with the same content:

- a **GitHub Actions secret**, read by the CI scan as an environment variable;
- a **git-ignored local file** on the maintainer's machine, read by the `pre-commit` hook, so a leak is caught before it is pushed (once pushed, it stays in history).

The CI scan covers changed files, commit messages and the PR title and body. Issues and comments are not scanned automatically; they are covered by the audit before the repo goes public.

## Consequences

- When the scan reports a hit, the report must not print the matched private term, only the file and line, because CI logs become public with the repo.
- A fork or a cloner's CI runs only the generic patterns; the private layer is the maintainer's alone. This is intended.
- The secret and the local file must be kept in sync by hand. Adding a term means updating both.
