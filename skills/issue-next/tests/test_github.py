import json
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import backlog
import github

BLOCKED = "gh: GitHub GraphQL is not available from Claude Code sessions (HTTP 403)"
NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)
AT = "2026-12-01T00:00:00Z"


def user(login, kind="User"):
    return {"login": login, "type": kind}


def issue(number, comments=0, labels=("confirmed",)):
    return {"number": number, "title": f"issue {number}", "body": "report", "updated_at": AT, "created_at": AT,
            "user": user("reporter"), "milestone": None, "comments": comments,
            "labels": [{"name": n} for n in labels]}


def pull(number, body="", sha="abc", base="main"):
    return {"number": number, "title": f"pr {number}", "body": body, "updated_at": AT, "created_at": AT,
            "draft": False, "head": {"sha": sha}, "base": {"ref": base, "repo": {"default_branch": "main"}}, "author_association": "CONTRIBUTOR", "user": user("contrib"),
            "milestone": None, "labels": []}


class FakeGh:
    def __init__(self, routes, graphql_error=BLOCKED):
        self.routes, self.graphql_error = routes, graphql_error

    def __call__(self, *args):
        if args[:2] == ("api", "graphql"):
            raise subprocess.CalledProcessError(1, ["gh", *args], stderr=self.graphql_error)
        path = next(a for a in args[1:] if a.startswith("repos/")).split("?")[0]
        found = self.routes[path.removeprefix("repos/a/b/")]
        return json.dumps([found] if "--slurp" in args else found)


def routes(pr_body="Fixes #1", conclusion="success", base="main"):
    return {
        "issues": [issue(1), issue(2, comments=1), {**issue(10), "pull_request": {}}],
        "issues/1": issue(1),
        "issues/1/comments": [],
        "issues/2/comments": [{"node_id": "IC_1", "body": "🤖 Claude Code: seen", "user": user("sibson"),
                               "created_at": AT}],
        "issues/10/comments": [],
        "pulls": [pull(10, pr_body, base=base)],
        "pulls/10": {"mergeable": False},
        "pulls/10/files": [{"filename": "a.py", "additions": 2, "deletions": 1}],
        "pulls/10/reviews": [],
        "commits/abc": {"commit": {"committer": {"date": AT}}},
        "commits/abc/check-runs": {"check_runs": [{"name": "Tests", "status": "completed",
                                                   "conclusion": conclusion, "details_url": "u"}]},
        "commits/abc/status": {"statuses": []},
        "labels": [{"name": "confirmed"}],
    }


class FallbackTest(unittest.TestCase):
    def gather(self, fake):
        with mock.patch.object(github, "gh", fake):
            return backlog.gather("a/b")

    def test_blocked_graphql_gathers_the_same_shape_over_rest(self):
        pages = self.gather(FakeGh(routes(conclusion="failure")))
        found = backlog.classify(pages, "sibson", "a/b", NOW, 90)
        self.assertEqual((found["not_ready"], found["ranked"]), ({"pr-author": ["1"]}, ["2"]))
        self.assertTrue(pages[0]["linksFromText"])

    def test_a_stacked_pr_closes_nothing(self):
        pages = self.gather(FakeGh(routes(base="other-branch")))
        self.assertEqual(backlog.open_pulls(pages)[0]["closingIssuesReferences"], {"nodes": []})

    def test_any_other_graphql_failure_is_not_hidden(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.gather(FakeGh(routes(), graphql_error="HTTP 502"))

    def test_pr_details_carry_links_checks_and_files(self):
        with mock.patch.object(github, "gh", FakeGh(routes("closes: a/b#1", "timed_out"))):
            data = github.pr_details("a/b")
        found = data["pullRequests"]["nodes"][0]
        self.assertEqual([i["number"] for i in found["closingIssuesReferences"]["nodes"]], [1])
        self.assertEqual(found["mergeable"], "CONFLICTING")
        self.assertEqual(found["files"]["nodes"], [{"path": "a.py", "additions": 2, "deletions": 1}])
        rollup = found["commits"]["nodes"][0]["commit"]["statusCheckRollup"]
        self.assertEqual((rollup["state"], rollup["contexts"]["nodes"][0]["conclusion"]), ("FAILURE", "TIMED_OUT"))


class ClosingNumbersTest(unittest.TestCase):
    def test_reads_closing_keywords_for_this_repository_only(self):
        text = "Fixes #1, resolved: a/b#2. Closes other/repo#3. See #4. prefix#5"
        self.assertEqual(github.closing_numbers(text, "a/b"), [1, 2])


if __name__ == "__main__":
    unittest.main()
