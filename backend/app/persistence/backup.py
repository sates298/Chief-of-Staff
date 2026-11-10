from __future__ import annotations

import argparse
import os
import sqlite3
import stat
import sys
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from app.persistence.sqlite import SCHEMA_VERSION

_REQUIRED_TABLES = {"source_accounts", "google_authorizations", "source_states", "task_records", "task_bodies"}


def _connect_read_only(path: Path) -> sqlite3.Connection:
    if path.is_symlink() or not path.is_file():
        raise ValueError("database path must be a regular, non-symlink file")
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    connection.execute("PRAGMA busy_timeout = 5000")
    return connection


def _validate_database(connection: sqlite3.Connection) -> None:
    if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
        raise ValueError("SQLite integrity check failed")
    if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("SQLite foreign-key check failed")
    if connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
        raise ValueError("database schema is not current")
    tables = {
        row[0]
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    if not _REQUIRED_TABLES.issubset(tables):
        raise ValueError("database is not a Chief of Staff application database")


def _private_directory(path: Path) -> Path:
    if path.is_symlink():
        raise ValueError("backup directory must not be a symlink")
    if not path.exists():
        if not path.parent.is_dir():
            raise ValueError("backup directory parent must already exist")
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


def restore_backup(
    backup_path: Path,
    database_path: Path,
    *,
    confirmed: bool,
    backend_stopped: bool,
) -> Path:
    """Restore to a new private database; the caller must confirm and stop the backend."""
    if not confirmed or not backend_stopped:
        raise ValueError("restore requires explicit confirmation and an assertion that the backend is stopped")
    source_path = Path(backup_path)
    destination_path = Path(database_path)
    if source_path.is_symlink() or not source_path.is_file():
        raise ValueError("backup path must be a regular, non-symlink file")
    source_metadata = source_path.stat()
    if source_metadata.st_uid != os.getuid() or stat.S_IMODE(source_metadata.st_mode) & 0o077:
        raise ValueError("backup file must be private and owned by the current user")
    if destination_path.exists() or destination_path.is_symlink():
        raise FileExistsError("restore target must not already exist")
    if not destination_path.parent.is_dir() or destination_path.parent.is_symlink():
        raise ValueError("restore target parent must be an existing, non-symlink directory")

    with closing(_connect_read_only(source_path)) as source:
        _validate_database(source)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination_path.name}-restore-", suffix=".tmp", dir=destination_path.parent
        )
        os.fchmod(descriptor, 0o600)
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            with closing(sqlite3.connect(temporary, timeout=5)) as destination:
                source.backup(destination)
                destination.execute("BEGIN IMMEDIATE")
                destination.execute(
                    """UPDATE source_states
                       SET phase = CASE WHEN phase = 'disabled' THEN 'disabled' ELSE 'pending' END,
                           stale = CASE WHEN phase = 'disabled' THEN stale ELSE 1 END,
                           error_code = CASE WHEN phase = 'disabled' THEN error_code
                                             ELSE 'restore_refresh_required' END"""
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
            )
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"Backup operation failed: {error}", file=sys.stderr)
        return 1
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
