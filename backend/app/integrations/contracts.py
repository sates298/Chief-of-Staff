from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.domain.calendars import Calendar, CalendarEvent


@dataclass(frozen=True)
class CalendarAcquisition:
    events: tuple[CalendarEvent, ...]
    cancelled_occurrence_ids: tuple[str, ...]
    complete: bool


class CalendarProvider(Protocol):
    """Read-only provider contract; returned records are canonical, never payloads."""

    def discover(
        self, account_id: str, access_token: str
    ) -> tuple[tuple[Calendar, str | None], ...]: ...

    def acquire(
        self,
        calendar: Calendar,
        access_token: str,
        start: datetime,
        end: datetime,
    ) -> CalendarAcquisition: ...
