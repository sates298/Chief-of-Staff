from __future__ import annotations

import sqlite3
from pydantic import ValidationError

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from app.api.local_security import (
    account_service,
    host_is_canonical,
    issue_browser_session,
    safe_headers,
    set_session_cookie,
    wrong_host_response,
)
from app.daily_brief.models import DailyBrief
from app.daily_brief.service import compose_daily_brief
router = APIRouter(prefix="/api")


@router.get("/daily-brief", response_model=DailyBrief)
def daily_brief(request: Request, response: Response) -> DailyBrief | Response:
    if not host_is_canonical(request):
        return wrong_host_response(request)
    if request.headers.get("x-cos-request") != "daily-brief":
        return JSONResponse(
            {"error": "daily_brief_request_header_required"},
            status_code=403,
            headers=safe_headers(),
        )
    try:
        session_id, _, _ = issue_browser_session(request)
        result = compose_daily_brief(request.app.state.config, request.app.state.store)
        for key, value in safe_headers().items():
            response.headers[key] = value
        set_session_cookie(response, request, session_id)
        return result
    except (sqlite3.Error, OSError, ValueError, ValidationError):
        raise HTTPException(
            status_code=503,
            detail="Daily Brief storage is temporarily unavailable",
            headers=safe_headers(),
        ) from None
