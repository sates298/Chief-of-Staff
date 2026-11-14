from __future__ import annotations

from datetime import UTC, date, datetime
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import unittest

from app.domain.common import DateValue, SourcePhase, SourceRef, SourceState, entity_id
from app.domain.projects import Project
from app.domain.tasks import Task, TaskPriority, TaskProjectMapping, TaskStatus
from app.domain.tasknotes import TaskNotesConfiguration, tasknotes_v1_mappings
from app.persistence.backup import create_backup, restore_backup
from app.persistence.sqlite import (
    SCHEMA_VERSION,
    TASKNOTES_SINGLETON_SCHEMA_VERSION,
    SQLiteStore,
    _MIGRATIONS,
)


NOW = datetime(2026, 11, 7, 9, tzinfo=UTC)


class BackupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.database = self.root / "brief.sqlite3"
        self.store = SQLiteStore(self.database)
        self.store.initialize()

    def seed_task(self) -> tuple[str, str]:
        source = SourceRef(
            account_id="fixture-source",
            resource_kind="task",
            namespace="tasknotes",
            external_id="task.md",
            source_url="obsidian://open?vault=Fixture&file=Tasks%2Ftask.md",
        )
        task = Task(
            id=entity_id(source),
            source=source,
            title="Synthetic task",
            description="Synthetic description.",
            status=TaskStatus.TODO,
            source_status="Todo",
            source_collection_ref="fixture-scope",
            source_location="task.md",
        )
        ready = SourceState(
            connection_id="tasknotes:fixture-source",
            account_id="fixture-source",
            capability="tasks",
            scope="fixture-scope",
            phase=SourcePhase.READY,
            last_attempt_at=NOW,
            last_success_at=NOW,
        )
        self.store.reconcile_tasks(
            [task],
            [],
            [],
            [ready],
            account_id="fixture-source",
            namespace="tasknotes",
            scope="fixture-scope",
            complete=True,
        )
        disabled = SourceState(
            connection_id="tasknotes:fixture-source",
            account_id="fixture-source",
            capability="tasks",
            scope="disabled-scope",
            phase=SourcePhase.DISABLED,
            last_attempt_at=NOW,
            stale=True,
        )
        self.store.reconcile_tasks(
            [],
            [],
            [],
            [disabled],
            account_id="fixture-source",
            namespace="tasknotes",
            scope="disabled-scope",
            complete=False,
        )
        return task.id, "disabled-scope"

    def test_backup_restore_preserves_private_task_body_and_marks_refresh_required(self) -> None:
        task_id, disabled_scope = self.seed_task()
        backup_directory = self.root / "backups"
        backup = create_backup(self.database, backup_directory, now=NOW)

        self.assertEqual(stat.S_IMODE(backup_directory.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
        restored_path = self.root / "restored.sqlite3"
        restore_backup(backup, restored_path, confirmed=True, backend_stopped=True)
        restored = SQLiteStore(restored_path)
        detail = restored.read_task_detail(task_id, NOW)
        assert detail is not None
        self.assertEqual(detail.description, "Synthetic description.")
        ready_state = restored.task_source_states("fixture-source", "fixture-scope", NOW)[0]
        self.assertEqual(ready_state.phase, SourcePhase.PENDING)
        self.assertTrue(ready_state.stale)
        self.assertEqual(ready_state.error_code, "restore_refresh_required")
        disabled_state = restored.task_source_states("fixture-source", disabled_scope, NOW)[0]
        self.assertEqual(disabled_state.phase, SourcePhase.DISABLED)
        self.assertTrue(disabled_state.stale)
        self.assertIsNone(disabled_state.error_code)

        with self.assertRaises(FileExistsError):
            restore_backup(backup, restored_path, confirmed=True, backend_stopped=True)
        unconfirmed_path = self.root / "unconfirmed.sqlite3"
        with self.assertRaisesRegex(ValueError, "explicit confirmation"):
            restore_backup(backup, unconfirmed_path, confirmed=False, backend_stopped=True)
        self.assertFalse(unconfirmed_path.exists())
        with self.assertRaisesRegex(ValueError, "backend is stopped"):
            restore_backup(backup, unconfirmed_path, confirmed=True, backend_stopped=False)
        self.assertFalse(unconfirmed_path.exists())

    def test_backup_rejects_public_destination_directory(self) -> None:
        self.seed_task()
        backup_directory = self.root / "public-backups"
        backup_directory.mkdir(mode=0o700)
        backup_directory.chmod(0o755)

        with self.assertRaisesRegex(ValueError, "permissions must be private"):
            create_backup(self.database, backup_directory, now=NOW)

    def test_schema_migration_preserves_existing_google_authorization_and_grant(self) -> None:
        legacy_path = self.root / "legacy.sqlite3"
        connection = sqlite3.connect(legacy_path)
        connection.execute("PRAGMA foreign_keys = ON")
        for version, migration in enumerate(_MIGRATIONS[:2], start=1):
            for statement in migration:
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {version}")
        scopes = ["openid", "email", "calendar.readonly"]
        connection.execute(
            """INSERT INTO source_accounts
               (id, provider, external_identity, display_name, created_at)
               VALUES (?, 'google', ?, ?, ?)""",
            ("google-account", "subject-123", "person@example.test", NOW.isoformat()),
        )
        connection.execute(
            """INSERT INTO google_authorizations
               (id, account_id, credential_ref, status, granted_scopes_json,
                last_error_code, revocation_unconfirmed)
               VALUES (?, ?, ?, 'connected', ?, NULL, 0)""",
            ("authorization-1", "google-account", "credential-ref-1", json.dumps(scopes)),
        )
        connection.commit()
        connection.close()

        SQLiteStore(legacy_path).initialize()

        migrated = sqlite3.connect(legacy_path)
        try:
            self.assertEqual(migrated.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
            self.assertEqual(
                migrated.execute(
                    "SELECT id, provider, external_identity, display_name FROM source_accounts"
                ).fetchone(),
                ("google-account", "google", "subject-123", "person@example.test"),
            )
            self.assertEqual(
                migrated.execute(
                    "SELECT id, account_id, credential_ref, status, granted_scopes_json, last_error_code, revocation_unconfirmed "
                    "FROM google_authorizations"
                ).fetchone(),
                (
                    "authorization-1",
                    "google-account",
                    "credential-ref-1",
                    "connected",
                    json.dumps(scopes),
                    None,
                    0,
                ),
            )
            self.assertIsNone(migrated.execute("PRAGMA foreign_key_check").fetchone())
        finally:
            migrated.close()

    def test_populated_legacy_tasknotes_upgrade_and_backup_restore_preserve_ids(self) -> None:
        legacy_path = self.root / "legacy-tasknotes.sqlite3"
        source_key = "legacy/source#1"
        scope = "legacy-scope-preserved"
        source = SourceRef(
            account_id=source_key,
            resource_kind="task",
            namespace="tasknotes",
            external_id="Legacy Task.md",
            source_url="obsidian://open?vault=Fixture&file=Tasks%2FLegacy%20Task.md",
        )
        task = Task(
            id=entity_id(source),
            source=source,
            title="Legacy task",
            description="Preserved legacy body.",
            status=TaskStatus.TODO,
            source_status="to-do",
            priority=TaskPriority.HIGH,
            deadline=DateValue(value=date(2026, 11, 20)),
            planned_for=date(2026, 11, 14),
            project_id="legacy-project-id",
            source_collection_ref=scope,
            source_location="Tasks/Legacy Task.md",
            tags=["task"],
        )
        project = Project(
            id="legacy-project-id",
            name="Work Project",
            display_color="#123456",
        )
        mapping = TaskProjectMapping(
            account_id=source_key,
            namespace="tasknotes",
            external_ref="path:Work/Project",
            project_id=project.id,
        )
        state = SourceState(
            connection_id=f"tasknotes:{source_key}",
            account_id=source_key,
            capability="tasks",
            scope=scope,
            phase=SourcePhase.READY,
            last_attempt_at=NOW,
            last_success_at=NOW,
        )
        self.store.reconcile_tasks(
            [task],
            [project],
            [mapping],
            [state],
            account_id=source_key,
            namespace="tasknotes",
            scope=scope,
            complete=True,
        )
        mapping_values = tasknotes_v1_mappings("Europe/Warsaw").model_dump()
        mapping_values["source_created_property"] = "created_at"
        mapping_values["priority_values"]["low"] = "normal"
        configuration = TaskNotesConfiguration(
            enabled=True,
            source_key=source_key,
            task_root="/tmp/synthetic-tasknotes",
            mappings=mapping_values,
        )

        with sqlite3.connect(self.database) as connection:
            connection.execute(
                """INSERT INTO source_accounts
                   (id, provider, external_identity, display_name, created_at)
                   VALUES (?, 'google', ?, ?, ?)""",
                ("google-account", "subject-123", "person@example.test", NOW.isoformat()),
            )
            connection.execute(
                """INSERT INTO google_authorizations
                   (id, account_id, credential_ref, status, granted_scopes_json,
                    last_error_code, revocation_unconfirmed)
                   VALUES (?, ?, ?, 'connected', ?, NULL, 0)""",
                (
                    "authorization-1",
                    "google-account",
                    "credential-ref-1",
                    json.dumps(["openid", "email", "calendar.readonly"]),
                ),
            )
            connection.execute("DROP TABLE tasknotes_scope_namespaces")
            connection.execute("DROP TABLE tasknotes_sources")
            connection.execute("DROP TABLE tasknotes_legacy_configurations")
            connection.execute(
                """CREATE TABLE tasknotes_configuration (
                    singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
                    configuration_json TEXT NOT NULL,
                    scope_id TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
            )
            connection.execute(
                """INSERT INTO tasknotes_configuration
                   (singleton_id, configuration_json, scope_id, updated_at)
                   VALUES (1, ?, ?, ?)""",
                (configuration.model_dump_json(), scope, NOW.isoformat()),
            )
            connection.execute(
                f"PRAGMA user_version = {TASKNOTES_SINGLETON_SCHEMA_VERSION}"
            )
        legacy_path.write_bytes(self.database.read_bytes())
        legacy_path.chmod(0o600)

        def assert_preserved(database_path: Path, *, restored: bool) -> None:
            migrated = SQLiteStore(database_path)
            stored_source = migrated.tasknotes_configurations()[0]
            self.assertEqual(stored_source.integration_id, source_key)
            self.assertEqual(stored_source.configuration, configuration)
            self.assertEqual(stored_source.scope_id, scope)
            self.assertEqual(stored_source.namespace, "tasknotes")
            self.assertEqual(stored_source.revision, 1)
            detail = migrated.read_task_detail(task.id, NOW)
            assert detail is not None
            self.assertEqual(detail.task.id, task.id)
            self.assertEqual(detail.task.project_id, project.id)
            self.assertEqual(detail.task.deadline, task.deadline)
            self.assertEqual(detail.task.planned_for, task.planned_for)
            self.assertEqual(detail.description, task.description)
            self.assertEqual(detail.project, project)
            source_state = migrated.task_source_states(source_key, scope, NOW)[0]
            self.assertEqual(
                source_state.phase,
                SourcePhase.PENDING if restored else SourcePhase.READY,
            )
            if restored:
                self.assertEqual(source_state.error_code, "restore_refresh_required")
            self.assertEqual(source_state.last_success_at, NOW)
            self.assertEqual(source_state.connection_id, f"tasknotes:{source_key}")
            self.assertEqual(source_state.account_id, source_key)
            self.assertEqual(source_state.scope, scope)
            with sqlite3.connect(database_path) as connection:
                self.assertEqual(
                    connection.execute(
                        """SELECT integration_id, scope_id, namespace
                           FROM tasknotes_scope_namespaces"""
                    ).fetchone(),
                    (source_key, scope, "tasknotes"),
                )
                self.assertEqual(
                    connection.execute(
                        """SELECT account_id, namespace, external_ref, project_id
                           FROM task_project_mappings"""
                    ).fetchone(),
                    (source_key, "tasknotes", mapping.external_ref, project.id),
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT id, provider, external_identity, display_name FROM source_accounts WHERE id = 'google-account'"
                    ).fetchone(),
                    (
                        "google-account",
                        "google",
                        "subject-123",
                        "person@example.test",
                    ),
                )
                self.assertEqual(
                    connection.execute(
                        """SELECT id, account_id, credential_ref, status,
                                  granted_scopes_json, last_error_code, revocation_unconfirmed
                           FROM google_authorizations"""
                    ).fetchone(),
                    (
                        "authorization-1",
                        "google-account",
                        "credential-ref-1",
                        "connected",
                        json.dumps(["openid", "email", "calendar.readonly"]),
                        None,
                        0,
                    ),
                )

        restored_path = self.root / "restored-legacy-tasknotes.sqlite3"
        restore_backup(
            legacy_path,
            restored_path,
            confirmed=True,
            backend_stopped=True,
            now=NOW,
        )
        assert_preserved(restored_path, restored=True)

        SQLiteStore(legacy_path).initialize()
        assert_preserved(legacy_path, restored=False)
        current_backup = create_backup(
            legacy_path, self.root / "backups", now=NOW
        )
        current_restore = self.root / "restored-current-tasknotes.sqlite3"
        restore_backup(
            current_backup,
            current_restore,
            confirmed=True,
            backend_stopped=True,
            now=NOW,
        )
        assert_preserved(current_restore, restored=True)

    def test_malformed_and_incomplete_legacy_configuration_is_quarantined(self) -> None:
        raw_configurations = [
            "{",
            "{}",
            json.dumps(
                {
                    "source_key": " ",
                    "task_root": "/tmp/synthetic-tasknotes",
                    "mappings": {},
                }
            ),
            json.dumps({"source_key": "missing-root", "mappings": {}}),
        ]
        for index, raw_configuration in enumerate(raw_configurations):
            with self.subTest(raw_configuration=raw_configuration):
                database_path = self.root / f"invalid-legacy-{index}.sqlite3"
                SQLiteStore(database_path).initialize()
                with sqlite3.connect(database_path) as connection:
                    connection.execute("DROP TABLE tasknotes_scope_namespaces")
                    connection.execute("DROP TABLE tasknotes_sources")
                    connection.execute("DROP TABLE tasknotes_legacy_configurations")
                    connection.execute(
                        """CREATE TABLE tasknotes_configuration (
                            singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
                            configuration_json TEXT NOT NULL,
                            scope_id TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        )"""
                    )
                    connection.execute(
                        """INSERT INTO tasknotes_configuration
                           (singleton_id, configuration_json, scope_id, updated_at)
                           VALUES (1, ?, 'legacy-scope', ?)""",
                        (raw_configuration, NOW.isoformat()),
                    )
                    connection.execute(
                        f"PRAGMA user_version = {TASKNOTES_SINGLETON_SCHEMA_VERSION}"
                    )
                database_path.chmod(0o600)
                SQLiteStore(database_path).initialize()
                with sqlite3.connect(database_path) as connection:
                    self.assertEqual(
                        connection.execute(
                            "SELECT COUNT(*) FROM tasknotes_sources"
                        ).fetchone()[0],
                        0,
                    )
                    self.assertEqual(
                        connection.execute(
                            """SELECT configuration_json, scope_id
                               FROM tasknotes_legacy_configurations"""
                        ).fetchone(),
                        (raw_configuration, "legacy-scope"),
                    )
                    self.assertIsNone(
                        connection.execute(
                            """SELECT integration_id FROM tasknotes_sources
                               WHERE integration_id = 'legacy-tasknotes'"""
                        ).fetchone()
                    )

if __name__ == "__main__":
    unittest.main()
