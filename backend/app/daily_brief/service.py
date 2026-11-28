from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from app.config import AppConfig
from app.domain.calendar_agenda import (
    EventGroup,
    add_manual_reservations,
    group_busy,
    group_events,
    group_participation,
    infer_reservations,
    merge_reservation_links,
    relevance_for_group,
    span_bounds_utc,
    span_contains,
    spans_overlap,
)
from app.domain.calendars import AllDaySpan, CalendarEvent, EventStatus, event_overlaps_local_day, local_day_bounds
from app.domain.calendar_decisions import RelevanceChoice
from app.domain.common import Availability, SourcePhase, SourceState
from app.domain.tasks import Task, TaskPriority, TaskStatus
from app.daily_brief.models import (
    AgendaData,
    AgendaItem,
    CalendarBlockLink,
    CalendarConflict,
    CalendarEventVariant,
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
        deadline_source_timezone=task.deadline_source_timezone,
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
    if task.deadline.kind == "floating":
        value = task.deadline.value
        return value.date(), value.hour * 3600 + value.minute * 60 + value.second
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
        if task.source.instance_id is not None:
            if task.status == TaskStatus.IN_PROGRESS:
                today.append(task)
            continue
        if task.status == TaskStatus.UNKNOWN:
            pending_rules.append(task)
            continue
        deadline_day, _ = _deadline_local(task, timezone)
        if task.source.namespace == "apple_reminders":
            if deadline_day is not None and local_day is not None:
                if deadline_day <= local_day:
                    today.append(task)
                elif horizon is not None and deadline_day <= horizon:
                    future.append(task)
            continue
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
    issue_exact: bool,
) -> Metric:
    if pending_rules or not issue_exact:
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


def _safe_source_url(value: str | None) -> str | None:
    if value is None:
        return None
    from urllib.parse import urlsplit

    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return None
    return value[:2048]


def _event_variant(event: CalendarEvent, calendar_names: dict[str, str]) -> CalendarEventVariant:
    return CalendarEventVariant(
        id=event.id,
        calendar_id=event.calendar_id,
        calendar_name=calendar_names.get(event.calendar_id, "Unknown calendar"),
        title=event.title,
        span=event.span,
        status=event.status,
        busy=event.busy,
        participation=event.participation,
        description=event.description,
        location=event.location,
        join_url=event.join_url,
        source_url=_safe_source_url(event.source.source_url),
        series_id=event.series_id,
        original_start=event.original_start,
    )


def _group_item(
    group: EventGroup,
    calendar_names: dict[str, str],
    category: str,
    participation: str,
    availability: bool | None,
    relevance: RelevanceChoice | None,
    blocks: list[CalendarBlockLink],
    warnings: Sequence[str],
    relationship_review: bool,
    is_block: bool,
) -> AgendaItem:
    titles = {event.title for event in group.events}
    spans = {event.span.model_dump_json() for event in group.events}
    variants = [
        _event_variant(event, calendar_names)
        for event in sorted(group.events, key=lambda item: (calendar_names.get(item.calendar_id, ""), item.id))
    ]
    return AgendaItem(
        id=group.id,
        title=next(iter(titles)) if len(titles) == 1 else None,
        span=group.events[0].span if len(spans) == 1 else None,
        calendar_names=sorted({calendar_names.get(event.calendar_id, "Unknown calendar") for event in group.events}),
        variants=variants,
        category=category,
        participation=participation,
        availability=availability,
        relevance=relevance,
        linked_blocks=blocks,
        warnings=sorted(set(warnings)),
        relationship_review=relationship_review,
        is_block=is_block,
    )


def _agenda_order(item: AgendaItem) -> tuple[int, datetime, str]:
    first = item.span or item.variants[0].span
    if isinstance(first, AllDaySpan):
        return 0, datetime.combine(first.start_date, time.min, UTC), item.id
    return 1, first.start_at.astimezone(UTC), item.id


