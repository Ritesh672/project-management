---
name: add-worker-job
description: How to add scheduled or queued background work to the TaskFlow worker. Use whenever a task sends email, calls the model, or runs on a schedule.
---

# Add a worker job

Slow or scheduled work never runs inside an API request. It runs in the `worker` process.

1. **Decide the trigger.** A schedule (daily 9:00 IST, Monday 9:00) → an APScheduler cron job in
   `app/worker/schedule.py`. A user request (an AI plan) → a queue row the API inserts and the worker claims.
2. **Put the logic in a service**, e.g. `app/services/followup.py`. It takes a `Session` and a `Clock`
   and returns what it did (a list of sent items). The scheduler entry only wires it up.
3. **Make it idempotent.** Running the job twice must not repeat side effects. For email, insert a
   `notifications` row with a unique `dedupe_key` first; skip on conflict.
4. **Claim queue rows safely:** `SELECT ... FOR UPDATE SKIP LOCKED LIMIT 1`, set `running`, commit, do the work,
   set `ready`/`failed` with the error text. Never leave a row `running` after an exception.
5. **Test with fakes:** `FrozenClock` for time, `FakeMailer` for email, `FakeModelClient` for the model.
   Test: the happy path, running twice, a failure in the middle, nothing to do.
6. Times in the schedule are in `settings.team_timezone`.
