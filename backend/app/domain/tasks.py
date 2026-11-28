from datetime import date
from enum import Enum
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import AwareDatetime, NaiveDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.common import (
    StrictModel,
    SourceRef,
    DateValue,
    InstantValue,
    entity_id,
    validate_date_only,
)


class FloatingDeadline(StrictModel):
    kind: Literal["floating"] = "floating"
    value: NaiveDatetime


TaskDeadline = Annotated[DateValue | InstantValue | FloatingDeadline, Field(discriminator="kind")]


class TaskStatus(str, Enum):
    BACKLOG = "backlog"
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELED = "canceled"
    UNKNOWN = "unknown"


class TaskPriority(str, Enum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    source: SourceRef
    title: str
    description: str | None = None
    status: TaskStatus = TaskStatus.UNKNOWN
    source_status: str | None = None
    blocked: bool = False
    priority: TaskPriority | None = None
    source_priority: str | None = None
    deadline: TaskDeadline | None = None
    deadline_source_timezone: str | None = Field(default=None, max_length=128)
    planned_for: date | None = None
    opportunity_for: date | None = None
    project_id: str | None = None
    source_collection_ref: str | None = None
    source_location: str | None = None
    tags: list[str] = Field(default_factory=list)
    source_created_at: AwareDatetime | None = None
    source_updated_at: AwareDatetime | None = None

    @field_validator("id", "title")
    @classmethod
    def require_nonempty_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value

    @field_validator("source_location")
    @classmethod
    def require_safe_relative_location(cls, value: str | None) -> str | None:
        if value is None:
            return None
        path = PurePosixPath(value)
        if (
            not value
            or "\x00" in value
            or "\\" in value
            or path.is_absolute()
            or ".." in path.parts
        ):
            raise ValueError("source_location must be a safe relative POSIX path")
        return value

    @field_validator("tags")
    @classmethod
    def require_nonblank_tags(cls, value: list[str]) -> list[str]:
        if any(not tag.strip() for tag in value):
            raise ValueError("tags must not be blank")
        return value

    @field_validator("planned_for", "opportunity_for", mode="before")
    @classmethod
    def require_date_only_values(cls, value: object) -> object:
        if value is None:
            return None
        return validate_date_only(value)

    @model_validator(mode="after")
    def validate_source_identity(self) -> "Task":
        if self.source.resource_kind != "task":
            raise ValueError("task source resource_kind must be 'task'")
        if self.id != entity_id(self.source):
            raise ValueError("id must match the stable identity derived from source")
        return self


class TaskProjectMapping(StrictModel):
    account_id: str
    namespace: str
    external_ref: str
    project_id: str

    @field_validator("account_id", "namespace", "external_ref", "project_id")
    @classmethod
    def require_nonempty_identity(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
        return value
