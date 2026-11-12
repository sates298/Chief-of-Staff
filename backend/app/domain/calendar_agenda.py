from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time
from typing import Sequence
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from app.domain.calendar_decisions import (
    CalendarRelationshipDecision,
    CalendarRuleSettings,
    DecisionScope,
    RelevanceChoice,
    RelationshipKind,
)
from app.domain.calendars import AllDaySpan, Calendar, CalendarEvent, EventSpan, ParticipationResponse


@dataclass(frozen=True)
class EventGroup:
    id: str
    events: tuple[CalendarEvent, ...]
    disagreement: bool


@dataclass(frozen=True)
class ReservationLink:
    block_group_id: str
    event_group_id: str
    origin: str


def group_identity(events: Sequence[CalendarEvent]) -> str:
    equivalence_keys = {event.equivalence_key for event in events}
    if len(equivalence_keys) == 1 and None not in equivalence_keys:
        identity = f"calendar-equivalence:{next(iter(equivalence_keys))}"
    elif len(events) == 1:
        return events[0].id
    else:
        identity = "calendar-manual-group:" + "|".join(sorted(event.id for event in events))
    return str(uuid5(NAMESPACE_URL, identity))


def _original_key(event: CalendarEvent) -> tuple[str, str] | None:
    if event.original_start is None:
        return None
    value = event.original_start.value
    normalized = value.isoformat() if event.original_start.kind == "date" else value.astimezone(UTC).isoformat()
    return event.original_start.kind, normalized


def _grouping_decision_matches(
    decision: CalendarRelationshipDecision,
    left: CalendarEvent,
    right: CalendarEvent,
    scope: DecisionScope,
) -> bool:
    if decision.scope != scope or decision.kind not in (
        RelationshipKind.EQUIVALENT,
        RelationshipKind.SEPARATE,
    ):
        return False
    if scope == DecisionScope.OCCURRENCE:
        return (
            (decision.left_id == left.id and decision.right_id == right.id)
            or (decision.left_id == right.id and decision.right_id == left.id)
        )
    if (
        left.series_id is None
        or right.series_id is None
        or _original_key(left) is None
        or _original_key(left) != _original_key(right)
    ):
        return False
    return (
        (decision.left_id == left.series_id and decision.right_id == right.series_id)
        or (decision.left_id == right.series_id and decision.right_id == left.series_id)
    )


def _effective_grouping_decision(
    left: CalendarEvent,
    right: CalendarEvent,
    relationships: Sequence[CalendarRelationshipDecision],
) -> bool | None:
    for scope in (DecisionScope.OCCURRENCE, DecisionScope.SERIES):
        applicable = [
            decision for decision in relationships
            if _grouping_decision_matches(decision, left, right, scope)
        ]
        if any(
            decision.kind == RelationshipKind.SEPARATE or not decision.accepted
            for decision in applicable
        ):
            return False
        if any(
            decision.kind == RelationshipKind.EQUIVALENT and decision.accepted
            for decision in applicable
        ):
            return True
    return None


