from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import unittest

from app.domain.common import DateValue, SourcePhase, SourceRef, SourceState, entity_id
from app.domain.issues import IssueFact, IssueRepositoryBatch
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

    @staticmethod
    def _create_schema_prefix(path: Path, version: int) -> None:
        connection = sqlite3.connect(path)
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            for migration_version, migration in enumerate(
                _MIGRATIONS[:version], start=1
            ):
                for statement in migration:
                    connection.execute(statement)
                connection.execute(f"PRAGMA user_version = {migration_version}")
            connection.commit()
        finally:
            connection.close()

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
        with sqlite3.connect(self.database) as connection:
            connection.execute("INSERT INTO task_work_windows VALUES (?, ?, ?)", (task_id, "2026-11-07", "2026-11-08"))
        backup_directory = self.root / "backups"
        backup = create_backup(self.database, backup_directory, now=NOW)

        self.assertEqual(stat.S_IMODE(backup_directory.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
        restored_path = self.root / "restored.sqlite3"
        restore_backup(backup, restored_path, confirmed=True, backend_stopped=True)
        restored = SQLiteStore(restored_path)
        with sqlite3.connect(restored_path) as connection:
            self.assertEqual(connection.execute("SELECT start_date, end_date FROM task_work_windows WHERE task_id = ?", (task_id,)).fetchone(), ("2026-11-07", "2026-11-08"))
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
        for version, migration in enumerate(_MIGRATIONS[:3], start=1):
            for statement in migration:
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {version}")
        connection.execute(
            "INSERT INTO projects (id, name, display_color) VALUES (?, ?, ?)",
            ("calendar-project", "Synthetic project", "#123456"),
        )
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
        connection.execute(
            """INSERT INTO source_accounts
               (id, provider, external_identity, display_name, created_at)
               VALUES (?, 'tasknotes', ?, ?, ?)""",
            ("tasknotes-account", "vault-identity", "Fixture vault", NOW.isoformat()),
        )
        tasknotes_source = SourceRef(
            account_id="tasknotes-account",
            resource_kind="task",
            namespace="tasknotes",
            external_id="Tasks/plan.md",
        )
        tasknotes_task_id = entity_id(tasknotes_source)
        connection.execute(
            """INSERT INTO task_records
               (id, account_id, resource_kind, namespace, external_id, source_url,
                title, status)
               VALUES (?, ?, 'task', 'tasknotes', ?, ?, ?, 'todo')""",
            (
                tasknotes_task_id,
                "tasknotes-account",
                "Tasks/plan.md",
                "obsidian://open?vault=Fixture&file=Tasks%2Fplan.md",
                "Synthetic plan",
            ),
        )
        connection.execute(
            "INSERT INTO task_bodies (task_id, description) VALUES (?, ?)",
            (tasknotes_task_id, "Synthetic existing body."),
        )
        connection.commit()
        connection.close()
        collision = sqlite3.connect(legacy_path)
        collision.execute("CREATE TABLE issue_connections (collision TEXT)")
        collision.commit()
        collision.close()
        with self.assertRaises(sqlite3.OperationalError):
            SQLiteStore(legacy_path).initialize()
        rolled_back = sqlite3.connect(legacy_path)
        try:
            self.assertEqual(rolled_back.execute("PRAGMA user_version").fetchone()[0], 6)
            self.assertNotIn(
                "instance_id",
                {row[1] for row in rolled_back.execute("PRAGMA table_info(source_accounts)")},
            )
            self.assertNotIn(
                "instance_id",
                {row[1] for row in rolled_back.execute("PRAGMA table_info(task_records)")},
            )
            self.assertEqual(
                rolled_back.execute(
                    "SELECT id, account_id, credential_ref, status FROM google_authorizations"
                ).fetchone(),
                ("authorization-1", "google-account", "credential-ref-1", "connected"),
            )
            self.assertEqual(
                rolled_back.execute("SELECT id, account_id FROM task_records").fetchone(),
                (tasknotes_task_id, "tasknotes-account"),
            )
            self.assertIsNone(
                rolled_back.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'provider_instances'"
                ).fetchone()
            )
            self.assertEqual(
                rolled_back.execute(
                    "SELECT task_id, description FROM task_bodies"
                ).fetchone(),
                (tasknotes_task_id, "Synthetic existing body."),
            )
            self.assertIsNone(rolled_back.execute("PRAGMA foreign_key_check").fetchone())
        finally:
            rolled_back.close()
        collision = sqlite3.connect(legacy_path)
        collision.execute("DROP TABLE issue_connections")
        collision.commit()
        collision.close()
        calendar_connection = sqlite3.connect(legacy_path)
        calendar_connection.execute("PRAGMA foreign_keys = ON")
        calendar_connection.execute(
            """INSERT INTO calendars
               (id, account_id, resource_kind, namespace, external_id,
                source_url, name, timezone, source_updated_at)
               VALUES (?, ?, 'calendar', 'google-calendar', ?, NULL, ?, ?, ?)""",
            ("calendar-id", "google-account", "calendar-1", "Synthetic calendar",
             "Europe/Warsaw", NOW.isoformat()),
        )
        calendar_connection.execute(
            """INSERT INTO calendar_events
               (id, account_id, resource_kind, namespace, external_id, source_url,
                calendar_id, title, span_kind, start_at, end_at, source_timezone,
                start_date, end_date_exclusive, status, busy, source_updated_at)
               VALUES (?, ?, 'calendar_event', ?, ?, NULL, ?, ?, 'timed', ?, ?,
                       'Europe/Warsaw', NULL, NULL, 'confirmed', 0, ?)""",
            ("calendar-event-id", "google-account", "calendar-1", "event-1",
             "calendar-id", "Synthetic event", NOW.isoformat(),
             (NOW + timedelta(hours=1)).isoformat(), NOW.isoformat()),
        )
        calendar_connection.execute(
            """INSERT INTO calendar_discovery
               (account_id, calendar_external_id, calendar_id, name, timezone,
                access_role, discovered_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            ("google-account", "calendar-1", "calendar-id", "Synthetic calendar",
             "Europe/Warsaw", "owner", NOW.isoformat()),
        )
        calendar_connection.execute(
            """INSERT INTO calendar_selections
               (account_id, calendar_external_id, selected, participating)
               VALUES (?, ?, 1, 1)""",
            ("google-account", "calendar-1"),
        )
        calendar_connection.commit()
        calendar_connection.close()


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
                    "SELECT id, name, display_color FROM projects WHERE id = ?",
                    ("calendar-project",),
                ).fetchone(),
                ("calendar-project", "Synthetic project", "#123456"),
            )
            self.assertEqual(
                migrated.execute(
                    "SELECT id, account_id FROM calendars WHERE id = ?",
                    ("calendar-id",),
                ).fetchone(),
                ("calendar-id", "google-account"),
            )
            self.assertEqual(
                migrated.execute(
                    "SELECT calendar_external_id, selected, participating "
                    "FROM calendar_selections WHERE account_id = ?",
                    ("google-account",),
                ).fetchone(),
                ("calendar-1", 1, 1),
            )
            self.assertEqual(
                migrated.execute(
                    "SELECT id, calendar_id, title FROM calendar_events WHERE id = ?",
                    ("calendar-event-id",),
                ).fetchone(),
                ("calendar-event-id", "calendar-id", "Synthetic event"),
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
            self.assertEqual(
                migrated.execute(
                    "SELECT id, account_id, instance_id, namespace, external_id FROM task_records"
                ).fetchone(),
                (
                    tasknotes_task_id,
                    "tasknotes-account",
                    None,
                    "tasknotes",
                    "Tasks/plan.md",
                ),
            )
            self.assertEqual(
                migrated.execute(
                    "SELECT description FROM task_bodies WHERE task_id = ?",
                    (tasknotes_task_id,),
                ).fetchone(),
                ("Synthetic existing body.",),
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
        mapping_values = tasknotes_v1_mappings("Europe/Warsaw").model_dump()
        mapping_values["source_created_property"] = "created_at"
        mapping_values["priority_values"]["low"] = "normal"
        configuration = TaskNotesConfiguration(
            enabled=True,
            source_key=source_key,
            task_root="/tmp/synthetic-tasknotes",
            mappings=mapping_values,
        )

        self._create_schema_prefix(legacy_path, TASKNOTES_SINGLETON_SCHEMA_VERSION)
        with sqlite3.connect(legacy_path) as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute(
                "INSERT INTO projects (id, name, display_color) VALUES (?, ?, ?)",
                (project.id, project.name, project.display_color),
            )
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
            assert task.deadline is not None
            deadline = task.deadline
            connection.execute(
                """INSERT INTO task_records (
                    id, account_id, resource_kind, namespace, external_id, source_url,
                    title, status, source_status, deadline_kind, deadline_value,
                    planned_for, opportunity_for, project_id, source_collection_ref,
                    source_updated_at, blocked, priority, source_priority, tags_json,
                    source_created_at, source_location
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )""",
                (
                    task.id,
                    source_key,
                    task.source.resource_kind,
                    task.source.namespace,
                    task.source.external_id,
                    task.source.source_url,
                    task.title,
                    task.status.value,
                    task.source_status,
                    deadline.kind,
                    deadline.value.isoformat(),
                    task.planned_for.isoformat() if task.planned_for else None,
                    task.opportunity_for.isoformat() if task.opportunity_for else None,
                    task.project_id,
                    task.source_collection_ref,
                    task.source_updated_at.isoformat()
                    if task.source_updated_at
                    else None,
                    int(task.blocked),
                    task.priority.value if task.priority else None,
                    task.source_priority,
                    json.dumps(task.tags),
                    task.source_created_at.isoformat() if task.source_created_at else None,
                    task.source_location,
                ),
            )
            connection.execute(
                "INSERT INTO task_bodies (task_id, description) VALUES (?, ?)",
                (task.id, task.description),
            )
            connection.execute(
                """INSERT INTO task_project_mappings
                   (account_id, namespace, external_ref, project_id)
                   VALUES (?, ?, ?, ?)""",
                (
                    mapping.account_id,
                    mapping.namespace,
                    mapping.external_ref,
                    mapping.project_id,
                ),
            )
            connection.execute(
                """INSERT INTO source_states
                   (connection_id, account_id, capability, scope, phase,
                    last_attempt_at, last_success_at, stale)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    state.connection_id,
                    state.account_id,
                    state.capability,
                    state.scope,
                    state.phase.value,
                    state.last_attempt_at.isoformat(),
                    state.last_success_at.isoformat(),
                    int(state.stale),
                ),
            )
            connection.execute(
                """INSERT INTO tasknotes_configuration
                   (singleton_id, configuration_json, scope_id, updated_at)
                   VALUES (1, ?, ?, ?)""",
                (configuration.model_dump_json(), scope, NOW.isoformat()),
            )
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
                self._create_schema_prefix(
                    database_path, TASKNOTES_SINGLETON_SCHEMA_VERSION
                )
                with sqlite3.connect(database_path) as connection:
                    connection.execute(
                        """INSERT INTO tasknotes_configuration
                           (singleton_id, configuration_json, scope_id, updated_at)
                           VALUES (1, ?, 'legacy-scope', ?)""",
                        (raw_configuration, NOW.isoformat()),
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

    def test_issue_schema_upgrade_keeps_legacy_state_stale_until_reconciled(self) -> None:
        legacy_path = self.root / "legacy-issue-schema.sqlite3"
        connection = sqlite3.connect(legacy_path)
        connection.execute("PRAGMA foreign_keys = ON")
        for version, migration in enumerate(_MIGRATIONS[:7], start=1):
            for statement in migration:
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {version}")

        instance_id = "legacy-instance"
        issue_source = SourceRef(
            instance_id=instance_id,
            resource_kind="task",
            namespace="issues",
            external_id="issue-1",
        )
        issue_task_id = entity_id(issue_source)

        connection.execute(
            """INSERT INTO provider_instances
               (id, provider, base_url, api_root, web_root, verified_at, created_at)
               VALUES (?, 'gitlab', ?, ?, ?, ?, ?)""",
            (
                instance_id,
                "https://gitlab.example.test",
                "https://gitlab.example.test/api/v4",
                "https://gitlab.example.test",
                NOW.isoformat(),
                NOW.isoformat(),
            ),
        )
        connection.execute(
            """INSERT INTO source_accounts
               (id, provider, external_identity, display_name, created_at, instance_id)
               VALUES (?, 'gitlab', ?, ?, ?, ?)""",
            ("legacy-account", "principal-1", "Synthetic principal", NOW.isoformat(), instance_id),
        )
        connection.execute(
            """INSERT INTO issue_connections
               (id, account_id, enabled, identity_active, auth_state, generation)
               VALUES ('legacy-connection', 'legacy-account', 1, 1, 'connected', 0)"""
        )
        connection.execute(
            """INSERT INTO issue_repositories
               (id, instance_id, external_id, name, path, web_path,
                workflow_kind, workflow_external_id)
               VALUES ('legacy-repository', ?, 'project-1', 'Synthetic repo',
                       'group/repo', 'group/repo', 'gitlab_board', 'board-1')""",
            (instance_id,),
        )
        connection.execute(
            """INSERT INTO issue_connection_repositories
               (connection_id, repository_id, enabled, generation)
               VALUES ('legacy-connection', 'legacy-repository', 1, 1)"""
        )
        connection.execute(
            """INSERT INTO issue_workflow_mappings (repository_id, external_value, task_status)
               VALUES ('legacy-repository', 'active', 'in_progress')"""
        )
        connection.execute(
            """INSERT INTO task_records
               (id, account_id, instance_id, resource_kind, namespace, external_id,
                source_url, title, status, source_status)
               VALUES (?, NULL, ?, 'task', 'issues', 'issue-1',
                       'https://gitlab.example.test/group/repo/-/issues/1',
                       'Synthetic issue', 'in_progress', 'active')""",
            (issue_task_id, instance_id),
        )
        connection.execute(
            "INSERT INTO task_bodies (task_id, description) VALUES (?, ?)",
            (issue_task_id, "Synthetic legacy issue body."),
        )
        connection.execute(
            """INSERT INTO issue_facts
               (task_id, instance_id, repository_id, external_issue_id, number,
                source_state, workflow_value, workflow_status, assignees_known)
               VALUES (?, ?, 'legacy-repository', 'issue-1', '1',
                       'open', 'active', 'in_progress', 1)""",
            (issue_task_id, instance_id),
        )
        connection.execute(
            """INSERT INTO issue_observations
               (task_id, connection_id, repository_id, observed_at,
                configuration_generation, identity_generation, data_generation,
                connection_generation, repository_revision, selection_generation)
               VALUES (?, 'legacy-connection', 'legacy-repository', ?,
                       0, 0, 0, 0, 1, 1)""",
            (issue_task_id, NOW.isoformat()),
        )
        connection.execute(
            """INSERT INTO issue_repository_states
               (connection_id, repository_id, issue_phase, workflow_phase,
                issue_last_attempt_at, issue_last_success_at,
                workflow_last_attempt_at, workflow_last_success_at,
                issues_complete, workflow_complete, eligibility_complete,
                configuration_generation, identity_generation, data_generation,
                selection_generation, repository_revision)
               VALUES ('legacy-connection', 'legacy-repository', 'ready', 'ready',
                       ?, ?, ?, ?, 1, 1, 1, 0, 0, 0, 1, 1)""",
            (NOW.isoformat(), NOW.isoformat(), NOW.isoformat(), NOW.isoformat()),
        )
        connection.commit()
        connection.close()

        store = SQLiteStore(legacy_path)
        store.initialize()

        legacy_state = store.get_issue_repository_states("legacy-repository")[0]
        self.assertIsNone(legacy_state.connection_generation)
        snapshot = store.read_snapshot(NOW)
        self.assertEqual([task.id for task in snapshot.tasks.items], [issue_task_id])
        self.assertTrue(snapshot.issue_coverage.stale)
        self.assertFalse(snapshot.issue_coverage.exact_eligibility)
        detail = store.read_task_detail(issue_task_id, NOW)
        assert detail is not None
        self.assertTrue(detail.stale)
        self.assertTrue(detail.source_states[0].stale)
        self.assertEqual(detail.description, "Synthetic legacy issue body.")
        cursor = store.get_issue_reconciliation_cursor(
            "legacy-connection", "legacy-repository"
        )

        self.assertEqual([task.id for task in store.read_snapshot(NOW).tasks.items], [issue_task_id])
        self.assertTrue(
            store.reconcile_issue_repository(
                IssueRepositoryBatch(
                    connection_id=cursor.connection_id,
                    repository_id=cursor.repository_id,
                    configuration_generation=cursor.configuration_generation,
                    identity_generation=cursor.identity_generation,
                    data_generation=cursor.data_generation,
                    connection_generation=cursor.connection_generation,
                    attempt_generation=cursor.attempt_generation,
                    commit_generation=cursor.commit_generation,
                    selection_generation=cursor.selection_generation,
                    repository_revision=cursor.repository_revision,
                    attempted_at=NOW,
                    facts=(
                        IssueFact(
                            external_id="issue-1",
                            number="1",
                            title="Synthetic issue",
                            description="Synthetic legacy issue body.",
                            source_url="https://gitlab.example.test/group/repo/-/issues/1",
                            source_state="open",
                            workflow_value="active",
                            assignees=(),
                        ),
                    ),
                    issues_complete=True,
                    workflow_complete=True,
                    eligibility_complete=True,
                )
            )
        )
        current_state = store.get_issue_repository_states("legacy-repository")[0]
        self.assertEqual(
            current_state.connection_generation,
            cursor.connection_generation,
        )
        current_snapshot = store.read_snapshot(NOW)
        self.assertFalse(current_snapshot.issue_coverage.stale)
        self.assertTrue(current_snapshot.issue_coverage.exact_eligibility)
        current_detail = store.read_task_detail(issue_task_id, NOW)
        assert current_detail is not None
        self.assertFalse(current_detail.stale)

        migrated = sqlite3.connect(legacy_path)
        try:
            self.assertEqual(migrated.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
            self.assertIsNone(migrated.execute("PRAGMA foreign_key_check").fetchone())
            self.assertEqual(
                migrated.execute(
                    """SELECT commit_generation FROM issue_repositories
                       WHERE id = 'legacy-repository'"""
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                migrated.execute(
                    """SELECT connection_generation FROM issue_repository_states
                       WHERE connection_id = 'legacy-connection'"""
                ).fetchone()[0],
                cursor.connection_generation,
            )
        finally:
            migrated.close()

if __name__ == "__main__":
    unittest.main()
