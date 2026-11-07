from __future__ import annotations

import sqlite3
from pydantic import ValidationError

from fastapi import APIRouter, HTTPException, Request

from app.daily_brief.models import DailyBrief
from app.daily_brief.service import compose_daily_brief

router = APIRouter(prefix="/api")


@router.get("/daily-brief", response_model=DailyBrief)
def daily_brief(request: Request) -> DailyBrief:
    try:
        return compose_daily_brief(request.app.state.config, request.app.state.store)
    except (sqlite3.Error, OSError, ValueError, ValidationError):
        raise HTTPException(
            status_code=503,
            detail="Daily Brief storage is temporarily unavailable",
        ) from None
