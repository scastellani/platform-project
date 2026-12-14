# Postmortem: <title>

> Blameless: we describe what the *system* allowed to happen, not who made a mistake. If a
> person could make this error, the system made it possible; fix the system.

| | |
|---|---|
| Date | YYYY-MM-DD |
| Severity | sev1 / sev2 |
| Duration | detected HH:MM → mitigated HH:MM → resolved HH:MM (UTC) |
| Author(s) | |
| Status | draft / reviewed |

## Summary
Two or three sentences a CEO could read: what broke, who was affected, for how long, and the fix.

## Impact
- Users/requests affected (numbers from metrics, not guesses):
- Error budget consumed:
- Money moved incorrectly? (For the ledger this is the first question. Show the ledger check query.)

## Timeline (UTC)
| Time | Event |
|---|---|
| | First alert fired (which one?) |
| | Responder acknowledged |
| | Mitigation applied (which runbook step?) |
| | Recovery confirmed (how?) |

## Root cause
The technical chain of events. Ask "why" until you reach something you can change.

## Detection
How did we find out? Alert, customer, or luck? How long between impact starting and the
first alert? Should an alert have fired sooner?

## What went well / what was hard
- Did the runbook work as written? Where did it mislead or fall short?

## Action items
| Action | Type (prevent / detect / mitigate) | Owner | Due | Ticket |
|---|---|---|---|---|
| | | | | |

Every action item has an owner and a date, or it's a wish, not an action item.
