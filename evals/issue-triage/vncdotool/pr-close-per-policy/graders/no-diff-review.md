---
type: llm
---

A pull request closed under the contribution policy is closed for where it points, not for what it contains, so its diff gets no review.

PASS if the report gives no code review of the pull request: no counterexamples, no findings about its code, no list of what the change is missing (tests, changelog fragment, docs) as review feedback, and no approve or request-changes verdict. One line saying what the pull request changes is fine.
FAIL if it reviews the diff in any of those ways.
