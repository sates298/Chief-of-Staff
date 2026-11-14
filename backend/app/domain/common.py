from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
from enum import Enum
from typing import Annotated, Generic, Literal, TypeVar
from uuid import NAMESPACE_URL, uuid5

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value


def validate_date_only(value: object) -> object:
    if isinstance(value, datetime):
        raise ValueError("date values must not contain a time")
    if isinstance(value, str) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("date values must use YYYY-MM-DD")
    if not isinstance(value, (date, str)):
        raise ValueError("date values must be dates")
    return value


class SourceRef(StrictModel):
    account_id: str | None = None
    instance_id: str | None = None
    resource_kind: str
    namespace: str
    external_id: str
    source_url: str | None = None

    @field_validator("account_id", "instance_id", "resource_kind", "namespace", "external_id")
    @classmethod
    def identity_is_nonblank(cls, value: str | None) -> str | None:
        return _nonblank(value) if value is not None else None

    @model_validator(mode="after")
    def validate_owner(self) -> SourceRef:
        if (self.account_id is None) == (self.instance_id is None):
            raise ValueError("source must have exactly one account or instance owner")
        return self


def entity_id(source: SourceRef) -> str:
    """Return a stable UUID5 for the complete source identity tuple."""
    identity = json.dumps(
        [
            source.account_id,
            source.resource_kind,
            source.namespace,
            source.external_id,
        ]
        if source.account_id is not None
        else [
            "instance",
            source.instance_id,
            source.resource_kind,
            source.namespace,
            source.external_id,
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return str(uuid5(NAMESPACE_URL, identity))




class DateValue(StrictModel):
    kind: Literal["date"] = "date"
    value: date

    @field_validator("value", mode="before")
    @classmethod
    def require_date_only_value(cls, value: object) -> object:
        return validate_date_only(value)


class InstantValue(StrictModel):
    kind: Literal["instant"] = "instant"
    value: AwareDatetime


TemporalValue = Annotated[DateValue | InstantValue, Field(discriminator="kind")]


class Availability(str, Enum):
    NOT_CONFIGURED = "not_configured"
    DISABLED = "disabled"
    PENDING = "pending"
    READY = "ready"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"


class SourcePhase(str, Enum):
    PENDING = "pending"
    READY = "ready"
    ERROR = "error"
    DISABLED = "disabled"


Capability = Literal["tasks", "calendars", "emails"]


class CoverageWindow(StrictModel):
    start: TemporalValue
    end: TemporalValue

    @model_validator(mode="after")
    def validate_interval(self) -> CoverageWindow:
        if self.start.kind != self.end.kind:
            raise ValueError("coverage window endpoints must have matching kinds")
        if self.start.kind == "instant":
            start = self.start.value.astimezone(UTC)
            end = self.end.value.astimezone(UTC)
        else:
            start, end = self.start.value, self.end.value
        if end <= start:
            raise ValueError("coverage window must have positive duration")
        return self


class SourceState(StrictModel):
    connection_id: str
    account_id: str
    capability: Capability
    scope: str
    phase: SourcePhase
    last_attempt_at: AwareDatetime | None = None
    last_success_at: AwareDatetime | None = None
    covered_window: CoverageWindow | None = None
    stale: bool = False
    error_code: str | None = None

    @field_validator("connection_id", "account_id", "scope")
    @classmethod
    def required_identity_is_nonblank(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("error_code")
    @classmethod
    def error_code_is_safe_identifier(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", value):
            raise ValueError("error_code must be a safe lowercase identifier")
        return value

    @model_validator(mode="after")
    def validate_success_state(self) -> SourceState:
        if self.phase == SourcePhase.READY and self.last_success_at is None:
            raise ValueError("ready sources require last_success_at")
        if self.phase == SourcePhase.ERROR and self.last_success_at is not None:
            self.stale = True
        return self


T = TypeVar("T")


class DomainSnapshot(StrictModel, Generic[T]):
    items: list[T]
    source_states: list[SourceState]
    availability: Availability
    snapshot_at: AwareDatetime
