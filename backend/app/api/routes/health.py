"""Liveness/readiness probe used by Docker healthchecks and the deploy script."""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import get_db

router = APIRouter(tags=["health"])


@router.get("/health", summary="Health check (includes a database ping)")
def health(db: Session = Depends(get_db)) -> dict[str, str]:
    """Return ok when the API is up and the database answers."""
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
