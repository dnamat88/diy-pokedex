# Research notes live in docs/research; prototypes stay on their branches

A research note (facts from primary sources that a decision was taken on) is merged into `docs/research/` as a dated snapshot, with a note at the top that says when it was written, which issue it served, where the decision is recorded and which of its facts are now outdated. A prototype (throwaway code that answered one question) is never merged: it stays on its own `prototype/<name>` branch, and the issue it answered links to that branch. Research goes into the repo because it explains *why* a decision was taken, and a branch is easy to miss or delete; prototype code stays out of `main` because it is unmaintained and would rot, and the issue already holds the answer it gave.

## Consequences

- A note that a newer document in `main` fully supersedes (for example a how-to that the README now covers better) is deleted rather than merged, so the repo never holds two guides that disagree.
- Prototype branches are public too: they follow the same content rules as `main` (no Pokémon names, Descriptions or Artwork; invented text and code-generated images only; nothing private). Fixing one means rewriting the branch, since a fix on top leaves the old commit in its history.
- A research branch is deleted only after its note is on `main` and the issue that links to it points to the new path.
