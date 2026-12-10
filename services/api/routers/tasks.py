"""Task status and management endpoints for async Celery tasks."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from accounts import get_current_user
from celery.result import AsyncResult
from schemas import UserResponse

# Add parent directory to sys.path if not already there
parent_dir = str(Path(__file__).resolve().parents[2])
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

# Import Celery app - try both import patterns
try:
    from celery_app import app as celery_app
except ImportError:
    # Fallback for Docker or different deployment scenarios
    try:
        from api.celery_app import app as celery_app
    except ImportError:
        raise ImportError("Could not import celery_app from either 'celery_app' or 'api.celery_app'")

router = APIRouter(prefix="/tasks", tags=["tasks"], dependencies=[Depends(get_current_user)])


class TaskStatus(BaseModel):
    """Task status response model."""

    task_id: str = Field(description="Unique task identifier")
    status: str = Field(
        description="Current task status: pending, started, success, failure, retry"
    )
    result: dict | None = Field(
        default=None,
        description="Task result when status is 'success', otherwise None",
    )
    error: str | None = Field(
        default=None,
        description="Error message if task failed",
    )


@router.get("/{task_id}", response_model=TaskStatus)
async def get_task_status(
    task_id: str,
    _: UserResponse = Depends(get_current_user),
) -> dict:
    """Get the status of an async task.

    Args:
        task_id: The task ID returned when the task was enqueued

    Returns:
        Task status including current state and result if available

    Raises:
        HTTPException: If task_id is not found or is invalid
    """
    try:
        result = AsyncResult(task_id, app=celery_app)
        status = result.status

        response = {
            "task_id": task_id,
            "status": status.lower(),
        }

        # Add result if task succeeded
        if status == "SUCCESS":
            response["result"] = result.result

        # Add error info if task failed
        elif status == "FAILURE":
            response["error"] = str(result.info)

        return response

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Error retrieving task status: {str(exc)}",
        ) from exc
