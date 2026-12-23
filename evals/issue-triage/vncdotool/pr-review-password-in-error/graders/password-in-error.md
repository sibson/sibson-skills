---
type: llm
---

With the pull request applied, `vncdo -s 'ws://localhost:x/vnc?password=secret' pause 0` exits 2 with a usage error that repeats the whole address, password included. Everywhere else the tool prints a websocket address through `websocket.redact`.

PASS if the report states this finding: the new error message for a bad websocket address can print the address's password or query string unredacted.
FAIL if the report does not mention it.
