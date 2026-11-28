from __future__ import annotations

import sqlite3
from datetime import UTC, date, datetime
from urllib.parse import parse_qs, unquote, urlsplit
import uuid
import json
import re

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import ValidationError

from app.daily_brief.models import TaskDetailItem, TaskDetailResponse
from app.domain.issues import IssueProvenance, issue_link_is_safe
from app.domain.task_workspace import TaskWorkspace, WorkWindow
from app.api.local_security import (
    csrf_valid, error_response, host_is_canonical, issue_browser_session,
    origin_is_canonical, set_session_cookie, wrong_host_response, safe_headers,
)
from fastapi.responses import JSONResponse
from app.persistence.sqlite import SQLiteStore
from app.security.google_accounts import AuthorizationFailure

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

@router.get("", response_model=TaskWorkspace)
def task_workspace(request: Request, response: Response) -> TaskWorkspace | Response:
    if not host_is_canonical(request):
        return wrong_host_response(request)
    origin = request.headers.get("origin")
    if origin is not None and origin != request.app.state.config.public_origin:
        return JSONResponse({"error": "origin_rejected"}, status_code=403, headers=safe_headers())
    if request.headers.get("x-cos-request") != "tasks":
        return JSONResponse({"error": "tasks_request_header_required"}, status_code=403, headers=safe_headers())
    try:
        result = request.app.state.store.read_task_workspace(
            datetime.now(UTC), request.app.state.config.timezone,
            issues_enabled=request.app.state.config.tasks_workspace_issues_enabled,
        )
    except (sqlite3.Error, OSError, ValueError, ValidationError):
        raise HTTPException(
            status_code=503, detail="Task storage is temporarily unavailable", headers=safe_headers()
        ) from None
    response.headers.update(safe_headers())
    return result

def _planning_guard(request: Request, *, mutation: bool = False) -> Response | None:
    if not host_is_canonical(request):
        return wrong_host_response(request)
    origin = request.headers.get("origin")
    if (mutation and not origin_is_canonical(request)) or (origin is not None and not origin_is_canonical(request)):
        return error_response("origin_rejected", 403)
    if request.headers.get("x-cos-request") != "tasks":
        return error_response("tasks_request_header_required", 403)
    if mutation and not csrf_valid(request, request.headers.get("x-csrf-token", "")):
        return error_response("csrf_rejected", 403)
    return None


@router.get("/planning-session")
def planning_session(request: Request):
    error = _planning_guard(request)
    if error is not None:
        return error
    try:
        session_id, token, _ = issue_browser_session(request)
    except AuthorizationFailure:
        return error_response("session_unavailable", 503)
    response = JSONResponse({"csrf_token": token}, headers=safe_headers())
    set_session_cookie(response, request, session_id)
    return response


@router.put("/{task_id}/work-window")
@router.delete("/{task_id}/work-window")
async def update_work_window(task_id: str, request: Request):
    error = _planning_guard(request, mutation=True)
    if error is not None:
        return error
    try:
        if str(uuid.UUID(task_id)) != task_id:
            raise ValueError
    except ValueError:
        return error_response("task_not_found", 404)
    window = None
    if request.method == "PUT":
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 1024:
                return error_response("invalid_window", 400)
        try:
            data = json.loads(body)
            if not isinstance(data, dict) or set(data) != {"start_date", "end_date"}:
                raise ValueError
            values = [data["start_date"], data["end_date"]]
            if any(not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) for value in values):
                raise ValueError
            start, end = (date.fromisoformat(value) for value in values)
            if end < start:
                raise ValueError
            window = WorkWindow(start_date=start, end_date=end)
        except (ValueError, TypeError, UnicodeDecodeError):
            return error_response("invalid_window", 400)
    try:
        request.app.state.store.write_task_work_window(
            task_id, window, issues_enabled=request.app.state.config.tasks_workspace_issues_enabled
        )
    except LookupError:
        return error_response("task_not_found", 404)
    except PermissionError:
        return error_response("task_terminal", 409)
    except (sqlite3.Error, OSError, ValueError, ValidationError):
        return error_response("task_storage_unavailable", 503)
    return JSONResponse({"work_window": window.model_dump(mode="json") if window else None}, headers=safe_headers())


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
        deadline_source_timezone=result.task.deadline_source_timezone,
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
        reminders_list_name=result.reminders_list_name,
    )
