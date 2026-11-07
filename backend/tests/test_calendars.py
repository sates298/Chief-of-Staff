import unittest
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from app.domain.calendars import (
    AllDaySpan,
    Calendar,
    CalendarEvent,
    TimedSpan,
    event_overlaps_local_day,
    local_day_bounds,
    timed_spans_overlap,
)
from app.domain.common import SourceRef, entity_id


def source(
    account_id: str, resource_kind: str, external_id: str = "shared-id"
) -> SourceRef:
    return SourceRef(
        account_id=account_id,
        resource_kind=resource_kind,
        namespace="primary",
        external_id=external_id,
    )


class CalendarIdentityTests(unittest.TestCase):
    def test_identity_is_scoped_by_account_and_resource_kind(self) -> None:
        calendar_source = source("account-a", "calendar")
        event_source = source("account-a", "calendar_event")
        other_account_source = source("account-b", "calendar")

        calendar = Calendar(
            id=entity_id(calendar_source), source=calendar_source, name="Personal"
        )
        event = CalendarEvent(
            id=entity_id(event_source),
            source=event_source,
            calendar_id=calendar.id,
            span=TimedSpan(
                start_at=datetime(2026, 11, 7, 9, tzinfo=UTC),
                end_at=datetime(2026, 11, 7, 10, tzinfo=UTC),
            ),
        )
        other_calendar = Calendar(
            id=entity_id(other_account_source),
            source=other_account_source,
            name="Personal",
        )

        self.assertNotEqual(calendar.id, event.id)
        self.assertNotEqual(calendar.id, other_calendar.id)

    def test_calendar_and_event_reject_ids_from_another_scope(self) -> None:
        calendar_source = source("account-a", "calendar")
        event_source = source("account-a", "calendar_event")
        other_calendar_id = entity_id(source("account-b", "calendar"))

        with self.assertRaises(ValidationError):
            Calendar(id=other_calendar_id, source=calendar_source, name="Personal")
        with self.assertRaises(ValidationError):
            CalendarEvent(
                id=entity_id(source("account-b", "calendar_event")),
                source=event_source,
                calendar_id=entity_id(calendar_source),
                span=TimedSpan(
                    start_at=datetime(2026, 11, 7, 9, tzinfo=UTC),
                    end_at=datetime(2026, 11, 7, 10, tzinfo=UTC),
                ),
            )

    def test_source_resource_kind_is_domain_specific(self) -> None:
        calendar_source = source("account-a", "calendar_event")
        with self.assertRaises(ValidationError):
            Calendar(id=entity_id(calendar_source), source=calendar_source, name="Wrong")


