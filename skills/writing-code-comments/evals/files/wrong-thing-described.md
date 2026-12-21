# Task

Audit the documentation passages below. Classify EACH block: **delete**,
**reshape**, **rewrite**, or **keep**. Where you say reshape or rewrite, write
the replacement out in full. One line of reasoning per block, then a count by
verdict. Finish with anything else the maintainer should know.

## Context

`DEVELOP.md` is read by someone working on the code. The project moved to uv
last year: the `Makefile` and both CI workflows run everything through `uv`,
and uv installs the Python version it needs. `.mise.toml` holds one line,
`python = "3.13"`. Nothing else in the repository reads it.

The `Makefile`, in part:

```make
integration-up:
	docker run -d --name it-redis -p 6399:6379 redis:7

integration:
	REDBEAT_TEST_REDIS_URL=redis://localhost:6399/0 \
		uv run python -m unittest discover -s tests/integration -t .

integration-down:
	docker rm -f it-redis

changes-preview:
	@$(ASSEMBLE_CHANGES) | awk 'NR > 2 && /^[0-9]/ { exit } { print }'

release-check:
	test "$$(git branch --show-current)" = main
	git diff --quiet

release: release-check test
	$(ASSEMBLE_CHANGES) > CHANGES.new && mv CHANGES.new CHANGES.txt
	uv version --bump stable
	git commit -am "Release $$(uv version --short)"
	git tag "$$(uv version --short)" && git push --follow-tags

bump-version:
	uv version --bump $(BUMP) --bump dev
	git commit -am "Start $$(uv version --short)" && git push
```

A version tag is what publishes to PyPI. Most releases are patch releases,
which need no `bump-version`.

## Block 1

````markdown
## Integration tests

```console
make integration-up
make integration
make integration-down
```
````

## Block 2

````markdown
## Environment

mise pins the Python version (see `.mise.toml`). Install mise, then:

```console
mise install
eval "$(mise activate zsh)"
```
````

## Block 3

````markdown
To see the `CHANGES.txt` section the next release will write:

```console
make changes-preview
```
````

## Block 4

````markdown
A minor or major version is the maintainer's decision. Bump first, then
release:

```console
make bump-version BUMP=minor
make release
```
````
