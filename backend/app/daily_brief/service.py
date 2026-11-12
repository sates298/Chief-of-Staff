from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.config import AppConfig
from app.domain.calendars import AllDaySpan, event_overlaps_local_day, local_day_bounds
from app.domain.common import Availability, SourcePhase, SourceState
from app.domain.tasks import Task, TaskPriority, TaskStatus
from app.daily_brief.models import (
    ChangesData,
    DailyBrief,
    Metric,
    Metrics,
    MessageItem,
    ReasonCode,
    Section,
    SummaryData,
    TaskItem,
    TaskSectionData,
    TimelineItem,
)
from app.persistence.sqlite import SQLiteSnapshot, SQLiteStore


def _stale(states: list[SourceState]) -> bool:
    return any(
        state.stale for state in states if state.phase != SourcePhase.DISABLED
    )


def _rule_metric(availability: Availability, stale: bool, has_records: bool) -> Metric:
    if availability == Availability.READY and not has_records:
        return Metric(value=0, availability=Availability.READY, stale=stale)
    if availability == Availability.READY and has_records:
        return Metric(value=None, availability=Availability.PENDING, stale=stale)
    return Metric(value=None, availability=availability, stale=stale)


def _calendar_window_coverage(
    state: SourceState, day: date, timezone: str
) -> tuple[bool, bool]:
    window = state.covered_window
    if state.last_success_at is None or window is None:
        return False, False
    if window.start.kind == "date":
        query_start, query_end = day, day + timedelta(days=1)
        window_start, window_end = window.start.value, window.end.value
    else:
        query_start, query_end = local_day_bounds(day, timezone)
        window_start = window.start.value.astimezone(UTC)
        window_end = window.end.value.astimezone(UTC)
    return (
        window_start <= query_start and window_end >= query_end,
        window_start < query_end and query_start < window_end,
    )


def _calendar_availability(
    states: list[SourceState], day: date, timezone: str, has_records: bool
) -> Availability:
    if not states:
        return Availability.NOT_CONFIGURED
    enabled = [state for state in states if state.phase != SourcePhase.DISABLED]
    if not enabled:
        return Availability.DISABLED
    coverage = [
        _calendar_window_coverage(state, day, timezone) for state in enabled
    ]
    if all(
        state.phase == SourcePhase.READY and not state.stale and full_day
        for state, (full_day, _) in zip(enabled, coverage)
    ):
        return Availability.READY
    if has_records or any(overlaps_day for _, overlaps_day in coverage):
        return Availability.PARTIAL
    if any(state.phase == SourcePhase.ERROR for state in enabled):
        return Availability.UNAVAILABLE
    return Availability.PENDING


def _combined_availability(
    snapshot: SQLiteSnapshot, calendar_availability: Availability
) -> tuple[Availability, bool]:
    groups = (snapshot.tasks, snapshot.events, snapshot.emails)
    states = [state for group in groups for state in group.source_states]
    stale = _stale(states)
    if not states:
        return Availability.NOT_CONFIGURED, stale

    enabled = [state for state in states if state.phase != SourcePhase.DISABLED]
    if not enabled:
        return Availability.DISABLED, stale
    ready_by_capability = {
        capability: [
            state for state in enabled if state.capability == capability
        ]
        for capability in ("tasks", "calendars", "emails")
    }
    all_ready = (
        calendar_availability == Availability.READY
        and all(
            capability_states
            and all(
                state.phase == SourcePhase.READY and not state.stale
                for state in capability_states
            )
            for capability_states in ready_by_capability.values()
        )
    )
    if all_ready:
        return Availability.READY, False
    has_usable_data = any(
        (
            calendar_availability in (Availability.READY, Availability.PARTIAL)
            if state.capability == "calendars"
            else state.phase == SourcePhase.READY or state.last_success_at is not None
        )
        for state in enabled
    )
    if has_usable_data:
        return Availability.PARTIAL, stale
    if any(state.phase == SourcePhase.ERROR for state in enabled):
        return Availability.UNAVAILABLE, stale
    return Availability.PENDING, stale


def _task_item(task: Task) -> TaskItem:
    return TaskItem(
        id=task.id,
        source=task.source,
        title=task.title,
        status=task.status,
        source_status=task.source_status,
        blocked=task.blocked,
        priority=task.priority,
        deadline=task.deadline,
        planned_for=task.planned_for,
        opportunity_for=task.opportunity_for,
        project_id=task.project_id,
    )


def _priority_order(priority: TaskPriority | None) -> int:
    return {
        TaskPriority.HIGH: 0,
        TaskPriority.NORMAL: 1,
        TaskPriority.LOW: 2,
        None: 3,
    }[priority]