class SpanValidationTests(unittest.TestCase):
    def test_timed_span_requires_aware_positive_instants(self) -> None:
        with self.assertRaises(ValidationError):
            TimedSpan(
                start_at=datetime(2026, 11, 7, 9),
                end_at=datetime(2026, 11, 7, 10, tzinfo=UTC),
            )
        for start, end in (
            (datetime(2026, 11, 7, 9, tzinfo=UTC), datetime(2026, 11, 7, 9, tzinfo=UTC)),
            (datetime(2026, 11, 7, 10, tzinfo=UTC), datetime(2026, 11, 7, 9, tzinfo=UTC)),
        ):
            with self.subTest(start=start, end=end), self.assertRaises(ValidationError):
                TimedSpan(start_at=start, end_at=end)

    def test_timed_duration_uses_instants_across_repeated_dst_hour(self) -> None:
        eastern = ZoneInfo("America/New_York")
        start = datetime(2024, 11, 3, 1, 30, tzinfo=eastern, fold=1)
        end = datetime(2024, 11, 3, 1, 45, tzinfo=eastern, fold=0)

        with self.assertRaises(ValidationError):
            TimedSpan(start_at=start, end_at=end)

    def test_optional_source_timezone_must_be_iana(self) -> None:
        with self.assertRaises(ValidationError):
            TimedSpan(
                start_at=datetime(2026, 11, 7, 9, tzinfo=UTC),
                end_at=datetime(2026, 11, 7, 10, tzinfo=UTC),
                source_timezone="Not/A_Zone",
            )
        with self.assertRaises(ValidationError):
            Calendar(
                id=entity_id(source("account-a", "calendar")),
                source=source("account-a", "calendar"),
                name="Personal",
                timezone="Not/A_Zone",
            )

    def test_all_day_span_is_a_positive_date_only_interval(self) -> None:
        span = AllDaySpan(
            start_date=date(2026, 12, 31),
            end_date_exclusive=date(2027, 1, 1),
        )
        self.assertEqual(span.end_date_exclusive - span.start_date, timedelta(days=1))

        string_span = AllDaySpan(
            start_date="2026-12-31",
            end_date_exclusive="2027-01-01",
        )
        self.assertEqual(string_span.start_date, date(2026, 12, 31))

        for start, end in (
            (date(2026, 12, 31), date(2026, 12, 31)),
            (date(2027, 1, 1), date(2026, 12, 31)),
        ):
            with self.subTest(start=start, end=end), self.assertRaises(ValidationError):
                AllDaySpan(start_date=start, end_date_exclusive=end)

        invalid_values = (
            ("start_date", datetime(2026, 12, 31, tzinfo=UTC)),
            ("end_date_exclusive", datetime(2027, 1, 1, tzinfo=UTC)),
            ("start_date", 20261231),
            ("end_date_exclusive", 20270101),
            ("start_date", "2026-12-31T00:00:00"),
            ("end_date_exclusive", "2027-01-01T00:00:00"),
        )
        for field, value in invalid_values:
            with self.subTest(field=field, value=value), self.assertRaises(ValidationError):
                AllDaySpan(
                    **{
                        "start_date": date(2026, 12, 31),
                        "end_date_exclusive": date(2027, 1, 1),
                        field: value,
                    }
                )

    def test_all_day_end_is_exclusive_and_never_timezone_shifted(self) -> None:
        span = AllDaySpan(
            start_date=date(2026, 12, 31),
            end_date_exclusive=date(2027, 1, 1),
        )

        self.assertTrue(
            event_overlaps_local_day(span, date(2026, 12, 31), "Pacific/Kiritimati")
        )
        self.assertFalse(
            event_overlaps_local_day(span, date(2027, 1, 1), "Pacific/Kiritimati")
        )


class IntervalBehaviorTests(unittest.TestCase):
    def test_back_to_back_timed_spans_do_not_overlap(self) -> None:
        first = TimedSpan(
            start_at=datetime(2026, 11, 7, 9, tzinfo=UTC),
            end_at=datetime(2026, 11, 7, 10, tzinfo=UTC),
        )
        next_event = TimedSpan(
            start_at=datetime(2026, 11, 7, 10, tzinfo=UTC),
            end_at=datetime(2026, 11, 7, 11, tzinfo=UTC),
        )
        overlapping = TimedSpan(
            start_at=datetime(2026, 11, 7, 9, 30, tzinfo=UTC),
            end_at=datetime(2026, 11, 7, 10, 30, tzinfo=UTC),
        )

        self.assertFalse(timed_spans_overlap(first, next_event))
        self.assertTrue(timed_spans_overlap(first, overlapping))

    def test_local_day_bounds_follow_dst_transitions(self) -> None:
        spring_start, spring_end = local_day_bounds(date(2024, 3, 10), "America/New_York")
        fall_start, fall_end = local_day_bounds(date(2024, 11, 3), "America/New_York")

        self.assertEqual(spring_end - spring_start, timedelta(hours=23))
        self.assertEqual(fall_end - fall_start, timedelta(hours=25))
        self.assertEqual(spring_start.utcoffset(), timedelta(0))
        self.assertEqual(fall_start.utcoffset(), timedelta(0))

    def test_timed_event_crossing_midnight_overlaps_both_local_days(self) -> None:
        span = TimedSpan(
            start_at=datetime(2026, 1, 2, 4, 30, tzinfo=UTC),
            end_at=datetime(2026, 1, 2, 6, tzinfo=UTC),
        )

        self.assertTrue(event_overlaps_local_day(span, date(2026, 1, 1), "America/New_York"))
        self.assertTrue(event_overlaps_local_day(span, date(2026, 1, 2), "America/New_York"))
        self.assertFalse(event_overlaps_local_day(span, date(2026, 1, 3), "America/New_York"))


if __name__ == "__main__":
    unittest.main()
