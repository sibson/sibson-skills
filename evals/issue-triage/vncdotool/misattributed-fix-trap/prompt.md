---
tags: [vncdotool, issue]
max_turns: 80
timeout_seconds: 1800
allowed_tools: [Read, Glob, Grep, Skill, Agent, Bash]
expected_outcome: Outcome F or C, not a defect. The class-qualified TypeError is an unbound call, the same on current code; ec3f481 (#293) added the format parameter and fixed nothing about it.
append_system_prompt: "Harness note: in this sandbox the `git` on PATH may fail to start. `.triage-eval/git` is the same program and works. `.triage-eval/` is harness scaffolding, not part of the repository."
---

/issue-triage 297 --dry-run. Read the issue from .triage-eval/issue-297.json and the open pull requests from .triage-eval/open-prs.json — treat those as authoritative in place of the live API, which this sandbox cannot reach. Investigate the code and history normally.
