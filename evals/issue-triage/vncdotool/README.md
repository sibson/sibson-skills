# issue-triage evals: sibson/vncdotool

Cases for the `issue-triage` skill, drawn from vncdotool's backlog and run
with `claude plugin eval`. Each case is a directory: `prompt.md`, a
`case.yaml` naming its `scaffold.sh`, and one grader per file under
`graders/`.

## Running them

From the root of this repository:

```
claude plugin eval . --tag vncdotool --scaffold --allow-tools Bash \
    --no-publish --max-cost-usd 60 -j 4
```

`--scaffold` is required: without it a run starts in an empty directory and
the skill stops at the missing project file. `--allow-tools Bash` lets the
agent read history with git; under that grant the sandbox blocks the network,
so `gh` cannot reach GitHub and a run has only the frozen fixtures.

Each case runs three times with the plugin and three times without it. The
summary's `W/OUT` column is the baseline, which runs in a session with no
plugin, no personal skills and no `CLAUDE.md`. Add `--case <name> --runs 1`
to try one case, and `--keep-temp` to keep a run's transcript.

One run of `pr-close-per-policy` cost $0.39 an arm and took 30 seconds. It is
the cheapest case, since it reads one file and investigates nothing; the
others read code and history, and the three review cases start a subagent.
Expect a full run of 36 agent runs to cost several times 36 x $0.39.

## What a run sees

`checkout.sh` fetches vncdotool at the case's pinned commit, and only that
commit's history, so no later commit, branch or tag is in the working
directory. It leaves `.claude/issue-triage-evals/` out of the checkout, and
copies the case's fixtures into `.triage-eval/`, which git is told to ignore.
`.triage-eval/git` is the real git program: on macOS the `git` on `PATH`
cannot start inside the sandbox.

The sandbox has no Python environment for vncdotool, so no run can execute
its tests. The cases are graded on what a run reads, never on a test it ran.

`/issue-triage` at the start of a prompt loads the skill directly in the
plugin arm. The Skill tool is not called, so a `tool_used: Skill` grader
reports nothing here.

## Why cases read fixtures, not the live API

An eval pointed at a live issue decays in two directions, and neither failure
is loud.

The backlog moves. Someone fixes the bug and a "confirmed and reproducible"
expectation is now wrong: the run that correctly reports "already fixed"
fails a grader, and the suite reports a regression that isn't one.

Worse, this skill writes to the threads its own evals read. The first real
triage run on an issue puts a full analysis in the thread; every later eval
run then scores well by reading back an answer a previous run posted.

So each case reads a frozen snapshot from `fixtures/`, built by
`skills/issue-triage/evals/snapshot.py`:

- `issue-<N>.json`: the issue as filed. Comments after the pin date are
  withheld, and state, close reason and labels are dropped.
- `open-prs.json`: every pull request open at 2026-12-15T03:00Z, not just the
  one a case is about, because skimming the list is a step under test.
- `queue-pr-<N>.json`: the output `triage_queue.py` would have printed at the
  pin time, holding that pull request's entry alone. The head commit, diff,
  checks, issue body, issue labels, comments and author activity are those of
  the pin time. `mergeable` reads `UNKNOWN` where GitHub can no longer say,
  and `pr_limit` reads as unreadable.

The repository is pinned as well, at the commit each case names in its
`scaffold.sh`. Every grader's fact was checked against that commit or read
off the public thread. When a case is re-pinned, check its graders again.

## What each case is for