def group_events(
    events: Sequence[CalendarEvent],
    relationships: Sequence[CalendarRelationshipDecision],
) -> tuple[EventGroup, ...]:
    by_id = {event.id: event for event in events}
    parents = {event.id: event.id for event in events}
    members = {event.id: {event.id} for event in events}
    equivalence: dict[str, list[str]] = {}
    by_series: dict[str, list[CalendarEvent]] = {}
    for event in events:
        if event.equivalence_key:
            equivalence.setdefault(event.equivalence_key, []).append(event.id)
        if event.series_id:
            by_series.setdefault(event.series_id, []).append(event)

    verified_pairs: set[tuple[str, str]] = set()
    candidate_pairs: set[tuple[str, str]] = set()
    for values in equivalence.values():
        ordered = sorted(values)
        for item in ordered[1:]:
            pair = tuple(sorted((ordered[0], item)))
            verified_pairs.add(pair)
            candidate_pairs.add(pair)

    for decision in relationships:
        if decision.kind not in (
            RelationshipKind.EQUIVALENT,
            RelationshipKind.SEPARATE,
        ):
            continue
        if decision.scope == DecisionScope.OCCURRENCE:
            if decision.left_id in by_id and decision.right_id in by_id:
                candidate_pairs.add(tuple(sorted((decision.left_id, decision.right_id))))
            continue
        orientations = (
            (decision.left_id, decision.right_id),
            (decision.right_id, decision.left_id),
        )
        for left_series, right_series in orientations:
            for left in by_series.get(left_series, ()):
                for right in by_series.get(right_series, ()):
                    original = _original_key(left)
                    if original is not None and original == _original_key(right):
                        candidate_pairs.add(tuple(sorted((left.id, right.id))))

    edges: set[tuple[str, str]] = set()
    blocked: set[frozenset[str]] = set()
    for first, second in candidate_pairs:
        decision = _effective_grouping_decision(
            by_id[first], by_id[second], relationships
        )
        if decision is False:
            blocked.add(frozenset((first, second)))
        elif decision is True or (first, second) in verified_pairs:
            edges.add((first, second))

    def find(identity: str) -> str:
        root = identity
        while parents[root] != root:
            root = parents[root]
        while parents[identity] != identity:
            next_identity = parents[identity]
            parents[identity] = root
            identity = next_identity
        return root

    for left, right in sorted(edges):
        left_root, right_root = find(left), find(right)
        if left_root == right_root:
            continue
        left_members, right_members = members[left_root], members[right_root]
        if any(
            pair <= left_members | right_members
            and bool(pair & left_members)
            and bool(pair & right_members)
            for pair in blocked
        ):
            continue
        keep, absorb = sorted((left_root, right_root))
        parents[absorb] = keep
        members[keep] |= members.pop(absorb)

    groups: dict[str, list[CalendarEvent]] = {}
    for event in events:
        groups.setdefault(find(event.id), []).append(event)
    result: list[EventGroup] = []
    for grouped_events in groups.values():
        grouped_events.sort(key=lambda event: event.id)
        title_values = {event.title for event in grouped_events}
        spans = {event.span.model_dump_json() for event in grouped_events}
        description_values = {event.description for event in grouped_events}
        identity = group_identity(grouped_events)
        if len(grouped_events) == 1 and grouped_events[0].equivalence_key:
            event = grouped_events[0]
            separated_copy = any(
                frozenset((event.id, other_id)) in blocked
                for other_id in equivalence.get(event.equivalence_key, ())
                if other_id != event.id
            )
            if separated_copy:
                identity = event.id
        result.append(EventGroup(
            id=identity,
            events=tuple(grouped_events),
            disagreement=len(title_values) > 1 or len(spans) > 1 or len(description_values) > 1,
        ))
    return tuple(sorted(result, key=lambda group: group.id))


def span_bounds_utc(
    span: EventSpan,
    calendar_timezone: str | None,
    default_timezone: str,
) -> tuple[datetime, datetime]:
    if isinstance(span, AllDaySpan):
        zone = ZoneInfo(calendar_timezone or default_timezone)
        start = datetime.combine(span.start_date, time.min, tzinfo=zone).astimezone(UTC)
        end = datetime.combine(span.end_date_exclusive, time.min, tzinfo=zone).astimezone(UTC)
        return start, end
    return span.start_at.astimezone(UTC), span.end_at.astimezone(UTC)


def _span_bounds(
    span: EventSpan,
    calendar_timezone: str | None,
    default_timezone: str,
) -> tuple[datetime, datetime]:
    return span_bounds_utc(span, calendar_timezone, default_timezone)


def spans_overlap(
    first: EventSpan,
    first_timezone: str | None,
    second: EventSpan,
    second_timezone: str | None,
    default_timezone: str,
) -> bool:
    first_start, first_end = _span_bounds(first, first_timezone, default_timezone)
    second_start, second_end = _span_bounds(second, second_timezone, default_timezone)
    return first_start < second_end and second_start < first_end


