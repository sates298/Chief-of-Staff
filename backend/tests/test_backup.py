from __future__ import annotations

from datetime import UTC, datetime
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import unittest

from app.domain.common import SourcePhase, SourceRef, SourceState, entity_id
from app.domain.tasks import Task, TaskStatus
from app.persistence.backup import create_backup, restore_backup
from app.persistence.sqlite import SCHEMA_VERSION, SQLiteStore, _MIGRATIONS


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


if __name__ == "__main__":
    unittest.main()
