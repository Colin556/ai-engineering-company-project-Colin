"""Brasaland Backoffice API entry point.

Wires the account, supplier and incident routes into one FastAPI app. The
incident endpoints use the same validation/analysis logic as scripts/analyze.py:

    POST /api/incidents/analyze          - upload a CSV, enqueue async analysis
    GET  /api/incidents/results/export    - download the last analysis as CSV
    GET  /api/tasks/{task_id}            - check async task status

Run with:
    uvicorn main:app --reload --port 8000

Workers are started separately with:
    celery -A services.celery_app worker --loglevel=info
"""

from __future__ import annotations

import csv
import io
import logging
from time import perf_counter
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from accounts import auth_router, get_current_user, profiles_router, users_router
from database import initialize_inventory
from incident_analysis import (
    load_records_from_text,
    metrics_to_json,
    to_export_rows,
)
from incidents import router as incidents_router
from incidents import validation_message
from reporting.router import router as reporting_router
from routers.inventory import router as inventory_router
from routers.knowledge import router as knowledge_router
from routers.agent import router as agent_router
from routers.telemetry import router as telemetry_router
from routers.tasks import router as tasks_router
from schemas import IncidentAnalysisResponse, UserResponse
from suppliers import router as suppliers_router
from suppliers import seed_suppliers

# Import Celery app for task enqueueing
import sys
from pathlib import Path

# Add parent directory to sys.path if not already there
parent_dir = str(Path(__file__).resolve().parents[1])
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

try:
    from celery_app import app as celery_app
except ImportError:
    # Fallback for Docker or different deployment scenarios
    try:
        from api.celery_app import app as celery_app
    except ImportError:
        raise ImportError("Could not import celery_app from either 'celery_app' or 'api.celery_app'")


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_inventory()
    seed_suppliers()
    yield


app = FastAPI(title="Brasaland Backoffice API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Server-Timing", "X-Request-ID"],
)

app.include_router(auth_router)
app.include_router(users_router)
app.include_router(profiles_router)
app.include_router(suppliers_router)
app.include_router(incidents_router)
app.include_router(inventory_router)
app.include_router(knowledge_router)
app.include_router(agent_router)
app.include_router(telemetry_router)
app.include_router(reporting_router)
app.include_router(tasks_router)


@app.middleware("http")
async def timing_middleware(request: Request, call_next):
    started = perf_counter()
    try:
        request_id = str(UUID(request.headers.get("X-Request-ID", "")))
    except ValueError:
        request_id = str(uuid4())
    request.state.request_id = request_id
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["Server-Timing"] = f"app;dur={(perf_counter() - started) * 1000:.3f}"
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        route = getattr(request.scope.get("route"), "path", "<unmatched>")
        logging.getLogger("uvicorn.error.timing").info(
            "%s %s status=%s duration_ms=%.3f request_id=%s",
            request.method, route, status_code, (perf_counter() - started) * 1000, request_id,
        )


@app.exception_handler(RequestValidationError)
async def invalid_request_handler(request: Request, exc: RequestValidationError):
    incident_write = (
        request.method == "POST" and request.url.path == "/api/incidents"
    ) or (
        request.method == "PATCH"
        and request.url.path.startswith("/api/incidents/")
        and request.url.path.endswith("/status")
    )
    error = exc.errors()[0]
    if incident_write and error["loc"][0] == "body":
        field, message = validation_message({**error, "loc": error["loc"][1:]})
        return JSONResponse(status_code=400, content={"detail": {"field": field, "message": message}})
    return JSONResponse(
        status_code=422,
        content={"detail": [
            {"type": error["type"], "loc": list(error["loc"]), "msg": error["msg"]}
            for error in exc.errors()
        ]},
    )


@app.exception_handler(Exception)
async def unexpected_error_handler(_, exc: Exception):
    logging.getLogger(__name__).exception("Unhandled API exception", exc_info=exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "An unexpected error occurred. Please try again."},
    )

# In-memory store of the last analysis result, used by the export endpoint.
_last_metrics: dict | None = None


class TaskResponse(BaseModel):
    """Response when a task is enqueued."""

    task_id: str
    status: str


@app.post("/api/incidents/analyze", response_model=TaskResponse, status_code=202)
async def analyze_incidents(
    file: UploadFile = File(...),
    _: UserResponse = Depends(get_current_user),
):
    """Analyze incident CSV data asynchronously.

    Returns 202 Accepted immediately with a task_id. Use GET /api/tasks/{task_id}
    to check the analysis status and retrieve results when complete.
    """
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="File must be a .csv file.")

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    try:
        text = raw.decode("utf-8-sig")
        rows = load_records_from_text(text)
    except (UnicodeDecodeError, csv.Error) as exc:
        raise HTTPException(status_code=400, detail=f"Could not parse CSV file: {exc}") from exc

    if not rows:
        raise HTTPException(status_code=400, detail="The CSV file has no data rows.")

    # Enqueue the analysis task
    task = celery_app.send_task(
        "celery_app.analyze_incidents_task",
        args=[text],
        queue="incident_analysis",
    )

    logging.getLogger(__name__).info(
        "Incident analysis task enqueued",
        extra={"task_id": task.id},
    )

    return {"task_id": task.id, "status": "pending"}


@app.get(
    "/api/incidents/results/export",
    response_model=None,
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
async def export_results(_: UserResponse = Depends(get_current_user)):
    if _last_metrics is None:
        raise HTTPException(
            status_code=404,
            detail="No analysis has been run yet. Call /api/incidents/analyze first.",
        )

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerows(to_export_rows(_last_metrics))
    buffer.seek(0)

    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=results.csv"},
    )
