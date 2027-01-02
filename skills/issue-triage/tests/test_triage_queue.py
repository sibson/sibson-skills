import json
import subprocess
import sys
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import triage_queue  # noqa: E402


def issue(number, author="sibson", opened="2026-12-01T00:00:00Z", labels=()):
    return {"number": number, "title": f"issue {number}", "body": "", "created_at": opened,
            "user": {"login": author}, "labels": [{"name": n} for n in labels], "comments": 0}


def pr(number, author="contrib", kind="User", draft=False, pushed="2026-12-02T00:00:00Z", replies=(),
       checks=(), files=("a.py",), opened="2026-12-02T00:00:00Z", closes=(), mergeable=True):
    return {"number": number, "title": f"pr {number}", "draft": draft, "head": {"sha": "sha"}, "body": "",
            "author_association": "CONTRIBUTOR", "user": {"type": kind, "login": author},
            "created_at": opened, "updated_at": opened, "pushed": pushed,
            "checks": list(checks), "check_state": triage_queue.backlog.check_state(checks),
            "comments": [{"user": {"login": "sibson"}, "created_at": at} for at in replies], "reviews": [],
            "closes": [i["number"] for i in closes], "linked": closes, "changed": files, "mergeable": mergeable}


class FakeGh:
    def __init__(self, prs):
        self.routes = {}
        for p in prs:
            path = f"repos/a/b/pulls/{p['number']}"
            self.routes[path] = {"mergeable": p["mergeable"]}
            self.routes[f"{path}/files"] = [{"filename": f, "additions": 1, "deletions": 0} for f in p["changed"]]
            self.routes |= {f"repos/a/b/issues/{i['number']}": i for i in p["linked"]}

    def __call__(self, *args):
        path = args[1].split("?")[0]
        if path not in self.routes:
            raise subprocess.CalledProcessError(1, ["gh", *args], stderr="HTTP 404")
        return json.dumps([self.routes[path]] if "--slurp" in args else self.routes[path])


def waiting(*prs):
    with mock.patch.object(triage_queue, "diff", return_value={"diff": "", "diff_truncated": False}), \
            mock.patch.object(triage_queue, "author_activity", return_value={"days": 7, "prs": 1, "repos": 1}), \
            mock.patch.object(triage_queue.backlog, "gh", FakeGh(prs)):
        return triage_queue.waiting_prs({"issues": [], "pulls": list(prs)}, "sibson", "a/b")


GREEN = [{"name": "Lint", "state": "success", "url": "v"}]


def batched(*prs, body="", comments=()):
    found = issue(10, author="reporter") | {"body": body, "comments": list(comments),
                                            "updated_at": "2026-12-01T00:00:00Z"}
    return [i["number"] for i in triage_queue.batch({"issues": [found], "pulls": list(prs)}, "sibson", 5)]


class BatchTest(unittest.TestCase):
    def test_issue_answered_on_its_pr_is_left_out(self):
        self.assertEqual(batched(pr(1, closes=[issue(10)], replies=["2026-12-03T00:00:00Z"])), [])

    def test_issue_with_an_unanswered_pr_is_kept(self):
        self.assertEqual(batched(pr(1, closes=[issue(10)])), [10])

    def test_newer_issue_comment_brings_it_back(self):
        reply = {"user": {"login": "reporter"}, "created_at": "2026-12-04T00:00:00Z", "body": "still broken"}
        answered = pr(1, closes=[issue(10)], replies=["2026-12-03T00:00:00Z"])
        self.assertEqual(batched(answered, comments=[reply]), [10])

    def test_generated_with_line_counts_for_the_maintainer_only(self):
        body = "idea\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)"
        self.assertFalse(triage_queue.backlog.is_claude(body, "reporter", "sibson"))
        self.assertTrue(triage_queue.backlog.is_claude(body, "sibson", "sibson"))