def _deadline_local(
    task: Task, timezone: str | None
) -> tuple[date | None, int]:
    if task.deadline is None:
        return None, -1
    if task.deadline.kind == "date":
        return task.deadline.value, -1
    instant = task.deadline.value.astimezone(
        ZoneInfo(timezone) if timezone is not None else UTC
    )
    return instant.date(), instant.hour * 3600 + instant.minute * 60 + instant.second


def _task_groups(
    tasks: list[Task], local_day: date | None, timezone: str | None
) -> tuple[list[Task], list[Task], list[Task], list[Task]]:
    today: list[Task] = []
    optional: list[Task] = []
    future: list[Task] = []
    pending_rules: list[Task] = []
    horizon = local_day + timedelta(days=7) if local_day is not None else None

    for task in tasks:
        if task.status in (TaskStatus.DONE, TaskStatus.CANCELED):
            continue
        if task.status == TaskStatus.UNKNOWN:
            pending_rules.append(task)
            continue
        deadline_day, _ = _deadline_local(task, timezone)
        if task.status == TaskStatus.IN_PROGRESS:
            today.append(task)
        elif local_day is None and task.deadline is not None:
            pending_rules.append(task)
        elif deadline_day is not None and local_day is not None and deadline_day <= local_day:
            today.append(task)
        elif task.status == TaskStatus.TODO and task.deadline is None:
            optional.append(task)
        elif (
            deadline_day is not None
            and local_day is not None
            and horizon is not None
            and local_day < deadline_day <= horizon
        ):
            future.append(task)

    def deadline_order(task: Task) -> tuple[int, int]:
        day, seconds = _deadline_local(task, timezone)
        return (day.toordinal(), seconds) if day is not None else (date.max.toordinal(), -1)

    today.sort(
        key=lambda task: (
            0
            if _deadline_local(task, timezone)[0] is not None
            and local_day is not None
            and _deadline_local(task, timezone)[0] <= local_day
            else 1,
            *deadline_order(task),
            _priority_order(task.priority),
            task.id,
        )
    )
    optional.sort(key=lambda task: (_priority_order(task.priority), task.id))
    future.sort(
        key=lambda task: (
            *deadline_order(task),
            _priority_order(task.priority),
            task.id,
        )
    )
    pending_rules.sort(key=lambda task: task.id)
    return today, optional, future, pending_rules


def _task_metric(
    availability: Availability,
    stale: bool,
    today: list[TaskItem],
    pending_rules: list[TaskItem],
) -> Metric:
    if pending_rules:
        return Metric(
            value=None,
            availability=Availability.PARTIAL
            if availability in (Availability.READY, Availability.PARTIAL)
            else availability,
            stale=stale,
        )
    value = len({task.id for task in today}) if availability in (
        Availability.READY,
        Availability.PARTIAL,
    ) else None
    return Metric(value=value, availability=availability, stale=stale)


def _timeline_items(
    snapshot: SQLiteSnapshot, day: date, timezone: str
) -> list[TimelineItem]:
    calendars = {calendar.id: calendar.name for calendar in snapshot.calendars.items}
    events = [
        event
        for event in snapshot.events.items
        if event_overlaps_local_day(event.span, day, timezone)
    ]

    def order(item: TimelineItem) -> tuple[int, datetime, str]:
        if isinstance(item.span, AllDaySpan):
            start = datetime.combine(item.span.start_date, time.min, UTC)
            return 0, start, item.id
        return 1, item.span.start_at.astimezone(UTC), item.id

    result = [
        TimelineItem(
            id=event.id,
            source=event.source,
            calendar_id=event.calendar_id,
            calendar_name=calendars.get(event.calendar_id),
            title=event.title,
            span=event.span,
            status=event.status,
            busy=event.busy,
        )
        for event in events
    ]
    return sorted(result, key=order)


def _messages(snapshot: SQLiteSnapshot) -> list[MessageItem]:
    return [
        MessageItem(
            id=message.id,
            source=message.source,
            subject=message.subject,
            sender=message.sender,
            received_at=message.received_at,
            preview=message.preview,
            assessment=None,
        )
        for message in snapshot.emails.items
    ]


def _section_availability(
    availability: Availability, has_items: bool
) -> Availability:
    if availability == Availability.READY and has_items:
        return Availability.PENDING
    return availability


def _attention_availability(
    availability: Availability, has_source_data: bool
) -> Availability:
    if availability == Availability.READY and has_source_data:
        return Availability.PENDING
    return availability


