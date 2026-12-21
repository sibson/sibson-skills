# Working in this repo

Commit straight to `main` and push. No feature branches, no pull requests:
Marc is the only contributor and the only user, so a PR is overhead with no
reviewer.

The plugin manifests carry no `version` (see README): every push to `main` is
an update. Run `claude plugin validate` on the repo root, and on any
`plugins/<name>` you changed, before pushing.

Before pushing a `SKILL.md` change, run that skill's evals and compare with
the published version; don't push one that scores lower without saying so in
the commit. For `writing-code-comments`, from its `evals/` directory:

- `python3 run_evals.py` scores `evals.json`.
- `python3 run_reviews.py` sweeps docs Marc reviewed by hand and scores the
  edits against his comments, kept in `reviews/`.

Both compare the working tree with `origin/main` and call Claude many times.
One round is noisy: the same skill has scored from 4 to 7 of 9 on one review.
