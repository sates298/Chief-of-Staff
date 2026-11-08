from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Sequence

from pydantic import ValidationError
from app.domain.accounts import GoogleAuthorization, SourceAccount

from app.domain.calendars import (
    AllDaySpan,
    Calendar,
    CalendarEvent,
    EventSpan,
    TimedSpan,
)
from app.domain.common import (
    Availability,
    CoverageWindow,
    DateValue,
    DomainSnapshot,
    InstantValue,
    SourcePhase,
    SourceRef,
    SourceState,
    TemporalValue,
)
from app.domain.emails import EmailAddress, EmailMessage
from app.domain.projects import Project


from app.domain.tasks import Task


_MIGRATIONS: tuple[tuple[str, ...], ...] = (
    (
        """CREATE TABLE projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            display_color TEXT
        )""",
        """CREATE TABLE source_states (
            connection_id TEXT NOT NULL,
            account_id TEXT NOT NULL,
            capability TEXT NOT NULL CHECK (capability IN ('tasks', 'calendars', 'emails')),
            scope TEXT NOT NULL,
            phase TEXT NOT NULL CHECK (phase IN ('pending', 'ready', 'error', 'disabled')),
            last_attempt_at TEXT,
            last_success_at TEXT,
            window_start_kind TEXT CHECK (window_start_kind IN ('date', 'instant')),
            window_start_value TEXT,
            window_end_kind TEXT CHECK (window_end_kind IN ('date', 'instant')),
            window_end_value TEXT,
            stale INTEGER NOT NULL CHECK (stale IN (0, 1)),
            error_code TEXT,
            PRIMARY KEY (connection_id, capability, scope)
        )""",
        """CREATE TABLE task_records (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            resource_kind TEXT NOT NULL CHECK (resource_kind = 'task'),
            namespace TEXT NOT NULL,
            external_id TEXT NOT NULL,
            source_url TEXT,
            title TEXT NOT NULL,
            status TEXT NOT NULL,
            source_status TEXT,
            deadline_kind TEXT CHECK (deadline_kind IN ('date', 'instant')),
            deadline_value TEXT,
            planned_for TEXT,
            opportunity_for TEXT,
            project_id TEXT REFERENCES projects(id),
            source_collection_ref TEXT,
            source_updated_at TEXT,
            UNIQUE (account_id, resource_kind, namespace, external_id)
        )""",
        """CREATE TABLE calendars (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            resource_kind TEXT NOT NULL CHECK (resource_kind = 'calendar'),
            namespace TEXT NOT NULL,
            external_id TEXT NOT NULL,
            source_url TEXT,
            name TEXT NOT NULL,
            timezone TEXT,
            source_updated_at TEXT,
            UNIQUE (account_id, resource_kind, namespace, external_id)
        )""",
        """CREATE TABLE calendar_events (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            resource_kind TEXT NOT NULL CHECK (resource_kind = 'calendar_event'),
            namespace TEXT NOT NULL,
            external_id TEXT NOT NULL,
            source_url TEXT,
            calendar_id TEXT NOT NULL REFERENCES calendars(id),
            title TEXT,
            span_kind TEXT NOT NULL CHECK (span_kind IN ('timed', 'all_day')),
            start_at TEXT,
            end_at TEXT,
            source_timezone TEXT,
            start_date TEXT,
            end_date_exclusive TEXT,
            status TEXT NOT NULL,
            busy INTEGER CHECK (busy IN (0, 1)),
            source_updated_at TEXT,
            UNIQUE (account_id, resource_kind, namespace, external_id)
        )""",
        """CREATE TABLE email_messages (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            resource_kind TEXT NOT NULL CHECK (resource_kind = 'email'),
            namespace TEXT NOT NULL,
            external_id TEXT NOT NULL,
            source_url TEXT,
            subject TEXT,
            sender_address TEXT,
            sender_display_name TEXT,
            received_at TEXT,
            preview TEXT,
            source_updated_at TEXT,
            UNIQUE (account_id, resource_kind, namespace, external_id)
        )""",
        """CREATE TABLE email_recipients (
            message_id TEXT NOT NULL REFERENCES email_messages(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            address TEXT NOT NULL,
            display_name TEXT,
            PRIMARY KEY (message_id, position)
        )""",
    ),
    (
        """CREATE TABLE source_accounts (
            id TEXT PRIMARY KEY,
            provider TEXT NOT NULL CHECK (provider = 'google'),
            external_identity TEXT NOT NULL,
            display_name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (provider, external_identity)
        )""",
        """CREATE TABLE google_authorizations (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL REFERENCES source_accounts(id),
            credential_ref TEXT,
            status TEXT NOT NULL CHECK (status IN (
                'staging', 'connected', 'disconnected', 'disconnecting',
                'local_delete_failed', 'reconnect_required', 'policy_blocked'
            )),
            granted_scopes_json TEXT NOT NULL,
            last_error_code TEXT,
            revocation_unconfirmed INTEGER NOT NULL CHECK (revocation_unconfirmed IN (0, 1)),
            UNIQUE (account_id)
        )""",
    ),
)


