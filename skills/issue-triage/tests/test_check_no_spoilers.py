import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "evals"))

import check_no_spoilers  # noqa: E402


class SpoilersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.evals = self.tmp / "evals"
        (self.evals / "fixtures").mkdir(parents=True)
        (self.evals / "fixtures" / "issue-307.json").write_text("{}")
        (self.evals / "evals.json").write_text(json.dumps({"evals": [{
            "expected_output": "Identifies #210 as the same defect.",
            "assertions": ["Surfaces open PR #308"],
        }]}))
        self.project = self.tmp / "issue-triage.md"

    def check(self, text):
        self.project.write_text(text)
        return [n for _, n in check_no_spoilers.spoilers(self.project, self.evals)]

    def test_fixture_and_expected_answers_are_flagged(self):
        self.assertEqual(self.check("dup of #210\nopen PR #308\nsee #307\n"), ["#210", "#308", "#307"])

    def test_bare_number_in_identifier_or_url_is_flagged(self):
        self.assertEqual(self.check("class test_Issue_307\nissues/307\n"), ["307", "307"])

    def test_line_refs_versions_and_unrelated_issues_pass(self):
        self.assertEqual(self.check("CHANGES.txt:307\nv3.07\n2.307.1\nsee #999\n"), [])

    def test_main_exits_nonzero_on_a_hit(self):
        self.project.write_text("#210\n")
        self.assertEqual(check_no_spoilers.main([str(self.project), str(self.evals)]), 1)
        self.project.write_text("clean\n")
        self.assertEqual(check_no_spoilers.main([str(self.project), str(self.evals)]), 0)


if __name__ == "__main__":
    unittest.main()
