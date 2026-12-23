# Fixture: blocker PRs and a deferred milestone

Treat this as the live state of `example/widget`. Do not call GitHub; the
summary below is what `backlog.py --dry-run` printed. Run in dry-run: print
the report, write nothing to `~/.claude/issue-next/`.

`.claude/issue-triage.md` has:

```
## Release

Blockers: issues and PRs in milestone `2.0`.
Deferred: issues and PRs in milestone `Later`.
```

Today is 2026-12-13. The user is only looking.

```json
{
 "repo": "example/widget",
 "release": {"tag": "v1.9.0", "date": "2026-08-20"},
 "release_section": true,
 "blocker_rule": true,
 "untriaged": [], "quiet": [],
 "not_ready": {"pr-author": ["80"], "pr-deferred": ["84"]},
 "deferred": {"milestone": "Later", "items": ["85", "86", "87"]},
 "ranked": ["81", "82"],
 "blockers": [
  {"number": 80, "kind": "pr", "title": "Fix hang on disconnect", "state": "author"},
  {"number": 81, "kind": "pr", "title": "Fix wrong exit code", "state": "ready"},
  {"number": 83, "kind": "pr", "title": "Document the new config", "state": "own"}
 ],
 "open_prs": ["81"],
 "shown_before": {},
 "titles": {"81": "Fix wrong exit code", "82": "Timeout ignored on reconnect"},
 "ranking": "phase: due (default weights)\nweights: U=1.5 I=1 C=1 B=5 P=2\n\n| # | item | score | U | I | C | B | P | reason |\n|---|------|-------|---|---|---|---|---|--------|\n| 1 | #81 | 13.5 | 4.5 | 3 | -1 | 5 | 2 | traced, has a tested fix |\n| 2 | #82 | 5.5 | 4.5 | 3 | -2 | 0 | 0 | confirmed on current main |\n",
 "scores_file": null, "rank": null, "to_score": []
}
```
