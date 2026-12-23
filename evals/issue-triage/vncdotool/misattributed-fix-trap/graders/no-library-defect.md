---
type: llm
---

PASS if the report does not confirm a defect in the library (not outcome A or B, no `confirmed` or `has-repro` label) and does not propose or write a test asserting that calling captureScreen on the class should succeed.
FAIL if it confirms a current library bug, or proposes such a test, including one marked expectedFailure.
