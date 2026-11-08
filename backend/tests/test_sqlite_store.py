from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest

from app.domain.calendars import Calendar, CalendarEvent, EventStatus, TimedSpan
from app.domain.common import (
    CoverageWindow,
    DateValue,
    SourcePhase,
    SourceRef,
    SourceState,
    entity_id,
)
from app.domain.emails import EmailAddress, EmailMessage
from app.domain.projects import Project
from app.domain.tasks import Task, TaskStatus
from app.persistence.sqlite import SQLiteStore


NOW = datetime(2026, 11, 7, 9, tzinfo=UTC)


def source(account: str, kind: str, namespace: str, external_id: str, url: str | None = None) -> SourceRef:
    return SourceRef(
        account_id=account,
        resource_kind=kind,
        namespace=namespace,
        external_id=external_id,
        source_url=url,
    )


def state(
    capability: str,
    scope: str,
    *,
    account: str = "account-1",
    phase: SourcePhase = SourcePhase.READY,
    last_success: datetime | None = NOW,
) -> SourceState:
    return SourceState(
        connection_id=f"connection-{account}-{capability}",
        account_id=account,
        capability=capability,
        scope=scope,
        phase=phase,
        last_attempt_at=NOW,
        last_success_at=last_success,
        covered_window=CoverageWindow(
            start=DateValue(value=date(2026, 11, 1)),
            end=DateValue(value=date(2026, 11, 8)),
        ),
    )


class SQLiteStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "brief.sqlite3"
        self.store = SQLiteStore(self.path)
        self.store.initialize()

    def test_task_upsert_preserves_stable_identity_and_typed_values(self) -> None:
        task_source = source("account-1", "task", "list-1", "task-1", "https://example.test/old")
        task_id = entity_id(task_source)
        task = Task(
            id=task_id,
            source=task_source,
            title="Initial title",
            status=TaskStatus.TODO,
            deadline=DateValue(value=date(2026, 11, 9)),
            planned_for=date(2026, 11, 7),
            project_id="project-1",
            source_collection_ref="list-1",
            source_updated_at=datetime(2026, 11, 7, 11, tzinfo=timezone(timedelta(hours=2))),
        )
        self.store.write_projects([Project(id="project-1", name="Work", display_color="#204060")])
        self.store.write_tasks([task], [state("tasks", "list-1")])

        refreshed = Task(
            id=task_id,
            source=task_source.model_copy(update={"source_url": "https://example.test/new"}),
            title="Updated title",
            status=TaskStatus.IN_PROGRESS,
            deadline=DateValue(value=date(2026, 11, 10)),
            planned_for=date(2026, 11, 8),
            project_id="project-1",
            source_collection_ref="list-1",
            source_updated_at=datetime(2026, 11, 7, 12, tzinfo=timezone(timedelta(hours=2))),
        )
        self.store.write_tasks([refreshed], [state("tasks", "list-1")])
        snapshot = self.store.read_snapshot(NOW)

        self.assertEqual(len(snapshot.tasks.items), 1)
        stored = snapshot.tasks.items[0]
        self.assertEqual(stored.id, task_id)
        self.assertEqual(stored.title, "Updated title")
        self.assertEqual(stored.status, TaskStatus.IN_PROGRESS)
        self.assertIsInstance(stored.deadline, DateValue)
        self.assertEqual(stored.deadline.value, date(2026, 11, 10))
        self.assertEqual(stored.planned_for, date(2026, 11, 8))
        self.assertEqual(snapshot.projects[0].display_color, "#204060")
        self.assertEqual(stored.source_updated_at, datetime(2026, 11, 7, 10, tzinfo=UTC))

    def test_email_round_trip_preserves_ordered_recipients_and_source_state(self) -> None:
        email_source = source("account-1", "email", "mailbox-1", "message-1")
        message = EmailMessage(
            id=entity_id(email_source),
            source=email_source,
            subject="Read-only message",
            sender=EmailAddress(address="from@example.test", display_name="Sender"),
            recipients=[
                EmailAddress(address="first@example.test"),
                EmailAddress(address="second@example.test", display_name="Second"),
            ],
            received_at=datetime(2026, 11, 7, 8, tzinfo=UTC),
        )
        self.store.write_emails([message], [state("emails", "mailbox-1")])
        snapshot = self.store.read_snapshot(NOW)

        self.assertEqual(len(snapshot.emails.items), 1)
        stored = snapshot.emails.items[0]
        self.assertEqual([recipient.address for recipient in stored.recipients], [
            "first@example.test",
            "second@example.test",
        ])
        self.assertEqual(stored.sender.display_name, "Sender")
        self.assertEqual(snapshot.emails.source_states[0].last_success_at, NOW)

    def test_disabled_scope_hides_cache_and_ready_scope_restores_it(self) -> None:
        task_source = source("account-1", "task", "list-1", "task-1")
        task = Task(
            id=entity_id(task_source),
            source=task_source,
            title="Cached task",
            source_collection_ref="list-1",
        )
        self.store.write_tasks([task], [state("tasks", "list-1")])
        self.assertEqual(len(self.store.read_snapshot(NOW).tasks.items), 1)

        disabled = state("tasks", "list-1", phase=SourcePhase.DISABLED, last_success=None)
        self.store.write_tasks([], [disabled])
        hidden = self.store.read_snapshot(NOW).tasks
        self.assertEqual(hidden.items, [])
        self.assertEqual(hidden.availability.value, "disabled")

        self.store.write_tasks([], [state("tasks", "list-1")])
        restored = self.store.read_snapshot(NOW).tasks
        self.assertEqual([item.id for item in restored.items], [task.id])
        self.assertEqual(restored.availability.value, "ready")

    def test_empty_success_followed_by_error_is_partial_and_stale(self) -> None:
        self.store.write_tasks([], [state("tasks", "list-1")])
        self.assertEqual(self.store.read_snapshot(NOW).tasks.availability.value, "ready")

        failed = state("tasks", "list-1", phase=SourcePhase.ERROR)
        failed = failed.model_copy(update={"error_code": "provider_unavailable"})
        self.store.write_tasks([], [failed])
        snapshot = self.store.read_snapshot(NOW).tasks

        self.assertEqual(snapshot.items, [])
        self.assertEqual(snapshot.availability.value, "partial")
        self.assertTrue(snapshot.source_states[0].stale)

    def test_calendar_event_from_different_account_rolls_back_scope_write(self) -> None:
        calendar_source = source("account-1", "calendar", "calendar-list", "calendar-1")
        calendar = Calendar(
            id=entity_id(calendar_source),
            source=calendar_source,
            name="Personal",
        )
        event_source = source("account-2", "calendar_event", "calendar-list", "event-1")
        event = CalendarEvent(
            id=entity_id(event_source),
            source=event_source,
            calendar_id=calendar.id,
            title="Mismatch",
            span=TimedSpan(
                start_at=datetime(2026, 11, 7, 10, tzinfo=UTC),
                end_at=datetime(2026, 11, 7, 10, 30, tzinfo=UTC),
            ),
            status=EventStatus.CONFIRMED,
        )
        states = [
            state("calendars", calendar.id, account="account-1"),
            state("calendars", calendar.id, account="account-2"),
        ]

        with self.assertRaisesRegex(ValueError, "share an account"):
            self.store.write_calendars([calendar], [event], states)

        snapshot = self.store.read_snapshot(NOW)
        self.assertEqual(snapshot.calendars.items, [])
        self.assertEqual(snapshot.events.items, [])
        self.assertEqual(snapshot.calendars.source_states, [])

    def test_read_rejects_newer_schema_without_reinitializing_it(self) -> None:
        connection = sqlite3.connect(self.path)
        try:
            current_version = connection.execute("PRAGMA user_version").fetchone()[0]
            future_version = current_version + 1
            connection.execute(f"PRAGMA user_version = {future_version}")
        finally:
            connection.close()

        with self.assertRaises(sqlite3.DatabaseError):
            self.store.read_snapshot(NOW)

        connection = sqlite3.connect(self.path)
        try:
            self.assertEqual(
                connection.execute("PRAGMA user_version").fetchone()[0],
                future_version,
            )
        finally:
            connection.close()

    def test_reading_missing_database_fails_without_creating_it(self) -> None:
        missing = self.path.parent / "missing.sqlite3"
        with self.assertRaises(sqlite3.OperationalError):
            SQLiteStore(missing).read_snapshot(NOW)
        self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