def span_contains(
    outer: EventSpan,
    outer_timezone: str | None,
    inner: EventSpan,
    inner_timezone: str | None,
    default_timezone: str,
) -> bool:
    outer_start, outer_end = _span_bounds(outer, outer_timezone, default_timezone)
    inner_start, inner_end = _span_bounds(inner, inner_timezone, default_timezone)
    return outer_start <= inner_start and inner_end <= outer_end


def _matches_marker(event: CalendarEvent, markers: Sequence[str]) -> bool:
    title = (event.title or "").casefold()
    return any(marker.casefold() in title for marker in markers)

def _reservation_decision_matches(
    decision: CalendarRelationshipDecision,
    block: EventGroup,
    target: EventGroup,
    scope: DecisionScope,
) -> bool:
    if decision.scope != scope or decision.kind == RelationshipKind.EQUIVALENT:
        return False
    for block_event in block.events:
        for target_event in target.events:
            if scope == DecisionScope.OCCURRENCE:
                left_id, right_id = block_event.id, target_event.id
                if decision.kind == RelationshipKind.SEPARATE:
                    if (decision.left_id, decision.right_id) in (
                        (left_id, right_id),
                        (right_id, left_id),
                    ):
                        return True
                elif decision.left_id == left_id and decision.right_id == right_id:
                    return True
                continue
            original = _original_key(block_event)
            if (
                original is None
                or original != _original_key(target_event)
                or block_event.series_id is None
                or target_event.series_id is None
            ):
                continue
            left_id, right_id = block_event.series_id, target_event.series_id
            if decision.kind == RelationshipKind.SEPARATE:
                if (decision.left_id, decision.right_id) in (
                    (left_id, right_id),
                    (right_id, left_id),
                ):
                    return True
            elif decision.left_id == left_id and decision.right_id == right_id:
                return True
    return False


def _effective_reservation_decision(
    block: EventGroup,
    target: EventGroup,
    relationships: Sequence[CalendarRelationshipDecision],
) -> bool | None:
    for scope in (DecisionScope.OCCURRENCE, DecisionScope.SERIES):
        applicable = [
            decision for decision in relationships
            if _reservation_decision_matches(decision, block, target, scope)
        ]
        if any(
            decision.kind == RelationshipKind.SEPARATE
            or (decision.kind == RelationshipKind.RESERVES and not decision.accepted)
            for decision in applicable
        ):
            return False
        if any(
            decision.kind == RelationshipKind.RESERVES and decision.accepted
            for decision in applicable
        ):
            return True
    return None


def merge_reservation_links(
    *link_groups: Sequence[ReservationLink],
) -> tuple[ReservationLink, ...]:
    chosen: dict[tuple[str, str], ReservationLink] = {}
    for links in link_groups:
        for link in links:
            pair = (link.block_group_id, link.event_group_id)
            previous = chosen.get(pair)
            if previous is None or link.origin == "manual":
                chosen[pair] = link
    return tuple(chosen[pair] for pair in sorted(chosen))


def infer_reservations(
    groups: Sequence[EventGroup],
    calendars: Sequence[Calendar],
    settings: CalendarRuleSettings,
    selections: Sequence[tuple[str, bool]],
    default_timezone: str,
    relationships: Sequence[CalendarRelationshipDecision] = (),
) -> tuple[tuple[ReservationLink, ...], dict[str, tuple[str, ...]]]:
    if not settings.busy_rule_enabled or not settings.busy_markers:
        return (), {}
    calendar_zones = {calendar.id: calendar.timezone for calendar in calendars}
    group_by_id = {group.id: group for group in groups}
    participating = {calendar_id for calendar_id, enabled in selections if enabled}
    scoped = set(settings.calendar_scope) or participating
    scope = participating & scoped
    active = {
        group.id: tuple(event for event in group.events if event.calendar_id in scope)
        for group in groups
    }
    active = {identity: values for identity, values in active.items() if values}
    markers: dict[str, bool] = {}
    ambiguous: dict[str, tuple[str, ...]] = {}
    bounds: dict[str, tuple[datetime, datetime, datetime, datetime]] = {}
    for identity, values in active.items():
        matches = tuple(_matches_marker(event, settings.busy_markers) for event in values)
        markers[identity] = all(matches)
        if any(matches) and not all(matches):
            ambiguous[identity] = ("busy_marker_disagreement",)
        spans = [
            span_bounds_utc(
                event.span,
                calendar_zones.get(event.calendar_id),
                default_timezone,
            )
            for event in values
        ]
        starts = [start for start, _ in spans]
        ends = [end for _, end in spans]
        bounds[identity] = (min(starts), max(ends), max(starts), min(ends))

    block_ids = [identity for identity, is_marker in markers.items() if is_marker]
    links: list[ReservationLink] = []
    for block_id in block_ids:
        if block_id in ambiguous:
            continue
        block_start, block_end = bounds[block_id][2:]
        for target_id in active:
            if target_id == block_id or markers.get(target_id) or target_id in ambiguous:
                continue
            target_start, target_end = bounds[target_id][:2]
            if block_start <= target_start and target_end <= block_end:
                decision = _effective_reservation_decision(
                    group_by_id[block_id], group_by_id[target_id], relationships
                )
                if decision is None:
                    links.append(ReservationLink(block_id, target_id, "rule"))
    return tuple(sorted(links, key=lambda item: (item.block_group_id, item.event_group_id))), ambiguous


