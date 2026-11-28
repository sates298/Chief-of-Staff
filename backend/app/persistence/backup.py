from __future__ import annotations

import argparse
import os
import sqlite3
import stat
import sys
import tempfile
from contextlib import closing
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.persistence.sqlite import (
    APPLE_REMINDERS_SCHEMA_VERSION,
    SCHEMA_VERSION,
    TASK_WORK_WINDOWS_SCHEMA_VERSION,
    TASKNOTES_MULTI_SOURCE_SCHEMA_VERSION,
    TASKNOTES_SINGLETON_SCHEMA_VERSION,
    SQLiteStore,
)

_REQUIRED_TABLES = {
    "projects",
    "source_accounts",
    "google_authorizations",
    "source_states",
    "task_records",
    "task_bodies",
    "tasknotes_sources",
    "tasknotes_scope_namespaces",
    "tasknotes_legacy_configurations",
    "calendars",
    "calendar_events",
    "calendar_discovery",
    "calendar_selections",
    "calendar_sync_generation",
    "calendar_tombstones",
    "calendar_event_observations",
    "calendar_preferences",
    "calendar_relationship_decisions",
    "calendar_decision_sources",
    "calendar_rule_settings",
    "calendar_relationship_observations",
    "provider_instances",
    "issue_connections",
    "issue_repositories",
    "issue_connection_repositories",
    "issue_workflow_mappings",
    "issue_repository_states",
    "issue_facts",
    "issue_assignees",
    "issue_observations",
    "issue_credential_cleanup",
    "issue_api_budgets",
    "task_work_windows",
    "reminders_pairing",
    "reminders_lists",
}