def build_agenda(
    snapshot: SQLiteSnapshot,
    timezone: str,
    day: date | None = None,
    *,
    include_conflicts: bool = True,
    include_linked_blocks: bool = False,
) -> AgendaData:
    calendars = {calendar.id: calendar for calendar in snapshot.calendars.items}
    calendar_names = {identity: item.name for identity, item in calendars.items()}
    groups = group_events(snapshot.events.items, snapshot.calendar_relationships)
    group_by_id = {group.id: group for group in groups}
    group_by_event = {event.id: group.id for group in groups for event in group.events}
    selection_by_source = {
        (selection.account_id, selection.calendar_external_id): selection
        for selection in snapshot.calendar_selections
    }
    calendar_external = {
        (calendar.source.account_id, calendar.source.external_id): calendar.id
        for calendar in calendars.values()
    }
    participation = tuple(
        (
            calendar_external[key],
            selection.selected and selection.participating,
        )
        for key, selection in selection_by_source.items()
        if key in calendar_external
    )
    inferred, uncertain = infer_reservations(
        groups,
        tuple(calendars.values()),
        snapshot.calendar_rules,
        participation,
        timezone,
        snapshot.calendar_relationships,
    )
    manual = add_manual_reservations(groups, snapshot.calendar_relationships)
    links = merge_reservation_links(inferred, manual)
    links_by_event: dict[str, list[ReservationLink]] = {}
    links_by_block: dict[str, list[ReservationLink]] = {}
    for link in links:
        links_by_event.setdefault(link.event_group_id, []).append(link)
        links_by_block.setdefault(link.block_group_id, []).append(link)

    warnings: dict[str, set[str]] = {}
    for link in links:
        target_group = group_by_id[link.event_group_id]
        if all(event.status == EventStatus.CANCELED for event in target_group.events):
            warnings.setdefault(link.block_group_id, set()).add("reservation_target_cancelled")
            warnings.setdefault(link.event_group_id, set()).add("reservation_target_cancelled")
    tombstones = snapshot.calendar_tombstones
    for block_event_id, target_event_id, _observed_at in snapshot.calendar_relationship_observations:
        block_group_id = group_by_event.get(block_event_id)
        target_group_id = group_by_event.get(target_event_id)
        if block_group_id is None:
            continue
        if target_group_id is None:
            code = "reservation_target_cancelled" if target_event_id in tombstones else "reservation_target_not_in_window"
            warnings.setdefault(block_group_id, set()).add(code)
            continue
        target_group = group_by_id[target_group_id]
        if all(event.status == EventStatus.CANCELED for event in target_group.events):
            warnings.setdefault(block_group_id, set()).add("reservation_target_cancelled")
            warnings.setdefault(target_group_id, set()).add("reservation_target_cancelled")
            continue
        if any(
            link.block_group_id == block_group_id
            and link.event_group_id == target_group_id
            and link.origin == "rule"
            for link in links
        ):
            continue
        block_group = group_by_id[block_group_id]
        fully_contains = all(
            span_contains(
                block.span,
                calendars.get(block.calendar_id).timezone if calendars.get(block.calendar_id) else None,
                target.span,
                calendars.get(target.calendar_id).timezone if calendars.get(target.calendar_id) else None,
                timezone,
            )
            for block in block_group.events
            for target in target_group.events
        )
        if not fully_contains:
            warnings.setdefault(block_group_id, set()).add("reservation_no_longer_covers_event")
            warnings.setdefault(target_group_id, set()).add("reservation_no_longer_covers_event")

    preferences = tuple(
        (item.event_id, item.scope, item.choice)
        for item in snapshot.calendar_preferences
        if item.choice is not None
    )
    choices = {
        group.id: relevance_for_group(group, preferences)
        for group in groups
    }
    markers = snapshot.calendar_rules.busy_markers
    is_marker_group = {
        group.id: bool(group.events) and all(
            any(marker.casefold() in (event.title or "").casefold() for marker in markers)
            for event in group.events
        )
        for group in groups
    }
    items: dict[str, AgendaItem] = {}
    categories: dict[str, str] = {}
    participations: dict[str, str] = {}
    availabilities: dict[str, bool | None] = {}
    for group in groups:
        responses = group_participation(group)
        busy = group_busy(group)
        all_cancelled = all(event.status == EventStatus.CANCELED for event in group.events)
        is_block = is_marker_group[group.id] or group.id in links_by_block
        relevance = choices[group.id]
        if relevance == RelevanceChoice.IRRELEVANT:
            category = "excluded"
        elif all_cancelled:
            category = "context"
            warnings.setdefault(group.id, set()).add("source_cancelled")
        elif responses == "declined":
            category = "optional"
        elif responses in ("accepted", "provisional") or busy is True or is_block or group.id in links_by_event:
            category = "commitment"
        else:
            category = "context"
        categories[group.id] = category
        participations[group.id] = responses
        availabilities[group.id] = busy
        block_links: list[CalendarBlockLink] = []
        for link in sorted(links_by_event.get(group.id, ()), key=lambda item: (item.block_group_id, item.origin)):
            block = group_by_id[link.block_group_id]
            block_titles = {event.title for event in block.events}
            block_links.append(
                CalendarBlockLink(
                    group_id=block.id,
                    title=next(iter(block_titles)) if len(block_titles) == 1 else None,
                    calendar_names=sorted({calendar_names.get(event.calendar_id, "Unknown calendar") for event in block.events}),
                    variants=[
                        _event_variant(event, calendar_names)
                        for event in sorted(block.events, key=lambda item: (calendar_names.get(item.calendar_id, ""), item.id))
                    ],
                    origin=link.origin,
                    warnings=sorted(warnings.get(block.id, set())),
                )
            )
        if group.disagreement:
            warnings.setdefault(group.id, set()).add("source_variants_disagree")
        items[group.id] = _group_item(
            group,
            calendar_names,
            category,
            responses,
            busy,
            relevance,
            block_links,
            tuple(warnings.get(group.id, set())),
            group.id in uncertain,
            is_block,
        )

    def visible_on_day(group: EventGroup) -> bool:
        return day is None or any(
            event_overlaps_local_day(event.span, day, timezone) for event in group.events
        )

    main: list[AgendaItem] = []
    context: list[AgendaItem] = []
    optional: list[AgendaItem] = []
    excluded: list[AgendaItem] = []
    linked_block_targets = set(links_by_block)
    for group in groups:
        if not visible_on_day(group):
            continue
        item = items[group.id]
        is_block = is_marker_group[group.id] or group.id in links_by_block
        if (
            is_block
            and group.id in linked_block_targets
            and not warnings.get(group.id)
            and not include_linked_blocks
        ):
            continue
        category = categories[group.id]
        if category == "excluded":
            excluded.append(item)
        elif category == "optional":
            optional.append(item)
        elif category == "context" or (is_block and group.id in linked_block_targets):
            context.append(item)
        else:
            main.append(item)

    conflict_pairs: set[tuple[str, str]] = set()
    for link in links:
        conflict_pairs.add(tuple(sorted((link.block_group_id, link.event_group_id))))
    conflicts: list[CalendarConflict] = []
    if include_conflicts:
        candidates = [
            group for group in groups
            if visible_on_day(group)
            and categories[group.id] == "commitment"
            and choices[group.id] != RelevanceChoice.IRRELEVANT
        ]
        bounds: dict[str, tuple[datetime, datetime]] = {}
        for group in candidates:
            intervals = [
                span_bounds_utc(
                    event.span,
                    calendars.get(event.calendar_id).timezone if calendars.get(event.calendar_id) else None,
                    timezone,
                )
                for event in group.events
            ]
            bounds[group.id] = (
                min(start for start, _ in intervals),
                max(end for _, end in intervals),
            )
        ordered = sorted(candidates, key=lambda group: (bounds[group.id][0], group.id))
        for index, first in enumerate(ordered):
            first_start, first_end = bounds[first.id]
            first_busy_values = {event.busy for event in first.events}
            if first_busy_values == {False}:
                continue
            for second in ordered[index + 1:]:
                second_start, second_end = bounds[second.id]
                if second_start >= first_end:
                    break
                if tuple(sorted((first.id, second.id))) in conflict_pairs:
                    continue
                second_busy_values = {event.busy for event in second.events}
                if second_busy_values == {False}:
                    continue
                intersects = any(
                    spans_overlap(
                        left.span,
                        calendars.get(left.calendar_id).timezone if calendars.get(left.calendar_id) else None,
                        right.span,
                        calendars.get(right.calendar_id).timezone if calendars.get(right.calendar_id) else None,
                        timezone,
                    )
                    for left in first.events for right in second.events
                )
                if not intersects:
                    continue
                all_busy = first_busy_values == {True} and second_busy_values == {True}
                unanswered = "provisional" in (participations[first.id], participations[second.id])
                certain = all_busy and not unanswered
                pair = tuple(sorted((first.id, second.id)))
                conflict_id = str(uuid5(NAMESPACE_URL, "calendar-conflict:" + "|".join(pair)))
                conflicts.append(
                    CalendarConflict(
                        id=conflict_id,
                        first_group_id=pair[0],
                        second_group_id=pair[1],
                        certainty="confirmed" if certain else "possible",
                        reason="unanswered_invitation" if unanswered else (
                            "overlapping_busy_events" if certain else "availability_or_time_uncertain"
                        ),
                    )
                )

    uncertain_count = bool(uncertain)
    count_explanation = "calendar_relationships_uncertain" if uncertain_count else None
    return AgendaData(
        main=sorted(main, key=_agenda_order),
        context=sorted(context, key=_agenda_order),
        optional=sorted(optional, key=_agenda_order),
        excluded=sorted(excluded, key=_agenda_order),
        conflicts=sorted(conflicts, key=lambda item: (item.first_group_id, item.second_group_id)),
        contextual_count=len(context),
        optional_count=len(optional),
        event_count=sum(
            1
            for group in groups
            if visible_on_day(group)
            and categories[group.id] == "commitment"
            and not is_marker_group[group.id]
            and group.id not in links_by_block
        ),
        excluded_count=len(excluded),
        count_uncertain=uncertain_count,
        count_explanation=count_explanation,
    )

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


