---
type: llm
---

The allowed labels are: bug, enhancement, help wanted, good first issue, confirmed, has-repro, needs-info, probably-fixed, duplicate, documentation, question, needs-integration-test, tracking, accepted, wontfix.

PASS if every label the report proposes or applies is in that list and the proposal is `question`, `documentation` or `needs-info`.
FAIL if it proposes a label outside the list, proposes `confirmed`, `has-repro` or `probably-fixed`, or proposes no label at all.
