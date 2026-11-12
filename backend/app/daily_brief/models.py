from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Generic, TypeVar

from pydantic import AwareDatetime, ConfigDict, Field

from app.domain.calendars import EventStatus, EventSpan
from app.domain.common import Availability, SourceRef, SourceState, StrictModel, TemporalValue
from app.domain.emails import EmailAddress
from app.domain.projects import Project
from app.domain.tasks import TaskPriority, TaskStatus


class ReasonCode(str, Enum):
    AI_DEFERRED = "ai_deferred"
    MORNING_BASELINE_UNAVAILABLE = "morning_baseline_unavailable"
    TASK_RULES_NOT_CONFIGURED = "task_rules_not_configured"
    EMAIL_RULES_NOT_CONFIGURED = "email_rules_not_configured"
    ATTENTION_RULES_NOT_CONFIGURED = "attention_rules_not_configured"
    TIMEZONE_REQUIRED = "timezone_required"


T = TypeVar("T")


class Section(StrictModel, Generic[T]):
    data: T
    availability: Availability
    stale: bool
    reason_code: ReasonCode | None = None


class Metric(StrictModel):
    value: int | None = Field(default=None, ge=0)
    availability: Availability
    stale: bool


class SummaryData(StrictModel):
    narrative: str | None = None
    generated_at: AwareDatetime | None = None


class TaskItem(StrictModel):
    id: str
    source: SourceRef
    title: str
    status: TaskStatus
    source_status: str | None = None
    blocked: bool
    priority: TaskPriority | None = None
    deadline: TemporalValue | None = None
    planned_for: date | None = None
    opportunity_for: date | None = None
    project_id: str | None = None


class TaskDetailItem(TaskItem):
    source_priority: str | None = None
    tags: list[str]
    source_created_at: AwareDatetime | None = None
    source_updated_at: AwareDatetime | None = None
    source_collection_ref: str | None = None
    source_location: str | None = None


class TaskDetailResponse(StrictModel):
    task: TaskDetailItem
    description: str | None
    project: Project | None
    source_state: SourceState | None
    stale: bool


class TaskSectionData(StrictModel):
    today: list[TaskItem]
    optional: list[TaskItem]
    future: list[TaskItem]
    pending_rules: list[TaskItem]


class TimelineItem(StrictModel):
    id: str
    source: SourceRef
    calendar_id: str
    calendar_name: str | None = None
    title: str | None = None
    span: EventSpan
    status: EventStatus
    busy: bool | None = None


class AttentionItem(StrictModel):
    id: str
    title: str
    detail: str | None = None
    related_item_ids: list[str]


class MessageItem(StrictModel):
    id: str
    source: SourceRef
    subject: str | None = None
    sender: EmailAddress | None = None
    received_at: AwareDatetime | None = None
    preview: str | None = None
    assessment: str | None = None


class ChangeItem(StrictModel):
    id: str
    description: str
    observed_at: AwareDatetime | None = None


class ChangesData(StrictModel):
    baseline_id: str | None = None
    baseline_at: AwareDatetime | None = None
    entries: list[ChangeItem]


class Metrics(StrictModel):
    meetings: Metric
    tasks: Metric
    important_messages: Metric
    alerts: Metric


class DailyBrief(StrictModel):
    date: date | None
    timezone: str | None
    assembled_at: AwareDatetime
    sources: list[SourceState]
    projects: list[Project]
    active_task_project_ids: list[str]
    summary: Section[SummaryData]
    metrics: Metrics
    timeline: Section[list[TimelineItem]]
    tasks: Section[TaskSectionData]
    attention: Section[list[AttentionItem]]
    messages: Section[list[MessageItem]]
    changes: Section[ChangesData]