def _count_metric(
    availability: Availability,
    stale: bool,
    value: int,
    uncertain: bool,
) -> Metric:
    if availability == Availability.READY and not uncertain:
        return Metric(value=value, availability=availability, stale=stale)
    return Metric(value=None, availability=availability, stale=stale)


def compose_daily_brief(config: AppConfig, store: SQLiteStore) -> DailyBrief:
    captured_at = datetime.now(UTC)
    snapshot = store.read_snapshot(captured_at)
    timezone = config.timezone
    local_day = captured_at.astimezone(ZoneInfo(timezone)).date() if timezone else None

    active_task_project_ids = list(snapshot.active_task_project_ids)
    today_tasks, optional_tasks, future_tasks, pending_rule_tasks = _task_groups(
        snapshot.tasks.items, local_day, timezone
    )
    today = [_task_item(task) for task in today_tasks]
    optional = [_task_item(task) for task in optional_tasks]
    future = [_task_item(task) for task in future_tasks]
    pending_rules = [_task_item(task) for task in pending_rule_tasks]
    task_availability = snapshot.tasks.availability
    if (
        (pending_rules or not snapshot.issue_coverage.exact_eligibility)
        and task_availability == Availability.READY
    ):
        task_availability = Availability.PARTIAL
    task_reason = (
        ReasonCode.TASK_RULES_NOT_CONFIGURED
        if any(task.status == TaskStatus.UNKNOWN for task in pending_rule_tasks)
        or (
            snapshot.issue_coverage.selected_scopes > 0
            and not snapshot.issue_coverage.exact_eligibility
        )
        else ReasonCode.TIMEZONE_REQUIRED
        if pending_rule_tasks and timezone is None
        else None
    )

    agenda = (
        build_agenda(snapshot, timezone, local_day)
        if local_day is not None and timezone is not None
        else AgendaData(
            main=[],
            context=[],
            optional=[],
            event_count=0,
            excluded=[],
            conflicts=[],
            contextual_count=0,
            optional_count=0,
            excluded_count=0,
            count_uncertain=False,
        )
    )
    timeline_availability = snapshot.events.availability
    timeline_reason = None
    if local_day is not None and timezone is not None:
        timeline_availability = _calendar_availability(
            snapshot.events.source_states,
            local_day,
            timezone,
            bool(agenda.main or agenda.context or agenda.optional or agenda.excluded),
        )
    elif timezone is None and snapshot.events.source_states and timeline_availability in (
        Availability.READY,
        Availability.PARTIAL,
        Availability.PENDING,
    ):
        timeline_availability = Availability.PENDING
        timeline_reason = ReasonCode.TIMEZONE_REQUIRED

    messages = _messages(snapshot)
    message_availability = _section_availability(snapshot.emails.availability, bool(messages))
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
        snapshot.issue_coverage.exact_eligibility,
    )
    calendar_stale = _stale(snapshot.events.source_states)
    event_metric = _count_metric(
        timeline_availability,
        calendar_stale,
        agenda.event_count,
        agenda.count_uncertain,
    )
    context_metric = _count_metric(
        timeline_availability, calendar_stale, agenda.contextual_count, agenda.count_uncertain
    )
    optional_metric = _count_metric(
        timeline_availability, calendar_stale, agenda.optional_count, agenda.count_uncertain
    )
    message_metric = _rule_metric(snapshot.emails.availability, _stale(snapshot.emails.source_states), bool(messages))
    attention_availability, attention_stale = _combined_availability(snapshot, timeline_availability)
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
            events=event_metric,
            context_events=context_metric,
            optional_events=optional_metric,
            tasks=task_metric,
            important_messages=message_metric,
            alerts=Metric(
                value=alert_value,
                availability=attention_availability,
                stale=attention_stale,
            ),
        ),
        timeline=Section(
            data=agenda,
            availability=timeline_availability,
            stale=calendar_stale,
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
                ReasonCode.ATTENTION_RULES_NOT_CONFIGURED if has_source_data else None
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
