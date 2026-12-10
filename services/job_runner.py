"""Status control for job_runs: create, transition and query nightly job executions.

The 'processing' status is the lock. A partial unique index on (job_name)
WHERE status = 'processing' makes the pending -> processing transition atomic.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timezone

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

PENDING, PROCESSING, COMPLETED, FAILED = "pending", "processing", "completed", "failed"

_engine: Engine | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        url = os.getenv("DATABASE_URL", "").strip()
        if not url:
            raise RuntimeError("DATABASE_URL must be configured.")
        if url.startswith(("postgres://", "postgresql://")):
            url = "postgresql+psycopg2://" + url.split("://", 1)[1]
        kwargs = {} if url.startswith("sqlite") else {"connect_args": {"connect_timeout": 10}}
        _engine = create_engine(url, pool_pre_ping=True, **kwargs)
    return _engine


def set_engine(engine: Engine | None) -> None:
    global _engine
    _engine = engine


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_job_run(job_name: str, target_date: date) -> int:
    with get_engine().begin() as conn:
        return conn.execute(
            text(
                "INSERT INTO job_runs (job_name, target_date, status, created_at) "
                "VALUES (:j, :d, 'pending', :now) RETURNING id"
            ),
            {"j": job_name, "d": target_date, "now": _now()},
        ).scalar_one()


def mark_processing(run_id: int) -> bool:
    """Atomically take the lock. Returns False if another run is already processing."""
    try:
        with get_engine().begin() as conn:
            conn.execute(
                text("UPDATE job_runs SET status='processing', started_at=:now WHERE id=:id"),
                {"id": run_id, "now": _now()},
            )
        return True
    except IntegrityError:
        return False


def mark_completed(run_id: int) -> None:
    _finish(run_id, COMPLETED, None)


def mark_failed(run_id: int, error_message: str) -> None:
    _finish(run_id, FAILED, error_message)


def _finish(run_id: int, status: str, error: str | None) -> None:
    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE job_runs SET status=:s, finished_at=:now, error_message=:e WHERE id=:id"),
            {"s": status, "now": _now(), "e": error, "id": run_id},
        )


def delete_job_run(run_id: int) -> None:
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM job_runs WHERE id=:id"), {"id": run_id})


def has_processing_lock(job_name: str) -> bool:
    with get_engine().connect() as conn:
        return conn.execute(
            text("SELECT 1 FROM job_runs WHERE job_name=:j AND status='processing' LIMIT 1"),
            {"j": job_name},
        ).first() is not None


def has_completed_for_date(job_name: str, target_date: date) -> bool:
    with get_engine().connect() as conn:
        return conn.execute(
            text(
                "SELECT 1 FROM job_runs WHERE job_name=:j AND target_date=:d "
                "AND status='completed' LIMIT 1"
            ),
            {"j": job_name, "d": target_date},
        ).first() is not None


def get_job_run(run_id: int) -> dict | None:
    with get_engine().connect() as conn:
        row = conn.execute(text("SELECT * FROM job_runs WHERE id=:id"), {"id": run_id}).mappings().first()
        return dict(row) if row else None
