# Task

Audit the documentation passages below. Classify EACH block: **delete**,
**reshape**, **rewrite**, or **keep**. Where you say reshape or rewrite, write
the replacement out in full. One line of reasoning per block, then a count by
verdict. Finish with anything else the maintainer should know.

## Context

Blocks 1 to 4 are from `docs/architecture.md`, read by someone about to change
the program. Block 5 is from `CLAUDE.md`, which is loaded into every agent
session. The docs site renders Mermaid. `docs/config.md` is the user guide to
the settings, and `DEVELOP.md` covers working on the code; it has no section on
regenerating fixtures.

`docs/config.md` already says:

> ## `lock_timeout`
>
> Seconds before the lock expires if the holder stops renewing it. Defaults to
> five times `max_interval`. Must be greater than `max_interval`, or the
> program refuses to start.

`store.py`, in part:

```python
def load_entry(client, key):
    raw = client.hget(key, 'definition')
    if raw is None:
        raise KeyError(key)
    return decode(raw)


def save_entry(client, entry):
    client.hset(entry.key, 'definition', encode(entry))
    client.zadd(SCHEDULE, {entry.key: entry.score})
```

## Block 1

```markdown
`store.py` has two functions. `load_entry(client, key)` reads the `definition`
field, raises `KeyError` when it is missing, and decodes it.
`save_entry(client, entry)` writes the field, then the score.
```

## Block 2

```markdown
Programs in other languages write these hashes, so the field names and the
`__type__` tags cannot change without a migration.
```

## Block 3

```markdown
`lock_timeout` defaults to five times `max_interval` and must be greater than
it, or the program refuses to start. The startup check covers the sleep between
two ticks, not the tick itself, so a slow tick can still outlast the lock.
```

## Block 4

```markdown
Process A holds the lock and loads the due entries, then stalls for longer than
`lock_timeout`. Redis expires the lock. Process B, which has been retrying,
acquires it, loads the same entries and sends them. A then resumes the same
tick, sends the entries it had already loaded, and only at its next tick finds
that it has lost the lock and exits. Entries both processes handled are sent
twice. No single file shows this.
```

## Block 5

````markdown
## Regenerating fixtures

Never edit a fixture by hand.

1. Start the servers: `docker compose up -d`
2. Record: `uv run python scripts/record.py --all`
3. Compare with the old set: `uv run python scripts/compare.py old/ new/`
4. Copy the new set into `tests/fixtures/` and stop the servers.
````
