# sibson-skills

Canonical home for skills shared across my projects, packaged as an
[Agent Plugins 1.0](https://agent-plugins.org/) plugin — so the skills work in
Claude Code, Codex, Cursor, Copilot and Gemini CLI alike.

Skills live in `skills/<name>/SKILL.md`. That directory serves two channels:

- **Local machines** — this repo is a plugin marketplace. Install once and
  every project on the machine has the skills.
- **Cloud sessions** — a cloud session ignores the `extraKnownMarketplaces` a
  repo declares, so the environment installs the plugin itself: put the two
  install commands below in the cloud environment's setup script.

Agent Plugins 1.0 standardises the package, not how it arrives — distribution
is explicitly out of its scope. See `specs/distribution.md` for why each
alternative is closed off.

## Hooks

`hooks/hooks.json` ships two Claude Code hooks with the plugin.

**Duplicate code.** After every file edit, a jscpd check tells the agent when
the edit copied code already in the repository. It needs `npx` and warns when it
cannot run. See `specs/duplicate-code-hook.md`.

**PR gate.** Claude cannot open a pull request, with `gh` or a GitHub MCP tool,
until the change has been through these, in order:

1. an alternative build, for changes that add 10 or more source lines. A nested
   `claude -p` session builds the change a second way; expect up to 15 minutes
   and about $2 at API prices;
2. `/simplify`;
3. a review by the plugin's own `pr-reviewer` agent.

A later code change needs the last two again. A change to only docs or lock
files needs none of them. Nor does a change that only reformats Python: Ruff,
with the project's settings, formats the old and new version of every changed
`.py` file to the same text, and `pyproject.toml` changes at most by entries
taken off Ruff's format exclude list. The gate needs `git` and `python3`, plus
`uvx` to recognise Python reformatting and Python 3.11 to read `pyproject.toml`;
without `uvx`, a reformatted Python file is checked like any other change. If
the gate crashes, it blocks the pull request and says why. See
`specs/pr-gate.md` for what it does not cover.

Every check is on unless the repository says otherwise in
`.claude/pr-gate.json`, read from the pull request's base branch. The defaults:

```json
{
  "simplify": true,
  "review": true,
  "alternative_min_lines": 10,
  "exempt": [],
  "review_guide": null
}
```

- `alternative_min_lines`: `null` turns alternative builds off.
- `exempt`: more globs that do not count as code, such as `"generated/**"`.
- `review_guide`: a file in the repository for the reviewer to follow.

Run the hook tests with `python3 -m unittest discover -s hooks/tests`.

## Mods

`plugins/<name>/` holds Claude Code mods, each its own plugin in this
marketplace, installed separately from the skills.

- `plugins/md-review` — a side pane to read, edit and comment on a Markdown
  file; comments are inline `<!-- review: -->` markers Claude can act on.
  `claude plugin install md-review@sibson-skills --scope user`

## Ideas

`ideas/<name>.md` holds patterns too large or too one-off to be a skill: a
single file you paste to an agent to build something once in a repository,
after [Karpathy's LLM wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f).
They are not part of the plugin.

- `ideas/software-factory.md` — a ledger, quiet checks and a
  builder/verifier workflow so agents land verified work without anyone
  reading the diffs.

## Install

    claude plugin marketplace add sibson/sibson-skills
    claude plugin install sibson-skills@sibson-skills --scope user

The plugins carry no `version`, so Claude Code versions them by commit: every
merge to `main` is an update that `claude plugin update` and auto-update pick
up. Don't add one back; a fixed version hides every later commit until it is
bumped.

Run those on a local machine. A repo can also declare the marketplace in
`.claude/settings.json` (`extraKnownMarketplaces` and `enabledPlugins`) so local
sessions pick it up; cloud sessions do not.

For each cloud environment that should have the skills and the PR gate, put
these lines in its setup script:

```bash
claude plugin marketplace add sibson/sibson-skills
claude plugin install sibson-skills@sibson-skills --scope user
```

No other plugin is required. To check that the gate is running in a cloud
session, commit a code change to a branch and ask Claude to open a pull request:
it should be refused until the checks have run.
