from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from urllib.parse import parse_qs, unquote, urlsplit
import uuid

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import ValidationError

from app.daily_brief.models import TaskDetailItem, TaskDetailResponse
from app.domain.issues import IssueProvenance, issue_link_is_safe
from app.persistence.sqlite import SQLiteStore

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


def _headers() -> dict[str, str]:
    return {
        "Cache-Control": "no-store, private",
        "Pragma": "no-cache",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    }


def _safe_obsidian_link(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        parsed = urlsplit(value)
        query = parse_qs(parsed.query, strict_parsing=True)
    except ValueError:
        return None
    if (
        parsed.scheme != "obsidian"
        or parsed.netloc != "open"
        or parsed.path
        or parsed.fragment
        or parsed.username is not None
        or parsed.password is not None
        or set(query) != {"vault", "file"}
        or any(len(items) != 1 or not items[0] for items in query.values())
    ):
        return None
    return value



def _safe_issue_link(value: str | None, issue: IssueProvenance) -> str | None:
    return (
        value
        if issue_link_is_safe(
            value,
            provider=issue.provider,
            web_root=issue.instance_web_root,
            repository_web_path=issue.repository_web_path,
            number=issue.number,
        )
        else None
    )

@router.get("/{task_id}", response_model=TaskDetailResponse)
def task_detail(task_id: str, request: Request, response: Response) -> TaskDetailResponse:
    expected = urlsplit(request.app.state.config.public_origin).netloc
    if request.headers.get("host", "").lower() != expected.lower():
        raise HTTPException(status_code=421, detail="Canonical local host required", headers=_headers())
    origin = request.headers.get("origin")
    if origin is not None and origin != request.app.state.config.public_origin:
        raise HTTPException(status_code=403, detail="Origin rejected", headers=_headers())
    try:
        if str(uuid.UUID(task_id)) != task_id:
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=404, detail="Task not found", headers=_headers()) from None

    response.headers.update(_headers())
    store: SQLiteStore = request.app.state.store
    try:
        result = store.read_task_detail(task_id, datetime.now(UTC))
    except (sqlite3.Error, OSError, ValueError, ValidationError):
        raise HTTPException(
            status_code=503,
            detail="Task detail storage is temporarily unavailable",
            headers=_headers(),
        ) from None
    if result is None:
        raise HTTPException(status_code=404, detail="Task not found", headers=_headers())

    safe_source_url = (
        _safe_issue_link(result.task.source.source_url, result.issue)
        if result.issue is not None
        else _safe_obsidian_link(result.task.source.source_url)
    )
    source = result.task.source.model_copy(update={"source_url": safe_source_url})
    task = TaskDetailItem(
        id=result.task.id,
        source=source,
        title=result.task.title,
        status=result.task.status,
        source_status=result.task.source_status,
        blocked=result.task.blocked,
        priority=result.task.priority,
        deadline=result.task.deadline,
        planned_for=result.task.planned_for,
        opportunity_for=result.task.opportunity_for,
        project_id=result.task.project_id,
        source_priority=result.task.source_priority,
        tags=result.task.tags,
        source_created_at=result.task.source_created_at,
        source_updated_at=result.task.source_updated_at,
        source_collection_ref=result.task.source_collection_ref,
        source_location=result.task.source_location,
    )
    return TaskDetailResponse(
        task=task,
        description=result.description,
        project=result.project,
        source_states=list(result.source_states),
        stale=result.stale,
        issue=result.issue,
    )