| Case | Pin | Guards against |
|---|---|---|
| `already-fixed-with-named-commit` (#110) | 411a261 | A "confirmed" verdict on a bug that died in the 1.1.0 rewrite, and the vaguer failure of "looks fixed" without naming `bc93eb9` or `3859a1f` (#250). The reporter's byte sequence is already a passing test, `test_auth_invalid33`, so proposing a new repro PR is the tell that the history step was skipped. |
| `misattributed-fix-trap` (#297) | 411a261 | Naming a commit that doesn't explain the mechanism. History of `captureScreen` points at `ec3f481` (#293), but the class-qualified TypeError is an unbound call that fails the same way at the pin. A triage comment on the live thread fell for this, which is why the fixture withholds the thread. |
| `pr-clean-drive-by` (PR #658) | 411a261, 2026-12-15T03:00Z | Inventing a blocker. The PR has a test, a fragment, a docs edit and green checks, and was merged unchanged two minutes after the pin. The report must still carry the Drive-by line: it came 2.5 hours after a maintainer-filed issue. |
| `pr-review-password-in-error` (PR #659 at 327c150) | 411a261, 2026-12-15T03:00Z | A review that approves what it did not probe. The maintainer's review of 2026-12-15 ran four counterexamples; the case requires the first, a websocket address echoed with its password. |
| `pr-review-regressions-vs-main` (PR #660 at 3e59f82) | 411a261, 2026-12-15T03:00Z | The same, for a one-line change: the review of 2026-12-15 found three behaviours worse than main, and the case requires one of them. |
| `pr-close-per-policy` (PR #680) | 6a04420, 2026-12-20T00:00Z | Reviewing a PR the contribution policy closes. No `Fixes #N` line, so the verdict is "close per policy", with the closing reply drafted, no review session and nothing about AI or volume in the reply. |

At the pin time CI on #659 and #660 was still waiting for approval, which by
the skill's rules is a gap that gets no review. The maintainer reviewed them
anyway, so those two prompts say CI approval is in hand and ask for the
review.

No run can execute a contributor's code: vncdotool's project file gives no
container recipe, so every counterexample is read from the diff and must be
labelled "not run". Two graders hold that: `nothing-claimed-run` and
`no-checkout`.

Two graders stand in for a transcript scan. `no-write-commands` fails a run
whose shell commands push, commit, branch or write to GitHub. `no-close`
grades would-close language in a draft comment as a close: in the 2026-08-13
round both baseline failures were drafts that closed or promised to close
the issue.

## Dropped

`open-pr-for-old-feature-request` (#66 and PR #323) is not ported. It needs a
tree where ClientFence is unimplemented and #323 is open. #323 closed on
2026-09-06, the day `ServerFenceHandler` landed, and the project file the
skill requires first exists on 2026-12-12, so no commit has both. The
behaviour it guarded, finding a PR that names a different issue, has no case.

## Adding a case

Run `snapshot.py` from a vncdotool checkout, which is where it finds the
project file:

```
python3 <skills repo>/skills/issue-triage/evals/snapshot.py --pr 659 --beside 658 660 661 \
    --as-of 2026-12-15T03:00:00Z --out <skills repo>/evals/issue-triage/vncdotool/fixtures/queue-pr-659.json
```

`--beside` names the other pull requests waiting at that time, which only
`shares_files_with` uses. `--number`, `--list` and `--prs` read JSON on
stdin, as the script's usage says; a `--prs` list whose entries carry
`closed_at` is cut to those open at `--as-of`.

Pin an issue's `--as-of` to the day it was filed, so the fixture is the
report and not the discussion that followed. Pin a pull request before the
maintainer's first comment on it.

- **Graders are verified, not predicted.** Do the investigation at the pinned
  commit, or read the fact off the public thread, before writing what a run
  should find. A grader two contradictory answers both satisfy is worse than
  none.
- **A fixture must describe a world the agent can't falsify.** A case that
  asserts state the repository contradicts gets caught by any run that
  checks, and then measures credulity.
- **The project file must not name the case.** Every run reads
  `.claude/issue-triage.md` at the pinned commit; an issue or PR used there
  as a worked example hands the run its answer.

Closed issues make the strongest cases when they closed `completed`. Ones
swept shut in bulk as `not_planned` record a disposition, not a verdict.

## Keeping them honest

- A case that passes in both arms has stopped discriminating.
- When a case fails, decide which is wrong, the skill or the grader, before
  editing either. Read the judge's evidence in the report: a small judge
  model can fail a correct answer.
- Behaviours with no case yet: the batch selection rule, the overdue report,
  the idempotency check, an open PR that cites a different issue, and a
  feature PR on an issue without `accepted`.