class WaitingPrsTest(unittest.TestCase):
    def test_maintainer_comment_after_push_is_the_authors_move(self):
        got = waiting(pr(1, checks=GREEN, replies=["2026-12-03T00:00:00Z"]),
                      pr(2, checks=GREEN, replies=["2026-12-01T00:00:00Z"]))
        self.assertEqual([p["number"] for p in got], [2])

    def test_drafts_bots_and_own_prs_are_left_out(self):
        got = waiting(pr(1, draft=True, checks=GREEN), pr(2, kind="Bot", checks=GREEN),
                      pr(3, author="sibson", checks=GREEN))
        self.assertEqual(got, [])

    def test_failing_checks_are_named(self):
        got = waiting(pr(1, checks=[{"name": "Tests", "state": "failure", "url": "u"}, *GREEN]))[0]
        self.assertEqual((got["checks"], got["failing"]), ("FAILURE", [{"name": "Tests", "url": "u"}]))

    def test_least_recently_updated_pr_comes_first(self):
        got = waiting(pr(1, checks=GREEN, opened="2026-12-05T00:00:00Z"), pr(2, checks=GREEN))
        self.assertEqual([p["number"] for p in got], [2, 1])

    def test_carries_mergeable_files_and_closed_issues(self):
        got = waiting(pr(1, checks=GREEN, mergeable=False, closes=[issue(10)]))[0]
        self.assertEqual((got["mergeable"], got["files"], [i["number"] for i in got["closes"]]),
                         ("CONFLICTING", ["a.py +1/-0"], [10]))

    def test_a_closing_number_that_names_no_issue_is_dropped(self):
        named = pr(1, checks=GREEN, closes=[issue(10), issue(11) | {"pull_request": {}}])
        named["closes"].append(99999)
        self.assertEqual([i["number"] for i in waiting(named)[0]["closes"]], [10])

    def test_prs_sharing_a_file_name_each_other(self):
        got = waiting(pr(1, checks=GREEN, files=["x.py"]), pr(2, checks=GREEN, files=["x.py", "y.py"]),
                      pr(3, checks=GREEN, files=["z.py"]))
        self.assertEqual({p["number"]: p["shares_files_with"] for p in got}, {1: [2], 2: [1], 3: []})

    def test_pr_within_two_days_of_a_maintainer_issue_is_a_drive_by(self):
        got = waiting(pr(1, checks=GREEN, opened="2026-12-01T06:00:00Z", closes=[issue(10)]),
                      pr(2, checks=GREEN, opened="2026-12-05T00:00:00Z", closes=[issue(11)]),
                      pr(3, checks=GREEN, opened="2026-12-01T06:00:00Z", closes=[issue(12, author="reporter")]),
                      pr(4, checks=GREEN))
        self.assertEqual({p["number"]: (p["on_maintainer_issue"], p["hours_after_issue"], p["drive_by"])
                          for p in got},
                         {1: ([10], 6.0, True), 2: ([11], 96.0, False), 3: ([], 6.0, False), 4: ([], None, False)})

    def test_help_wanted_or_good_first_issue_opens_a_maintainer_issue(self):
        got = waiting(pr(1, checks=GREEN, opened="2026-12-01T06:00:00Z", closes=[issue(10, labels=["help wanted"])]),
                      pr(2, checks=GREEN, opened="2026-12-01T06:00:00Z", closes=[issue(11, labels=["good first issue"])]),
                      pr(3, checks=GREEN, opened="2026-12-05T00:00:00Z", closes=[issue(12, labels=["bug"])]))
        self.assertEqual({p["number"]: (p["on_maintainer_only_issue"], p["drive_by"]) for p in got},
                         {1: ([], False), 2: ([], False), 3: ([12], False)})

    def test_issue_named_only_in_the_title_is_cited_not_linked(self):
        titled = pr(1, checks=GREEN)
        titled["title"] = "fix(cli): reject bad --warp (#641)"
        got = waiting(titled, pr(2, checks=GREEN, closes=[issue(10)]))
        self.assertEqual({p["number"]: (p["no_linked_issue"], p["cited_issues"]) for p in got},
                         {1: (True, [641]), 2: (False, [])})

    def test_a_huge_number_in_the_body_is_ignored_not_fatal(self):
        long = pr(1, checks=GREEN)
        long["body"] = "#" + "9" * 5000 + " and #12"
        self.assertEqual(waiting(long)[0]["cited_issues"], [12])

    def test_feature_without_accepted_is_named(self):
        got = waiting(pr(1, checks=GREEN, closes=[issue(10, author="reporter", labels=["enhancement"])]),
                      pr(2, checks=GREEN, closes=[issue(11, author="reporter", labels=["enhancement", "accepted"])]),
                      pr(3, checks=GREEN, closes=[issue(12, author="reporter", labels=["bug"])]))
        self.assertEqual({p["number"]: p["unaccepted_feature"] for p in got}, {1: [10], 2: [], 3: []})


