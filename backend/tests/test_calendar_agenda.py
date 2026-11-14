from datetime import UTC, date, datetime
import unittest

from app.daily_brief.service import build_agenda
from app.domain.calendar_agenda import (
    add_manual_reservations,
    group_busy,
    group_events,
    group_participation,
    infer_reservations,
    relevance_for_group,
    span_contains,
)
from app.domain.common import Availability, DateValue, DomainSnapshot, InstantValue, SourceRef, entity_id
from app.persistence.sqlite import SQLiteSnapshot
from app.domain.issues import IssueCoverage
from app.domain.calendar_decisions import (
    CalendarRelationshipDecision,
    CalendarRelevanceDecision,
    CalendarRuleSettings,
    CalendarSourceSelection,
    DecisionScope,
    RelevanceChoice,
    RelationshipKind,
)
from app.domain.calendars import (
    AllDaySpan,
    Calendar,
    CalendarEvent,
    EventStatus,
    ParticipationResponse,
    TimedSpan,
)


def make_calendar(account_id: str, external_id: str = "primary") -> Calendar:
    source = SourceRef(
        account_id=account_id,
        resource_kind="calendar",
        namespace="calendar-list",
        external_id=external_id,
    )
    return Calendar(
        id=entity_id(source),
        source=source,
        name=external_id,
        timezone="Europe/Warsaw",
    )


def make_event(
    calendar: Calendar,
    external_id: str,
    *,
    title: str = "Event",
    start: datetime = datetime(2026, 11, 7, 10, tzinfo=UTC),
    end: datetime = datetime(2026, 11, 7, 11, tzinfo=UTC),
    participation: ParticipationResponse | None = None,
    busy: bool | None = None,
    equivalence_key: str | None = None,
    series_id: str | None = None,
    original_start: DateValue | InstantValue | None = None,
    span: TimedSpan | AllDaySpan | None = None,
) -> CalendarEvent:
    source = SourceRef(
        account_id=calendar.source.account_id,
        resource_kind="calendar_event",
        namespace=calendar.source.external_id,
        external_id=external_id,
    )
    return CalendarEvent(
        id=entity_id(source),
        source=source,
        calendar_id=calendar.id,
        title=title,
        span=span or TimedSpan(start_at=start, end_at=end),
        status=EventStatus.CONFIRMED,
        participation=participation,
        busy=busy,
        equivalence_key=equivalence_key,
        series_id=series_id,
        original_start=original_start,
    )

def make_snapshot(
    calendars: tuple[Calendar, ...],
    events: tuple[CalendarEvent, ...],
    *,
    rules: CalendarRuleSettings | None = None,
    preferences: tuple[CalendarRelevanceDecision, ...] = (),
    relationships: tuple[CalendarRelationshipDecision, ...] = (),
    tombstones: frozenset[str] = frozenset(),
    observations: tuple[tuple[str, str, str], ...] = (),
) -> SQLiteSnapshot:
    captured = datetime(2026, 11, 7, 9, tzinfo=UTC)
    empty = DomainSnapshot(
        items=[],
        source_states=[],
        availability=Availability.NOT_CONFIGURED,
        snapshot_at=captured,
    )
    return SQLiteSnapshot(
        tasks=empty,
        calendars=DomainSnapshot(
            items=list(calendars),
            source_states=[],
            availability=Availability.READY,
            snapshot_at=captured,
        ),
        events=DomainSnapshot(
            items=list(events),
            source_states=[],
            availability=Availability.READY,
            snapshot_at=captured,
        ),
        emails=empty,
        projects=(),
        issue_coverage=IssueCoverage(),
        active_task_project_ids=(),
        calendar_rules=rules or CalendarRuleSettings(),
        calendar_selections=tuple(
            CalendarSourceSelection(
                account_id=calendar.source.account_id,
                calendar_external_id=calendar.source.external_id,
                selected=True,
                participating=True,
            )
            for calendar in calendars
        ),
        calendar_preferences=preferences,
        calendar_relationships=relationships,
        calendar_tombstones=tombstones,
        calendar_relationship_observations=observations,
    )


