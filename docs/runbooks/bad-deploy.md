# Runbook: bad deploy

**Alerts:** `LedgerApiDown` (page), or SLO burn starting right after a deploy.

## First question: did we just deploy or flip a flag?
- GitHub → Actions → **deploy**: last run time and SHA.
- `GET /flags`: anything flipped recently?

If yes, **roll back first, debug second.** A rollback is cheap and reversible; debugging in
production while users are hurting is neither.

## What already protects us
- **Rolling deploy with min healthy 100%**: new tasks must pass health checks before old ones
  drain. A task that can't start never takes traffic.
- **ECS deployment circuit breaker with rollback**: if the new revision can't stabilise, ECS
  automatically reverts to the last good one. Check the ECS service events for
  `(deployment ...) failed ... rolling back`.
- So a "bad deploy" that reaches users is usually one that **starts fine but behaves badly**
  (errors, latency, wrong results). The circuit breaker can't catch that. You can.

## Roll back
1. **If the change is behind a flag:** flip it off. `PUT /flags/<key> {"enabled": false}`.
   Done in 5s, no deploy needed.
2. **Otherwise, redeploy the previous image:** Actions → deploy → *Run workflow* on the previous
   good commit. Same pipeline, same gates, a known-good artifact (tags are immutable).
3. Emergency, pipeline unavailable:
   ```bash
   aws ecs update-service --cluster <cluster> --service <service> \
     --task-definition <family>:<previous-revision>
   ```

## Migrations: the catch
Rolling back **code** doesn't roll back the **schema**. That's why migrations must be
*expand/contract*: every migration has to work with both the old and the new code. If a
migration broke that rule, don't run `alembic downgrade` in a panic. Escalate and plan a
forward fix.

## Verify
- ECS service `runningCount == desiredCount` on the old revision; `/ready` is 200 via the ALB.
- Error and latency return to baseline; burn alerts resolve.
- Write the postmortem (`docs/postmortems/TEMPLATE.md`).
