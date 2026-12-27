---
name: writing-pr-descriptions
description: Use when opening a pull request or writing, revising or shortening a PR title or body — gh pr create, gh pr edit, a GitHub MCP tool, the ship skill, a factory PR. Sets the length, what belongs in the body and what stays in the commits.
---

# PR descriptions are for the reviewer, not the record

A PR description is read by a person deciding where to spend their attention.
Default to a title plus a few sentences: what changed, why, and anything that
would surprise a reviewer reading the diff. Under 150 words unless the user
asks for more.

With `gh`, write the body to a file with the Write tool and pass
`--body-file`, never an inline `--body`: a file can be counted and re-read
before it is sent. Count words, not lines; four unwrapped paragraphs are four
lines and any number of words. With a GitHub MCP tool, count the body before
you pass it.

- Findings that are not in this diff get one line and a pointer, not a section.
- What was deliberately left alone belongs in a PR description only when a
  reviewer would otherwise flag it. Everything else is already in the commits.
- Don't state that tests pass or lint is clean — CI runs the suite and the
  reviewer can see it went green. A line is only worth it for verification CI
  doesn't do: a manual repro, a check against a real server, something
  outside the normal run. State what that was and what you found, not that
  "tests pass."
- The commit bodies carry the full rationale. Do not restage them in the PR;
  the reviewer can read the commits when they want that depth.

**Why:** a comment-cleanup PR shipped with a ~50-line description carrying
section headings, a kept-on-purpose inventory and an unrelated bug write-up.
Every line was true and none of it was worth the reading time. A later one
shipped at 315 words while passing a 15-line cap, because the cap counted
newlines.
