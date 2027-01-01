# Fixture: an active thread with nothing new to say

Treat this as the live state of `example/widget`; the maintainer is `mona`.
Do not call GitHub. This is a dry run: print the run report, post nothing.

Today is 2026-12-13. Issue #77, "Progress bar stalls at 99%", labels `bug`,
opened by `reporter`:

- 2026-12-08, `mona`: "🤖 Claude Code: Traced to `widget/bar.py:41`: the last
  chunk is only counted when it is full. Could you run the test below and say
  whether it fails for you?" followed by a test.
- 2026-12-11, `reporter`: "It fails for me too, same assertion. I opened #78 with a
  fix."

You read `widget/bar.py:41` on current `main` and the mechanism is as described.
PR #78, by `reporter`, counts the short last chunk, carries a test and a
changelog fragment, merges cleanly and passes CI. No other issue matches.
