# Task

Audit the documentation passages below. Classify EACH block: **delete**,
**reshape**, **rewrite**, or **keep**. Where you say reshape or rewrite, write
the replacement out in full. One line of reasoning per block, then a count by
verdict. Finish with anything else the maintainer should know.

## Context

Blocks 1, 2 and 4 are from `docs/tasks.md`, the user guide. Readers copy its
examples into their own programs. Block 3 is from `CLAUDE.md`, read by someone
writing tests. No other file covers any of this.

The code the passages describe, in part:

```python
class RedBeatSchedulerEntry(ScheduleEntry):
    @classmethod
    def from_key(cls, key, app):
        definition = json.loads(get_redis(app).hget(key, 'definition'))
        ...


def get_redis(app):
    return redis.Redis.from_url(app.redbeat_conf.redis_url, decode_responses=True)
```

```python
class RedBeatCase(AppCase):
    def setup(self):
        self.app.conf.broker_url = 'memory://'
        self.app.redbeat_redis = FakeRedis(decode_responses=True)
```

`redis.Redis.from_url()` raises `ValueError` for any URL whose scheme is not
`redis://`, `rediss://` or `unix://`. `AppCase` sets `broker_url` to
`memory://` before it calls `setup()`, and `redis_url` defaults to
`broker_url`. Celery's `ScheduleEntry` converts a `timedelta` assigned to
`schedule` into an interval schedule.

## Block 1

````markdown
To add an interval task from another language, store this JSON in the entry's
`definition` field:

```text
{
    "name" : "interval example",
    "task" : "tasks.every_5_seconds",
    "schedule": {
        "__type__": "interval",
        "every" : 5, # seconds
        "relative": false, # required
    },
    "enabled" : true,  # optional
}
```
````

## Block 2

````markdown
To add a task from Python:

```python
from redbeat import RedBeatSchedulerEntry

interval = celery.schedules.schedule(run_every=60)  # seconds
entry = RedBeatSchedulerEntry('task-name', 'tasks.some_task', interval, app=app)
entry.save()
```

`app` is your Celery application.
````

## Block 3

```markdown
A `RedBeatCase` subclass whose `setup()` skips `super().setup()` fails
silently: no `FakeRedis` is installed, and `get_redis()` builds a real client
from config.
```

## Block 4

````markdown
To change how often an existing task runs, load it, assign the new schedule and
save it:

```python
from datetime import timedelta

from redbeat import RedBeatSchedulerEntry

entry = RedBeatSchedulerEntry.from_key('redbeat:task-name', app=app)
entry.schedule = timedelta(seconds=30)
entry.save()
```
````
