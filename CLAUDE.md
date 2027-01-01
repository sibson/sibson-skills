# Working in this repo

Commit straight to `main` and push. No feature branches, no pull requests:
Marc is the only contributor and the only user, so a PR is overhead with no
reviewer.

The plugin manifests carry no `version` (see README): every push to `main` is
an update. `make check` runs every test, the mod's included, and validates both
plugins. Run `make install-hooks` once per clone, so that a push to `main` runs
it first; CI runs it again, but only after the push is live.

Before pushing a `SKILL.md` change, run that skill's evals and compare with
the published version; don't push one that scores lower without saying so in
the commit. A skill without an `evals/evals.json` has none to run.

- `python3 evals/run_evals.py NAME` scores the skill's `evals/evals.json`. For
  `issue-triage`, the cases built on real issues are in redbeat and vncdotool,
  under `.claude/issue-triage-evals/`.
- `python3 evals/run_reviews.py` sweeps docs Marc reviewed by hand with
  `writing-code-comments` and scores the edits against his comments, kept in
  its `evals/reviews/`.

Both compare the working tree with `origin/main` and call Claude many times.
One round is noisy: the same skill has scored from 4 to 7 of 9 on one review.
