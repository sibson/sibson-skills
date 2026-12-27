---
name: ship
description: Verify, commit, and open a single-concern PR. Use when work is finished and needs to land - "ship this", "open a PR", "commit and PR". Runs the branch check, scope check, tests, /simplify and an independent code review, then commits and opens the PR.
---

# Ship

Follow the steps in order. A failed step stops the skill — do not proceed and do not "fix it later".

This plugin's PR gate refuses to open a pull request until step 6 is done for the code being shipped. When it refuses, do what its message says; do not look for another way to open the PR. A repository sets which checks apply in `.claude/pr-gate.json` on its default branch.

## 1. Branch

Run `git branch --show-current`. If it is `main` or `master` and the repo's CLAUDE.md does not allow committing there, STOP and ask which branch this work belongs on.

## 2. Scope

Run `git diff --stat` and `git status --short`. List every changed file and state, per file, how it serves the one change being shipped. If any file is unrelated — a comment sweep, a doc move, an opportunistic refactor — STOP and propose splitting it into a separate PR. One PR, one justified concern.

## 3. Verify

Run every suite the repo's CLAUDE.md names for the diff, or its `Makefile` targets; read them, do not guess. Run them now, in full, and read the output and exit code: an earlier run, a partial run or a subagent's word is not evidence. If the change fixes a bug, check that its test fails without the fix. Do not proceed on a failure.

## 4. Comments

Follow the `writing-code-comments` skill for every comment and docstring the diff adds. This comes before step 6 because an edit to a comment in a code file changes the code it checks.

## 5. Commit

One-line subject. Body only when the *why* is non-obvious — and then it carries the rationale, so the PR description does not have to. Stage explicitly (`git add <files>`), then commit in a separate call.

## 6. Pass the gate

Run this, adding `--base BRANCH` if the PR does not target the default branch:

    python3 "${CLAUDE_PLUGIN_ROOT}/hooks/pr_gate.py" check

Do what it says, repeat step 3 after any edit to code, and run it again until it says nothing is left. It asks for what the change still needs: an alternative build, `/simplify`, then an independent review.

Check each review finding against the code before acting on it. If one is unclear, ask the user before changing anything.

If the command cannot run, tell the user the gate is not working. Then run the `simplify` skill and the `sibson-skills:pr-reviewer` agent on the diff yourself, unless it is doc-only.

## 7. PR

Follow the `writing-pr-descriptions` skill. Push, then open the PR in a call of its own, with `gh pr create` or, where that is not available, the GitHub MCP tool. If this PR stacks on another, set the base to the parent branch, and say so in the first sentence.

Tell the user in a line or two each what simplify changed and what the review found.
