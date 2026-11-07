from datetime import date
from enum import Enum

from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator, model_validator

from app.domain.common import (
    SourceRef,
    TemporalValue,
    entity_id,
    validate_date_only,
)


class TaskStatus(str, Enum):
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELED = "canceled"
    UNKNOWN = "unknown"


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    source: SourceRef
    title: str
    status: TaskStatus = TaskStatus.UNKNOWN
    source_status: str | None = None
    deadline: TemporalValue | None = None
    planned_for: date | None = None
    opportunity_for: date | None = None
    project_id: str | None = None
    source_collection_ref: str | None = None
    source_updated_at: AwareDatetime | None = None

    @field_validator("id", "title")
    @classmethod
    def require_nonempty_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be empty")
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
