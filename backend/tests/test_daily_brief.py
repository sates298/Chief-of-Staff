from datetime import UTC, date, datetime, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app.config import AppConfig
from app.daily_brief.models import ReasonCode
from app.daily_brief.service import compose_daily_brief
from app.domain.calendars import (
    Calendar,
    CalendarEvent,
    EventStatus,
    TimedSpan,
    local_day_bounds,
)
from app.domain.common import (
    Availability,
    CoverageWindow,
    DateValue,
    InstantValue,
    SourcePhase,
    SourceRef,
    SourceState,
    entity_id,
)
from app.domain.emails import EmailMessage
from app.domain.projects import Project
from app.domain.tasks import Task, TaskStatus
from app.persistence.sqlite import SQLiteStore


NOW = datetime(2026, 11, 7, 9, tzinfo=UTC)


def source_state(
    capability: str,
    scope: str,
    phase: SourcePhase,
    last_success_at: datetime | None = None,
    covered_window: CoverageWindow | None = None,
    stale: bool = False,
) -> SourceState:
    return SourceState(
        connection_id=f"connection-{capability}-{scope}",
        account_id="account-1",
        capability=capability,
        scope=scope,
        phase=phase,
        last_attempt_at=last_success_at or NOW,
        last_success_at=last_success_at,
        covered_window=covered_window,
        stale=stale,
    )


class DailyBriefTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.database = Path(self.temporary.name) / "brief.sqlite3"
        self.store = SQLiteStore(self.database)
        self.store.initialize()

    def compose(
        self,
        timezone_name: str | None = None,
        captured_at: datetime = NOW,
    ):
        with patch("app.daily_brief.service.datetime", wraps=datetime) as clock:
            clock.now.return_value = captured_at
            return compose_daily_brief(
                AppConfig(sqlite_path=self.database, timezone=timezone_name),
                self.store,
            )

    def add_calendar_scope(
        self,
        scope: str,
        phase: SourcePhase,
        last_success_at: datetime | None,
        covered_window: CoverageWindow | None = None,
        event_span: TimedSpan | None = None,
        stale: bool = False,
    ) -> tuple[str, str | None]:
        calendar_source = SourceRef(
            account_id="account-1",
            resource_kind="calendar",
            namespace="calendar-list",
            external_id=scope,
        )
        calendar = Calendar(
            id=entity_id(calendar_source),
            source=calendar_source,
            name=scope,
        )
        events = []
        event_id = None
        if event_span is not None:
            event_source = SourceRef(
                account_id="account-1",
                resource_kind="calendar_event",
                namespace="calendar-list",
                external_id=f"{scope}-event",
            )
            event = CalendarEvent(
                id=entity_id(event_source),
                source=event_source,
                calendar_id=calendar.id,
                title="Event",
                span=event_span,
                status=EventStatus.CONFIRMED,
            )
            events.append(event)
            event_id = event.id
        self.store.write_calendars(
            [calendar],
            events,
            [
                source_state(
                    "calendars",
                    calendar.id,
                    phase,
                    last_success_at,
                    covered_window,
                    stale,
                )
            ],
        )
        return calendar.id, event_id

    def test_source_free_brief_has_all_sections_without_invented_zeros(self) -> None:
        brief = self.compose()

        self.assertIsNone(brief.date)
        self.assertIsNone(brief.timezone)
        self.assertEqual(brief.sources, [])
        self.assertEqual(brief.projects, [])
        self.assertEqual(brief.active_task_project_ids, [])
        self.assertEqual(brief.summary.availability.value, "disabled")
        self.assertEqual(brief.summary.reason_code, ReasonCode.AI_DEFERRED)
        self.assertIsNone(brief.summary.data.narrative)
        self.assertIsNone(brief.summary.data.generated_at)
        self.assertEqual(brief.timeline.availability.value, "not_configured")
        self.assertEqual(brief.tasks.availability.value, "not_configured")
        self.assertEqual(brief.attention.availability.value, "not_configured")
        self.assertEqual(brief.messages.availability.value, "not_configured")
        self.assertEqual(brief.changes.availability.value, "not_configured")
        self.assertEqual(brief.changes.reason_code, ReasonCode.MORNING_BASELINE_UNAVAILABLE)
        self.assertIsNone(brief.changes.data.baseline_id)
        self.assertIsNone(brief.changes.data.baseline_at)
        self.assertEqual(brief.changes.data.entries, [])

        for metric in (
            brief.metrics.events,
            brief.metrics.context_events,
            brief.metrics.optional_events,
            brief.metrics.tasks,
            brief.metrics.important_messages,
            brief.metrics.alerts,
        ):
            self.assertIsNone(metric.value)
            self.assertEqual(metric.availability.value, "not_configured")

    def test_pending_task_data_does_not_become_an_exact_count(self) -> None:
        task_source = SourceRef(
            account_id="account-1",
            resource_kind="task",
            namespace="tasks",
            external_id="task-1",
        )
        task = Task(
            id=entity_id(task_source),
            source=task_source,
            title="Unclassified task",
        )
        self.store.write_tasks(
            [task],
            [source_state("tasks", "tasks", SourcePhase.PENDING)],
        )

        brief = self.compose()

        self.assertEqual([item.id for item in brief.tasks.data.pending_rules], [task.id])
        self.assertEqual(brief.tasks.data.pending_rules[0].source, task_source)
        self.assertEqual(brief.tasks.availability.value, "pending")
        self.assertEqual(brief.tasks.reason_code, ReasonCode.TASK_RULES_NOT_CONFIGURED)
        self.assertIsNone(brief.metrics.tasks.value)
        self.assertEqual(brief.metrics.tasks.availability.value, "pending")

    def test_active_task_project_ids_reserve_hidden_work_and_track_status(
        self,
    ) -> None:
        project_ids = (
            "backlog-project",
            "far-future-project",
            "unknown-project",
            "done-only-project",
            "canceled-only-project",
            "transition-project",
            "empty-project",
        )
        self.store.write_projects(
            [Project(id=project_id, name=project_id) for project_id in project_ids]
        )

        def make_task(
            external_id: str,
            status: TaskStatus,
            project_id: str | None,
            deadline: DateValue | None = None,
        ) -> Task:
            source = SourceRef(
                account_id="account-1",
                resource_kind="task",
                namespace="tasks",
                external_id=external_id,
            )
            return Task(
                id=entity_id(source),
                source=source,
                title=external_id,
                status=status,
                project_id=project_id,
                deadline=deadline,
            )

        backlog = make_task("backlog", TaskStatus.BACKLOG, "backlog-project")
        duplicate_backlog = make_task(
            "duplicate-backlog", TaskStatus.BACKLOG, "backlog-project"
        )
        far_future = make_task(
            "far-future",
            TaskStatus.TODO,
            "far-future-project",
            DateValue(value=date(2026, 12, 1)),
        )
        unknown = make_task("unknown", TaskStatus.UNKNOWN, "unknown-project")
        projectless = make_task("projectless", TaskStatus.TODO, None)
        tasks = [
            backlog,
            duplicate_backlog,
            far_future,
            unknown,
            projectless,
            make_task("done", TaskStatus.DONE, "done-only-project"),
            make_task("canceled", TaskStatus.CANCELED, "canceled-only-project"),
            make_task("transition", TaskStatus.DONE, "transition-project"),
        ]
        self.store.write_tasks(
            tasks, [source_state("tasks", "tasks", SourcePhase.READY, NOW)]
        )

        brief = self.compose("Europe/Warsaw")

        self.assertEqual(
            brief.active_task_project_ids,
            ["backlog-project", "far-future-project", "unknown-project"],
        )
        displayed_task_ids = {
            item.id
            for group in (
                brief.tasks.data.today,
                brief.tasks.data.optional,
                brief.tasks.data.future,
                brief.tasks.data.pending_rules,
            )
            for item in group
        }
        self.assertNotIn(backlog.id, displayed_task_ids)
        self.assertNotIn(duplicate_backlog.id, displayed_task_ids)
        self.assertNotIn(far_future.id, displayed_task_ids)
        self.assertIn(unknown.id, displayed_task_ids)
        self.assertIn(projectless.id, displayed_task_ids)
        self.assertNotIn("done-only-project", brief.active_task_project_ids)
        self.assertNotIn("canceled-only-project", brief.active_task_project_ids)
        self.assertNotIn("empty-project", brief.active_task_project_ids)
        self.assertNotIn("transition-project", brief.active_task_project_ids)

        active_transition = make_task(
            "transition", TaskStatus.TODO, "transition-project"
        )
        self.store.write_tasks(
            [active_transition],
            [source_state("tasks", "tasks", SourcePhase.READY, NOW)],
        )

        updated_brief = self.compose("Europe/Warsaw")

        self.assertEqual(
            updated_brief.active_task_project_ids,
            [
                "backlog-project",
                "far-future-project",
                "transition-project",
                "unknown-project",
            ],
        )

    def test_calendar_read_without_timezone_does_not_claim_today_or_zero_meetings(self) -> None:
        calendar_source = SourceRef(
            account_id="account-1",
            resource_kind="calendar",
            namespace="calendar-list",
            external_id="calendar-1",
        )
        calendar = Calendar(
            id=entity_id(calendar_source),
            source=calendar_source,
            name="Calendar",
        )
        event_source = SourceRef(
            account_id="account-1",
            resource_kind="calendar_event",
            namespace="calendar-list",
            external_id="event-1",
        )
        event = CalendarEvent(
            id=entity_id(event_source),
            source=event_source,
            calendar_id=calendar.id,
            title="Event",
            span=TimedSpan(
                start_at=NOW,
                end_at=datetime(2026, 11, 7, 10, tzinfo=UTC),
            ),
            status=EventStatus.CONFIRMED,
        )
        self.store.write_calendars(
            [calendar],
            [event],
            [source_state("calendars", calendar.id, SourcePhase.READY, NOW)],
        )

        brief = self.compose()

        self.assertEqual(brief.timeline.data.main, [])
        self.assertEqual(brief.timeline.availability.value, "pending")
        self.assertEqual(brief.timeline.reason_code, ReasonCode.TIMEZONE_REQUIRED)
        self.assertIsNone(brief.metrics.events.value)
        self.assertEqual(brief.metrics.events.availability.value, "pending")

    def test_message_projection_preserves_blank_source_text_and_provenance(self) -> None:
        email_source = SourceRef(
            account_id="account-1",
            resource_kind="email",
            namespace="mailbox-1",
            external_id="message-1",
        )
        message = EmailMessage(
            id=entity_id(email_source),
            source=email_source,
            subject="",
        )
        self.store.write_emails(
            [message],
            [source_state("emails", "mailbox-1", SourcePhase.READY, NOW)],
        )

        brief = self.compose()

        self.assertEqual(len(brief.messages.data), 1)
        self.assertEqual(brief.messages.data[0].source, email_source)
        self.assertEqual(brief.messages.data[0].subject, "")
        self.assertEqual(brief.messages.reason_code, ReasonCode.EMAIL_RULES_NOT_CONFIGURED)

    def test_disabled_scope_stays_disabled_and_excludes_cached_rows(self) -> None:
        task_source = SourceRef(
            account_id="account-1",
            resource_kind="task",
            namespace="tasks",
            external_id="task-1",
        )
        task = Task(id=entity_id(task_source), source=task_source, title="Cached")
        self.store.write_tasks(
            [task],
            [source_state("tasks", "tasks", SourcePhase.READY, NOW)],
        )
        self.store.write_tasks(
            [],
            [source_state("tasks", "tasks", SourcePhase.DISABLED)],
        )

        brief = self.compose()

        self.assertEqual(brief.tasks.data.pending_rules, [])
        self.assertEqual(brief.tasks.availability.value, "disabled")
        self.assertEqual(brief.metrics.tasks.availability.value, "disabled")
        self.assertIsNone(brief.metrics.tasks.value)


    def test_yesterday_or_missing_calendar_coverage_is_not_todays_zero(self) -> None:
        yesterday_window = CoverageWindow(
            start=DateValue(value=date(2026, 11, 6)),
            end=DateValue(value=date(2026, 11, 7)),
        )
        for scope, window in (("yesterday", yesterday_window), ("missing", None)):
            with self.subTest(scope=scope):
                self.add_calendar_scope(
                    scope, SourcePhase.READY, NOW, covered_window=window
                )

                brief = self.compose("Europe/Warsaw")

                self.assertEqual(brief.timeline.availability, Availability.PENDING)
                self.assertIsNone(brief.metrics.events.value)
                self.assertEqual(
                    brief.metrics.events.availability, Availability.PENDING
                )
                self.assertIsNone(brief.metrics.alerts.value)
                self.assertEqual(brief.metrics.alerts.availability, Availability.PENDING)

    def test_full_date_coverage_makes_empty_today_ready_and_zero(self) -> None:
        self.add_calendar_scope(
            "calendar",
            SourcePhase.READY,
            NOW,
            CoverageWindow(
                start=DateValue(value=date(2026, 11, 7)),
                end=DateValue(value=date(2026, 11, 8)),
            ),
        )

        brief = self.compose("Europe/Warsaw")

        self.assertEqual(brief.timeline.data.main, [])
        self.assertEqual(brief.timeline.availability, Availability.READY)
        self.assertEqual(brief.metrics.events.value, 0)
        self.assertEqual(brief.metrics.events.availability, Availability.READY)

    def test_mixed_scopes_keep_partial_coverage_and_visible_rows_honest(self) -> None:
        day_start, _ = local_day_bounds(date(2026, 11, 7), "Europe/Warsaw")
        self.add_calendar_scope(
            "complete",
            SourcePhase.READY,
            NOW,
            CoverageWindow(
                start=DateValue(value=date(2026, 11, 7)),
                end=DateValue(value=date(2026, 11, 8)),
            ),
        )
        self.add_calendar_scope(
            "partial",
            SourcePhase.READY,
            NOW,
            CoverageWindow(
                start=InstantValue(value=day_start + timedelta(hours=1)),
                end=InstantValue(value=day_start + timedelta(hours=2)),
            ),
        )
        _, visible_event_id = self.add_calendar_scope(
            "visible-without-window",
            SourcePhase.READY,
            NOW,
            event_span=TimedSpan(
                start_at=NOW,
                end_at=NOW + timedelta(hours=1),
            ),
        )

        brief = self.compose("Europe/Warsaw")

        self.assertEqual(brief.timeline.availability, Availability.PARTIAL)
        visible_items = [
            *brief.timeline.data.main,
            *brief.timeline.data.context,
            *brief.timeline.data.optional,
            *brief.timeline.data.excluded,
        ]
        self.assertEqual([item.id for item in visible_items], [visible_event_id])
        self.assertIsNone(brief.metrics.events.value)
        self.assertEqual(brief.metrics.events.availability, Availability.PARTIAL)
        self.assertIsNone(brief.metrics.alerts.value)

    def test_stale_and_failed_cached_coverage_remain_partial(self) -> None:
        full_day = CoverageWindow(
            start=DateValue(value=date(2026, 11, 7)),
            end=DateValue(value=date(2026, 11, 8)),
        )
        for phase, stale in (
            (SourcePhase.READY, True),
            (SourcePhase.ERROR, False),
        ):
            with self.subTest(phase=phase):
                self.add_calendar_scope(
                    "calendar",
                    phase,
                    NOW,
                    full_day,
                    stale=stale,
                )

                brief = self.compose("Europe/Warsaw")

                self.assertEqual(brief.timeline.availability, Availability.PARTIAL)
                self.assertTrue(brief.timeline.stale)
                self.assertIsNone(brief.metrics.events.value)
                self.assertEqual(brief.metrics.events.availability, Availability.PARTIAL)
                self.assertIsNone(brief.metrics.alerts.value)

    def test_error_without_current_coverage_is_unavailable_not_zero(self) -> None:
        self.add_calendar_scope("failed", SourcePhase.ERROR, None)

        brief = self.compose("Europe/Warsaw")

        self.assertEqual(brief.timeline.availability, Availability.UNAVAILABLE)
        self.assertIsNone(brief.metrics.events.value)
        self.assertEqual(brief.metrics.events.availability, Availability.UNAVAILABLE)
        self.assertIsNone(brief.metrics.alerts.value)
        self.assertEqual(brief.metrics.alerts.availability, Availability.UNAVAILABLE)

    def test_warsaw_dst_days_use_exact_23_and_25_hour_coverage(self) -> None:
        for day, expected_hours in (
            (date(2026, 3, 29), 23),
            (date(2026, 10, 25), 25),
        ):
            with self.subTest(day=day):
                start, end = local_day_bounds(day, "Europe/Warsaw")
                self.assertEqual(end - start, timedelta(hours=expected_hours))
                captured_at = start + timedelta(hours=12)
                exact_window = CoverageWindow(
                    start=InstantValue(value=start),
                    end=InstantValue(value=end),
                )
                self.add_calendar_scope(
                    "dst-calendar",
                    SourcePhase.READY,
                    captured_at,
                    exact_window,
                )

                exact = self.compose("Europe/Warsaw", captured_at)

                self.assertEqual(exact.timeline.availability, Availability.READY)
                self.assertEqual(exact.metrics.events.value, 0)

                short_window = CoverageWindow(
                    start=InstantValue(value=start + timedelta(microseconds=1)),
                    end=InstantValue(value=end),
                )
                self.add_calendar_scope(
                    "dst-calendar",
                    SourcePhase.READY,
                    captured_at,
                    short_window,
                )

                partial = self.compose("Europe/Warsaw", captured_at)

                self.assertEqual(partial.timeline.availability, Availability.PARTIAL)
                self.assertIsNone(partial.metrics.events.value)


if __name__ == "__main__":
    unittest.main()
