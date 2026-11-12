from datetime import UTC, datetime
import unittest

from app.domain.calendars import AllDaySpan, Calendar, EventStatus, ParticipationResponse
from app.domain.common import SourceRef, entity_id
from app.integrations.google_calendar.adapter import CalendarProviderError, GoogleCalendarProvider, _event


def calendar():
    source = SourceRef(
        account_id="google-account-1",
        resource_kind="calendar",
        namespace="calendar-list",
        external_id="family-calendar",
    )

    return Calendar(
        id=entity_id(source),
        source=source,
        name="Family",
        timezone="Europe/Warsaw",
    )


class GoogleCalendarMappingTests(unittest.TestCase):
    def test_discovery_includes_event_read_access_and_excludes_busy_only_calendars(self) -> None:
        class Response:
            status_code = 200
            content = b"{}"

            def json(self):
                return {
                    "items": [
                        {"id": "primary", "summary": "Primary", "accessRole": "owner"},
                        {"id": "shared", "summary": "Shared", "accessRole": "reader"},
                        {"id": "busy-only", "summary": "Busy only", "accessRole": "freeBusyReader"},
                        {"id": "hidden", "summary": "Hidden", "accessRole": "none"},
                        {"id": "deleted", "summary": "Deleted", "accessRole": "reader", "deleted": True},
                    ]
                }

        class Session:
            def get(self, *_args, **_kwargs):
                return Response()

        result = GoogleCalendarProvider(session=Session()).discover(
            "google-account-1",
            "access-token-not-logged",
        )

        self.assertEqual(
            [(item.name, role) for item, role in result],
            [("Primary", "owner"), ("Shared", "reader")],
        )

    def test_recurring_moved_occurrence_keeps_source_identity_and_original_start(self) -> None:
        source_calendar = calendar()
        common = {
            "id": "provider-generated-exception-id",
            "iCalUID": "series@example.test",
            "recurringEventId": "recurring-master",
            "originalStartTime": {"dateTime": "2026-11-07T10:00:00+01:00"},
            "start": {"dateTime": "2026-11-07T10:00:00+01:00"},
            "end": {"dateTime": "2026-11-07T11:00:00+01:00"},
            "status": "confirmed",
        }
        before = _event(source_calendar, {**common, "summary": "Meeting"})
        moved = _event(
            source_calendar,
            {
                **common,
                "summary": "Meeting",
                "start": {"dateTime": "2026-11-07T12:00:00+01:00"},
                "end": {"dateTime": "2026-11-07T13:00:00+01:00"},
            },
        )

        self.assertIsNotNone(before)
        self.assertIsNotNone(moved)
        self.assertEqual(before.id, moved.id)
        self.assertEqual(before.original_start, moved.original_start)
        self.assertNotEqual(before.span, moved.span)

        with self.assertRaises(CalendarProviderError):
            _event(
                source_calendar,
                {key: value for key, value in common.items() if key != "originalStartTime"},
            )

    def test_acquisition_pages_recurrence_instances_and_cancellations_by_stable_identity(self) -> None:
        source_calendar = calendar()
        moved_occurrence = {
            "id": "provider-generated-moved-id",
            "iCalUID": "weekly@example.test",
            "recurringEventId": "weekly-master",
            "originalStartTime": {"dateTime": "2026-11-07T10:00:00+01:00"},
            "start": {"dateTime": "2026-11-07T12:00:00+01:00"},
            "end": {"dateTime": "2026-11-07T13:00:00+01:00"},
            "status": "confirmed",
            "summary": "Synthetic recurring event",
        }
        cancelled_occurrence = {
            "id": "cancelled-provider-id",
            "recurringEventId": "weekly-master",
            "originalStartTime": {"dateTime": "2026-11-08T10:00:00+01:00"},
            "status": "cancelled",
        }

        class Response:
            status_code = 200
            content = b"{}"

            def __init__(self, payload):
                self.payload = payload

            def json(self):
                return self.payload

        class Session:
            def __init__(self):
                self.calls = []

            def get(self, url, *, params, **_kwargs):
                self.calls.append((url, dict(params)))
                if "pageToken" in params:
                    return Response({"items": []})
                return Response({
                    "items": [moved_occurrence, cancelled_occurrence],
                    "nextPageToken": "page-2",
                })

        session = Session()
        acquired = GoogleCalendarProvider(session=session).acquire(
            source_calendar,
            "synthetic-access-token",
            datetime(2026, 11, 1, tzinfo=UTC),
            datetime(2026, 12, 1, tzinfo=UTC),
        )
        expected_cancelled = _event(
            source_calendar,
            {
                **cancelled_occurrence,
                "status": "confirmed",
                "start": {"dateTime": "2026-11-08T10:00:00+01:00"},
                "end": {"dateTime": "2026-11-08T11:00:00+01:00"},
            },
        )

        self.assertTrue(acquired.complete)
        self.assertEqual(len(session.calls), 2)
        self.assertEqual(session.calls[0][1]["singleEvents"], "true")
        self.assertEqual(session.calls[0][1]["showDeleted"], "true")
        self.assertEqual(session.calls[1][1]["pageToken"], "page-2")
        self.assertEqual(len(acquired.events), 1)
        self.assertEqual(acquired.events[0].id, _event(source_calendar, moved_occurrence).id)
        self.assertEqual(len(acquired.cancelled_occurrence_ids), 1)
        self.assertEqual(acquired.cancelled_occurrence_ids[0], expected_cancelled.id)

    def test_all_day_end_is_exclusive_and_only_self_response_is_retained(self) -> None:
        event = _event(
            calendar(),
            {
                "id": "all-day-event",
                "iCalUID": "allday@example.test",
                "status": "confirmed",
                "summary": "Visit",
                "start": {"date": "2026-03-29"},
                "end": {"date": "2026-03-31"},
                "attendees": [
                    {"self": False, "responseStatus": "declined", "email": "other@example.test"},
                    {"self": True, "responseStatus": "accepted", "email": "self@example.test"},
                ],
                "htmlLink": "https://calendar.google.com/event?eid=event",
                "description": "<p>Details</p><script>secret()</script>",
            },
        )

        self.assertIsNotNone(event)
        self.assertIsInstance(event.span, AllDaySpan)
        self.assertEqual(event.span.end_date_exclusive.isoformat(), "2026-03-31")
        self.assertEqual(event.participation, ParticipationResponse.ACCEPTED)
        self.assertEqual(event.description, "Details")
        self.assertEqual(event.source.source_url, "https://calendar.google.com/event?eid=event")
        self.assertFalse(hasattr(event, "attendees"))
        self.assertNotIn("secret", event.description)

    def test_provider_cancellation_is_not_mapped_to_a_fake_span(self) -> None:
        event = _event(
            calendar(),
            {
                "id": "cancelled",
                "status": "cancelled",
                "summary": "Canceled",
            },
        )

        self.assertIsNone(event)

    def test_join_url_rejects_unsafe_schemes(self) -> None:
        event = _event(
            calendar(),
            {
                "id": "event",
                "status": "confirmed",
                "summary": "Meeting",
                "start": {"dateTime": "2026-11-07T10:00:00+01:00"},
                "end": {"dateTime": "2026-11-07T11:00:00+01:00"},
                "hangoutLink": "javascript:alert(1)",
            },
        )

        self.assertIsNotNone(event)
        self.assertIsNone(event.join_url)
        self.assertEqual(event.status, EventStatus.CONFIRMED)


if __name__ == "__main__":
    unittest.main()
