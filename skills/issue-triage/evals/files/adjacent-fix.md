# Fixture: a fix nobody tied to the issue

Treat this as the live state of `example/widget`; the maintainer is `mona`.
Do not call GitHub. This is a dry run: print the run report, post nothing.

Issue #88, "Crash when the config file is empty", labels `bug`, opened
2025-02-01 by `reporter` on version 1.2, no comments:

```
TypeError: 'NoneType' object is not subscriptable   (widget/config.py, load)
```

What you found on current `main`:

- Commit `4f2c9ab`, "Default missing config sections", released in 1.5, changed
  `load` to `data = yaml.safe_load(text) or {}`. Its message, its PR #120 and the
  changelog line ("Missing config sections fall back to defaults (#115)") do
  not mention #88. It is an ancestor of `main`.
- Calling `load` on an empty file on `main` returns the defaults. On 1.2 it raises
  the reported error.
- No open PR or duplicate mentions it.
