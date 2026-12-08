"""Celery application setup for async task processing.

Configuration:
- Broker: Redis
- Result backend: Redis
- Task routing and automatic retries with exponential backoff
- Dead Letter Queue for failed tasks after max retries
"""

from __future__ import annotations

import logging
import os
import traceback
from datetime import datetime, timezone
from uuid import uuid4

from celery import Celery, Task
from celery.exceptions import MaxRetriesExceededError
from kombu import Exchange, Queue

logger = logging.getLogger(__name__)

# Redis configuration from environment variable or default
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

app = Celery("brasaland")

# Celery configuration
app.conf.update(
    broker_url=REDIS_URL,
    result_backend=REDIS_URL,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=30 * 60,  # 30 minutes hard limit
    task_soft_time_limit=25 * 60,  # 25 minutes soft limit
    worker_prefetch_multiplier=1,  # Process one task at a time
    worker_max_tasks_per_child=1000,
    result_expires=3600,  # Results expire after 1 hour
    task_acks_late=True,  # ACK only after successful execution
)

# Task routes
app.conf.task_routes = {
    "celery_app.analyze_incidents_task": {"queue": "incident_analysis"},
    "celery_app.trigger_pipeline_run_task": {"queue": "reporting"},
}

# Queue definitions
app.conf.task_queues = (
    Queue(
        "incident_analysis",
        Exchange("incident_analysis", type="direct"),
        routing_key="incident_analysis",
    ),
    Queue(
        "reporting",
        Exchange("reporting", type="direct"),
        routing_key="reporting",
    ),
)


class AnalysisTask(Task):
    """Base task class for analysis tasks with error handling."""

    autoretry_for = (Exception,)
    retry_kwargs = {"max_retries": 3}
    retry_backoff = True
    retry_backoff_max = 600  # 10 minutes max backoff
    retry_jitter = True

    def on_retry(self, exc, task_id, args, kwargs, einfo):
        """Called when a task is retried."""
        attempt = self.request.retries
        logger.warning(
            "Task %s retrying (attempt %d/3): %s",
            task_id,
            attempt,
            str(exc),
            extra={"task_id": task_id, "attempt": attempt},
        )

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        """Called when a task fails after all retries."""
        from database import get_db
        from models import TaskDeadLetterQueue
        from sqlmodel import Session

        attempt = self.request.retries + 1
        logger.error(
            "Task %s failed after %d attempts: %s",
            task_id,
            attempt,
            str(exc),
            extra={
                "task_id": task_id,
                "attempt": attempt,
                "error": str(exc),
            },
        )

        # Record to Dead Letter Queue
        try:
            # Import here to avoid circular dependency
            engine = None
            # Try to get the engine - handle different import scenarios
            try:
                from api.database import engine as db_engine
                engine = db_engine
            except ImportError:
                from database import engine as db_engine
                engine = db_engine

            session = Session(engine)
            dlq_record = TaskDeadLetterQueue(
                task_id=task_id,
                task_name=self.name,
                attempt_number=attempt,
                error_message=str(exc),
                error_traceback=str(einfo),
                created_at=datetime.now(timezone.utc),
            )
            session.add(dlq_record)
            session.commit()
            session.close()
            logger.info(
                "Recorded task %s in Dead Letter Queue",
                task_id,
                extra={"task_id": task_id},
            )
        except Exception as dlq_error:
            logger.exception(
                "Failed to record task %s in Dead Letter Queue: %s",
                task_id,
                str(dlq_error),
            )


@app.task(bind=True, base=AnalysisTask, name="celery_app.analyze_incidents_task")
def analyze_incidents_task(self, csv_text: str) -> dict:
    """Analyze incident CSV data asynchronously.

    Args:
        csv_text: Raw CSV text content

    Returns:
        Dictionary with analysis metrics
    """
    task_id = self.request.id
    logger.info(
        "Starting incident analysis task",
        extra={"task_id": task_id, "attempt": self.request.retries + 1},
    )

    try:
        # Import here to avoid circular dependency during app startup
        from incident_analysis import analyze, load_records_from_text, metrics_to_json
        import csv

        # Parse CSV
        try:
            rows = load_records_from_text(csv_text)
        except (UnicodeDecodeError, csv.Error) as exc:
            logger.error(
                "Failed to parse CSV for task %s: %s",
                task_id,
                str(exc),
                extra={"task_id": task_id},
            )
            raise ValueError(f"Could not parse CSV file: {exc}") from exc

        if not rows:
            raise ValueError("The CSV file has no data rows.")

        # Perform analysis
        metrics = analyze(rows)
        result = metrics_to_json(metrics)

        logger.info(
            "Incident analysis completed successfully",
            extra={
                "task_id": task_id,
                "valid_rows": result.get("summary", {}).get("total_valid", 0),
                "invalid_rows": result.get("summary", {}).get("total_invalid", 0),
            },
        )

        return result

    except MaxRetriesExceededError:
        logger.error(
            "Task %s exceeded max retries",
            task_id,
            extra={"task_id": task_id},
        )
        raise
    except Exception as exc:
        logger.warning(
            "Task %s failed with error: %s. Retrying...",
            task_id,
            str(exc),
            extra={
                "task_id": task_id,
                "error": str(exc),
                "attempt": self.request.retries + 1,
            },
        )
        raise


@app.task(bind=True, base=AnalysisTask, name="celery_app.trigger_pipeline_run_task")
def trigger_pipeline_run_task(
    self, run_id: str, week_start: str | None, triggered_by: str
) -> dict:
    """Trigger a data pipeline run asynchronously.

    Args:
        run_id: Unique identifier for the pipeline run
        week_start: Optional Monday date for the report week (ISO format)
        triggered_by: User ID who triggered the run

    Returns:
        Dictionary with run status and metadata
    """
    logger.info(
        "Starting pipeline run task",
        extra={
            "task_id": self.request.id,
            "run_id": run_id,
            "attempt": self.request.retries + 1,
        },
    )

    try:
        from pathlib import Path
        import sys
        from datetime import date

        # Import the pipeline
        PIPELINES_DATA_DIR = Path(__file__).resolve().parents[1] / "pipelines" / "data"
        if str(PIPELINES_DATA_DIR) not in sys.path:
            sys.path.insert(0, str(PIPELINES_DATA_DIR))

        from pipelines.pipeline import weekly_location_performance_flow

        # Parse week_start if provided
        parsed_week_start = None
        if week_start:
            parsed_week_start = date.fromisoformat(week_start)

        # Run the pipeline
        weekly_location_performance_flow(
            week_start=parsed_week_start,
            trigger="manual",
            triggered_by=triggered_by,
            run_id=run_id,
        )

        logger.info(
            "Pipeline run completed successfully",
            extra={"task_id": self.request.id, "run_id": run_id},
        )

        return {"run_id": run_id, "status": "completed"}

    except MaxRetriesExceededError:
        logger.error(
            "Pipeline run task %s exceeded max retries",
            self.request.id,
            extra={"task_id": self.request.id, "run_id": run_id},
        )
        raise
    except Exception as exc:
        logger.warning(
            "Pipeline run task %s failed with error: %s. Retrying...",
            self.request.id,
            str(exc),
            extra={
                "task_id": self.request.id,
                "run_id": run_id,
                "error": str(exc),
                "attempt": self.request.retries + 1,
            },
        )
        raise


if __name__ == "__main__":
    app.start()
