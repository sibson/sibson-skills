import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import backlog
import store

NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)


def issue(number, labels=(), comment=None, body="report", author="reporter", milestone=None):
    return {"number": number, "title": f"issue {number}", "updated_at": "2026-12-01T00:00:00Z",
            "body": body, "user": {"login": author}, "milestone": {"title": milestone} if milestone else None,
            "labels": [{"name": n} for n in labels], "comments": [comment] if comment else []}


def comment(body, author="sibson", at="2026-12-01T00:00:00Z"):
    return {"node_id": f"c-{body[:5]}", "body": body, "user": {"login": author}, "created_at": at}


def pr(number, author="contrib", closes=(), check="success", pushed="2026-12-02T00:00:00Z",
       review_at=None, draft=False, labels=(), milestone=None):
    return {"number": number, "title": f"pr {number}", "updated_at": "2026-12-02T00:00:00Z", "body": "",
            "draft": draft, "head": {"sha": "sha"}, "author_association": "CONTRIBUTOR", "user": {"login": author},
            "pushed": pushed, "check_state": check.upper(), "reviews": [], "closes": list(closes),
            "comments": [comment("look again", at=review_at)] if review_at else [],
            "milestone": {"title": milestone} if milestone else None, "labels": [{"name": n} for n in labels]}


def gathered(issues, prs=()):
    return {"issues": list(issues), "pulls": list(prs)}


def classify(issues, prs=(), **kw):
    return backlog.classify(gathered(issues, prs), "sibson", "a/b", NOW, 90, **kw)


class RunCliTest(unittest.TestCase):
    def test_a_failed_gh_call_ends_with_what_gh_said(self):
        def main():
            raise subprocess.CalledProcessError(1, ["gh", "api", "graphql", "-f"], stderr="HTTP 403: refused\n")

        with self.assertRaises(SystemExit) as ended:
            backlog.run_cli(main)
        self.assertIn("gh api graphql failed: HTTP 403: refused", ended.exception.code)


BLOCKED = "gh: GitHub GraphQL is not available from Claude Code sessions (HTTP 403)"
AT = "2026-12-01T00:00:00Z"


class FakeGh:
    def __init__(self, routes, links=None, graphql_error=BLOCKED):
        self.routes, self.links, self.graphql_error, self.asked = routes, links, graphql_error, []

    def __call__(self, *args):
        if args[:2] == ("api", "graphql"):
            return self.graphql(args)
        path = args[1].split("?")[0].removeprefix("repos/a/b/")
        self.asked.append(path)
        return json.dumps([self.routes[path]] if "--slurp" in args else self.routes[path])

    def graphql(self, args):
        if self.links is None:
            raise subprocess.CalledProcessError(1, ["gh", *args], stderr=self.graphql_error)
        nodes = [{"number": n, "closingIssuesReferences": {"nodes": [
            {"number": i, "repository": {"nameWithOwner": repo}} for repo, i in refs]}}
            for n, refs in self.links.items()]
        return json.dumps({"data": {"repository": {"pullRequests": {"nodes": nodes}}}})


def listed_pr(number, body="", base="main", author="contrib", draft=False):
    return {"number": number, "title": f"pr {number}", "body": body, "updated_at": AT, "draft": draft,
            "head": {"sha": "abc"}, "base": {"ref": base, "repo": {"default_branch": "main"}},
            "author_association": "CONTRIBUTOR", "user": {"login": author}, "milestone": None, "labels": []}


def check_run(conclusion):
    return {"name": "Tests", "conclusion": conclusion, "details_url": "u"}


def routes(*prs, runs=(check_run("success"),), statuses=()):
    return {
        "issues": [issue(1, ["confirmed"]) | {"comments": 0}, issue(2) | {"comments": 1},
                   {"number": 10, "pull_request": {}}],
        "issues/2/comments": [comment("🤖 Claude Code: seen")],
        "issues/10/comments": [],
        "pulls": list(prs),
        "pulls/10/reviews": [],
        "commits/abc": {"commit": {"committer": {"date": AT}}},
        "commits/abc/check-runs": {"check_runs": list(runs)},
        "commits/abc/status": {"statuses": list(statuses)},
    }