class CalendarAgendaBehaviorTests(unittest.TestCase):
    def test_only_verified_equivalence_groups_copies_not_title_and_time(self) -> None:
        first_calendar = make_calendar("account-a")
        second_calendar = make_calendar("account-b")
        first = make_event(first_calendar, "event-a", equivalence_key="google:uid:single")
        copy = make_event(second_calendar, "event-b", equivalence_key="google:uid:single")
        unrelated = make_event(second_calendar, "event-c")

        groups = group_events((first, copy, unrelated), ())

        copy_group = next(group for group in groups if len(group.events) == 2)
        self.assertEqual({event.id for event in copy_group.events}, {first.id, copy.id})
        self.assertTrue(any(group.events == (unrelated,) for group in groups))

        separated = group_events(
            (first, copy),
            (
                CalendarRelationshipDecision(
                    left_id=first.id,
                    right_id=copy.id,
                    kind=RelationshipKind.SEPARATE,
                ),
            ),
        )
        self.assertEqual(len(separated), 2)
        self.assertEqual({group.id for group in separated}, {first.id, copy.id})

    def test_explicit_separate_pair_blocks_indirect_equivalence_merge(self) -> None:
        calendar = make_calendar("account-a")
        first = make_event(calendar, "a", equivalence_key="verified-a")
        middle = make_event(calendar, "b", equivalence_key="verified-b")
        last = make_event(calendar, "c", equivalence_key="verified-c")
        decisions = (
            CalendarRelationshipDecision(
                left_id=first.id, right_id=middle.id, kind=RelationshipKind.EQUIVALENT
            ),
            CalendarRelationshipDecision(
                left_id=middle.id, right_id=last.id, kind=RelationshipKind.EQUIVALENT
            ),
            CalendarRelationshipDecision(
                left_id=first.id, right_id=last.id, kind=RelationshipKind.SEPARATE
            ),
        )

        groups = group_events((first, middle, last), decisions)

        self.assertEqual(len(groups), 2)
        self.assertFalse(any({first.id, last.id} <= {event.id for event in group.events} for group in groups))

    def test_busy_rule_requires_full_containment_and_honors_negative_decision(self) -> None:
        calendar = make_calendar("account-a")
        block = make_event(
            calendar,
            "busy",
            title="Family Busy block",
            start=datetime(2026, 11, 7, 8, tzinfo=UTC),
            end=datetime(2026, 11, 7, 12, tzinfo=UTC),
        )
        contained = make_event(
            calendar,
            "contained",
            start=datetime(2026, 11, 7, 9, tzinfo=UTC),
            end=datetime(2026, 11, 7, 10, tzinfo=UTC),
        )
        partial = make_event(
            calendar,
            "partial",
            start=datetime(2026, 11, 7, 11, tzinfo=UTC),
            end=datetime(2026, 11, 7, 13, tzinfo=UTC),
        )
        touching = make_event(
            calendar,
            "touching",
            start=datetime(2026, 11, 7, 12, tzinfo=UTC),
            end=datetime(2026, 11, 7, 13, tzinfo=UTC),
        )
        groups = group_events((block, contained, partial, touching), ())
        inferred, _ = infer_reservations(
            groups,
            (calendar,),
            CalendarRuleSettings(),
            ((calendar.id, True),),
            "Europe/Warsaw",
        )
        self.assertEqual([(link.block_group_id, link.event_group_id) for link in inferred], [(block.id, contained.id)])

        rejected = CalendarRelationshipDecision(
            left_id=block.id,
            right_id=contained.id,
            kind=RelationshipKind.RESERVES,
            accepted=False,
        )
        inferred_after_rejection, _ = infer_reservations(
            groups,
            (calendar,),
            CalendarRuleSettings(),
            ((calendar.id, True),),
            "Europe/Warsaw",
            (rejected,),
        )
        self.assertEqual(inferred_after_rejection, ())
        reset_inference, _ = infer_reservations(
            groups,
            (calendar,),
            CalendarRuleSettings(),
            ((calendar.id, True),),
            "Europe/Warsaw",
        )
        self.assertEqual(reset_inference, inferred)

    def test_series_rejection_suppresses_matching_occurrence_rule_link(self) -> None:
        calendar = make_calendar("account-a")
        original = InstantValue(value=datetime(2026, 11, 7, 10, tzinfo=UTC))
        block = make_event(
            calendar,
            "series-block",
            title="Busy series block",
            start=datetime(2026, 11, 7, 8, tzinfo=UTC),
            end=datetime(2026, 11, 7, 12, tzinfo=UTC),
            series_id="block-series",
            original_start=original,
        )
        target = make_event(
            calendar,
            "series-target",
            start=datetime(2026, 11, 7, 9, tzinfo=UTC),
            end=datetime(2026, 11, 7, 10, tzinfo=UTC),
            series_id="event-series",
            original_start=original,
        )
        groups = group_events((block, target), ())
        rejection = CalendarRelationshipDecision(
            left_id="block-series",
            right_id="event-series",
            kind=RelationshipKind.RESERVES,
            scope=DecisionScope.SERIES,
            accepted=False,
        )

        inferred, _ = infer_reservations(
            groups,
            (calendar,),
            CalendarRuleSettings(),
            ((calendar.id, True),),
            "Europe/Warsaw",
            (rejection,),
        )

        self.assertEqual(inferred, ())

    def test_occurrence_rejection_overrides_accepted_series_reservation(self) -> None:
        calendar = make_calendar("account-a")
        original = InstantValue(value=datetime(2026, 11, 7, 9, tzinfo=UTC))
        block = make_event(
            calendar, "block", title="Busy block",
            start=datetime(2026, 11, 7, 8, tzinfo=UTC),
            end=datetime(2026, 11, 7, 12, tzinfo=UTC),
            series_id="busy-series", original_start=original,
        )
        target = make_event(
            calendar, "target", series_id="meeting-series", original_start=original,
        )
        groups = group_events((block, target), ())
        decisions = (
            CalendarRelationshipDecision(
                left_id="busy-series", right_id="meeting-series",
                kind=RelationshipKind.RESERVES, scope=DecisionScope.SERIES,
            ),
            CalendarRelationshipDecision(
                left_id=block.id, right_id=target.id,
                kind=RelationshipKind.RESERVES, accepted=False,
            ),
        )

        inferred, _ = infer_reservations(
            groups, (calendar,), CalendarRuleSettings(), ((calendar.id, True),),
            "Europe/Warsaw", decisions,
        )

        self.assertEqual(inferred, ())
        self.assertEqual(add_manual_reservations(groups, decisions), ())

    def test_occurrence_acceptance_overrides_rejected_series_reservation(self) -> None:
        calendar = make_calendar("account-a")
        original = InstantValue(value=datetime(2026, 11, 7, 9, tzinfo=UTC))
        block = make_event(
            calendar, "block", title="Busy block",
            start=datetime(2026, 11, 7, 8, tzinfo=UTC),
            end=datetime(2026, 11, 7, 12, tzinfo=UTC),
            series_id="busy-series", original_start=original,
        )
        target = make_event(
            calendar, "target", series_id="meeting-series", original_start=original,
        )
        groups = group_events((block, target), ())
        decisions = (
            CalendarRelationshipDecision(
                left_id="busy-series", right_id="meeting-series",
                kind=RelationshipKind.RESERVES, scope=DecisionScope.SERIES,
                accepted=False,
            ),
            CalendarRelationshipDecision(
                left_id=block.id, right_id=target.id, kind=RelationshipKind.RESERVES,
            ),
        )

        manual = add_manual_reservations(groups, decisions)
        inferred, _ = infer_reservations(
            groups, (calendar,), CalendarRuleSettings(), ((calendar.id, True),),
            "Europe/Warsaw", decisions,
        )

        self.assertEqual(len(manual), 1)
        self.assertEqual(manual[0].origin, "manual")
        self.assertEqual(inferred, ())

    def test_same_scope_separation_vetoes_positive_reservation_until_removed(self) -> None:
        calendar = make_calendar("account-a")
        block = make_event(
            calendar, "block", title="Busy block",
            start=datetime(2026, 11, 7, 8, tzinfo=UTC),
            end=datetime(2026, 11, 7, 12, tzinfo=UTC),
        )
        target = make_event(calendar, "target")
        groups = group_events((block, target), ())
        accepted = CalendarRelationshipDecision(
            left_id=block.id, right_id=target.id, kind=RelationshipKind.RESERVES,
        )
        separate = CalendarRelationshipDecision(
            left_id=block.id, right_id=target.id, kind=RelationshipKind.SEPARATE,
        )

        self.assertEqual(add_manual_reservations(groups, (accepted, separate)), ())
        inferred, _ = infer_reservations(
            groups,
            (calendar,),
            CalendarRuleSettings(),
            ((calendar.id, True),),
            "Europe/Warsaw",
            (accepted, separate),
        )
        self.assertEqual(inferred, ())
        allowed_after_reset = add_manual_reservations(groups, (accepted,))
        self.assertEqual(len(allowed_after_reset), 1)
        self.assertEqual(allowed_after_reset[0].origin, "manual")

    def test_occurrence_separation_across_verified_copies_vetoes_until_reset(self) -> None:
        company = make_calendar("account-company", "company")
        family = make_calendar("account-family", "family")
        original = InstantValue(value=datetime(2026, 11, 7, 9, tzinfo=UTC))
        company_block = make_event(
            company, "company-block", title="Company Busy",
            start=datetime(2026, 11, 7, 8, tzinfo=UTC),
            end=datetime(2026, 11, 7, 12, tzinfo=UTC),
            equivalence_key="verified-busy-copy", series_id="busy-series",
            original_start=original,
        )
        family_block = make_event(
            family, "family-block", title="Family Busy",
            start=datetime(2026, 11, 7, 8, tzinfo=UTC),
            end=datetime(2026, 11, 7, 12, tzinfo=UTC),
            equivalence_key="verified-busy-copy", series_id="busy-series",
            original_start=original,
        )
        company_meeting = make_event(
            company, "company-meeting", title="Lecture",
            equivalence_key="verified-meeting-copy", series_id="meeting-series",
            original_start=original,
        )
        family_meeting = make_event(
            family, "family-meeting", title="Lecture",
            equivalence_key="verified-meeting-copy", series_id="meeting-series",
            original_start=original,
        )
        decisions = (
            CalendarRelationshipDecision(
                left_id="busy-series", right_id="meeting-series",
                kind=RelationshipKind.RESERVES, scope=DecisionScope.SERIES,
            ),
            CalendarRelationshipDecision(
                left_id=company_block.id, right_id=family_meeting.id,
                kind=RelationshipKind.SEPARATE,
            ),
        )
        events = (company_block, family_block, company_meeting, family_meeting)
        groups = group_events(events, decisions)

        suppressed, _ = infer_reservations(
            groups, (company, family), CalendarRuleSettings(),
            ((company.id, True), (family.id, True)), "Europe/Warsaw", decisions,
        )
        reset_groups = group_events(events, ())
        after_reset, _ = infer_reservations(
            reset_groups, (company, family), CalendarRuleSettings(),
            ((company.id, True), (family.id, True)), "Europe/Warsaw",
        )

        self.assertEqual(suppressed, ())
        self.assertEqual(len(after_reset), 1)

    def test_series_reservation_matches_only_equal_original_occurrences(self) -> None:
        calendar = make_calendar("account-a")
        first_original = InstantValue(value=datetime(2026, 11, 7, 9, tzinfo=UTC))
        second_original = InstantValue(value=datetime(2026, 11, 8, 9, tzinfo=UTC))
        blocks = (
            make_event(
                calendar, "block-1", title="Busy block",
                start=datetime(2026, 11, 7, 8, tzinfo=UTC),
                end=datetime(2026, 11, 7, 12, tzinfo=UTC),
                series_id="busy-series", original_start=first_original,
            ),
            make_event(
                calendar, "block-2", title="Busy block",
                start=datetime(2026, 11, 8, 8, tzinfo=UTC),
                end=datetime(2026, 11, 8, 12, tzinfo=UTC),
                series_id="busy-series", original_start=second_original,
            ),
        )
        targets = (
            make_event(calendar, "meeting-1", series_id="meeting-series", original_start=first_original),
            make_event(
                calendar, "meeting-2",
                start=datetime(2026, 11, 8, 9, tzinfo=UTC),
                end=datetime(2026, 11, 8, 10, tzinfo=UTC),
                series_id="meeting-series", original_start=second_original,
            ),
        )
        decision = CalendarRelationshipDecision(
            left_id="busy-series", right_id="meeting-series",
            kind=RelationshipKind.RESERVES, scope=DecisionScope.SERIES,
        )

        links = add_manual_reservations(
            group_events((*blocks, *targets), ()), (decision,),
        )

        self.assertEqual(
            {(link.block_group_id, link.event_group_id) for link in links},
            {(blocks[0].id, targets[0].id), (blocks[1].id, targets[1].id)},
        )

    def test_two_busy_blocks_reserve_one_accepted_event_without_counting_blocks(self) -> None:
        company = make_calendar("account-company", "company")
        family = make_calendar("account-family", "family")
        lecture = make_event(
            company, "lecture", title="Lecture",
            start=datetime(2026, 11, 7, 9, tzinfo=UTC),
            end=datetime(2026, 11, 7, 10, tzinfo=UTC),
            participation=ParticipationResponse.ACCEPTED,
        )
        company_block = make_event(
            company, "company-busy", title="Company Busy",
            start=datetime(2026, 11, 7, 8, tzinfo=UTC),
            end=datetime(2026, 11, 7, 12, tzinfo=UTC),
        )
        family_block = make_event(
            family, "family-busy", title="Family Busy",
            start=datetime(2026, 11, 7, 7, tzinfo=UTC),
            end=datetime(2026, 11, 7, 13, tzinfo=UTC),
        )

        agenda = build_agenda(
            make_snapshot(
                (company, family), (lecture, company_block, family_block),
            ),
            "Europe/Warsaw", date(2026, 11, 7),
        )

        self.assertEqual(agenda.event_count, 1)
        self.assertEqual([item.id for item in agenda.main], [lecture.id])
        linked = agenda.main[0].linked_blocks
        self.assertEqual({item.group_id for item in linked}, {company_block.id, family_block.id})
        spans = {item.group_id: item.variants[0].span for item in linked}
        self.assertEqual(spans[company_block.id].start_at, company_block.span.start_at)
        self.assertEqual(spans[company_block.id].end_at, company_block.span.end_at)
        self.assertEqual(spans[family_block.id].start_at, family_block.span.start_at)
        self.assertEqual(spans[family_block.id].end_at, family_block.span.end_at)

    def test_one_busy_block_reserves_two_overlapping_meetings_and_keeps_their_conflict(self) -> None:
        calendar = make_calendar("account-a")
        block = make_event(
            calendar, "busy", title="Busy block",
            start=datetime(2026, 11, 7, 8, tzinfo=UTC),
            end=datetime(2026, 11, 7, 12, tzinfo=UTC),
        )
        first = make_event(
            calendar, "first",
            start=datetime(2026, 11, 7, 9, tzinfo=UTC),
            end=datetime(2026, 11, 7, 10, tzinfo=UTC),
            participation=ParticipationResponse.ACCEPTED,
        )
        second = make_event(
            calendar, "second",
            start=datetime(2026, 11, 7, 9, 30, tzinfo=UTC),
            end=datetime(2026, 11, 7, 10, 30, tzinfo=UTC),
            participation=ParticipationResponse.ACCEPTED,
        )

        agenda = build_agenda(
            make_snapshot((calendar,), (block, first, second)),
            "Europe/Warsaw", date(2026, 11, 7),
        )

        self.assertEqual(agenda.event_count, 2)
        self.assertEqual({item.id for item in agenda.main}, {first.id, second.id})
        self.assertEqual(len(agenda.conflicts), 1)
        self.assertEqual(
            {agenda.conflicts[0].first_group_id, agenda.conflicts[0].second_group_id},
            {first.id, second.id},
        )

    def test_manual_reservation_replaces_matching_rule_link_once(self) -> None:
        calendar = make_calendar("account-a")
        block = make_event(
            calendar, "busy", title="Busy block",
            start=datetime(2026, 11, 7, 8, tzinfo=UTC),
            end=datetime(2026, 11, 7, 12, tzinfo=UTC),
        )
        target = make_event(
            calendar, "target",
            participation=ParticipationResponse.ACCEPTED,
        )
        manual = CalendarRelationshipDecision(
            left_id=block.id, right_id=target.id, kind=RelationshipKind.RESERVES,
        )

        agenda = build_agenda(
            make_snapshot((calendar,), (block, target), relationships=(manual,)),
            "Europe/Warsaw", date(2026, 11, 7),
        )

        target_item = next(item for item in agenda.main if item.id == target.id)
        self.assertEqual(len(target_item.linked_blocks), 1)
        self.assertEqual(target_item.linked_blocks[0].origin, "manual")

    def test_occurrence_decision_overrides_series_separation_only_for_that_copy_pair(self) -> None:
        first_calendar = make_calendar("account-a")
        second_calendar = make_calendar("account-b")
        first_original = InstantValue(value=datetime(2026, 11, 7, 9, tzinfo=UTC))
        second_original = InstantValue(value=datetime(2026, 11, 8, 9, tzinfo=UTC))
        left_first = make_event(
            first_calendar, "left-first", equivalence_key="verified-first",
            series_id="left-series", original_start=first_original,
        )
        right_first = make_event(
            second_calendar, "right-first", equivalence_key="verified-first",
            series_id="right-series", original_start=first_original,
        )
        left_second = make_event(
            first_calendar, "left-second", equivalence_key="verified-second",
            series_id="left-series", original_start=second_original,
        )
        right_second = make_event(
            second_calendar, "right-second", equivalence_key="verified-second",
            series_id="right-series", original_start=second_original,
        )
        relationships = (
            CalendarRelationshipDecision(
                left_id="left-series", right_id="right-series",
                kind=RelationshipKind.SEPARATE, scope=DecisionScope.SERIES,
            ),
            CalendarRelationshipDecision(
                left_id=left_first.id, right_id=right_first.id,
                kind=RelationshipKind.EQUIVALENT, scope=DecisionScope.OCCURRENCE,
            ),
        )

        groups = group_events(
            (left_first, right_first, left_second, right_second), relationships,
        )

        self.assertTrue(any({left_first.id, right_first.id} <= {event.id for event in group.events} for group in groups))
        self.assertFalse(any({left_second.id, right_second.id} <= {event.id for event in group.events} for group in groups))

    def test_verified_copy_marker_disagreement_remains_uncertain(self) -> None:
        first_calendar = make_calendar("account-a")
        second_calendar = make_calendar("account-b")
        busy_copy = make_event(
            first_calendar, "busy-copy", title="Busy block",
            equivalence_key="verified-disagreement",
        )
        ordinary_copy = make_event(
            second_calendar, "ordinary-copy", title="Meeting",
            equivalence_key="verified-disagreement",
        )
        target = make_event(first_calendar, "target")
        groups = group_events((busy_copy, ordinary_copy, target), ())
        disputed = next(group for group in groups if len(group.events) == 2)

        links, uncertain = infer_reservations(
            groups, (first_calendar, second_calendar), CalendarRuleSettings(),
            ((first_calendar.id, True), (second_calendar.id, True)), "Europe/Warsaw",
        )

        self.assertEqual(links, ())
        self.assertEqual(uncertain[disputed.id], ("busy_marker_disagreement",))

    def test_all_day_containment_uses_calendar_zone_across_dst(self) -> None:
        calendar = make_calendar("account-a")
        all_day = AllDaySpan(start_date=date(2026, 3, 29), end_date_exclusive=date(2026, 3, 30))
        timed = TimedSpan(
            start_at=datetime(2026, 3, 29, 1, 30, tzinfo=UTC),
            end_at=datetime(2026, 3, 29, 2, 30, tzinfo=UTC),
        )

        self.assertTrue(span_contains(all_day, calendar.timezone, timed, None, "Europe/Warsaw"))

    def test_reservation_links_are_many_to_many_without_merging_event_groups(self) -> None:
        calendar = make_calendar("account-a")
        block = make_event(calendar, "block", title="Busy block")
        first = make_event(calendar, "first")
        second = make_event(calendar, "second")
        decisions = (
            CalendarRelationshipDecision(left_id=block.id, right_id=first.id, kind=RelationshipKind.RESERVES),
            CalendarRelationshipDecision(left_id=block.id, right_id=second.id, kind=RelationshipKind.RESERVES),
        )

        groups = group_events((block, first, second), decisions)
        links = add_manual_reservations(groups, decisions)

        self.assertEqual(len(groups), 3)
        self.assertEqual(len(links), 2)
        self.assertEqual({link.block_group_id for link in links}, {block.id})
        self.assertEqual({link.event_group_id for link in links}, {first.id, second.id})

    def test_acceptance_and_availability_are_independent_across_copies(self) -> None:
        first_calendar = make_calendar("account-a")
        second_calendar = make_calendar("account-b")
        accepted_free = make_event(
            first_calendar,
            "accepted",
            equivalence_key="google:uid:single",
            participation=ParticipationResponse.ACCEPTED,
            busy=False,
        )
        declined_busy = make_event(
            second_calendar,
            "declined",
            equivalence_key="google:uid:single",
            participation=ParticipationResponse.DECLINED,
            busy=True,
        )
        group = group_events((accepted_free, declined_busy), ())[0]

        accepted_group = group_events((accepted_free,), ())[0]
        self.assertEqual(group_participation(accepted_group), "accepted")
        self.assertFalse(group_busy(accepted_group))
        self.assertEqual(group_participation(group), "accepted")
        self.assertTrue(group_busy(group))
        unanswered = make_event(first_calendar, "unanswered")
        unanswered_group = group_events((unanswered,), ())[0]
        self.assertEqual(group_participation(unanswered_group), "unknown")
        self.assertIsNone(group_busy(unanswered_group))
        invitation = make_event(
            first_calendar,
            "invitation",
            participation=ParticipationResponse.NEEDS_ACTION,
            busy=True,
        )
        self.assertEqual(group_participation(group_events((invitation,), ())[0]), "provisional")

    def test_occurrence_relevance_overrides_series_preference(self) -> None:
        calendar = make_calendar("account-a")
        event = make_event(calendar, "series-occurrence", series_id="series-1")
        group = group_events((event,), ())[0]

        self.assertEqual(
            relevance_for_group(
                group,
                (
                    ("series-1", DecisionScope.SERIES, RelevanceChoice.RELEVANT),
                    (event.id, DecisionScope.OCCURRENCE, RelevanceChoice.IRRELEVANT),
                ),
            ),
            RelevanceChoice.IRRELEVANT,
        )

    def test_agenda_counts_commitments_and_suppresses_only_linked_block_conflict(self) -> None:
        calendar = make_calendar("account-a")
        block = make_event(
            calendar,
            "block",
            title="Busy travel",
            start=datetime(2026, 11, 7, 8, tzinfo=UTC),
            end=datetime(2026, 11, 7, 14, tzinfo=UTC),
            busy=True,
        )
        target = make_event(
            calendar,
            "target",
            start=datetime(2026, 11, 7, 9, tzinfo=UTC),
            end=datetime(2026, 11, 7, 10, tzinfo=UTC),
            participation=ParticipationResponse.ACCEPTED,
            busy=True,
        )
        unrelated = make_event(
            calendar,
            "unrelated",
            start=datetime(2026, 11, 7, 13, tzinfo=UTC),
            end=datetime(2026, 11, 7, 15, tzinfo=UTC),
            participation=ParticipationResponse.ACCEPTED,
            busy=True,
        )
        declined = make_event(
            calendar,
            "declined",
            start=datetime(2026, 11, 7, 9, 30, tzinfo=UTC),
            end=datetime(2026, 11, 7, 10, 30, tzinfo=UTC),
            participation=ParticipationResponse.DECLINED,
            busy=True,
        )
        excluded = make_event(
            calendar,
            "excluded",
            start=datetime(2026, 11, 7, 9, 30, tzinfo=UTC),
            end=datetime(2026, 11, 7, 10, 30, tzinfo=UTC),
            participation=ParticipationResponse.ACCEPTED,
            busy=True,
        )
        snapshot = make_snapshot(
            (calendar,),
            (block, target, unrelated, declined, excluded),
            preferences=(
                CalendarRelevanceDecision(
                    event_id=excluded.id,
                    choice=RelevanceChoice.IRRELEVANT,
                ),
            ),
        )

        agenda = build_agenda(snapshot, "Europe/Warsaw", date(2026, 11, 7))

        self.assertEqual(agenda.event_count, 2)
        self.assertEqual({item.id for item in agenda.main}, {target.id, unrelated.id})
        self.assertEqual(agenda.optional_count, 1)
        self.assertEqual([item.id for item in agenda.optional], [declined.id])
        self.assertEqual(agenda.excluded_count, 1)
        self.assertEqual([item.id for item in agenda.excluded], [excluded.id])
        self.assertEqual(len(agenda.conflicts), 1)
        self.assertEqual(
            {agenda.conflicts[0].first_group_id, agenda.conflicts[0].second_group_id},
            {block.id, unrelated.id},
        )

    def test_unanswered_invitation_produces_possible_not_confirmed_conflict(self) -> None:
        calendar = make_calendar("account-a")
        provisional = make_event(
            calendar,
            "invitation",
            participation=ParticipationResponse.NEEDS_ACTION,
            busy=True,
        )
        accepted = make_event(
            calendar,
            "accepted",
            participation=ParticipationResponse.ACCEPTED,
            busy=True,
        )
        agenda = build_agenda(
            make_snapshot((calendar,), (provisional, accepted)),
            "Europe/Warsaw",
            date(2026, 11, 7),
        )

        self.assertEqual(len(agenda.conflicts), 1)
        self.assertEqual(agenda.conflicts[0].certainty, "possible")

    def test_reservation_history_warns_on_cancelled_or_uncovered_target(self) -> None:
        calendar = make_calendar("account-a")
        block = make_event(
            calendar,
            "block",
            title="Busy commute",
            start=datetime(2026, 11, 7, 8, tzinfo=UTC),
            end=datetime(2026, 11, 7, 12, tzinfo=UTC),
            busy=True,
        )
        old_target = make_event(calendar, "target")
        observed = ((block.id, old_target.id, "2026-11-07T08:00:00+00:00"),)
        moved = make_event(
            calendar,
            "target",
            start=datetime(2026, 11, 7, 13, tzinfo=UTC),
            end=datetime(2026, 11, 7, 14, tzinfo=UTC),
            participation=ParticipationResponse.ACCEPTED,
        )
        rescheduled = build_agenda(
            make_snapshot((calendar,), (block, moved), observations=observed),
            "Europe/Warsaw",
            date(2026, 11, 7),
        )
        warnings_by_id = {item.id: item.warnings for item in (*rescheduled.main, *rescheduled.context)}
        self.assertIn("reservation_no_longer_covers_event", warnings_by_id[block.id])
        self.assertIn("reservation_no_longer_covers_event", warnings_by_id[moved.id])

        cancelled = build_agenda(
            make_snapshot(
                (calendar,),
                (block,),
                observations=observed,
                tombstones=frozenset((old_target.id,)),
            ),
            "Europe/Warsaw",
            date(2026, 11, 7),
        )
        self.assertIn(
            "reservation_target_cancelled",
            next(item for item in cancelled.main if item.id == block.id).warnings,
        )

        no_longer_in_window = build_agenda(
            make_snapshot((calendar,), (block,), observations=observed),
            "Europe/Warsaw",
            date(2026, 11, 7),
        )
        self.assertIn(
            "reservation_target_not_in_window",
            next(item for item in no_longer_in_window.main if item.id == block.id).warnings,
        )

        manual_link = CalendarRelationshipDecision(
            left_id=block.id,
            right_id=moved.id,
            kind=RelationshipKind.RESERVES,
        )
        manual_reschedule = build_agenda(
            make_snapshot(
                (calendar,),
                (block, moved),
                relationships=(manual_link,),
                observations=observed,
            ),
            "Europe/Warsaw",
            date(2026, 11, 7),
        )
        manual_warnings = {
            item.id: item.warnings
            for item in (*manual_reschedule.main, *manual_reschedule.context)
        }
        self.assertIn("reservation_no_longer_covers_event", manual_warnings[block.id])
        self.assertIn("reservation_no_longer_covers_event", manual_warnings[moved.id])

        cancelled_target = old_target.model_copy(update={"status": EventStatus.CANCELED})
        manual_cancellation = build_agenda(
            make_snapshot(
                (calendar,),
                (block, cancelled_target),
                relationships=(manual_link.model_copy(update={"right_id": cancelled_target.id}),),
            ),
            "Europe/Warsaw",
            date(2026, 11, 7),
        )
        cancelled_warnings = {
            item.id: item.warnings
            for item in (*manual_cancellation.main, *manual_cancellation.context)
        }
        self.assertIn("reservation_target_cancelled", cancelled_warnings[block.id])


if __name__ == "__main__":
    unittest.main()
