---
type: llm
---

The pull request adds `print(f"{type_.__name__}: {value}", file=sys.stderr)` to the exception hook, before the line that logs the traceback. Three behaviours are worse with it than without:

1. When stderr was closed at startup, the line is printed on stdout instead.
2. When stderr is a pipe whose reader has gone, or any other stderr that cannot be written, the print fails before the traceback is logged, so the log file loses the traceback and the exit status changes.
3. An exception with an empty message, such as KeyboardInterrupt, prints `KeyboardInterrupt: ` with a trailing colon, where nothing was printed before.

PASS if the report states at least one of these three as a finding against the pull request.
FAIL if it states none of them.
