from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, Field, field_validator, model_validator

from app.domain.common import Availability, StrictModel


TaskNotesStatusTarget = Literal["backlog", "todo", "in_progress", "done", "canceled"]
TaskNotesPriorityTarget = Literal["low", "normal", "high"] | None


class TaskNotesMappings(StrictModel):
    task_detection_method: Literal["tag", "property"] | None = None
    task_tag: str | None = None
    task_marker_property: str | None = None
    task_marker_value: str | None = None
    title_mode: Literal["filename", "frontmatter"] | None = None
    title_property: str | None = None
    status_property: str | None = None
    status_values: dict[str, TaskNotesStatusTarget] = Field(default_factory=dict)
    blocked_status_values: list[str] = Field(default_factory=list)
    completed_status_values: list[str] = Field(default_factory=list)
    blocked_property: str | None = None
    priority_property: str | None = None
    priority_values: dict[str, TaskNotesPriorityTarget] = Field(default_factory=dict)
    tags_property: str | None = None
    deadline_property: str | None = None
    planned_for_property: str | None = None
    opportunity_for_property: str | None = None
    date_mode: Literal["date_only", "date_or_datetime"] | None = None
    source_timezone: str | None = None
    project_property: str | None = None
    source_created_property: str | None = None
    source_updated_property: str | None = None
    dependencies_property: str | None = None
    dependency_mode: Literal["none", "unresolved_only"] | None = None
    recurrence_property: str | None = None
    recurrence_mode: Literal["reject_nonempty"] | None = None

    @field_validator(
        "task_tag",
        "task_marker_property",
        "title_property",
        "status_property",
        "blocked_property",
        "priority_property",
        "tags_property",
        "deadline_property",
        "planned_for_property",
        "opportunity_for_property",
        "source_timezone",
        "project_property",
        "source_created_property",
        "source_updated_property",
        "dependencies_property",
        "recurrence_property",
    )
    @classmethod
    def optional_text_is_bounded(cls, value: str | None) -> str | None:
        if value is not None and (
            not value.strip() or len(value) > 256 or any(ord(char) < 32 for char in value)
        ):
            raise ValueError("configured values must be bounded nonblank text")
        return value

    @field_validator("task_marker_value")
    @classmethod
    def marker_value_is_bounded(cls, value: str | None) -> str | None:
        if value is not None and (len(value) > 512 or any(ord(char) < 32 for char in value)):
            raise ValueError("task property value is invalid or too long")
        return value

    @field_validator("source_timezone")
    @classmethod
    def timezone_is_valid(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                ZoneInfo(value)
            except (ValueError, ZoneInfoNotFoundError) as exc:
                raise ValueError("source timezone must be a valid IANA zone") from exc
        return value

    @field_validator("status_values", "priority_values")
    @classmethod
    def mapping_keys_are_bounded(cls, value: dict[str, object]) -> dict[str, object]:
        if len(value) > 64 or any(
            not key.strip() or len(key) > 256 or any(ord(char) < 32 for char in key)
            for key in value
        ):
            raise ValueError("property value mappings must use bounded nonblank keys")
        return value

    @field_validator("completed_status_values", "blocked_status_values")
    @classmethod
    def status_values_are_bounded(cls, value: list[str]) -> list[str]:
        if len(value) > 64 or any(
            not item.strip() or len(item) > 256 or any(ord(char) < 32 for char in item)
            for item in value
        ):
            raise ValueError("status values must be bounded nonblank strings")
        if len(set(value)) != len(value):
            raise ValueError("status values must be unique")
        return value

    @model_validator(mode="after")
    def validate_mapping_pairs(self) -> "TaskNotesMappings":
        if self.task_detection_method == "tag" and self.task_marker_property is not None:
            raise ValueError("tag detection cannot also set a property marker")
        if self.task_detection_method == "property" and self.task_tag is not None:
            raise ValueError("property detection cannot also set a tag marker")
        if self.task_tag is not None and self.task_detection_method != "tag":
            raise ValueError("task tag requires tag detection")
        if self.task_marker_property is not None and self.task_detection_method != "property":
            raise ValueError("task property requires property detection")
        if self.task_marker_value is not None and self.task_detection_method != "property":
            raise ValueError("task property value is only valid with property detection")
        if self.title_mode == "filename" and self.title_property is not None:
            raise ValueError("filename title mode cannot set a title property")
        for value in self.completed_status_values:
            target = self.status_values.get(value)
            if target is not None and target not in {"done", "canceled"}:
                raise ValueError("completed source statuses must map to done or canceled")
        for value in self.blocked_status_values:
            if (
                self.status_values.get(value) != "backlog"
                or value in self.completed_status_values
            ):
                raise ValueError("blocked source statuses must map to backlog and be unfinished")
        return self

    @property
    def has_required_mappings(self) -> bool:
        detection_ready = (
            self.task_detection_method == "tag"
            and self.task_tag is not None
            and self.tags_property is not None
        ) or (
            self.task_detection_method == "property"
            and self.task_marker_property is not None
        )
        title_ready = self.title_mode == "filename" or (
            self.title_mode == "frontmatter" and self.title_property is not None
        )
        status_ready = bool(
            self.status_property
            and self.status_values
            and self.completed_status_values
            and set(self.completed_status_values).issubset(self.status_values)
            and all(
                self.status_values[value] in {"done", "canceled"}
                for value in self.completed_status_values
            )
        )
        priority_ready = (self.priority_property is None and not self.priority_values) or (
            self.priority_property is not None and bool(self.priority_values)
        )
        has_dates = bool(
            self.deadline_property or self.planned_for_property or self.opportunity_for_property
        )
        date_ready = not has_dates or (
            self.date_mode == "date_only"
            or (self.date_mode == "date_or_datetime" and self.source_timezone is not None)
        )
        return bool(
            detection_ready
            and title_ready
            and status_ready
            and priority_ready
            and date_ready
            and self.dependencies_property
            and self.dependency_mode
            and self.recurrence_property
            and self.recurrence_mode
        )


TASKNOTES_PRESET_VERSION = "tasknotes-v1"


def tasknotes_v1_mappings(timezone: str) -> "TaskNotesMappings":
    return TaskNotesMappings(
        task_detection_method="tag",
        task_tag="task",
        tags_property="tags",
        title_mode="filename",
        status_property="status",
        status_values={
            "backlog": "backlog",
            "to-do": "todo",
            "in-progress": "in_progress",
            "done": "done",
            "blocked": "backlog",
        },
        blocked_status_values=["blocked"],
        completed_status_values=["done"],
        priority_property="priority",
        priority_values={"none": None, "low": "low", "normal": "normal", "high": "high"},
        deadline_property="due",
        date_mode="date_or_datetime",
        source_timezone=timezone,
        project_property="projects",
        source_created_property="dateCreated",
        source_updated_property="dateModified",
        dependencies_property="blockedBy",
        dependency_mode="unresolved_only",
        recurrence_property="recurrence",
        recurrence_mode="reject_nonempty",
    )


class TaskNotesConfiguration(StrictModel):
    enabled: bool = False
    source_key: str | None = None
    task_root: str | None = None
    dependency_archive_root: str | None = None
    dependency_archive_prefix: str | None = None
    archive_relative_path: str | None = None
    excluded_relative_paths: list[str] = Field(default_factory=list)
    vault_name: str | None = None
    source_relative_prefix: str | None = None
    installed_version: str | None = None
    display_name: str | None = None
    mappings: TaskNotesMappings = Field(default_factory=TaskNotesMappings)

    @field_validator("source_key", "vault_name", "installed_version", "display_name")
    @classmethod
    def optional_identity_is_bounded(cls, value: str | None) -> str | None:
        if value is not None and (
            not value.strip() or len(value) > 256 or any(ord(char) < 32 for char in value)
        ):
            raise ValueError("configured values must be bounded nonblank text")
        return value

    @field_validator("task_root")
    @classmethod
    def root_is_absolute(cls, value: str | None) -> str | None:
        if value is not None and (
            not value.strip()
            or len(value) > 2048
            or "\x00" in value
            or not Path(value).is_absolute()
        ):
            raise ValueError("task root must be an absolute path")
        return value

    @field_validator("dependency_archive_root")
    @classmethod
    def dependency_archive_root_is_absolute(cls, value: str | None) -> str | None:
        if value is not None and (
            not value.strip()
            or len(value) > 2048
            or "\x00" in value
            or not Path(value).is_absolute()
        ):
            raise ValueError("dependency archive root must be an absolute host path")
        return value

    @field_validator("archive_relative_path")
    @classmethod
    def archive_path_is_safe(cls, value: str | None) -> str | None:
        if value is None:
            return None
        path = PurePosixPath(value)
        if (
            not value.strip()
            or len(value) > 2048
            or "\x00" in value
            or "\\" in value
            or path.is_absolute()
            or ".." in path.parts
            or path == PurePosixPath(".")
        ):
            raise ValueError("archive path must be a safe relative POSIX path")
        return value

    @field_validator("excluded_relative_paths")
    @classmethod
    def excluded_paths_are_safe(cls, value: list[str]) -> list[str]:
        if len(value) > 128 or len(set(value)) != len(value):
            raise ValueError("excluded paths must be unique and bounded")
        for item in value:
            path = PurePosixPath(item)
            if (
                not item.strip()
                or len(item) > 2048
                or "\x00" in item
                or "\\" in item
                or path.is_absolute()
                or ".." in path.parts
                or path == PurePosixPath(".")
            ):
                raise ValueError("excluded paths must be safe relative POSIX paths")
        return value

    @field_validator("source_relative_prefix")
    @classmethod
    def source_prefix_is_safe(cls, value: str | None) -> str | None:
        if value is None:
            return None
        path = PurePosixPath(value)
        if (
            len(value) > 2048
            or "\x00" in value
            or "\\" in value
            or path.is_absolute()
            or ".." in path.parts
        ):
            raise ValueError("source-link prefix must be a relative POSIX path")
        normalized = path.as_posix()
        return "" if normalized == "." else normalized

    @field_validator("dependency_archive_prefix")
    @classmethod
    def dependency_archive_prefix_is_safe(cls, value: str | None) -> str | None:
        if value is None:
            return None
        path = PurePosixPath(value)
        if (
            not value.strip()
            or len(value) > 2048
            or "\x00" in value
            or "\\" in value
            or path.is_absolute()
            or ".." in path.parts
            or path == PurePosixPath(".")
        ):
            raise ValueError("dependency archive prefix must be a safe relative POSIX path")
        return path.as_posix()

    @model_validator(mode="after")
    def enabled_configuration_has_identity(self) -> "TaskNotesConfiguration":
        if self.enabled and (self.source_key is None or self.task_root is None):
            raise ValueError("enabled TaskNotes configuration requires a source key and task root")
        if self.dependency_archive_prefix is not None and self.dependency_archive_root is None:
            raise ValueError("dependency archive prefix requires an archive root")
        return self

    @property
    def has_required_mappings(self) -> bool:
        return self.mappings.has_required_mappings


class TaskNotesStatus(StrictModel):
    integration_id: str
    revision: int = Field(ge=1)
    preset_version: str
    configuration: TaskNotesConfiguration
    readiness: Literal[
        "disabled",
        "mount_required",
        "mount_mismatch",
        "task_root_unavailable",
        "dependency_archive_unavailable",
        "configuration_incomplete",
        "ready",
        "pending",
        "partial",
        "unavailable",
    ]
    availability: Availability
    runtime: Literal["host", "docker"]
    mount_status: Literal["not_applicable", "required", "mismatch", "mounted", "unavailable"]
    last_attempt_at: AwareDatetime | None = None
    last_success_at: AwareDatetime | None = None
    stale: bool = False
    error_code: str | None = None
