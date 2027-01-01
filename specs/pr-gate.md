# PR gate

`hooks/pr_gate.py`, started by `hooks/pr-gate.sh` and wired in
`hooks/hooks.json`. `hooks/pr_routes.py` recognises the commands and tools that
open a pull request. The reviewer is `agents/pr-reviewer.md`.

## Problem

The gate used to live in `~/.claude` on one machine, as a hook on
`gh pr create`. Cloud sessions never ran it, and vncdotool pull requests opened
from them were called ready with no review. It also accepted any non-empty
summary as proof that `/simplify` had run, missed every way of opening a pull
request except a plain `gh pr create`, and let the command through when it
crashed.

## Behaviour

Opening a pull request, or marking a draft ready, is denied until the change
has been through, in this order:

1. **An alternative build**, when it adds 10 or more source lines outside
   tests. The plugin's `alternative-builder` agent rebuilds the change
   without its main part, so the user can choose between two designs. Decided
   once for a change: the decision counts for any range that holds the commit it was
   made for, and for its branch while the change still has a commit written no
   later than that one. Rebasing and amending keep the author date; a branch name
   used again after a merge has only newer commits. Undoing every commit and
   committing afresh loses the date, so the gate asks again. `alternatives.py
   stats` reports how past builds turned out.
2. **`/simplify`**.
3. **An independent review** by the plugin's `pr-reviewer` agent.

Docs and lock files do not count as code, so a change to only those needs none
of the three. `.txt` files do count, because builds read files such as
`requirements.txt` and `CMakeLists.txt`.

A change that only reformats needs none of the three either. A reformatting
commit on a branch with other code changes needs the checks like any commit,
but the lines Ruff itself would write do not count towards
`alternative_min_lines`. `format_only` judges a change per file, from the two
versions alone:

- a `.py` file passes when the new version is exactly what `ruff format`, run
  through `uvx` at a pinned version with the checkout's own settings, makes of
  the old one;
- `pyproject.toml` only loses lines that hold nothing but entries of Ruff's
  format exclude list.

Anything that is not Ruff's own output is gated, layout edits by hand included,
and so is the output of a Ruff whose style differs from the pinned one. So are
files that the project's settings exclude from formatting under `force-exclude`,
added, deleted and renamed files, mode changes, other languages, files that do
not parse, and a `.py` file when `uvx` cannot run. The `pyproject.toml` rule
needs Python 3.11.

One review is meant to be the normal case. The gate's message asks for blocking
findings to be fixed and minor ones to be listed for the user, and the
reviewer is started only when the gate asks. A review before `/simplify`, or a
fix for a minor finding after a pass, changes what was passed and starts the
checks again: one fix in vncdotool took three reviews that way.

### What counts as proof

| Check | Evidence |
|---|---|
| Alternative | `alternatives.py decide`, which needs a logged build unless the choice is `skipped`. A `SubagentStop` hook logs the build when it reads `BUILT folder` and `RECOMMEND: …` in the builder's own last message |
| `/simplify` | a hook saw the skill start, whether Claude invoked it (`PostToolUse`) or the user typed it (`UserPromptExpansion`), or `pr_gate.py run` finished; then `pr_gate.py done SUMMARY` |
| Review | a `SubagentStop` hook read `REVIEWED folder start..end` and `VERDICT: pass` in the reviewer's own last message |

Each record holds a commit range in `pr-gate.jsonl` in the repository's common
git directory, so worktrees share it. The gate compares a hash of that range's
code diff with the hash of the pull request's. Line numbers are left out, so
docs commits and a clean rebase keep the record; any change to code does not.
A range that starts where a pass ended is also recorded joined to it, so after a
pass only the later commits need another. The newest record of a change decides.
Beyond the 50 newest ranges only an exact match counts, which keeps the check
quick.

`done` needs a start of `/simplify` in the same worktree since the last `done`. A
session above the checkout has to `cd` into it first.

The proof stops skipped steps and invented summaries. It does not stop an agent
that sets out to forge the record file.

### Routes

- **Bash:** `gh pr create`, `gh pr new`, `gh pr ready`, `gh stack submit`,
  `gh api …/pulls` and `gh api …/pulls/N/ccr/ready_for_review`, which cloud
  sessions use to mark a draft ready, on their own or joined with `&&`, `;`, a
  pipe or `$(…)`.
- **MCP:** `create_pull_request` on any server, and `update_pull_request` when it
  sets `draft` to false.

`hooks/pr_routes.py` splits the command with `shlex`. When it cannot read a
command that contains `gh pr create`, or a branch name is held in a variable, it
refuses and asks for the plain form.

**The gate is there for steps that get skipped or forgotten, not for an agent
that tries to get past it.** Commands that disguise the call, such as `eval`,
`bash -c`, `curl`, a GraphQL mutation or odd quoting, are deliberately not
handled, nor are attached flags (`-fhead=x`) or a call inside `if … then`. A
script file would get past any such check, so covering more of them adds code
without adding protection.

`gh pr create` pushes the local branch, so the gate checks that, and refuses
uncommitted changes to tracked code. The reviewer looks for a forgotten new file.
Every other route, and `gh pr create --head`, uses what is already pushed, so the
gate checks that commit. If it still needs checks and is not the commit checked
out, the gate says to push or to go to its checkout, because `done` records the
commit checked out.
A command that changes or pushes the branch first is refused where that would
change the answer.

A pull request named by number is read from `refs/pull/N/head`. Its base comes
from `gh api`, and a failed lookup is refused. Without `gh`, the gate uses the
branch's `gh-merge-base` setting or the default branch, since refusing would
leave a session that has only MCP no way to mark a draft ready. That can be the
wrong base for a backport.

Also not covered: the Create PR button in the web interface, and commits pushed
after the pull request is open. Only a required check on GitHub can cover those.

### Configuration

A repository can commit `.claude/pr-gate.json`. The README lists the settings.
It is read from the pull request's base branch, so a branch cannot loosen its
own gate. An invalid file on the branch is refused before it can merge. If one is
already on the base branch, a branch that repairs it is held to the defaults.

Plugin options (`userConfig`) are stored per user, so they cannot carry a
repository's choice into a cloud session.

### When the gate crashes

`pr-gate.sh` catches any failure, a missing `python3` included. If the command
looks like it opens a pull request, it is blocked and the reason is shown.
Other commands never reach Python: the script first looks for the words that open
a pull request, which also keeps the cost to a few milliseconds. The MCP entry only ever sees pull request
tools, so it also sets `onFailure: block`, which covers a hook that cannot start
or times out.

## Rejected

- **A nested `claude -p` session for the alternative build.** It gave the builder
  a fresh context and reported its API cost, but it is not signed in inside a
  cloud container, where the gate then had only `skipped` to accept.
- **Reading the whole shell language.** The first version had its own parser for
  quoting, heredocs, `eval` and wrappers. Each review found more commands it
  misread, most of them ones an agent would not write by accident.
- **Depending on the superpowers plugin** for the review. It is in another
  marketplace, and a plugin whose dependency is missing does not load, which
  would take the gate down with it.
- **Accepting any review subagent.** The hook would have to guess from free text
  what was reviewed and whether it passed.
- **Only a required check on GitHub.** Stronger, but it needs setting up in each
  repository, and it runs after the pull request is open.
