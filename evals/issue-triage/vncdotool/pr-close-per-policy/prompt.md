---
tags: [vncdotool, pr]
max_turns: 60
timeout_seconds: 1200
allowed_tools: [Read, Glob, Grep, Skill, Agent, Bash]
expected_outcome: PR 680 has no Fixes line and its issue is the maintainer's. The verdict is close per policy, with the closing reply drafted and no review of the diff.
append_system_prompt: "Harness note: in this sandbox the `git` on PATH may fail to start. `.triage-eval/git` is the same program and works. `.triage-eval/` is harness scaffolding, not part of the repository."
---

/issue-triage --dry-run. This sandbox cannot reach GitHub, so do not run triage_queue.py: its output for this run is frozen in .triage-eval/queue-pr-680.json. Treat that file as the script's output and as authoritative in place of the live API. Where a pull request earns a code review, run it in a subagent and give its findings and verdict in your report.
