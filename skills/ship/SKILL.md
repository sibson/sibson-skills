---
name: ship
description: Verify, commit, and open a single-concern PR. Use when work is finished and needs to land - "ship this", "open a PR", "commit and PR". Runs the branch check, scope check, tests, /simplify and an independent code review, then commits and opens the PR.
---

# Ship

Follow the steps in order. A failed step stops the skill — do not proceed and do not "fix it later".

This plugin's PR gate refuses to open a pull request until steps 6 and 7 have run on the code being shipped. When it refuses, do what its message says; do not look for another way to open the PR. A repository sets which checks apply in `.claude/pr-gate.json` on its default branch.

## 1. Branch

Run `git branch --show-current`. If it is `main` or `master` and the repo's CLAUDE.md does not allow committing there, STOP and ask which branch this work belongs on.

## 2. Scope

Run `git diff --stat` and `git status --short`. List every changed file and state, per file, how it serves the one change being shipped. If any file is unrelated — a comment sweep, a doc move, an opportunistic refactor — STOP and propose splitting it into a separate PR. One PR, one justified concern.

## 3. Verify

Run every suite the repo's CLAUDE.md names for the diff, or its `Makefile` targets; read them, do not guess. Run them now, in full, and read the output and exit code: an earlier run, a partial run or a subagent's word is not evidence. If the change fixes a bug, check that its test fails without the fix. Do not proceed on a failure.

## 4. Comments

Follow the `writing-code-comments` skill for every comment and docstring the diff adds. This comes before steps 6 and 7 because an edit to a comment in a code file changes the code they checked.

## 5. Commit

One-line subject. Body only when the *why* is non-obvious — and then it carries the rationale, so the PR description does not have to. Stage explicitly (`git add <files>`), then commit in a separate call.

## 6. Simplify

Skip this step and the next for a doc-only diff.

See what the gate will ask for, adding `--base BRANCH` if the PR does not target the default branch:

    python3 "${CLAUDE_PLUGIN_ROOT}/hooks/pr_gate.py" check

If it asks for an alternative build, do that first. If it cannot run, tell the user the gate is not working, and carry on with the steps here.

Invoke the `simplify` skill on the diff against the base branch. Read each edit it makes and undo any that changes behaviour, weakens a test or reverses a deliberate choice. Repeat step 3 and commit the rest on its own. Then record the run with the `done` command from the gate's message.

## 7. Review

Start the `sibson-skills:pr-reviewer` agent with the checkout's folder, the range `BASE..HEAD` and the requirements, not your belief that it works.

Check each finding against the code before acting on it:

- Right: fix it, repeat step 3 and commit. The new commits need steps 6 and 7 again.
- Wrong: start the reviewer again with your evidence.
- Unclear: ask the user before changing anything.

## 8. PR

Follow the `writing-pr-descriptions` skill. Push, then open the PR in a call of its own, with `gh pr create` or, where that is not available, the GitHub MCP tool. If this PR stacks on another, set the base to the parent branch, and say so in the first sentence.

Tell the user in a line or two each what simplify changed and what the review found.
