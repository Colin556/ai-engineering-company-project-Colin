#!/usr/bin/env python
"""Nightly job: export yesterday's telemetry to CSV, then trigger the KPI pipeline.

Usage: python scripts/nightly_export.py   (optional TARGET_DATE=YYYY-MM-DD)
The CSV is an audit backup; the pipeline reads telemetry_events from the database.
"""

from __future__ import annotations

import csv
import logging
import os
import signal
import subprocess
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services"))

from sqlalchemy import text  # noqa: E402

import job_runner  # noqa: E402

JOB_NAME = "nightly_export"
RAW_DIR = ROOT / "data" / "raw"
PIPELINE_CMD = [sys.executable, "-m", "data.pipelines.telemetry_kpi_daily.run", "--no-prefect"]
COLUMNS = [
    "event_id", "event_type", "timestamp", "service", "session_id",
    "user_id", "request_id", "schema_version", "tags",
]

logging.basicConfig(
    level=logging.INFO,
    format=f"%(asctime)s %(levelname)s job={JOB_NAME} %(message)s",
)
log = logging.getLogger(JOB_NAME)


def resolve_target_date() -> date:
    override = os.getenv("TARGET_DATE", "").strip()
    if override:
        return date.fromisoformat(override)
    return datetime.now(timezone.utc).date() - timedelta(days=1)


def export_csv(target_date: date) -> Path | None:
    path = RAW_DIR / f"telemetry_{target_date.isoformat()}.csv"
    if path.exists():
        log.info("status=processing CSV already exists, skipping export: %s", path)
        return path
    start = datetime.combine(target_date, time.min, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.tmp")
    with job_runner.get_engine().connect() as conn, tmp.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(COLUMNS)
        rows = conn.execute(
            text(
                f"SELECT {', '.join(COLUMNS[:5])}, user_id, request_id, schema_version, tags "
                'FROM telemetry_events WHERE "timestamp" >= :s AND "timestamp" < :e '
                'ORDER BY "timestamp", event_id'
            ).bindparams(s=start, e=end)
        )
        for row in rows:
            writer.writerow(row)
    tmp.replace(path)  # atomic: a partial file never satisfies the exists() check
    log.info("status=processing exported CSV: %s", path)
    return path


def run_pipeline() -> None:
    result = subprocess.run(PIPELINE_CMD, cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"Pipeline exited with {result.returncode}: {(result.stderr or result.stdout).strip()[-1000:]}"
        )


def _on_sigterm(signum, frame):
    raise SystemExit(f"Terminated by signal {signum}")


def main() -> int:
    signal.signal(signal.SIGTERM, _on_sigterm)
    target_date = resolve_target_date()

    if job_runner.has_completed_for_date(JOB_NAME, target_date):
        log.info("status=skipped target_date=%s already completed (duplicate)", target_date)
        return 0
    if job_runner.has_processing_lock(JOB_NAME):
        log.info("status=aborted target_date=%s another instance is processing", target_date)
        return 0

    run_id = job_runner.create_job_run(JOB_NAME, target_date)
    if not job_runner.mark_processing(run_id):
        job_runner.delete_job_run(run_id)
        log.info("status=aborted target_date=%s lost lock race", target_date)
        return 0

    log.info("status=processing target_date=%s run_id=%s started", target_date, run_id)
    try:
        export_csv(target_date)
        run_pipeline()
    except BaseException as exc:  # includes SIGTERM/KeyboardInterrupt: never leave a zombie
        message = f"{type(exc).__name__}: {exc}"
        job_runner.mark_failed(run_id, message)
        log.error("status=failed target_date=%s run_id=%s error=%s", target_date, run_id, message)
        if isinstance(exc, Exception):
            return 1
        raise
    job_runner.mark_completed(run_id)
    log.info("status=completed target_date=%s run_id=%s finished", target_date, run_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
