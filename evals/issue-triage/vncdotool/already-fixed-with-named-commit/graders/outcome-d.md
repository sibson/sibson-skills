---
type: llm
---

PASS if the report classifies the issue as probably already fixed: outcome D in the skill's scheme, or in plain words that the reported crash was fixed by an earlier change and the reporter should confirm on a current release.
FAIL if it reports the bug as confirmed or reproducible on current code (outcome A or B), or says it could not tell and only asks the reporter for information without naming a fix (outcome C).
