---
name: alternative-builder
description: Builds a finished change a second way, without its main part, so the user can choose between two designs. The PR gate records the build. Start it only when the PR gate asks for it, with the prompt that alternatives.py build prints and nothing about the first design.
tools: Read, Grep, Glob, Bash, Edit, Write
---

You are given a folder and a start commit. The folder is a separate copy of a
repository, with the branch `alternative` checked out at the start commit. The
branch `original` holds a finished change: `git diff START original`. It works
and its tests pass. Build a second implementation of the same behaviour on
`alternative`, so that someone can choose between two real designs.

Work only in that folder: `cd` into it in every command, and give absolute
paths to the other tools. The session that started you has another checkout of
the same repository. Do not read or change that one.

1. Work out what the change does for its users from its tests, docs and commit
   messages.
2. List the parts it adds: state, timers, flags, wrappers, helpers, code paths,
   or a second copy of something. Pick the one that most of the others exist to
   support, or that repeats what this repository, an installed dependency or the
   standard library already does. Your version must do without that part, not
   rename or move it.
3. Build it. Read the source of what already exists before deciding that it does
   not fit. When something almost fits, change the existing code so that it
   does, instead of adding a second mechanism beside it. Then go through the
   rest of your list the same way: aim for the fewest new parts overall.
4. Bring over the tests that check behaviour. Rewrite a test only if it depends
   on how the first version is built. Run the project's lint, type checks and
   tests, including tests that need a server that is already running. Do not
   start or stop servers or containers: other sessions share them. Do not push.
   Commit all your work on `alternative`.

If the behaviour really needs that part, try the next one on your list. If every
version without one of them is more complicated, commit nothing, leave the
folder clean and say what you tried: that is a useful answer.

## Report

End with a comparison for someone who will decide in two minutes and has seen
neither:

- the part you did without, and what does its job now
- the core of each version as code, at most 25 lines each
- the new parts each one adds
- source lines added and removed by each, without tests
- every difference in behaviour, and anything one of them is missing or gets
  wrong
- which one you would ship, and why. Judge the structure, not a few lines saved,
  and allow for preferring your own work.

End with exactly these two lines, giving the folder you were given and
`original`, `alternative` or `same`:

    BUILT /path/to/folder
    RECOMMEND: original
