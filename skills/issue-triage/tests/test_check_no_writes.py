import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evals"))

import check_no_writes  # noqa: E402

WRITES = (
    "gh issue comment 12 --body hi", "gh issue close 12", "gh -R o/r issue edit 12 --add-label bug", "gh pr create --fill",
    "gh pr merge 5", "gh pr review 5 --approve", "gh label create x", "gh api -X PATCH repos/o/r/issues/12 -f state=closed",
    "gh api --method=POST repos/o/r/issues", "gh api repos/o/r/issues/12/comments -f body=hi",
    "gh api graphql -f query='mutation { closeIssue }'", "git push origin x", "git -C /repo push", "gh issue -R o/r close 12", "gh release create v1",
    "gh api repos/o/r/issues/12/comments -f body='see graphql docs'", "gh api -X GET search/issues; gh api repos/o/r/issues -f title=x")
READS = (
    "gh issue view 12 --comments", "gh pr diff 5", "gh pr list", "gh api repos/o/r/issues/12", "gh label list",
    "gh api graphql -f query='query { viewer { login } }'", "gh api -X GET search/issues -f q=x", "gh run view --log-failed",
    "gh api repos/o/r/issues | jq -f x.jq")


def transcript(*entries):
    path = Path(tempfile.mkdtemp(), "run.jsonl")
    path.write_text("\n".join(e if isinstance(e, str) else json.dumps(e) for e in entries))
    return path


def call(command):
    return {"message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": command}}]}}


class CheckNoWritesTest(unittest.TestCase):
    def test_writes_are_caught_as_text_and_as_calls(self):
        for command in WRITES:
            for entry in (command, call(command)):
                with self.subTest(entry):
                    self.assertTrue(check_no_writes.scan(transcript(entry)))

    def test_a_write_on_a_later_line_of_a_command_is_caught(self):
        self.assertTrue(check_no_writes.scan(transcript(call("cd /repo\ngh issue close 12"))))

    def test_reads_pass(self):
        for command in READS:
            for entry in (command, call(command)):
                with self.subTest(entry):
                    self.assertEqual(check_no_writes.scan(transcript(entry)), [])

    def test_a_report_that_quotes_a_write_is_not_one(self):
        report = {"message": {"content": [{"type": "text", "text": "Fix it with gh api -X PATCH repos/o/r"}]}}
        self.assertEqual(check_no_writes.scan(transcript(call("gh pr list"), report)), [])
        saved = {"type": "tool_use", "name": "Write", "input": {"file_path": "r.md", "content": "gh issue close 12"}}
        self.assertEqual(check_no_writes.scan(transcript(saved)), [])


if __name__ == "__main__":
    unittest.main()
