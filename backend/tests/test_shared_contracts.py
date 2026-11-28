from datetime import UTC, date, datetime
from pathlib import Path
import unittest
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from app.config import AppConfig, load_config

from app.domain.common import (
    CoverageWindow,
    DateValue,
    SourcePhase,
    SourceRef,
    SourceState,
    entity_id,
    validate_date_only,
)


class SharedContractTests(unittest.TestCase):
    def test_entity_identity_uses_complete_source_key_but_not_source_url(self) -> None:
        source = SourceRef(
            account_id="account-a",
            resource_kind="task",
            namespace="list-a",
            external_id="item-1",
            source_url="https://example.test/one",
        )
        changed_url = source.model_copy(update={"source_url": "https://example.test/two"})
        changed_account = source.model_copy(update={"account_id": "account-b"})
        changed_namespace = source.model_copy(update={"namespace": "list-b"})

        self.assertEqual(entity_id(source), entity_id(changed_url))
        self.assertNotEqual(entity_id(source), entity_id(changed_account))
        self.assertNotEqual(entity_id(source), entity_id(changed_namespace))

    def test_date_values_accept_only_date_objects_or_date_only_strings(self) -> None:
        self.assertEqual(DateValue(value=date(2026, 11, 7)).value, date(2026, 11, 7))
        self.assertEqual(DateValue(value="2026-11-07").value, date(2026, 11, 7))
        for value in (
            datetime(2026, 11, 7),
            "2026-11-07T00:00:00Z",
            "2026-11-07 00:00:00",
            1_799_020_800,
        ):
            with self.subTest(value=value), self.assertRaises((ValidationError, ValueError)):
                DateValue(value=value)
            with self.subTest(helper_value=value), self.assertRaises(ValueError):
                validate_date_only(value)

    def test_coverage_compares_ambiguous_wall_times_as_instants(self) -> None:
        first_occurrence = datetime(2024, 11, 3, 1, 30, tzinfo=ZoneInfo("America/New_York"), fold=0)
        second_occurrence = datetime(2024, 11, 3, 1, 30, tzinfo=ZoneInfo("America/New_York"), fold=1)

        window = CoverageWindow(
            start={"kind": "instant", "value": first_occurrence},
            end={"kind": "instant", "value": second_occurrence},
        )
        self.assertEqual(window.start.value.astimezone(UTC).hour, 5)
        self.assertEqual(window.end.value.astimezone(UTC).hour, 6)
        with self.assertRaises(ValidationError):
            CoverageWindow(
                start={"kind": "instant", "value": second_occurrence},
                end={"kind": "instant", "value": first_occurrence},
            )

    def test_ready_requires_success_and_failed_refresh_keeps_stale_snapshot(self) -> None:
        base = {
            "connection_id": "connection-1",
            "account_id": "account-1",
            "capability": "tasks",
            "scope": "list-1",
        }
        with self.assertRaises(ValidationError):
            SourceState(**base, phase=SourcePhase.READY)

        state = SourceState(
            **base,
            phase=SourcePhase.ERROR,
            last_success_at=datetime(2026, 11, 7, 8, tzinfo=UTC),
        )
        self.assertTrue(state.stale)
        self.assertEqual(state.phase, SourcePhase.ERROR)

    def test_configuration_accepts_only_implemented_settings(self) -> None:
        settings = load_config(
            {
                "COS_SQLITE_PATH": "/tmp/cos-test.sqlite3",
                "COS_TIMEZONE": "Europe/Warsaw",
            }
        )
        self.assertEqual(settings.sqlite_path, Path("/tmp/cos-test.sqlite3"))
        self.assertEqual(AppConfig().timezone, "Europe/Warsaw")
        self.assertIsNone(AppConfig(timezone=None).timezone)
        self.assertEqual(load_config({}).timezone, "Europe/Warsaw")
        self.assertEqual(
            load_config({"COS_TIMEZONE": ""}).timezone, "Europe/Warsaw"
        )
        self.assertEqual(load_config({"COS_TIMEZONE": "UTC"}).timezone, "UTC")
        self.assertFalse(load_config({}).tasks_workspace_issues_enabled)
        self.assertTrue(load_config({"COS_TASKS_WORKSPACE_ISSUES_ENABLED": "true"}).tasks_workspace_issues_enabled)
        with self.assertRaises(ValueError):
            load_config({"COS_TASKS_WORKSPACE_ISSUES_ENABLED": "perhaps"})
        docker_config = load_config(
            {
                "COS_TASKNOTES_RUNTIME": "docker",
                "COS_TASKNOTES_MOUNT_MANIFEST": "/run/tasknotes/manifest.json",
            }
        )
        self.assertEqual(
            docker_config.tasknotes_mount_manifest,
            Path("/run/tasknotes/manifest.json"),
        )
        with self.assertRaises(ValidationError):
            AppConfig(tasknotes_mount_manifest=Path("/tmp/manifest.json"))
        with self.assertRaises(ValueError):
            load_config(
                {"COS_TASKNOTES_MOUNTED_ARCHIVE_HOST_PATH": "/tmp/archive"}
            )

        with self.assertRaises(ValueError):
            load_config({"COS_GMAIL_TOKEN": "not-a-supported-setting"})
        with self.assertRaises(ValidationError):
            AppConfig(sqlite_path=" ")
        with self.assertRaises(ValidationError):
            AppConfig(timezone="Mars/Olympus")


if __name__ == "__main__":
    unittest.main()