def compose_daily_brief(config: AppConfig, store: SQLiteStore) -> DailyBrief:
    captured_at = datetime.now(UTC)
    snapshot = store.read_snapshot(captured_at)
    timezone = config.timezone
    local_day = captured_at.astimezone(ZoneInfo(timezone)).date() if timezone else None

    active_task_project_ids = sorted(
        {
            task.project_id
            for task in snapshot.tasks.items
            if task.project_id is not None
            and task.status not in (TaskStatus.DONE, TaskStatus.CANCELED)
        }
    )
    today_tasks, optional_tasks, future_tasks, pending_rule_tasks = _task_groups(
        snapshot.tasks.items, local_day, timezone
    )
    today = [_task_item(task) for task in today_tasks]
    optional = [_task_item(task) for task in optional_tasks]
    future = [_task_item(task) for task in future_tasks]
    pending_rules = [_task_item(task) for task in pending_rule_tasks]
    task_has_items = bool(snapshot.tasks.items)
    task_availability = snapshot.tasks.availability
    if pending_rules and task_availability == Availability.READY:
        task_availability = Availability.PARTIAL
    task_reason = (
        ReasonCode.TASK_RULES_NOT_CONFIGURED
        if any(task.status == TaskStatus.UNKNOWN for task in pending_rule_tasks)
        else ReasonCode.TIMEZONE_REQUIRED
        if pending_rule_tasks and timezone is None
        else None
    )

    timeline = (
        _timeline_items(snapshot, local_day, timezone)
        if local_day is not None and timezone is not None
        else []
    )
    timeline_availability = snapshot.events.availability
    timeline_reason = None
    if local_day is not None and timezone is not None:
        timeline_availability = _calendar_availability(
            snapshot.events.source_states,
            local_day,
            timezone,
            bool(timeline),
        )
    elif timezone is None and snapshot.events.source_states and timeline_availability in (
        Availability.READY,
        Availability.PARTIAL,
        Availability.PENDING,
    ):
        timeline_availability = Availability.PENDING
        timeline_reason = ReasonCode.TIMEZONE_REQUIRED

    messages = _messages(snapshot)
    message_availability = _section_availability(
        snapshot.emails.availability, bool(messages)
    )
    message_reason = (
        ReasonCode.EMAIL_RULES_NOT_CONFIGURED
        if messages and snapshot.emails.availability in (Availability.READY, Availability.PARTIAL)
        else None
    )

    task_metric = _task_metric(
        task_availability,
        _stale(snapshot.tasks.source_states),
        today,
        pending_rules,
    )
    meeting_metric = _rule_metric(
        timeline_availability,
        _stale(snapshot.events.source_states),
        bool(timeline),
    )
    message_metric = _rule_metric(
        snapshot.emails.availability,
        _stale(snapshot.emails.source_states),
        bool(messages),
    )
    attention_availability, attention_stale = _combined_availability(
        snapshot, timeline_availability
    )
    has_source_data = bool(snapshot.tasks.items or snapshot.events.items or snapshot.emails.items)
    if attention_availability == Availability.READY and has_source_data:
        attention_availability = Availability.PENDING
    alert_value = (
        0
        if attention_availability == Availability.READY and not has_source_data
        else None
    )

    source_states = sorted(
        [
            *snapshot.tasks.source_states,
            *snapshot.events.source_states,
            *snapshot.emails.source_states,
        ],
        key=lambda state: (state.capability, state.account_id, state.scope, state.connection_id),
    )
    return DailyBrief(
        date=local_day,
        timezone=timezone,
        assembled_at=captured_at,
        active_task_project_ids=active_task_project_ids,
        sources=source_states,
        projects=list(snapshot.projects),
        summary=Section(
            data=SummaryData(narrative=None, generated_at=None),
            availability=Availability.DISABLED,
            stale=False,
            reason_code=ReasonCode.AI_DEFERRED,
        ),
        metrics=Metrics(
            meetings=meeting_metric,
            tasks=task_metric,
            important_messages=message_metric,
            alerts=Metric(
                value=alert_value,
                availability=attention_availability,
                stale=attention_stale,
            ),
        ),
        timeline=Section(
            data=timeline,
            availability=timeline_availability,
            stale=_stale(snapshot.events.source_states),
            reason_code=timeline_reason,
        ),
        tasks=Section(
            data=TaskSectionData(
                today=today,
                optional=optional,
                future=future,
                pending_rules=pending_rules,
            ),
            availability=task_availability,
            stale=_stale(snapshot.tasks.source_states),
            reason_code=task_reason,
        ),
        attention=Section(
            data=[],
            availability=_attention_availability(attention_availability, has_source_data),
            stale=attention_stale,
            reason_code=(
                ReasonCode.ATTENTION_RULES_NOT_CONFIGURED
                if has_source_data
                else None
            ),
        ),
        messages=Section(
            data=messages,
            availability=message_availability,
            stale=_stale(snapshot.emails.source_states),
            reason_code=message_reason,
        ),
        changes=Section(
            data=ChangesData(baseline_id=None, baseline_at=None, entries=[]),
            availability=Availability.NOT_CONFIGURED,
            stale=False,
            reason_code=ReasonCode.MORNING_BASELINE_UNAVAILABLE,
        ),
    )
