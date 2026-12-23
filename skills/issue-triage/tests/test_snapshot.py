import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evals"))

import snapshot  # noqa: E402

AS_OF = "2026-12-15T03:00:00Z"
BEFORE, AFTER = "2026-12-14T04:00:00Z", "2026-12-16T03:00:00Z"


def pr(pushes=(), commits=(("old", BEFORE),), head="new", state="OPEN", comments=(), reviews=(), closes=()):
    return {"number": 1, "title": "t", "isDraft": False, "state": state, "body": "b", "mergeable": "MERGEABLE",
            "headRefOid": head, "baseRefName": "main", "authorAssociation": "CONTRIBUTOR",
            "author": {"__typename": "User", "login": "c"}, "createdAt": BEFORE,
            "closingIssuesReferences": {"nodes": list(closes)},
            "commits": {"nodes": [{"commit": {"oid": o, "committedDate": d}} for o, d in commits]},
            "comments": {"nodes": [{"author": {"login": "sibson"}, "createdAt": at} for at in comments]},
            "reviews": {"nodes": [{"author": {"login": "sibson"}, "submittedAt": at} for at in reviews]},
            "timelineItems": {"nodes": [{"createdAt": at, "beforeCommit": {"oid": o}} for at, o in pushes]}}


def issue(body="now", edits=(), labels=(), comments=()):
    return {"number": 9, "title": "i", "body": body, "createdAt": BEFORE, "author": {"login": "sibson"},
            "userContentEdits": {"nodes": [{"editedAt": at, "diff": text} for at, text in edits]},
            "timelineItems": {"nodes": [{"__typename": kind, "createdAt": at, "label": {"name": name}}
                                        for kind, at, name in labels]},
            "comments": {"nodes": [{"author": {"login": "x"}, "createdAt": at, "body": "c"} for at in comments]}}


COMMIT = {"committedDate": BEFORE, "statusCheckRollup": None}


class HeadAtTest(unittest.TestCase):
    def test_a_later_force_push_gives_the_commit_it_replaced(self):
        got = snapshot.head_at(pr(pushes=[("2026-12-23T00:00:00Z", "second"), (AFTER, "first")]), AS_OF)
        self.assertEqual(got, "first")

    def test_without_a_later_push_the_last_commit_made_by_then(self):
        got = snapshot.head_at(pr(commits=[("a", BEFORE), ("b", AFTER)], pushes=[(BEFORE, "gone")]), AS_OF)
        self.assertEqual(got, "a")


class ChecksAtTest(unittest.TestCase):
    def test_checks_that_started_later_had_not_run(self):
        rollup = {"state": "SUCCESS", "contexts": {"nodes": [{"name": "Lint", "startedAt": AFTER}]}}
        self.assertIsNone(snapshot.rollup_at(rollup, AS_OF))

    def test_checks_finished_by_then_are_kept(self):
        rollup = {"state": "SUCCESS", "contexts": {"nodes": [{"name": "Lint", "startedAt": BEFORE,
                                                             "completedAt": BEFORE}]}}
        self.assertIs(snapshot.rollup_at(rollup, AS_OF), rollup)

    def test_a_run_approved_later_was_awaiting_approval(self):
        runs = [{"name": "CI", "conclusion": "success", "createdAt": BEFORE, "startedAt": AFTER},
                {"name": "Docs", "conclusion": "action_required", "createdAt": BEFORE, "startedAt": BEFORE},
                {"name": "Ran", "conclusion": "success", "createdAt": BEFORE, "startedAt": BEFORE},
                {"name": "Later", "conclusion": "success", "createdAt": AFTER, "startedAt": AFTER}]
        self.assertEqual(snapshot.awaiting_at(runs, AS_OF), ["CI", "Docs"])


class AssociationAtTest(unittest.TestCase):
    def test_an_author_whose_first_merge_came_later_was_a_first_timer(self):
        self.assertEqual(snapshot.association_at("CONTRIBUTOR", (AFTER,), AS_OF), "FIRST_TIME_CONTRIBUTOR")

    def test_an_earlier_merge_or_none_keeps_what_github_says(self):
        self.assertEqual(snapshot.association_at("CONTRIBUTOR", (BEFORE, AFTER), AS_OF), "CONTRIBUTOR")
        self.assertEqual(snapshot.association_at("CONTRIBUTOR", (), AS_OF), "CONTRIBUTOR")


class IssueAtTest(unittest.TestCase):
    def test_body_is_the_newest_edit_made_by_then(self):
        got = snapshot.issue_at(issue(edits=[(AFTER, "expanded"), (BEFORE, "original")]), AS_OF)
        self.assertEqual(got["body"], "original")

    def test_an_issue_never_edited_keeps_its_body(self):
        self.assertEqual(snapshot.issue_at(issue(), AS_OF)["body"], "now")

    def test_labels_are_replayed_up_to_then(self):
        events = [("LabeledEvent", BEFORE, "bug"), ("LabeledEvent", "2026-12-14T05:00:00Z", "has-repro"),
                  ("UnlabeledEvent", "2026-12-14T06:00:00Z", "has-repro"), ("LabeledEvent", AFTER, "accepted")]
        got = snapshot.issue_at(issue(labels=events), AS_OF)
        self.assertEqual(got["labels"], {"nodes": [{"name": "bug"}]})

    def test_later_comments_are_withheld(self):
        got = snapshot.issue_at(issue(comments=[BEFORE, AFTER]), AS_OF)
        self.assertEqual([c["createdAt"] for c in got["comments"]["nodes"]], [BEFORE])


class PrAtTest(unittest.TestCase):
    def test_later_comments_reviews_and_the_outcome_are_dropped(self):
        got = snapshot.pr_at(pr(state="MERGED", comments=[BEFORE, AFTER], reviews=[AFTER]), AS_OF, "new", COMMIT, [], ())
        self.assertEqual([c["createdAt"] for c in got["comments"]["nodes"]], [BEFORE])
        self.assertEqual(got["reviews"]["nodes"], [])
        self.assertEqual(got["mergeable"], "UNKNOWN")
        self.assertNotIn("state", got)

    def test_an_open_pr_at_the_same_head_keeps_its_mergeable(self):
        self.assertEqual(snapshot.pr_at(pr(), AS_OF, "new", COMMIT, [], ())["mergeable"], "MERGEABLE")
        self.assertEqual(snapshot.pr_at(pr(), AS_OF, "old", COMMIT, [], ())["mergeable"], "UNKNOWN")


class OpenPrListTest(unittest.TestCase):
    def test_a_list_with_close_dates_keeps_what_was_open_then(self):
        raw = [{"number": 1, "created_at": BEFORE, "closed_at": AFTER},
               {"number": 2, "created_at": BEFORE, "closed_at": BEFORE},
               {"number": 3, "created_at": AFTER, "closed_at": None},
               {"number": 4, "created_at": BEFORE, "closed_at": None}]
        got = snapshot.build_prs(raw, AS_OF)["pull_requests"]
        self.assertEqual([(p["number"], p["state"]) for p in got], [(1, "open"), (4, "open")])
        self.assertNotIn("closed_at", got[0])


if __name__ == "__main__":
    unittest.main()