class PrLimitTest(unittest.TestCase):
    def test_reads_the_creation_cap(self):
        cap = '{"enabled":true,"max_open_pull_requests":1,"include_drafts":true}'
        with mock.patch.object(triage_queue.backlog, "gh", return_value=cap):
            self.assertEqual(triage_queue.pr_limit("a/b"),
                             {"enabled": True, "max_open_pull_requests": 1, "include_drafts": True})

    def test_unreadable_cap_is_unknown_not_off(self):
        err = triage_queue.subprocess.CalledProcessError(1, "gh")
        with mock.patch.object(triage_queue.backlog, "gh", side_effect=err):
            self.assertEqual(triage_queue.pr_limit("a/b"), {"enabled": None})


class AuthorActivityTest(unittest.TestCase):
    def test_counts_prs_and_distinct_repos(self):
        found = '[{"total_count":3,"items":[{"repository_url":"a/x"},{"repository_url":"a/x"},' \
                '{"repository_url":"b/y"}]}]'
        with mock.patch.object(triage_queue.backlog, "gh", return_value=found) as gh:
            got = triage_queue.author_activity("someone", triage_queue.when("2026-12-15T00:00:00Z"))
        self.assertEqual(got, {"days": 7, "prs": 3, "repos": 2})
        self.assertIn("q=author:someone type:pr created:>=2026-12-08", gh.call_args.args)


class CapDiffTest(unittest.TestCase):
    def test_short_diff_is_whole(self):
        self.assertEqual(triage_queue.cap_diff("a\nb"), {"diff": "a\nb", "diff_truncated": False})

    def test_one_long_line_is_cut_and_flagged(self):
        got = triage_queue.cap_diff("x" * 100000)
        self.assertTrue(got["diff_truncated"])
        self.assertLess(len(got["diff"]), 400)

    def test_total_size_is_bounded_under_the_line_cap(self):
        got = triage_queue.cap_diff("\n".join(["y" * 290] * 500))
        self.assertTrue(got["diff_truncated"])
        self.assertLessEqual(len(got["diff"]), triage_queue.DIFF_CHARS + 300)


class FailedTestsTest(unittest.TestCase):
    def test_reads_unittest_ids_old_and_new_and_pytest_once_each(self):
        log = ("Tests\tRun\t2026-12-14T00:00:00Z FAIL: test_scroll (tests.test_command.TestCmd.test_scroll)\n"
               "Tests\tRun\t2026-12-14T00:00:01Z ERROR: test_click (tests.test_client.TestClient)\n"
               "Tests\tRun\t2026-12-14T00:00:02Z FAIL: test_scroll (tests.test_command.TestCmd.test_scroll)\n"
               "FAILED tests/test_x.py::test_y - AssertionError\n")
        self.assertEqual(triage_queue.failed_tests(log), [
            "tests.test_command.TestCmd.test_scroll", "tests.test_client.TestClient.test_click",
            "tests/test_x.py::test_y"])


if __name__ == "__main__":
    unittest.main()