def _private_file(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    metadata = path.stat()
    return metadata.st_uid == os.getuid() and not (stat.S_IMODE(metadata.st_mode) & 0o077)


def _connect_read_only(path: Path) -> sqlite3.Connection:
    if not _private_file(path):
        raise ValueError("database file must be private, regular, and owned by the current user")
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    connection.execute("PRAGMA busy_timeout = 5000")
    return connection


def _validate_database(
    connection: sqlite3.Connection, *, allow_older: bool = False
) -> None:
    integrity = connection.execute("PRAGMA integrity_check").fetchone()
    if integrity is None or integrity[0] != "ok":
        raise ValueError("SQLite integrity check failed")
    if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("SQLite foreign-key check failed")
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION or (
        version != SCHEMA_VERSION and not allow_older
    ):
        raise ValueError("database schema is not current")
    tables = {
        row[0]
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    required = set(_REQUIRED_TABLES)
    if allow_older:
        if version < 2:
            required.difference_update(
                {"task_bodies", "task_project_mappings", "tasknotes_configuration"}
            )
        if version < 3:
            required.difference_update(
                {
                    "calendar_discovery",
                    "calendar_selections",
                    "calendar_sync_generation",
                    "calendar_tombstones",
                    "calendar_event_observations",
                }
            )
        if version < 4:
            required.difference_update(
                {
                    "calendar_preferences",
                    "calendar_relationship_decisions",
                    "calendar_rule_settings",
                    "calendar_decision_sources",
                    "calendar_relationship_observations",
                }
            )
        if version < TASKNOTES_SINGLETON_SCHEMA_VERSION:
            required.difference_update(
                {
                    "tasknotes_sources",
                    "tasknotes_scope_namespaces",
                    "tasknotes_legacy_configurations",
                }
            )
        elif version == TASKNOTES_SINGLETON_SCHEMA_VERSION:
            required.difference_update(
                {
                    "tasknotes_sources",
                    "tasknotes_scope_namespaces",
                    "tasknotes_legacy_configurations",
                }
            )
            required.add("tasknotes_configuration")
        elif version == TASKNOTES_MULTI_SOURCE_SCHEMA_VERSION:
            required.discard("tasknotes_legacy_configurations")
        if version < 7:
            required.difference_update(
                {
                    "provider_instances",
                    "issue_connections",
                    "issue_repositories",
                    "issue_connection_repositories",
                    "issue_workflow_mappings",
                    "issue_repository_states",
                    "issue_facts",
                    "issue_assignees",
                    "issue_observations",
                }
            )
        if version < 12:
            required.discard("issue_credential_cleanup")
        if version < 13:
            required.discard("issue_api_budgets")
        if version < TASK_WORK_WINDOWS_SCHEMA_VERSION:
            required.discard("task_work_windows")
        if version < APPLE_REMINDERS_SCHEMA_VERSION:
            required.difference_update({"reminders_pairing", "reminders_lists"})
    if not required.issubset(tables):
        raise ValueError("database is not a Chief of Staff application database")

def _private_directory(path: Path) -> Path:
    if path.is_symlink():
        raise ValueError("backup directory must not be a symlink")
    if not path.exists():
        if not path.parent.is_dir() or path.parent.is_symlink():
            raise ValueError("backup directory parent must be an existing, non-symlink directory")
        path.mkdir(mode=0o700)
    metadata = path.stat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid():
        raise ValueError("backup directory must be owned by the current user")
    if stat.S_IMODE(metadata.st_mode) & 0o077:
        raise ValueError("backup directory permissions must be private (0700)")
    return path


def _sync_file(path: Path) -> None:
    with path.open("rb") as file:
        os.fsync(file.fileno())


def _publish_without_overwrite(temporary: Path, destination: Path) -> None:
    os.link(temporary, destination)
    temporary.unlink()
    directory_fd = os.open(destination.parent, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def create_backup(
    database_path: Path,
    backup_directory: Path,
    *,
    now: datetime | None = None,
) -> Path:
    """Create a private, consistent SQLite snapshot without replacing an existing backup."""
    source_path = Path(database_path)
    directory = _private_directory(Path(backup_directory))
    with closing(_connect_read_only(source_path)) as source:
        _validate_database(source)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".cos-backup-", suffix=".tmp", dir=directory
        )
        os.fchmod(descriptor, 0o600)
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            with closing(sqlite3.connect(temporary, timeout=5)) as destination:
                source.backup(destination)
                _validate_database(destination)
            _sync_file(temporary)
            timestamp = (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
            destination_path = directory / f"chief-of-staff-{timestamp}-{uuid4().hex[:8]}.sqlite3"
            _publish_without_overwrite(temporary, destination_path)
            return destination_path
        finally:
            temporary.unlink(missing_ok=True)


def _expire_restored_calendar_content(
    connection: sqlite3.Connection,
    *,
    now: datetime,
    timezone: str,
) -> None:
    zone = ZoneInfo(timezone)
    local_day = now.astimezone(zone).date()
    start = datetime.combine(local_day - timedelta(days=7), time.min, tzinfo=zone).astimezone(UTC)
    end = datetime.combine(local_day + timedelta(days=31), time.min, tzinfo=zone).astimezone(UTC)
    rows = connection.execute(
        """SELECT e.*, c.timezone FROM calendar_events e
           JOIN calendars c ON c.id = e.calendar_id"""
    ).fetchall()
    for row in rows:
        if row["span_kind"] == "timed":
            keep = (
                datetime.fromisoformat(row["end_at"]).astimezone(UTC) > start
                and datetime.fromisoformat(row["start_at"]).astimezone(UTC) < end
            )
        else:
            source_zone = ZoneInfo(row["timezone"] or timezone)
            span_start = datetime.combine(
                date.fromisoformat(row["start_date"]), time.min, tzinfo=source_zone
            ).astimezone(UTC)
            span_end = datetime.combine(
                date.fromisoformat(row["end_date_exclusive"]), time.min, tzinfo=source_zone
            ).astimezone(UTC)
            keep = span_start < end and start < span_end
        if not keep:
            related = connection.execute(
                """SELECT 1 FROM calendar_relationship_decisions
                   WHERE kind='reserves' AND accepted=1
                     AND (left_identity=? OR right_identity=?) LIMIT 1""",
                (row["id"], row["id"]),
            ).fetchone()
            if not related:
                connection.execute(
                    "DELETE FROM calendar_event_observations WHERE event_id = ?", (row["id"],)
                )
            connection.execute("DELETE FROM calendar_events WHERE id = ?", (row["id"],))
    cutoff = (now.astimezone(UTC) - timedelta(days=90)).isoformat()
    connection.execute("DELETE FROM calendar_tombstones WHERE observed_at < ?", (cutoff,))
    connection.execute("DELETE FROM calendar_event_observations WHERE observed_at < ?", (cutoff,))


def restore_backup(
    backup_path: Path,
    database_path: Path,
    *,
    confirmed: bool,
    backend_stopped: bool,
    timezone: str = "Europe/Warsaw",
    now: datetime | None = None,
) -> Path:
    """Restore to a new private database; the caller must confirm and stop the backend."""
    if not confirmed or not backend_stopped:
        raise ValueError("restore requires explicit confirmation and an assertion that the backend is stopped")
    source_path = Path(backup_path)
    destination_path = Path(database_path)
    if not _private_file(source_path):
        raise ValueError("backup file must be private, regular, and owned by the current user")
    if destination_path.exists() or destination_path.is_symlink():
        raise FileExistsError("restore target must not already exist")
    if (
        not destination_path.parent.is_dir()
        or destination_path.parent.is_symlink()
        or destination_path.parent.stat().st_uid != os.getuid()
        or stat.S_IMODE(destination_path.parent.stat().st_mode) & 0o077
    ):
        raise ValueError("restore target parent must be an existing private directory")
    ZoneInfo(timezone)
    captured = (now or datetime.now(UTC)).astimezone(UTC)

    with closing(_connect_read_only(source_path)) as source:
        _validate_database(source, allow_older=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination_path.name}-restore-", suffix=".tmp", dir=destination_path.parent
        )
        os.fchmod(descriptor, 0o600)
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            with closing(sqlite3.connect(temporary, timeout=5)) as destination:
                source.backup(destination)
            # Apply append-only schema migrations before validating the restored copy.
            SQLiteStore(temporary).initialize()
            with closing(sqlite3.connect(temporary, timeout=5)) as destination:
                destination.row_factory = sqlite3.Row
                destination.execute("PRAGMA foreign_keys = ON")
                destination.execute("BEGIN IMMEDIATE")
                destination.execute(
                    "DELETE FROM task_records WHERE namespace = 'apple_reminders' "
                    "AND account_id IN (SELECT id FROM source_accounts WHERE provider = 'apple_reminders')"
                )
                destination.execute(
                    "DELETE FROM source_states WHERE connection_id = 'apple_reminders' AND capability = 'tasks'"
                )
                destination.execute("DELETE FROM reminders_lists")
                destination.execute("DELETE FROM reminders_pairing")
                destination.execute("DELETE FROM source_accounts WHERE provider = 'apple_reminders'")
                destination.execute(
                    """UPDATE source_states
                       SET phase=CASE WHEN phase='disabled' THEN 'disabled' ELSE 'pending' END,
                           stale=CASE WHEN phase='disabled' THEN stale ELSE 1 END,
                           error_code=CASE WHEN phase='disabled' THEN error_code
                                           ELSE 'restore_refresh_required' END"""
                )
                destination.execute(
                    "UPDATE calendar_sync_generation SET generation=generation+1"
                )
                _expire_restored_calendar_content(
                    destination, now=captured, timezone=timezone
                )
                destination.execute(
                    """UPDATE issue_connections SET
                           enabled = 0, identity_active = 0, auth_state = 'reconnect_required',
                           credential_ref = NULL, workflow_credential_ref = NULL,
                           verified_permissions_json = '[]',
                           error_code = 'restore_reconnect_required', generation = generation + 1"""
                )
                destination.execute(
                    """UPDATE issue_connection_repositories
                       SET enabled = 0, generation = generation + 1"""
                )
                destination.execute(
                    """UPDATE issue_repository_states
                       SET issue_phase = 'disabled', workflow_phase = 'disabled',
                           issues_complete = 0, workflow_complete = 0, eligibility_complete = 0,
                           issue_error_code = 'restore_reconnect_required',
                           workflow_error_code = 'restore_reconnect_required'"""
                )
                destination.execute(
                    """UPDATE provider_instances SET
                           configuration_generation = configuration_generation + 1,
                           identity_generation = identity_generation + 1,
                           data_generation = data_generation + 1"""
                )
                destination.execute("COMMIT")
                _validate_database(destination)
            _sync_file(temporary)
            _publish_without_overwrite(temporary, destination_path)
            return destination_path
        finally:
            temporary.unlink(missing_ok=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Private Chief of Staff SQLite backup and restore")
    subparsers = parser.add_subparsers(dest="command", required=True)
    backup_parser = subparsers.add_parser("backup", help="create a consistent private backup")
    backup_parser.add_argument("--database", type=Path, required=True)
    backup_parser.add_argument("--directory", type=Path, required=True)
    restore_parser = subparsers.add_parser("restore", help="restore into a new database file")
    restore_parser.add_argument("--backup", type=Path, required=True)
    restore_parser.add_argument("--database", type=Path, required=True)
    restore_parser.add_argument("--confirm", action="store_true", help="confirm the restore operation")
    restore_parser.add_argument("--timezone", default="Europe/Warsaw")
    restore_parser.add_argument(
        "--backend-stopped",
        action="store_true",
        help="assert that the backend is stopped and will stay stopped during restore",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "backup":
            result = create_backup(args.database, args.directory)
        else:
            result = restore_backup(
                args.backup,
                args.database,
                confirmed=args.confirm,
                backend_stopped=args.backend_stopped,
                timezone=args.timezone,
            )
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"Backup operation failed: {error}", file=sys.stderr)
        return 1
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
