# Background execution, offline sync and migrations

Three small modules, all standard library, none touching a device or a
project.

## Choosing how background work runs

`scripts/background.py` `classify_work` takes the lifetime (`screen`,
`app-session`, `survives-exit`), the deadline (`none`, `flexible`, `exact`),
whether the work must be durable, whether the user can see it, the network
need, battery sensitivity, the expected duration and whether the user asked for
an exact time. It returns the choice, the reason, the constraints to set, what
the choice requires, and why each alternative was rejected:

| Choice | When |
|---|---|
| exact alarm | the user asked for an exact time; needs a permission and a fallback if it is denied |
| foreground service | visible, ongoing work that must outlive the screen and is long or not durable; needs a notification and a service type |
| persistent work | the work must finish after the process or device restarts; retry with backoff |
| scoped coroutine | the work ends with its screen or session and loses nothing if cancelled |

The rules are a starting point. A person may overrule them with a recorded
reason. `backoff_schedule` gives the expected capped exponential delays, and
`check_backoff` reports an observed delay list that is missing, not positive,
decreasing, over the cap, flat or much shorter than the base.

## Sync scenarios

`scripts/syncscenarios.py` holds five scenarios for an offline first sync: a
record survives process recreation, a lost acknowledgement creates one remote
record, a repeated record is sent once, nothing is sent offline and nothing is
lost on recovery, and retry delays grow within a cap. They run against a small
client interface, so a consumer can drive its own implementation through an
adapter. A reference client passes all five. Four broken variants (queue lost
on restart, a new id on retry, no backoff, and a service that is not
idempotent) each fail, which shows the scenarios catch broken behavior.

## Migrations

`check_migrations(supported, migrations, latest)` checks that every supported
version reaches the latest through one forward step at a time, with no gap,
no duplicate step, no loop and no migration out of the latest version, and that
a destructive step is approved.

## Status

Fixture tests only (`scripts/test_background.py`). The scenarios run against a
model, not against a real app, a database, a work scheduler or a device. No
process recreation, reboot, permission denial or connectivity change was tried
on Android. There is no command line entry.
