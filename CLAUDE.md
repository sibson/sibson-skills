# Working in this repo

Commit straight to `main` and push. No feature branches, no pull requests:
Marc is the only contributor and the only user, so a PR is overhead with no
reviewer.

The plugin manifests carry no `version` (see README): every push to `main` is
an update. Run `claude plugin validate` on the repo root, and on any
`plugins/<name>` you changed, before pushing.

Before pushing a `SKILL.md` change, run that skill's evals and compare with
the published version; don't push one that scores lower without saying so in
the commit. For `writing-code-comments`, from the top-level `evals/`
directory:

- `python3 run_evals.py` scores the skill's `evals/evals.json`.
- `python3 run_reviews.py` sweeps docs Marc reviewed by hand and scores the
  edits against his comments, kept in the skill's `evals/reviews/`.

Both compare the working tree with `origin/main` and call Claude many times.
One round is noisy: the same skill has scored from 4 to 7 of 9 on one review.

The same directory measures the review gate that runs before a pull request,
against the threads Marc left on merged ones:

- `python3 collect_prs.py sibson/vncdotool --since 2026-12-01` rewrites
  `prs/vncdotool.json` and prints threads per week. It calls GitHub, not
  Claude.
- `python3 replay_prs.py` runs each reviewer in `reviewers.json` over every
  reviewed pull request and grades its findings against the threads: two
  Claude calls per pull request, reviewer and round. Ask Marc before a full
  run; `--pr N` and `--variant NAME` narrow it, `--noise N` adds N pull
  requests that drew no thread.
- `python3 -m unittest discover -s evals`, from the repo root, tests the
  parts of both that call nothing.

A reviewer is an entry in `reviewers.json`: `instructions` names a file
appended to the system prompt, `prompt` replaces the bare "review this diff".

For `issue-triage`, from the repo root:

```
claude plugin eval . --tag vncdotool --scaffold --allow-tools Bash --no-publish --max-cost-usd 60 -j 4
```

It scores the working tree against a session with no plugin, not against
`origin/main`: to compare with the published version, run it on a checkout of
`origin/main` too. The cases, their pins and what a run costs are in
`evals/issue-triage/vncdotool/README.md`.
