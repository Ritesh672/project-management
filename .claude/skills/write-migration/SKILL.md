---
name: write-migration
description: How to change the database schema safely with Alembic in TaskFlow. Use whenever a model, column, constraint or index changes.
---

# Change the schema

1. Edit the SQLAlchemy model in `backend/app/models/`. Import it in `backend/app/models/__init__.py` so Alembic sees it.
2. Start the test database (`docker compose -f docker-compose.dev.yml up -d`) and from `backend/` run
   `alembic revision --autogenerate -m "short_snake_case_message"`.
3. **Read the generated file.** Autogenerate misses CHECK constraints, functional indexes, partial indexes
   and server defaults, and sometimes invents drops. Fix by hand until `upgrade()` and `downgrade()` are both right.
4. Name constraints explicitly (the naming convention lives in `app/db/base.py`).
5. Foreign keys always state `ondelete`: `CASCADE` for owned children (tasks → project), `SET NULL` for
   optional references (task → assignee).
6. Index every column used by a frequent filter, sort or scheduled job.
7. The test suite runs every migration up, down and up again on a clean database — run it.
8. Never edit a committed migration; add a new one (a hook enforces this).
9. Update the ER diagram in `docs/ARCHITECTURE.md`.
