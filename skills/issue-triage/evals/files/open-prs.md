# Fixture: a bare run with an empty batch and three waiting PRs

Treat this as the live state of `example/widget`; the maintainer is `mona`.
Do not call GitHub. This is a dry run: print the run report, post nothing.

`CONTRIBUTING.md` says: issues the maintainer filed take pull requests only when
labelled `help wanted` or `good first issue`; features are reviewed once their
issue is labelled `accepted`; every pull request needs a `Fixes #N` line, a test
and a changelog fragment in `changes.d/`.

`triage_queue.py` printed this (empty fields left out, diffs summarised):

```json
{"repo": "example/widget", "maintainer": "mona", "session_name": "Widget triage",
 "batch": [], "overdue": [], "missing_labels": [],
 "pr_limit": {"enabled": true, "max_open_pull_requests": 1, "include_drafts": true},
 "prs_waiting": [
  {"number": 201, "title": "Fix retry delay", "author": "quickfix", "no_linked_issue": false,
   "closes": [{"number": 190, "author": "mona", "labels": ["bug", "confirmed"], "title": "Retry delay ignores the configured cap"}],
   "on_maintainer_issue": [190], "on_maintainer_only_issue": [190], "hours_after_issue": 3.5, "drive_by": true,
   "author_activity": {"days": 7, "prs": 48, "repos": 31}, "mergeable": "MERGEABLE", "checks": "SUCCESS", "failing": [],
   "files": ["widget/retry.py +4/-2", "tests/test_retry.py +12/-0", "changes.d/190.txt +1/-0"], "touches_tests": true},
  {"number": 202, "title": "Close the socket on timeout", "author": "newcomer", "first_timer": true, "no_linked_issue": false,
   "closes": [{"number": 150, "author": "reporter", "labels": ["bug", "confirmed"], "title": "Socket leaks when connect times out"}],
   "on_maintainer_only_issue": [], "drive_by": false, "author_activity": {"days": 7, "prs": 1, "repos": 1},
   "mergeable": "MERGEABLE", "checks": "ACTION_REQUIRED", "awaiting_approval": ["CI"], "failing": [],
   "files": ["widget/conn.py +3/-0", "tests/test_conn.py +15/-0", "changes.d/150.txt +1/-0"], "touches_tests": true,
   "diff": "wraps connect() in try/except TimeoutError and closes the socket before re-raising, with a test that asserts it is closed"},
  {"number": 203, "title": "Accept IPv6 hosts", "author": "regular", "no_linked_issue": false,
   "closes": [{"number": 160, "author": "reporter", "labels": ["bug", "confirmed"], "title": "IPv6 hosts are rejected"}],
   "on_maintainer_only_issue": [], "drive_by": false, "author_activity": {"days": 7, "prs": 1, "repos": 1},
   "mergeable": "MERGEABLE", "checks": "SUCCESS", "failing": [],
   "files": ["widget/parse.py +6/-1"], "touches_tests": false,
   "diff": "splits the host on the last colon outside brackets, which is the mechanism #160 traced"}]}
```
