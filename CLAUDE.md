# Working in this repo

Commit straight to `main` and push. No feature branches, no pull requests:
Marc is the only contributor and the only user, so a PR is overhead with no
reviewer.

The plugin manifests carry no `version` (see README): every push to `main` is
an update. Run `claude plugin validate` on the repo root, and on any
`plugins/<name>` you changed, before pushing.