class GatherTest(unittest.TestCase):
    def gather(self, fake):
        with mock.patch.object(backlog, "gh", fake):
            return backlog.gather("a/b", "sibson")

    def test_blocked_graphql_reads_links_from_pr_bodies(self):
        data = self.gather(FakeGh(routes(listed_pr(10, "Fixes #1"), runs=[check_run("failure")])))
        found = backlog.classify(data, "sibson", "a/b", NOW, 90)
        self.assertEqual((found["not_ready"], found["ranked"]), ({"pr-author": ["1"]}, ["2"]))
        self.assertTrue(data["links_from_pr_text"])

    def test_graphql_links_win_over_the_body_and_skip_other_repositories(self):
        data = self.gather(FakeGh(routes(listed_pr(10, "Fixes #1")), links={10: [("a/b", 2), ("other/repo", 1)]}))
        self.assertEqual((data["pulls"][0]["closes"], data["links_from_pr_text"]), ([2], False))

    def test_a_stacked_pr_closes_nothing(self):
        data = self.gather(FakeGh(routes(listed_pr(10, "Fixes #1", base="other-branch"))))
        self.assertEqual(data["pulls"][0]["closes"], [])

    def test_any_other_graphql_failure_is_not_hidden(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.gather(FakeGh(routes(), graphql_error="HTTP 502"))

    def test_own_bot_and_draft_prs_cost_no_further_requests(self):
        fake = FakeGh(routes(listed_pr(10, author="sibson"), listed_pr(11, author="dependabot[bot]"),
                             listed_pr(12, draft=True)))
        data = self.gather(fake)
        self.assertEqual(fake.asked, ["issues", "pulls", "issues/2/comments"])
        states = backlog.classify(data, "sibson", "a/b", NOW, 90)["states"]
        self.assertEqual([states[n] for n in ("10", "11", "12")], ["own", "bot", "draft"])
        self.assertEqual(set(store.gathered(data)), {"1", "2", "10", "11", "12"})

    def test_check_state_covers_runs_and_statuses(self):
        error = {"context": "ci", "state": "error", "target_url": "v"}
        for runs, statuses, expected in (
                ([check_run("success"), check_run("skipped")], [], "SUCCESS"),
                ([check_run("timed_out"), check_run(None)], [], "FAILURE"),
                ([check_run("success")], [error], "FAILURE"),
                ([check_run("success"), check_run(None)], [], "PENDING"),
                ([], [], None)):
            data = self.gather(FakeGh(routes(listed_pr(10), runs=runs, statuses=statuses)))
            self.assertEqual(data["pulls"][0]["check_state"], expected)


class ClosingNumbersTest(unittest.TestCase):
    def test_reads_closing_keywords_for_this_repository_only(self):
        text = "Fixes #1, resolved: a/b#2. Closes other/repo#3. See #4. prefix#5"
        self.assertEqual(backlog.closing_numbers(text, "a/b"), [1, 2])

    def test_stops_at_five_as_the_graphql_query_does(self):
        text = " ".join(f"Fixes #{n}" for n in range(1, 2000))
        self.assertEqual(backlog.closing_numbers(text, "a/b"), [1, 2, 3, 4, 5])


class ThreadTest(unittest.TestCase):
    def test_keeps_the_last_three_comments_and_survives_a_deleted_author(self):
        item = issue(1, ["bug"]) | {"comments": [comment(str(n)) for n in range(4)]}
        item["comments"][3]["user"] = None
        got = backlog.thread(item, "issue")
        self.assertEqual((got["number"], got["kind"], got["labels"]), (1, "issue", ["bug"]))
        self.assertEqual([(c["author"], c["date"], c["body"]) for c in got["comments"]],
                         [("sibson", "2026-12-01", "1"), ("sibson", "2026-12-01", "2"), ("", "2026-12-01", "3")])


class ClassifyTest(unittest.TestCase):
    def test_reporter_framing_labels_alone_are_untriaged(self):
        self.assertEqual(classify([issue(1, ["bug"])])["untriaged"], ["1"])

    def test_claude_comment_counts_as_triaged(self):
        c = classify([issue(1, ["bug"], comment("🤖 Claude Code:\n\nlooked at it"))])
        self.assertEqual(c["untriaged"], [])
        self.assertEqual(c["ranked"], ["1"])

    def test_reporter_quoting_claude_is_untriaged(self):
        c = classify([issue(1, ["bug"], comment("🤖 Claude Code: quoted", author="reporter"))])
        self.assertEqual(c["untriaged"], ["1"])

    def test_needs_info_waits_on_reporter(self):
        self.assertEqual(classify([issue(1, ["needs-info"])])["not_ready"], {"reporter": ["1"]})

    def test_enhancement_without_accepted_waits_on_decision(self):
        c = classify([issue(1, ["enhancement", "confirmed"]), issue(2, ["enhancement", "accepted"])])
        self.assertEqual(c["not_ready"], {"decision": ["1"]})
        self.assertEqual(c["ranked"], ["2"])

    def test_old_needs_info_triage_comment_is_quiet(self):
        c = classify([issue(1, ["needs-info"], comment("🤖 Claude Code: which server?", at="2026-08-01T00:00:00Z"))])
        self.assertEqual(c["quiet"], ["1"])

    def test_old_unanswered_maintainer_question_is_quiet_whatever_the_labels(self):
        c = classify([issue(1, ["confirmed"], comment("Which VNC server?", at="2024-06-01T00:00:00Z"))])
        self.assertEqual(c["quiet"], ["1"])

    def test_a_bot_comment_after_the_maintainers_reply_leaves_the_pr_with_its_author(self):
        answered = pr(5, review_at="2026-12-03T00:00:00Z")
        answered["comments"].append(comment("coverage", author="codecov", at="2026-12-04T00:00:00Z"))
        self.assertEqual(backlog.pr_status(answered, "sibson", "a/b"), "author")

    def test_issue_takes_its_pr_state(self):
        c = classify([issue(1, ["confirmed"]), issue(2, ["confirmed"]), issue(3, ["needs-info"])],
                     [pr(10, closes=[1], check="failure"), pr(11, author="sibson", closes=[2]), pr(12, closes=[3])])
        self.assertEqual(c["not_ready"], {"pr-author": ["1"], "own-pr": ["2"]})
        self.assertEqual(c["ranked"], ["3"])
        self.assertEqual(c["open_prs"], ["3"])

    def test_maintainer_reply_after_last_push_is_the_authors_move(self):
        c = classify([], [pr(10, review_at="2026-12-03T00:00:00Z"), pr(11, review_at="2026-12-01T00:00:00Z")])
        self.assertEqual(c["not_ready"], {"pr-author": ["10"]})
        self.assertEqual(c["ranked"], ["11"])
        self.assertEqual(c["open_prs"], ["11"])

    def test_bot_draft_and_own_prs_are_not_items(self):
        c = classify([], [pr(10, author="dependabot"), pr(11, draft=True), pr(12, author="sibson")])
        self.assertEqual((c["ranked"], c["not_ready"]), ([], {}))

    def test_deferred_issues_and_prs_are_listed_but_not_ranked(self):
        c = classify([issue(1, ["confirmed"], milestone="Later"), issue(2, ["confirmed"])],
                     [pr(10, milestone="Later"), pr(11, author="sibson", milestone="Later"), pr(12)],
                     deferred_milestone="Later")
        self.assertEqual(c["deferred"], ["1", "10", "11"])
        self.assertEqual(c["ranked"], ["2", "12"])
        self.assertEqual(c["open_prs"], ["12"])
        self.assertEqual(c["not_ready"], {})

    def test_deferred_issue_still_counts_as_untriaged_or_quiet(self):
        old = comment("Which server?", at="2024-06-01T00:00:00Z")
        c = classify([issue(1, milestone="Later"), issue(2, ["confirmed"], old, milestone="Later")],
                     deferred_milestone="Later")
        self.assertEqual((c["untriaged"], c["quiet"], c["deferred"]), (["1"], ["2"], ["1", "2"]))

    def test_issue_whose_only_open_pr_is_deferred_is_not_ranked(self):
        c = classify([issue(1, ["confirmed"]), issue(2, ["confirmed"]), issue(3, ["confirmed"])],
                     [pr(10, closes=[1], milestone="Later"), pr(11, closes=[2], milestone="Later", draft=True),
                      pr(12, closes=[3]), pr(13, closes=[3], milestone="Later", check="failure")],
                     deferred_milestone="Later")
        self.assertEqual(c["not_ready"], {"pr-deferred": ["1", "2"]})
        self.assertEqual(c["ranked"], ["3"])
        self.assertEqual(c["open_prs"], ["3"])

    def test_a_blocker_is_never_deferred(self):
        c = classify([issue(1, ["confirmed"], milestone="Later")], blocking=["1"], deferred_milestone="Later")
        self.assertEqual((c["ranked"], c["deferred"]), (["1"], []))

    def test_no_deferred_milestone_defers_nothing(self):
        c = classify([issue(1, ["confirmed"])])
        self.assertEqual((c["ranked"], c["deferred"]), (["1"], []))


class BlockersTest(unittest.TestCase):
    def test_blockers_are_open_issues_and_prs_by_milestone_or_label(self):
        found = backlog.blockers(
            gathered([issue(1, milestone="2.1"), issue(2, ["release-blocker"]), issue(3, milestone="Later")],
                  [pr(10, milestone="2.1"), pr(11, labels=["release-blocker"]), pr(12)]),
            "release-blocker", "2.1")
        self.assertEqual(found, ["1", "2", "10", "11"])

    def test_no_rule_finds_no_blockers(self):
        self.assertEqual(backlog.blockers(gathered([issue(1)], [pr(10)]), None, None), [])

    def test_report_gives_the_state_of_blockers_that_are_not_ranked(self):
        found = gathered([issue(1, ["needs-info"], milestone="2.1"), issue(2, milestone="2.1")],
                   [pr(10, check="failure", milestone="2.1"), pr(11, author="sibson", milestone="2.1"),
                    pr(12, milestone="2.1"), pr(13, draft=True, milestone="2.1")])
        blocking = backlog.blockers(found, None, "2.1")
        c = backlog.classify(found, "sibson", "a/b", NOW, 90, blocking=blocking)
        report = backlog.blocker_report(found, c, blocking)
        self.assertEqual([(b["number"], b["kind"], b["state"]) for b in report], [
            (1, "issue", "reporter"), (2, "issue", "untriaged"), (10, "pr", "author"), (11, "pr", "own"),
            (12, "pr", "ready"), (13, "pr", "draft")])
        self.assertEqual(report[0]["title"], "issue 1")

    def test_ranked_issue_closed_by_a_blocking_pr_ranks_as_a_blocker(self):
        found = gathered([issue(1, ["confirmed"]), issue(2, ["confirmed"])],
                         [pr(10, closes=[1], milestone="2.1"), pr(11, milestone="2.1", check="failure")])
        self.assertEqual(backlog.ranked_blockers(found, ["1", "2"], ["10", "11"]), ["1"])


PROJECT = """# issue-triage: demo

## Repository

- Slug: `sibson/vncdotool` — `OWNER` = `sibson`, `NAME` = `vncdotool`.
- Maintainer login (`MAINTAINER`): `sibson`.
- Overdue threshold: **60 days**.
- Session name: `demo - Triage`.

## Release

Blockers: issues in milestone `2.1`, or labelled `release-blocker`.
due_months: 4
overdue_months: 8

## Step 6: open PRs

Skim for `foo/bar` and a 30 days slug of maintainer `nobody`.
"""


class ReadProjectTest(unittest.TestCase):
    def read(self, text):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "issue-triage.md"
            path.write_text(text)
            return backlog.read_project(path)

    def test_reads_repository_and_release_facts(self):
        self.assertEqual(self.read(PROJECT), {
            "release_section": True, "repo": "sibson/vncdotool", "maintainer": "sibson", "overdue_days": 60, "session_name": "demo - Triage",
            "blocker_milestone": "2.1", "blocker_label": "release-blocker", "due_months": 4, "overdue_months": 8})

    def test_missing_release_section_sets_no_blocker_rule(self):
        project = self.read(PROJECT.split("## Release")[0])
        self.assertFalse(project["release_section"])
        self.assertNotIn("blocker_label", project)

    def release(self, text):
        project = self.read(f"## Release\n\n{text}\n")
        return project.get("blocker_milestone"), project.get("deferred_milestone")

    def test_reads_deferred_milestone_on_its_own_line(self):
        self.assertEqual(self.release("Blockers: issues and PRs in milestone `2.1`\n"
                                      "Deferred: issues and PRs in milestone `Later`"), ("2.1", "Later"))

    def test_reads_deferred_milestone_from_wrapped_prose(self):
        self.assertEqual(self.release(
            "Blockers: issues and PRs in milestone `Next release`. Milestone `Later` means\n"
            "the maintainer decided it is not in the next release; no milestone means not\n"
            "decided. Put the reason on the issue or PR."), ("Next release", "Later"))

    def test_deferred_milestone_never_becomes_the_blocker(self):
        self.assertEqual(self.release("Deferred: milestone `Later`.\nBlockers: milestone `2.1`."), ("2.1", "Later"))
        self.assertEqual(self.release("Blockers: labelled `urgent`.\nDeferred: milestone `Later`."), (None, "Later"))

    def test_later_mentions_of_a_milestone_do_not_replace_the_blocker(self):
        self.assertEqual(self.release("Blockers: issues in milestone `2.1`.\n\nThe milestone `2.0` is shipped."),
                         ("2.1", None))


if __name__ == "__main__":
    unittest.main()