@dataclass(frozen=True)
class SQLiteSnapshot:
    tasks: DomainSnapshot[Task]
    calendars: DomainSnapshot[Calendar]
    events: DomainSnapshot[CalendarEvent]
    emails: DomainSnapshot[EmailMessage]
    projects: tuple[Project, ...]


def _timestamp(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value is not None else None


def _parse_datetime(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value is not None else None


def _temporal_columns(value: TemporalValue | None) -> tuple[str | None, str | None]:
    if value is None:
        return None, None
    raw_value = value.value.astimezone(UTC) if value.kind == "instant" else value.value
    return value.kind, raw_value.isoformat()


def _temporal_value(kind: str | None, value: str | None) -> TemporalValue | None:
    if kind is None and value is None:
        return None
    if kind is None or value is None:
        raise ValueError("stored temporal value is incomplete")
    if kind == "date":
        return DateValue(value=date.fromisoformat(value))
    if kind == "instant":
        return InstantValue(value=datetime.fromisoformat(value))
    raise ValueError("stored temporal value kind is invalid")

def _source_values(source: SourceRef) -> tuple[str, str, str, str, str | None]:
    return (
        source.account_id,
        source.resource_kind,
        source.namespace,
        source.external_id,
        source.source_url,
    )


def _source(row: sqlite3.Row) -> SourceRef:
    return SourceRef(
        account_id=row["account_id"],
        resource_kind=row["resource_kind"],
        namespace=row["namespace"],
        external_id=row["external_id"],
        source_url=row["source_url"],
    )


def _state_window_columns(
    window: CoverageWindow | None,
) -> tuple[str | None, str | None, str | None, str | None]:
    if window is None:
        return None, None, None, None
    start_kind, start_value = _temporal_columns(window.start)
    end_kind, end_value = _temporal_columns(window.end)
    return start_kind, start_value, end_kind, end_value


def _state_window(row: sqlite3.Row) -> CoverageWindow | None:
    start = _temporal_value(row["window_start_kind"], row["window_start_value"])
    end = _temporal_value(row["window_end_kind"], row["window_end_value"])
    if start is None and end is None:
        return None
    if start is None or end is None:
        raise ValueError("stored source coverage window is incomplete")
    return CoverageWindow(start=start, end=end)


def _state(row: sqlite3.Row) -> SourceState:
    return SourceState(
        connection_id=row["connection_id"],
        account_id=row["account_id"],
        capability=row["capability"],
        scope=row["scope"],
        phase=row["phase"],
        last_attempt_at=_parse_datetime(row["last_attempt_at"]),
        last_success_at=_parse_datetime(row["last_success_at"]),
        covered_window=_state_window(row),
        stale=bool(row["stale"]),
        error_code=row["error_code"],
    )


def _availability(states: Sequence[SourceState]) -> Availability:
    if not states:
        return Availability.NOT_CONFIGURED
    enabled = [state for state in states if state.phase != SourcePhase.DISABLED]
    if not enabled:
        return Availability.DISABLED
    usable = [state for state in enabled if state.phase == SourcePhase.READY]
    if usable and len(usable) == len(enabled) and not any(state.stale for state in enabled):
        return Availability.READY
    has_cached_snapshot = any(state.last_success_at is not None for state in enabled)
    if usable or has_cached_snapshot:
        return Availability.PARTIAL
    if any(state.phase == SourcePhase.ERROR for state in enabled):
        return Availability.UNAVAILABLE
    return Availability.PENDING


def _record_scope(record: Task | Calendar | CalendarEvent | EmailMessage) -> str:
    if isinstance(record, Task):
        return record.source_collection_ref or record.source.namespace
    if isinstance(record, CalendarEvent):
        return record.calendar_id
    if isinstance(record, Calendar):
        return record.id
    return record.source.namespace


def _active_scopes(states: Sequence[SourceState]) -> set[tuple[str, str]]:
    return {
        (state.account_id, state.scope)
        for state in states
        if state.phase != SourcePhase.DISABLED
    }

def _validate_states(
    states: Sequence[SourceState],
    capability: str,
    required_scopes: set[tuple[str, str]],
) -> list[SourceState]:
    validated = [SourceState.model_validate(state) for state in states]
    if any(state.capability != capability for state in validated):
        raise ValueError(f"source state capability must be {capability!r}")
    available_scopes = {(state.account_id, state.scope) for state in validated}
    if not required_scopes.issubset(available_scopes):
        raise ValueError("each record requires a matching account and source scope")
    return validated




def _upsert_states(connection: sqlite3.Connection, states: Sequence[SourceState]) -> None:
    for state in states:
        start_kind, start_value, end_kind, end_value = _state_window_columns(
            state.covered_window
        )
        connection.execute(
            """INSERT INTO source_states (
                connection_id, account_id, capability, scope, phase,
                last_attempt_at, last_success_at, window_start_kind,
                window_start_value, window_end_kind, window_end_value,
                stale, error_code
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(connection_id, capability, scope) DO UPDATE SET
                account_id=excluded.account_id, phase=excluded.phase,
                last_attempt_at=excluded.last_attempt_at,
                last_success_at=excluded.last_success_at,
                window_start_kind=excluded.window_start_kind,
                window_start_value=excluded.window_start_value,
                window_end_kind=excluded.window_end_kind,
                window_end_value=excluded.window_end_value,
                stale=excluded.stale, error_code=excluded.error_code""",
            (
                state.connection_id,
                state.account_id,
                state.capability,
                state.scope,
                state.phase.value,
                _timestamp(state.last_attempt_at),
                _timestamp(state.last_success_at),
                start_kind,
                start_value,
                end_kind,
                end_value,
                int(state.stale),
                state.error_code,
            ),
        )


def _read_tasks(connection: sqlite3.Connection) -> list[Task]:

    rows = connection.execute("SELECT * FROM task_records ORDER BY id").fetchall()
    return [
        Task(
            id=row["id"],
            source=_source(row),
            title=row["title"],
            status=row["status"],
            source_status=row["source_status"],
            deadline=_temporal_value(row["deadline_kind"], row["deadline_value"]),
            planned_for=_date(row["planned_for"]),
            opportunity_for=_date(row["opportunity_for"]),
            project_id=row["project_id"],
            source_collection_ref=row["source_collection_ref"],
            source_updated_at=_parse_datetime(row["source_updated_at"]),
        )
        for row in rows
    ]


def _read_calendars(connection: sqlite3.Connection) -> list[Calendar]:
    rows = connection.execute("SELECT * FROM calendars ORDER BY id").fetchall()
    return [
        Calendar(
            id=row["id"],
            source=_source(row),
            name=row["name"],
            timezone=row["timezone"],
            source_updated_at=_parse_datetime(row["source_updated_at"]),
        )
        for row in rows
    ]


def _read_events(connection: sqlite3.Connection) -> list[CalendarEvent]:
    rows = connection.execute("SELECT * FROM calendar_events ORDER BY id").fetchall()
    events: list[CalendarEvent] = []
    for row in rows:
        if row["span_kind"] == "timed":
            span: EventSpan = TimedSpan(
                start_at=datetime.fromisoformat(row["start_at"]),
                end_at=datetime.fromisoformat(row["end_at"]),
                source_timezone=row["source_timezone"],
            )
        elif row["span_kind"] == "all_day":
            span = AllDaySpan(
                start_date=date.fromisoformat(row["start_date"]),
                end_date_exclusive=date.fromisoformat(row["end_date_exclusive"]),
            )
        else:
            raise ValueError("stored event span kind is invalid")
        events.append(
            CalendarEvent(
                id=row["id"],
                source=_source(row),
                calendar_id=row["calendar_id"],
                title=row["title"],
                span=span,
                status=row["status"],
                busy=None if row["busy"] is None else bool(row["busy"]),
                source_updated_at=_parse_datetime(row["source_updated_at"]),
            )
        )
    return events


def _read_emails(connection: sqlite3.Connection) -> list[EmailMessage]:
    rows = connection.execute("SELECT * FROM email_messages ORDER BY id").fetchall()
    messages: list[EmailMessage] = []
    for row in rows:
        recipients = connection.execute(
            "SELECT address, display_name FROM email_recipients "
            "WHERE message_id = ? ORDER BY position",
            (row["id"],),
        ).fetchall()
        sender = (
            EmailAddress(
                address=row["sender_address"],
                display_name=row["sender_display_name"],
            )
            if row["sender_address"] is not None
            else None
        )
        messages.append(
            EmailMessage(
                id=row["id"],
                source=_source(row),
                subject=row["subject"],
                sender=sender,
                recipients=[
                    EmailAddress(address=recipient["address"], display_name=recipient["display_name"])
                    for recipient in recipients
                ],
                received_at=_parse_datetime(row["received_at"]),
                preview=row["preview"],
                source_updated_at=_parse_datetime(row["source_updated_at"]),
            )
        )
    return messages



class SQLiteStore:
    """Typed SQLite persistence for canonical records and scoped source state."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def _connect(self, create: bool = True) -> sqlite3.Connection:
        if create:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        else:
            if not self.path.is_file():
                raise sqlite3.OperationalError("database file is missing")
            connection = sqlite3.connect(
                self.path.resolve().as_uri() + "?mode=rw",
                uri=True,
                timeout=5,
                isolation_level=None,
            )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    def initialize(self) -> None:
        with closing(self._connect()) as connection:
            while True:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    version = connection.execute("PRAGMA user_version").fetchone()[0]
                    if version > len(_MIGRATIONS):
                        raise sqlite3.DatabaseError(
                            "database schema is newer than this application"
                        )
                    if version == len(_MIGRATIONS):
                        connection.execute("COMMIT")
                        return
                    for statement in _MIGRATIONS[version]:
                        connection.execute(statement)
                    connection.execute(f"PRAGMA user_version = {version + 1}")
                    connection.execute("COMMIT")
                except Exception:
                    if connection.in_transaction:
                        connection.execute("ROLLBACK")
                    raise

    @staticmethod
    def _account_authorization(
        row: sqlite3.Row,
    ) -> tuple[SourceAccount, GoogleAuthorization]:
        account = SourceAccount(
            id=row["id"],
            provider=row["provider"],
            external_identity=row["external_identity"],
            display_name=row["display_name"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )
        authorization = GoogleAuthorization(
            id=row["authorization_id"],
            account_id=row["authorization_account_id"],
            credential_ref=row["credential_ref"],
            status=row["status"],
            granted_scopes=tuple(json.loads(row["granted_scopes_json"])),
            last_error_code=row["last_error_code"],
            revocation_unconfirmed=bool(row["revocation_unconfirmed"]),
        )
        return account, authorization

    def list_google_authorizations(
        self,
    ) -> tuple[tuple[SourceAccount, GoogleAuthorization], ...]:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            rows = database.execute(
                """SELECT a.*, c.id AS authorization_id,
                          c.account_id AS authorization_account_id,
                          c.credential_ref, c.status, c.granted_scopes_json,
                          c.last_error_code, c.revocation_unconfirmed
                   FROM source_accounts AS a
                   JOIN google_authorizations AS c ON c.account_id = a.id
                   ORDER BY a.created_at, a.id"""
            ).fetchall()
        return tuple(self._account_authorization(row) for row in rows)

    def get_google_authorization(
        self, account_id: str
    ) -> tuple[SourceAccount, GoogleAuthorization] | None:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            row = database.execute(
                """SELECT a.*, c.id AS authorization_id,
                          c.account_id AS authorization_account_id,
                          c.credential_ref, c.status, c.granted_scopes_json,
                          c.last_error_code, c.revocation_unconfirmed
                   FROM source_accounts AS a
                   JOIN google_authorizations AS c ON c.account_id = a.id
                   WHERE a.id = ?""",
                (account_id,),
            ).fetchone()
        return self._account_authorization(row) if row is not None else None

    def find_google_account(self, external_identity: str) -> SourceAccount | None:
        self.initialize()
        with closing(self._connect(create=False)) as database:
            row = database.execute(
                """SELECT * FROM source_accounts
                   WHERE provider = 'google' AND external_identity = ?""",
                (external_identity,),
            ).fetchone()
        return SourceAccount(**dict(row)) if row is not None else None

    def save_google_authorization(
        self, account: SourceAccount, authorization_value: GoogleAuthorization
    ) -> tuple[SourceAccount, GoogleAuthorization]:
        account_value = SourceAccount.model_validate(account)
        authorization = GoogleAuthorization.model_validate(authorization_value)
        if account_value.provider != "google":
            raise ValueError("only Google account metadata is supported")
        if account_value.id != authorization.account_id:
            raise ValueError("authorization account reference does not match")
        if authorization.status not in ("staging", "connected") or authorization.credential_ref is None:
            raise ValueError("a persisted authorization requires an opaque credential reference")
        self.initialize()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                existing_account = database.execute(
                    """SELECT id, created_at FROM source_accounts
                       WHERE provider = 'google' AND external_identity = ?""",
                    (account_value.external_identity,),
                ).fetchone()
                if existing_account is None:
                    database.execute(
                        """INSERT INTO source_accounts
                           (id, provider, external_identity, display_name, created_at)
                           VALUES (?, 'google', ?, ?, ?)""",
                        (
                            account_value.id,
                            account_value.external_identity,
                            account_value.display_name,
                            account_value.created_at.isoformat(),
                        ),
                    )
                    stable_account_id = account_value.id
                    created_at = account_value.created_at
                else:
                    stable_account_id = existing_account["id"]
                    created_at = datetime.fromisoformat(existing_account["created_at"])
                    database.execute(
                        "UPDATE source_accounts SET display_name = ? WHERE id = ?",
                        (account_value.display_name, stable_account_id),
                    )
                if stable_account_id != authorization.account_id:
                    raise ValueError("Google identity resolved to a different account id")
                existing = database.execute(
                    """SELECT id, revocation_unconfirmed FROM google_authorizations
                       WHERE account_id = ?""",
                    (stable_account_id,),
                ).fetchone()
                stable_authorization_id = existing["id"] if existing else authorization.id
                prior_notice = bool(existing["revocation_unconfirmed"]) if existing else False
                database.execute(
                    """INSERT INTO google_authorizations
                       (id, account_id, credential_ref, status, granted_scopes_json,
                        last_error_code, revocation_unconfirmed)
                       VALUES (?, ?, ?, ?, ?, NULL, ?)
                       ON CONFLICT(account_id) DO UPDATE SET
                           credential_ref = excluded.credential_ref,
                           status = excluded.status,
                           granted_scopes_json = excluded.granted_scopes_json,
                           last_error_code = NULL""",
                    (
                        stable_authorization_id,
                        stable_account_id,
                        authorization.credential_ref,
                        authorization.status,
                        json.dumps(list(authorization.granted_scopes), separators=(",", ":")),
                        int(prior_notice or authorization.revocation_unconfirmed),
                    ),
                )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return (
            account_value.model_copy(update={"id": stable_account_id, "created_at": created_at}),
            authorization.model_copy(
                update={"id": stable_authorization_id, "account_id": stable_account_id}
            ),
        )

    def complete_google_authorization(self, account_id: str) -> None:
        self.initialize()
        with closing(self._connect()) as database:
            cursor = database.execute(
                """UPDATE google_authorizations SET status = 'connected',
                   last_error_code = NULL
                   WHERE account_id = ? AND status = 'staging'
                   AND credential_ref IS NOT NULL""",
                (account_id,),
            )
            if cursor.rowcount != 1:
                raise KeyError("Google authorization is not staged")

    def mark_google_authorization_error(
        self, account_id: str, error_code: str, status: str | None = None
    ) -> None:
        self.initialize()
        with closing(self._connect()) as database:
            if status is None:
                cursor = database.execute(
                    "UPDATE google_authorizations SET last_error_code = ? WHERE account_id = ?",
                    (error_code, account_id),
                )
            else:
                cursor = database.execute(
                    """UPDATE google_authorizations SET last_error_code = ?, status = ?
                       WHERE account_id = ?""",
                    (error_code, status, account_id),
                )
            if cursor.rowcount != 1:
                raise KeyError("Google authorization does not exist")

    def begin_google_disconnect(self, account_id: str) -> GoogleAuthorization | None:
        self.initialize()
        with closing(self._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                row = database.execute(
                    "SELECT * FROM google_authorizations WHERE account_id = ?",
                    (account_id,),
                ).fetchone()
                if row is None:
                    database.execute("ROLLBACK")
                    return None
                if row["status"] == "disconnected" and row["credential_ref"] is None:
                    database.execute("COMMIT")
                    return GoogleAuthorization(
                        id=row["id"],
                        account_id=row["account_id"],
                        credential_ref=None,
                        status="disconnected",
                        granted_scopes=tuple(json.loads(row["granted_scopes_json"])),
                        last_error_code=row["last_error_code"],
                        revocation_unconfirmed=bool(row["revocation_unconfirmed"]),
                    )
                database.execute(
                    """UPDATE google_authorizations SET status = 'disconnecting',
                       last_error_code = NULL WHERE account_id = ?""",
                    (account_id,),
                )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return GoogleAuthorization(
            id=row["id"],
            account_id=row["account_id"],
            credential_ref=row["credential_ref"],
            status="disconnecting",
            granted_scopes=tuple(json.loads(row["granted_scopes_json"])),
            last_error_code=None,
            revocation_unconfirmed=bool(row["revocation_unconfirmed"]),
        )

    def finish_google_disconnect(
        self, account_id: str, *, revocation_unconfirmed: bool
    ) -> None:
        self.initialize()
        with closing(self._connect()) as database:
            cursor = database.execute(
                """UPDATE google_authorizations SET credential_ref = NULL,
                   status = 'disconnected', granted_scopes_json = '[]',
                   last_error_code = NULL, revocation_unconfirmed = ?
                   WHERE account_id = ? AND status = 'disconnecting'""",
                (int(revocation_unconfirmed), account_id),
            )
            if cursor.rowcount != 1:
                raise KeyError("Google authorization is not disconnecting")

    def fail_google_local_delete(self, account_id: str) -> None:
        self.initialize()
        with closing(self._connect()) as database:
            cursor = database.execute(
                """UPDATE google_authorizations SET status = 'local_delete_failed',
                   last_error_code = 'local_delete_failed' WHERE account_id = ?""",
                (account_id,),
            )
            if cursor.rowcount != 1:
                raise KeyError("Google authorization does not exist")

    def write_projects(self, projects: Sequence[Project]) -> None:
        values = [Project.model_validate(project) for project in projects]
        if not values:
            return
        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                for project in values:
                    connection.execute(
                        """INSERT INTO projects (id, name, display_color) VALUES (?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET
                            name=excluded.name, display_color=excluded.display_color""",
                        (project.id, project.name, project.display_color),
                    )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def write_tasks(
        self, tasks: Sequence[Task], source_states: Sequence[SourceState]
    ) -> None:
        values = [Task.model_validate(task) for task in tasks]
        required_scopes = {(task.source.account_id, _record_scope(task)) for task in values}
        states = _validate_states(source_states, "tasks", required_scopes)
        if not values and not states:
            return
        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                for task in values:
                    deadline_kind, deadline_value = _temporal_columns(task.deadline)
                    connection.execute(
                        """INSERT INTO task_records (
                            id, account_id, resource_kind, namespace, external_id,
                            source_url, title, status, source_status, deadline_kind,
                            deadline_value, planned_for, opportunity_for, project_id,
                            source_collection_ref, source_updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(account_id, resource_kind, namespace, external_id)
                        DO UPDATE SET id=excluded.id, source_url=excluded.source_url,
                            title=excluded.title, status=excluded.status,
                            source_status=excluded.source_status,
                            deadline_kind=excluded.deadline_kind,
                            deadline_value=excluded.deadline_value,
                            planned_for=excluded.planned_for,
                            opportunity_for=excluded.opportunity_for,
                            project_id=excluded.project_id,
                            source_collection_ref=excluded.source_collection_ref,
                            source_updated_at=excluded.source_updated_at""",
                        (
                            task.id,
                            *_source_values(task.source),
                            task.title,
                            task.status.value,
                            task.source_status,
                            deadline_kind,
                            deadline_value,
                            task.planned_for.isoformat() if task.planned_for else None,
                            task.opportunity_for.isoformat() if task.opportunity_for else None,
                            task.project_id,
                            task.source_collection_ref,
                            _timestamp(task.source_updated_at),
                        ),
                    )
                _upsert_states(connection, states)
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def write_calendars(
        self,
        calendars: Sequence[Calendar],
        events: Sequence[CalendarEvent],
        source_states: Sequence[SourceState],
    ) -> None:
        calendar_values = [Calendar.model_validate(value) for value in calendars]
        event_values = [CalendarEvent.model_validate(value) for value in events]
        required_scopes = {
            (record.source.account_id, _record_scope(record))
            for record in (*calendar_values, *event_values)
        }
        states = _validate_states(source_states, "calendars", required_scopes)
        if not calendar_values and not event_values and not states:
            return
        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                for calendar in calendar_values:
                    connection.execute(
                        """INSERT INTO calendars (
                            id, account_id, resource_kind, namespace, external_id,
                            source_url, name, timezone, source_updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(account_id, resource_kind, namespace, external_id)
                        DO UPDATE SET id=excluded.id, source_url=excluded.source_url,
                            name=excluded.name, timezone=excluded.timezone,
                            source_updated_at=excluded.source_updated_at""",
                        (
                            calendar.id,
                            *_source_values(calendar.source),
                            calendar.name,
                            calendar.timezone,
                            _timestamp(calendar.source_updated_at),
                        ),
                    )
                for event in event_values:
                    timed = isinstance(event.span, TimedSpan)
                    calendar_row = connection.execute(
                        "SELECT account_id FROM calendars WHERE id = ?",
                        (event.calendar_id,),
                    ).fetchone()
                    if calendar_row is None or calendar_row["account_id"] != event.source.account_id:
                        raise ValueError("calendar event and calendar must share an account")
                    connection.execute(
                        """INSERT INTO calendar_events (
                            id, account_id, resource_kind, namespace, external_id,
                            source_url, calendar_id, title, span_kind, start_at,
                            end_at, source_timezone, start_date, end_date_exclusive,
                            status, busy, source_updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(account_id, resource_kind, namespace, external_id)
                        DO UPDATE SET id=excluded.id, source_url=excluded.source_url,
                            calendar_id=excluded.calendar_id, title=excluded.title,
                            span_kind=excluded.span_kind, start_at=excluded.start_at,
                            end_at=excluded.end_at, source_timezone=excluded.source_timezone,
                            start_date=excluded.start_date,
                            end_date_exclusive=excluded.end_date_exclusive,
                            status=excluded.status, busy=excluded.busy,
                            source_updated_at=excluded.source_updated_at""",
                        (
                            event.id,
                            *_source_values(event.source),
                            event.calendar_id,
                            event.title,
                            event.span.kind,
                            _timestamp(event.span.start_at) if timed else None,
                            _timestamp(event.span.end_at) if timed else None,
                            event.span.source_timezone if timed else None,
                            event.span.start_date.isoformat() if isinstance(event.span, AllDaySpan) else None,
                            event.span.end_date_exclusive.isoformat() if isinstance(event.span, AllDaySpan) else None,
                            event.status.value,
                            None if event.busy is None else int(event.busy),
                            _timestamp(event.source_updated_at),
                        ),
                    )
                _upsert_states(connection, states)
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def write_emails(
        self, messages: Sequence[EmailMessage], source_states: Sequence[SourceState]
    ) -> None:
        message_values = [EmailMessage.model_validate(value) for value in messages]
        required_scopes = {
            (message.source.account_id, _record_scope(message))
            for message in message_values
        }
        states = _validate_states(source_states, "emails", required_scopes)
        if not message_values and not states:
            return
        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                for message in message_values:
                    connection.execute(
                        """INSERT INTO email_messages (
                            id, account_id, resource_kind, namespace, external_id,
                            source_url, subject, sender_address, sender_display_name,
                            received_at, preview, source_updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(account_id, resource_kind, namespace, external_id)
                        DO UPDATE SET id=excluded.id, source_url=excluded.source_url,
                            subject=excluded.subject, sender_address=excluded.sender_address,
                            sender_display_name=excluded.sender_display_name,
                            received_at=excluded.received_at, preview=excluded.preview,
                            source_updated_at=excluded.source_updated_at""",
                        (
                            message.id,
                            *_source_values(message.source),
                            message.subject,
                            message.sender.address if message.sender else None,
                            message.sender.display_name if message.sender else None,
                            _timestamp(message.received_at),
                            message.preview,
                            _timestamp(message.source_updated_at),
                        ),
                    )
                    connection.execute(
                        "DELETE FROM email_recipients WHERE message_id = ?",
                        (message.id,),
                    )
                    connection.executemany(
                        """INSERT INTO email_recipients
                            (message_id, position, address, display_name)
                            VALUES (?, ?, ?, ?)""",
                        [
                            (message.id, position, recipient.address, recipient.display_name)
                            for position, recipient in enumerate(message.recipients)
                        ],
                    )
                _upsert_states(connection, states)
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def read_snapshot(self, snapshot_at: datetime) -> SQLiteSnapshot:
        connection = self._connect(create=False)
        try:
            connection.execute("BEGIN")
            schema_version = connection.execute("PRAGMA user_version").fetchone()[0]
            if schema_version != len(_MIGRATIONS):
                raise sqlite3.DatabaseError("database schema is not current")
            tasks = _read_tasks(connection)
            calendars = _read_calendars(connection)
            events = _read_events(connection)
            calendar_accounts = {
                calendar.id: calendar.source.account_id for calendar in calendars
            }
            if any(
                calendar_accounts.get(event.calendar_id) != event.source.account_id
                for event in events
            ):
                raise ValueError("stored calendar event and calendar must share an account")
            emails = _read_emails(connection)
            all_states = [
                _state(row)
                for row in connection.execute(
                    "SELECT * FROM source_states ORDER BY capability, account_id, scope, connection_id"
                ).fetchall()
            ]
            task_states = [state for state in all_states if state.capability == "tasks"]
            calendar_states = [
                state for state in all_states if state.capability == "calendars"
            ]
            email_states = [state for state in all_states if state.capability == "emails"]
            task_scopes = _active_scopes(task_states)
            calendar_scopes = _active_scopes(calendar_states)
            email_scopes = _active_scopes(email_states)
            tasks = [
                task
                for task in tasks
                if (task.source.account_id, _record_scope(task)) in task_scopes
            ]
            calendars = [
                calendar
                for calendar in calendars
                if (calendar.source.account_id, calendar.id) in calendar_scopes
            ]
            events = [
                event
                for event in events
                if (event.source.account_id, event.calendar_id) in calendar_scopes
            ]
            emails = [
                message
                for message in emails
                if (message.source.account_id, message.source.namespace) in email_scopes
            ]
            referenced_projects = sorted(
                {task.project_id for task in tasks if task.project_id is not None}
            )
            projects: list[Project] = []
            if referenced_projects:
                placeholders = ",".join("?" for _ in referenced_projects)
                project_rows = connection.execute(
                    f"SELECT id, name, display_color FROM projects WHERE id IN ({placeholders}) ORDER BY id",
                    referenced_projects,
                ).fetchall()
                projects = [Project(**dict(row)) for row in project_rows]
            connection.execute("COMMIT")
        except (ValidationError, ValueError, TypeError, KeyError):
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise sqlite3.DatabaseError("stored canonical data is invalid") from None
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

        return SQLiteSnapshot(
            tasks=DomainSnapshot(
                items=tasks,
                source_states=task_states,
                availability=_availability(task_states),
                snapshot_at=snapshot_at,
            ),
            calendars=DomainSnapshot(
                items=calendars,
                source_states=calendar_states,
                availability=_availability(calendar_states),
                snapshot_at=snapshot_at,
            ),
            events=DomainSnapshot(
                items=events,
                source_states=calendar_states,
                availability=_availability(calendar_states),
                snapshot_at=snapshot_at,
            ),
            emails=DomainSnapshot(
                items=emails,
                source_states=email_states,
                availability=_availability(email_states),
                snapshot_at=snapshot_at,
            ),
            projects=tuple(projects),
        )

