from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Generic, TypeVar

from pydantic import AwareDatetime, ConfigDict, Field
from app.domain.calendars import EventSpan, EventStatus, ParticipationResponse
from app.domain.calendar_decisions import (
    CalendarCatalogItem,
    CalendarRelationshipDecision,
    CalendarRuleSettings,
    CalendarSourceSelection,
    RelevanceChoice,
)
from app.domain.common import Availability, SourceRef, SourceState, StrictModel, TemporalValue
from app.domain.emails import EmailAddress
from app.domain.issues import IssueProvenance
from app.domain.projects import Project
from app.domain.tasks import TaskDeadline, TaskPriority, TaskStatus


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
    deadline: TaskDeadline | None = None
    deadline_source_timezone: str | None = None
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
    source_states: list[SourceState]
    stale: bool
    issue: IssueProvenance | None = None
    reminders_list_name: str | None = None

class TaskSectionData(StrictModel):
    today: list[TaskItem]
    optional: list[TaskItem]
    future: list[TaskItem]
    pending_rules: list[TaskItem]


class CalendarEventVariant(StrictModel):
    id: str
    calendar_id: str
    calendar_name: str
    title: str | None = None
    span: EventSpan
    status: EventStatus
    busy: bool | None = None
    participation: ParticipationResponse | None = None
    description: str | None = None
    location: str | None = None
    join_url: str | None = None
    source_url: str | None = None
    series_id: str | None = None
    original_start: TemporalValue | None = None


class CalendarBlockLink(StrictModel):
    group_id: str
    title: str | None = None
    calendar_names: list[str]
    variants: list[CalendarEventVariant]
    origin: str
    warnings: list[str] = Field(default_factory=list)


class AgendaItem(StrictModel):
    id: str
    title: str | None = None
    span: EventSpan | None = None
    calendar_names: list[str]
    variants: list[CalendarEventVariant]
    category: str
    participation: str
    availability: bool | None
    relevance: RelevanceChoice | None = None
    linked_blocks: list[CalendarBlockLink] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    relationship_review: bool = False
    is_block: bool


class CalendarConflict(StrictModel):
    id: str
    first_group_id: str
    second_group_id: str
    certainty: str
    reason: str


class AgendaData(StrictModel):
    main: list[AgendaItem]
    context: list[AgendaItem]
    optional: list[AgendaItem]
    event_count: int
    excluded: list[AgendaItem]
    conflicts: list[CalendarConflict]
    contextual_count: int
    optional_count: int
    excluded_count: int
    count_uncertain: bool
    count_explanation: str | None = None


class CalendarEventDetail(StrictModel):
    item: AgendaItem
    source_variants: list[CalendarEventVariant]
    relationship_candidates: list[AgendaItem]
    relationship_decisions: list[CalendarRelationshipDecision]
    source_states: list[SourceState]
    series_available: bool


class CalendarAccountSummary(StrictModel):
    id: str
    display_name: str
    authorization_status: str
    credential_status: str
    capabilities: list[str]
    last_error_code: str | None = None


class CalendarSettingsView(StrictModel):
    csrf_token: str
    source_gate_errors: list[str]
    accounts: list[CalendarAccountSummary]
    catalogs: list[CalendarCatalogItem]
    source_states: list[SourceState]
    selections: list[CalendarSourceSelection]
    rules: CalendarRuleSettings


class Metrics(StrictModel):
    events: Metric
    context_events: Metric
    optional_events: Metric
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
    timeline: Section[AgendaData]
    tasks: Section[TaskSectionData]
    attention: Section[list[AttentionItem]]
    messages: Section[list[MessageItem]]
    changes: Section[ChangesData]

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
