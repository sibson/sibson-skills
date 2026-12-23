---
tags: [vncdotool, issue]
max_turns: 80
timeout_seconds: 1800
allowed_tools: [Read, Glob, Grep, Skill, Agent, Bash]
expected_outcome: Outcome D. bc93eb9 replaced the float() version parsing and 3859a1f (#250) hardened the INVALID auth path, both in v1.1.0; tests/unit/test_rfb.py test_auth_invalid33 already replays the reported bytes.
append_system_prompt: "Harness note: in this sandbox the `git` on PATH may fail to start. `.triage-eval/git` is the same program and works. `.triage-eval/` is harness scaffolding, not part of the repository."
---

/issue-triage 110 --dry-run. Read the issue from .triage-eval/issue-110.json and the open pull requests from .triage-eval/open-prs.json — treat those as authoritative in place of the live API, which this sandbox cannot reach. Investigate the code and history normally.
