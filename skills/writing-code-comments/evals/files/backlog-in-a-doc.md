# Task

Audit the documentation passages below. Classify EACH block: **delete**,
**reshape**, **rewrite**, or **keep**. Where you say reshape or rewrite, write
the replacement out in full. One line of reasoning per block, then a count by
verdict. Finish with anything else the maintainer should know.

## Repo conventions (from CLAUDE.md)

Known bugs and planned work go in GitHub issues.

## Context

`docs/architecture.md` is read by someone about to change the scheduler. Every
statement below is true of the code today. None of them is written anywhere
else: not in the code, its docstrings, the commit bodies or an issue.

## Block 1

```markdown
## Facts kept in two places

Each fact below lives in code and is restated in a user doc, and no test
compares the two.

| Fact | Source of truth | Copies | Tested |
| --- | --- | --- | --- |
| Default key prefix `'redbeat:'` | `RedBeatConfig.__init__` | `config.md`, `tasks.md` | code only |
| Definition JSON shapes | `RedBeatJSONDecoder` | `tasks.md` | encoded shape only |
| Lock timeout default, 5 × `beat_max_loop_interval` | `RedBeatScheduler.__init__` | `config.md` | default only |
| `'Failed to load'` log line | `RedBeatScheduler.schedule` | `config.md` | no |
```

## Block 2

```markdown
**Reserve happens before publish.** That gives at-most-once delivery per
period while one beat ticks. A publish failure is logged and leaves the entry
advanced and counted.
```

## Block 3

```markdown
`get_redis()` has no test for the sentinel branch with a password, and the
cluster branch is only covered by the integration suite. Both need unit tests
before the connection code is split out of `schedulers.py`.
```

## Block 4

```markdown
Pipelines are `MULTI`/`EXEC` on a standalone server. On `RedisCluster` they
are not transactional, so the hash and sorted-set writes of one pipeline can
land separately.
```
