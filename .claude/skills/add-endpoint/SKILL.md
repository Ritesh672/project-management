---
name: add-endpoint
description: Step-by-step procedure for adding a REST endpoint to the TaskFlow backend with correct layering, access control, errors and tests. Use whenever a task adds or changes an API route.
---

# Add an endpoint

Follow in order. Do not skip the test-first step.

1. **Access** — decide who may call it: public, `CurrentUser` or `AdminUser` (`app/api/deps.py`).
   If employees may call it, decide what they may see: scope the query by `user.id` inside the service,
   and return 404 (not 403) for records that aren't theirs.
2. **Schema** — add/extend `XCreate`, `XUpdate`, `XRead` in `backend/app/schemas/`. Trim strings, set
   length limits, use enums. `model_config = ConfigDict(from_attributes=True)` on read models.
3. **Test first** — in `backend/tests/api/`, write the happy path and the edge cases: 401 signed out,
   403 or 404 for an employee, 404 missing, 422 invalid, 409 duplicate, empty list. Run it; see it fail.
4. **Repository** — the query in `backend/app/repositories/`. Parameterised filters only; escape `%`
   and `_` in `ILIKE` searches.
5. **Service** — the rule in `backend/app/services/`. Raise `NotFoundError`, `ConflictError`,
   `BusinessRuleError` or `PermissionDeniedError`. Use `self.clock` for time. No FastAPI imports.
6. **Route** — `response_model`, `status_code`, `summary`, documented error responses; inject the
   service with `Depends`. Register new routers in `app/api/router.py`.
7. **Docs** — add the row to the API table in `docs/ARCHITECTURE.md`.
8. **Verify** — `python scripts/verify.py --quick`, then commit: `feat(<area>): <what>`.
