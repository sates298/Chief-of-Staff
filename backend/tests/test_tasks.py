import unittest
from datetime import UTC, date, datetime

from pydantic import ValidationError

from app.domain.common import DateValue, InstantValue, SourceRef, entity_id
from app.domain.tasks import Task, TaskStatus


class TaskContractTests(unittest.TestCase):
    @staticmethod
    def source(external_id: str, resource_kind: str = "task") -> SourceRef:
        return SourceRef(
            account_id="local-vault",
            resource_kind=resource_kind,
            namespace="primary",
            external_id=external_id,
        )

    @classmethod
    def task(cls, source: SourceRef, **values: object) -> Task:
        return Task(id=entity_id(source), source=source, title="Review proposal", **values)

    def test_unknown_status_does_not_infer_dates_or_project(self) -> None:
        task = self.task(self.source("task-1"), source_status="needs-triage")

        self.assertIs(task.status, TaskStatus.UNKNOWN)
        self.assertEqual(task.source_status, "needs-triage")
        self.assertIsNone(task.deadline)
        self.assertIsNone(task.planned_for)
        self.assertIsNone(task.opportunity_for)
        self.assertIsNone(task.project_id)

    def test_deadline_plan_and_opportunity_coexist_without_date_conversion(self) -> None:
        deadline = date(2026, 3, 29)
        planned = date(2026, 3, 28)
        opportunity = date(2026, 3, 30)
        task = self.task(
            self.source("task-2"),
            deadline=DateValue(value=deadline),
            planned_for=planned,
            opportunity_for=opportunity,
        )

        self.assertEqual(task.deadline, DateValue(value=deadline))
        self.assertIsInstance(task.deadline, DateValue)
        self.assertEqual(task.planned_for, planned)
        self.assertEqual(task.opportunity_for, opportunity)

    def test_plan_dates_accept_strict_iso_dates(self) -> None:
        task = self.task(
            self.source("task-9"),
            planned_for="2026-03-28",
            opportunity_for="2026-03-30",
        )

        self.assertEqual(task.planned_for, date(2026, 3, 28))
        self.assertEqual(task.opportunity_for, date(2026, 3, 30))

    def test_plan_dates_reject_times_numeric_values_and_non_iso_strings(self) -> None:
        invalid_values = (
            datetime(2026, 3, 29, tzinfo=UTC),
            0,
            "2026-03-29T00:00:00Z",
            "03/29/2026",
        )
        for field in ("planned_for", "opportunity_for"):
            for value in invalid_values:
                with self.subTest(field=field, value=value):
                    with self.assertRaises(ValidationError):
                        self.task(self.source(f"{field}-{value!r}"), **{field: value})

    def test_instant_deadline_requires_timezone_aware_value(self) -> None:
        deadline = datetime(2026, 3, 29, 8, 15, tzinfo=UTC)
        task = self.task(
            self.source("task-3"),
            deadline=InstantValue(value=deadline),
        )

        self.assertEqual(task.deadline, InstantValue(value=deadline))
        with self.assertRaises(ValidationError):
            self.task(
                self.source("task-4"),
                deadline={"kind": "instant", "value": datetime(2026, 3, 29, 8, 15)},
            )

    def test_equal_titles_from_distinct_sources_have_distinct_stable_ids(self) -> None:
        first_source = self.source("task-5")
        second_source = self.source("task-6")
        first = self.task(first_source)
        second = self.task(second_source)

        self.assertEqual(first.title, second.title)
        self.assertEqual(first.id, entity_id(first_source))
        self.assertEqual(second.id, entity_id(second_source))
        self.assertNotEqual(first.id, second.id)

    def test_rejects_mismatched_id_and_non_task_source(self) -> None:
        source = self.source("task-7")
        with self.assertRaises(ValidationError):
            Task(id="unrelated-id", source=source, title="Review proposal")
        with self.assertRaises(ValidationError):
            self.task(self.source("calendar-1", resource_kind="calendar"))

    def test_rejects_blank_title_and_uncontracted_fields(self) -> None:
        source = self.source("task-8")
        with self.assertRaises(ValidationError):
            Task(id=entity_id(source), source=source, title=" \t ")
        with self.assertRaises(ValidationError):
            self.task(source, group="today")


if __name__ == "__main__":
    unittest.main()