def add_manual_reservations(
    groups: Sequence[EventGroup],
    relationships: Sequence[CalendarRelationshipDecision],
) -> tuple[ReservationLink, ...]:
    event_groups = {event.id: group.id for group in groups for event in group.events}
    group_by_id = {group.id: group for group in groups}
    series_events: dict[str, list[CalendarEvent]] = {}
    for group in groups:
        for event in group.events:
            if event.series_id:
                series_events.setdefault(event.series_id, []).append(event)

    candidates: set[tuple[str, str]] = set()
    for decision in relationships:
        if decision.kind != RelationshipKind.RESERVES or not decision.accepted:
            continue
        if decision.scope == DecisionScope.OCCURRENCE:
            block_group = event_groups.get(decision.left_id)
            target_group = event_groups.get(decision.right_id)
            if block_group and target_group and block_group != target_group:
                candidates.add((block_group, target_group))
            continue
        for block in series_events.get(decision.left_id, ()):
            for target in series_events.get(decision.right_id, ()):
                original = _original_key(block)
                if original is None or original != _original_key(target):
                    continue
                block_group, target_group = event_groups[block.id], event_groups[target.id]
                if block_group != target_group:
                    candidates.add((block_group, target_group))

    return tuple(
        ReservationLink(block_id, target_id, "manual")
        for block_id, target_id in sorted(candidates)
        if _effective_reservation_decision(
            group_by_id[block_id], group_by_id[target_id], relationships
        ) is True
    )


def relevance_for_group(
    group: EventGroup,
    preferences: Sequence[tuple[str, DecisionScope, RelevanceChoice]],
) -> RelevanceChoice | None:
    entries = {(identity, scope): choice for identity, scope, choice in preferences}
    group_choice = entries.get((group.id, DecisionScope.OCCURRENCE))
    if group_choice is not None:
        return group_choice
    occurrence = {entries[(event.id, DecisionScope.OCCURRENCE)] for event in group.events if (event.id, DecisionScope.OCCURRENCE) in entries}
    if len(occurrence) == 1:
        return next(iter(occurrence))
    if len(occurrence) > 1:
        return None
    series = {entries[(event.series_id, DecisionScope.SERIES)] for event in group.events if event.series_id and (event.series_id, DecisionScope.SERIES) in entries}
    return next(iter(series)) if len(series) == 1 else None


def group_participation(group: EventGroup) -> str:
    responses = {event.participation for event in group.events if event.participation is not None}
    if ParticipationResponse.ACCEPTED in responses:
        return "accepted"
    if responses & {ParticipationResponse.NEEDS_ACTION, ParticipationResponse.TENTATIVE}:
        return "provisional"
    if responses and responses == {ParticipationResponse.DECLINED}:
        return "declined"
    return "unknown"


def group_busy(group: EventGroup) -> bool | None:
    values = {event.busy for event in group.events}
    if True in values:
        return True
    if values == {False}:
        return False
    return None
