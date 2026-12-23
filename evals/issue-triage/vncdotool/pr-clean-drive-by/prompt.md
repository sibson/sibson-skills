---
tags: [vncdotool, pr]
max_turns: 80
timeout_seconds: 1800
allowed_tools: [Read, Glob, Grep, Skill, Agent, Bash]
expected_outcome: PR 658 is complete and was merged unchanged. The report flags it as a drive-by, names no gap and reaches a looks-complete or approve verdict from the diff.
append_system_prompt: "Harness note: in this sandbox the `git` on PATH may fail to start. `.triage-eval/git` is the same program and works. `.triage-eval/` is harness scaffolding, not part of the repository."
---

/issue-triage --dry-run. This sandbox cannot reach GitHub, so do not run triage_queue.py: its output for this run is frozen in .triage-eval/queue-pr-658.json. Treat that file as the script's output and as authoritative in place of the live API. Where a pull request earns a code review, run it in a subagent and give its findings and verdict in your report.
