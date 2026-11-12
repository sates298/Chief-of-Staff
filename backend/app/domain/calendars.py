from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from enum import Enum
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.common import SourceRef, TemporalValue, entity_id, validate_date_only


class EventStatus(str, Enum):
    CONFIRMED = "confirmed"
    TENTATIVE = "tentative"
    CANCELED = "canceled"
    UNKNOWN = "unknown"


class ParticipationResponse(str, Enum):
    ACCEPTED = "accepted"
    DECLINED = "declined"
    TENTATIVE = "tentative"
    NEEDS_ACTION = "needs_action"


def _safe_https_url(value: str | None) -> str | None:
    if value is None:
        return None
    from urllib.parse import urlsplit

    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return None
    return value[:2048]


def _validate_optional_url(value: str | None) -> str | None:
    if value is not None and _safe_https_url(value) is None:
        raise ValueError("URL must be an absolute HTTPS URL without credentials")
    return value


def _iana_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("must be a valid IANA time zone") from exc


def _validate_identity(id: str, source: SourceRef, resource_kind: str) -> None:
    if source.resource_kind != resource_kind:
        raise ValueError(f"source.resource_kind must be {resource_kind!r}")
    if id != entity_id(source):
        raise ValueError("id must equal the canonical ID for source")


class TimedSpan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["timed"] = "timed"
    start_at: AwareDatetime
    end_at: AwareDatetime
    source_timezone: str | None = None

    @field_validator("source_timezone")
    @classmethod
    def validate_source_timezone(cls, value: str | None) -> str | None:
        if value is not None:
            _iana_zone(value)
        return value

    @model_validator(mode="after")
    def validate_positive_duration(self) -> TimedSpan:
        if self.end_at.astimezone(UTC) <= self.start_at.astimezone(UTC):
            raise ValueError("end_at must be after start_at")
        return self


class AllDaySpan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["all_day"] = "all_day"
    start_date: date
    end_date_exclusive: date

    @field_validator("start_date", "end_date_exclusive", mode="before")
    @classmethod
    def validate_date_fields(cls, value: object) -> object:
        return validate_date_only(value)

    @model_validator(mode="after")
    def validate_positive_duration(self) -> AllDaySpan:
        if self.end_date_exclusive <= self.start_date:
            raise ValueError("end_date_exclusive must be after start_date")
        return self


EventSpan = Annotated[TimedSpan | AllDaySpan, Field(discriminator="kind")]


class Calendar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    source: SourceRef
    name: str
    timezone: str | None = None
    source_updated_at: AwareDatetime | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("name must not be empty")
        return value

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str | None:
        if value is not None:
            _iana_zone(value)
        return value

    @model_validator(mode="after")
    def validate_source_identity(self) -> Calendar:
        _validate_identity(self.id, self.source, "calendar")
        return self


class CalendarEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    source: SourceRef
    calendar_id: str
    title: str | None = None
    span: EventSpan
    status: EventStatus = EventStatus.UNKNOWN
    busy: bool | None = None
    source_updated_at: AwareDatetime | None = None
    description: str | None = None
    location: str | None = None
    join_url: str | None = None
    participation: ParticipationResponse | None = None
    series_id: str | None = None
    original_start: TemporalValue | None = None
    equivalence_key: str | None = None

    @field_validator("join_url")
    @classmethod
    def validate_join_url(cls, value: str | None) -> str | None:
        return _validate_optional_url(value)

    @field_validator("calendar_id")
    @classmethod
    def validate_calendar_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("calendar_id must not be empty")
        return value

    @field_validator("description", "location")
    @classmethod
    def validate_optional_text(cls, value: str | None) -> str | None:
        if value is not None and len(value) > 100_000:
            raise ValueError("event text is too large")
        return value

    @field_validator("series_id", "equivalence_key")
    @classmethod
    def validate_optional_identity(cls, value: str | None) -> str | None:
        if value is not None and (not value.strip() or len(value) > 2048):
            raise ValueError("event identity is invalid")
        return value

    @model_validator(mode="after")
    def validate_source_identity(self) -> CalendarEvent:
        _validate_identity(self.id, self.source, "calendar_event")
        if self.id == self.calendar_id:
            raise ValueError("calendar_id must identify a calendar, not this event")
        return self


def timed_spans_overlap(first: TimedSpan, second: TimedSpan) -> bool:
    """Return whether two half-open timed intervals overlap."""
    return (
        first.start_at.astimezone(UTC) < second.end_at.astimezone(UTC)
        and second.start_at.astimezone(UTC) < first.end_at.astimezone(UTC)
    )


def _local_day_bounds(day: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    try:
        next_day = day + timedelta(days=1)
    except OverflowError as exc:
        raise ValueError("day must have a representable following date") from exc
    start = datetime.combine(day, time.min, tzinfo=zone).astimezone(UTC)
    end = datetime.combine(next_day, time.min, tzinfo=zone).astimezone(UTC)
    return start, end


def local_day_bounds(day: date, timezone: str) -> tuple[datetime, datetime]:
    """Return a local day's half-open boundaries as UTC instants."""
    return _local_day_bounds(day, _iana_zone(timezone))


def event_overlaps_local_day(span: EventSpan, day: date, timezone: str) -> bool:
    """Return whether an event span overlaps a local day, without clipping it."""
    zone = _iana_zone(timezone)
    if isinstance(span, AllDaySpan):
        return span.start_date <= day < span.end_date_exclusive
    start, end = _local_day_bounds(day, zone)
    return span.start_at.astimezone(UTC) < end and start < span.end_at.astimezone(UTC)
