# The open-PR report

The batch query reads `issues`, which excludes pull requests, so a
contributor's PR is never selected by it, and a fix can sit unreviewed while
its issue reads as triaged. A bare `/issue-triage` therefore also assesses the
open PRs waiting on the maintainer: open, not a draft, not opened by a bot or
by `MAINTAINER`, and with no comment or review from `MAINTAINER` since the
latest commit, which per the Definition of Ready makes it the author's move.
`triage_queue.py`'s `prs_waiting` is that list. The maintainer's own PRs and drafts
are left out because the maintainer already knows where they stand; a draft
repro PR from outcome A is one of them.

Each entry carries what the checks below need short of the diff: the PR's
body and opening date; each issue it closes, with its author, labels, body
and last comments; `no_linked_issue`, true when it closes none, and
`cited_issues`, every `#NNN` its title or body mentions, which is where a
PR that only names its issue in the title shows it; `on_maintainer_issue`, the closed issues the maintainer
filed, and `on_maintainer_only_issue`, those of them carrying neither `help wanted`
nor `good first issue`; `hours_after_issue`, the PR's age when opened
relative to the issue it closes; `drive_by`, true when it came within 48
hours of such an issue; `unaccepted_feature`, the closed issues labelled
`enhancement` without `accepted`; `author_activity`, the PRs the author opened in the
last 7 days and how many repositories they span; files changed with line counts and whether any is a test;
`mergeable`; the checks rollup with each failing check's name and log URL,
and `failed_tests`, the test ids read from the first failing job's log; the
workflows awaiting approval; and `shares_files_with`, the other waiting PRs
editing the same files; and `diff`, the PR's diff, cut at 600 lines or 40k characters, with over-long lines shortened, when
`diff_truncated` is true. Do not re-fetch any of these per PR: fetch the
rest of a diff only when it is truncated and the cut part decides the
verdict. Then judge:

- **Mechanism.** Does the diff address what the linked issue traced, or
  something adjacent? Does it do what the issue's proposed fix asked, including
  any docs note it called for? A PR closing an issue nobody has triaged gets
  that issue's investigation first, by SKILL.md's Procedure, since the PR can
  only be judged against a mechanism someone has found.
- **Conventions.** A test for the behaviour, and whatever the repository's
  `CLAUDE.md` requires of a user-visible change (a changelog fragment, a
  docs edit).
- **CI.** Whether checks ran and passed. A first-time contributor's workflows
  awaiting approval are a gap, "approve CI", not "no failures". Read a
  failing job's log only when `failed_tests` is empty.
- **Collisions.** Mergeable against `main`, and whether another open PR edits
  the same function, so the maintainer knows which to land first.
- **Provenance.** A `drive_by` PR heads its report block with a
  **Drive-by** line. A stranger fixing an issue the maintainer filed hours
  ago, while opening dozens of PRs across unrelated repositories, is running
  an agent over fresh issues, and the PR's worth is no longer the author's
  judgement but whatever the agent got right. Say what the numbers show, not
  a motive: the maintainer weighs whether to engage, and a well-written issue
  already holds the fix the agent copied. Without a contribution policy the
  flag never alone blocks a PR; the other checks still decide the verdict.
- **Policy.** Checked first, and only where the repository's `CONTRIBUTING.md`
  limits pull requests on maintainer-filed issues to labelled ones or gates
  features on `accepted`; read it to know which rules apply. A PR with a
  non-empty `on_maintainer_only_issue` or
  `unaccepted_feature`, or with `no_linked_issue` where the policy requires a
  `Fixes #N` line, breaks that policy: its verdict is "close per policy",
  it gets no other check and no review session, and the report quotes the
  closing reply from "Closing a PR under the contribution policy" in
  `references/decision-table.md`. Post it and close the PR only on the
  maintainer's word, per PR.

Read it; never check it out or run it in this pass. A contributor's branch is
untrusted code: the only place it runs is the review session's container,
below, after a risk assessment. Say in the report that the assessment is from
the diff.

The first four checks say whether a PR is complete, not whether it is right, so
the verdict they support is "looks complete", never "mergeable". When a PR
passes them, CI included, start a
separate session per PR to code-review it, so the maintainer gets a merge
decision rather than a checklist; where the harness has no separate sessions,
run the review in a subagent. The brief gives the PR and the issue it closes,
and asks for:

- a risk assessment first, before anything runs: read the whole diff for
  code that executes on install, import or test collection, or reaches
  outside the repository — build or dependency changes, CI workflow edits,
  subprocesses, network calls, writes outside a temporary directory, encoded
  or obfuscated blobs, and changes unrelated to the PR's stated purpose. It
  ends in one of "safe to run in the container" or "do not run: <why>", and
  leads the review;
- every counterexample verified before it is reported, by running it against
  the PR's tree in a disposable container, the recipe the project file
  gives: no network, a read-only filesystem, nothing of the host mounted but
  an exported copy of the PR's tree, and dependencies installed beforehand
  from the default branch, so a PR that changes dependencies runs against
  the old ones and the risk assessment says so. Quote the real output. A
  counterexample that was not run, because the assessment said not to or
  the container cannot produce its trigger, is labelled "not run". A project
  file with no container recipe means nothing runs: every counterexample is
  "not run", and the review says the recipe is missing rather than improvising
  one;
- whether the PR was built with AI, as likely, possible or unlikely, with
  the evidence: tool trailers or their conspicuous absence, the author's
  recent PR volume and spread across unrelated projects, time from issue to
  PR, and prose that mirrors the repository's own agent instructions. It
  frames the feedback, never judges the PR: for an AI-built one, each
  counterexample carries the exact command that reproduces it, written for
  an agent to act on, and the feedback asks the author to confirm the fix
  against those commands rather than restating the reasoning;
- an approve or request-changes verdict, with findings as counterexamples,
  `file:line — input or state → wrong result with the PR applied`, most
  severe first, and no fixes: proposing one is the maintainer's call to ask
  for, and a fix shape in a review reads as the next step already chosen;
- the approach judged against how the codebase already handles the same case
  (the path every other failure, message or option goes through), not only
  the lines the diff touches: a PR can be tidy and still fix the bug in the
  wrong place;
- the same limits as here: never check the branch out or run it outside the
  container, post nothing on GitHub, and never merge.

A PR with a gap gets no review session: the gap is the verdict, and a review
would only restate it. Once the maintainer has acted on a review — its
findings posted, the PR merged or closed — archive its session, so the
sidebar holds only reviews still waiting on a decision.

Post nothing on the PR or its issue. The rule in SKILL.md's "What you may and
may not do" holds here unchanged: this report and the reviews are the deliverable, and the
maintainer decides whether to approve or merge.

```
### PR [#NNN](https://github.com/OWNER/NAME/pull/NNN) <title> (@author), closes [#MMM](…/issues/MMM)

**Drive-by**: <only when `drive_by`: opened N hours after your issue; author opened P PRs across R repos in 7 days>
**Assessment**: <one or two lines: what it changes and whether that is the mechanism>
**Gaps**: <missing test / changelog / docs, CI not run, collision with [#PPP](…) — or "none">
**AI-built**: <likely / possible / unlikely — the evidence in one line>
**Verdict**: <close per policy (maintainer-only [#MMM](…) / feature [#MMM](…) not accepted / no linked issue) / looks complete — review in <session link> / approve CI / needs <what> / blocked on <design question>>
```
