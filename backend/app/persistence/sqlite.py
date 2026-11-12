from __future__ import annotations

import json
import os
import sqlite3
import stat
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Sequence
from uuid import NAMESPACE_URL, uuid5

from pydantic import ValidationError
from app.domain.calendar_decisions import (
    CalendarRelevanceDecision,
    CalendarRelationshipDecision,
    CalendarRuleSettings,
    CalendarSourceSelection,
    DecisionScope,
    RelevanceChoice,
)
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
from app.domain.tasknotes import TaskNotesConfiguration
from app.domain.tasks import Task, TaskPriority, TaskProjectMapping


TASK_FRESHNESS_SECONDS = 60


def _tasknotes_selection(configuration: TaskNotesConfiguration) -> dict[str, object]:
    mappings = configuration.mappings
    recognition: dict[str, object] = {"method": mappings.task_detection_method}
    if mappings.task_detection_method == "tag":
        recognition.update(
            {"tag": mappings.task_tag, "tags_property": mappings.tags_property}
        )
    elif mappings.task_detection_method == "property":
        recognition.update(
            {
                "marker_property": mappings.task_marker_property,
                "marker_value": mappings.task_marker_value,
            }
        )
    return {
        "source_key": configuration.source_key,
        "task_root": configuration.task_root,
        "archive_relative_path": configuration.archive_relative_path,
        "excluded_relative_paths": sorted(configuration.excluded_relative_paths),
        "recognition": recognition,
    }


def _tasknotes_scope_id(configuration: TaskNotesConfiguration) -> str:
    selection = json.dumps(
        _tasknotes_selection(configuration),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return str(uuid5(NAMESPACE_URL, f"tasknotes-scope:{selection}"))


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
    (
        """ALTER TABLE task_records ADD COLUMN blocked INTEGER NOT NULL
           DEFAULT 0 CHECK (blocked IN (0, 1))""",
        """ALTER TABLE task_records ADD COLUMN priority TEXT
           CHECK (priority IN ('low', 'normal', 'high'))""",
        "ALTER TABLE task_records ADD COLUMN source_priority TEXT",
        "ALTER TABLE task_records ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE task_records ADD COLUMN source_created_at TEXT",
        "ALTER TABLE task_records ADD COLUMN source_location TEXT",
        """CREATE TABLE task_bodies (
            task_id TEXT PRIMARY KEY REFERENCES task_records(id) ON DELETE CASCADE,
            description TEXT NOT NULL
        )""",
        """CREATE TABLE task_project_mappings (
            account_id TEXT NOT NULL,
            namespace TEXT NOT NULL,
            external_ref TEXT NOT NULL,
            project_id TEXT NOT NULL REFERENCES projects(id),
            PRIMARY KEY (account_id, namespace, external_ref)
        )""",
        """CREATE TABLE tasknotes_configuration (
            singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
            configuration_json TEXT NOT NULL,
            scope_id TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
        """CREATE TABLE source_accounts_expanded (
            id TEXT PRIMARY KEY,
            provider TEXT NOT NULL CHECK (provider IN ('google', 'tasknotes')),
            external_identity TEXT NOT NULL,
            display_name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (provider, external_identity)
        )""",
        """INSERT INTO source_accounts_expanded
           SELECT id, provider, external_identity, display_name, created_at
           FROM source_accounts""",
        """CREATE TABLE google_authorizations_expanded (
            id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL REFERENCES source_accounts_expanded(id),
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
        """INSERT INTO google_authorizations_expanded
           SELECT id, account_id, credential_ref, status, granted_scopes_json,
                  last_error_code, revocation_unconfirmed
           FROM google_authorizations""",
        "DROP TABLE google_authorizations",
        "DROP TABLE source_accounts",
        "ALTER TABLE source_accounts_expanded RENAME TO source_accounts",
        "ALTER TABLE google_authorizations_expanded RENAME TO google_authorizations",
    ),
    (
        "ALTER TABLE calendar_events ADD COLUMN description TEXT",
        "ALTER TABLE calendar_events ADD COLUMN location TEXT",
        "ALTER TABLE calendar_events ADD COLUMN join_url TEXT",
        "ALTER TABLE calendar_events ADD COLUMN participation TEXT",
        "ALTER TABLE calendar_events ADD COLUMN series_id TEXT",
        "ALTER TABLE calendar_events ADD COLUMN original_start_kind TEXT",
        "ALTER TABLE calendar_events ADD COLUMN original_start_value TEXT",
        "ALTER TABLE calendar_events ADD COLUMN equivalence_key TEXT",
        """CREATE TABLE calendar_discovery (
            account_id TEXT NOT NULL REFERENCES source_accounts(id) ON DELETE CASCADE,
            calendar_external_id TEXT NOT NULL,
            calendar_id TEXT NOT NULL,
            name TEXT NOT NULL,
            timezone TEXT,
            access_role TEXT,
            discovered_at TEXT NOT NULL,
            PRIMARY KEY (account_id, calendar_external_id),
            UNIQUE (calendar_id)
        )""",
        """CREATE TABLE calendar_selections (
            account_id TEXT NOT NULL,
            calendar_external_id TEXT NOT NULL,
            selected INTEGER NOT NULL CHECK (selected IN (0, 1)),
            participating INTEGER NOT NULL CHECK (participating IN (0, 1)),
            PRIMARY KEY (account_id, calendar_external_id),
            FOREIGN KEY (account_id, calendar_external_id)
                REFERENCES calendar_discovery(account_id, calendar_external_id)
                ON DELETE CASCADE
        )""",
        """CREATE TABLE calendar_sync_generation (
            account_id TEXT NOT NULL,
            calendar_id TEXT NOT NULL,
            generation INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (account_id, calendar_id)
        )""",
        """CREATE TABLE calendar_tombstones (
            event_id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            calendar_id TEXT NOT NULL,
            source_external_id TEXT NOT NULL,
            series_id TEXT,
            original_start_kind TEXT,
            original_start_value TEXT,
            observed_at TEXT NOT NULL
        )""",
        """CREATE TABLE calendar_event_observations (
            event_id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            calendar_id TEXT NOT NULL,
            span_kind TEXT NOT NULL CHECK (span_kind IN ('timed', 'all_day')),
            start_at TEXT,
            end_at TEXT,
            start_date TEXT,
            end_date_exclusive TEXT,
            status TEXT NOT NULL,
            observed_at TEXT NOT NULL
        )""",
        """CREATE TABLE calendar_preferences (
            identity TEXT NOT NULL,
            scope TEXT NOT NULL CHECK (scope IN ('occurrence', 'series')),
            relevance TEXT NOT NULL CHECK (relevance IN ('relevant', 'irrelevant')),
            PRIMARY KEY (identity, scope)
        )""",
        """CREATE TABLE calendar_relationship_decisions (
            left_identity TEXT NOT NULL,
            right_identity TEXT NOT NULL,
            scope TEXT NOT NULL CHECK (scope IN ('occurrence', 'series')),
            kind TEXT NOT NULL CHECK (kind IN ('equivalent', 'reserves', 'separate')),
            accepted INTEGER NOT NULL CHECK (accepted IN (0, 1)),
            PRIMARY KEY (left_identity, right_identity, scope, kind)
        )""",
        """CREATE TABLE calendar_rule_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            busy_rule_enabled INTEGER NOT NULL CHECK (busy_rule_enabled IN (0, 1)),
            busy_markers_json TEXT NOT NULL,
            calendar_scope_json TEXT NOT NULL
        )""",
        """CREATE TABLE calendar_decision_sources (
            identity TEXT NOT NULL,
            account_id TEXT NOT NULL,
            calendar_id TEXT NOT NULL,
            PRIMARY KEY (identity, account_id, calendar_id)
        )""",
        """CREATE TABLE calendar_relationship_observations (
            block_event_id TEXT NOT NULL,
            event_event_id TEXT NOT NULL,
            block_account_id TEXT NOT NULL,
            block_calendar_id TEXT NOT NULL,
            event_account_id TEXT NOT NULL,
            event_calendar_id TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            PRIMARY KEY (block_event_id, event_event_id)
        )""",
        "CREATE INDEX calendar_relationship_observation_time ON calendar_relationship_observations(observed_at)",
    ),
)

SCHEMA_VERSION = len(_MIGRATIONS)




@dataclass(frozen=True)
class SQLiteSnapshot:
    tasks: DomainSnapshot[Task]
    calendars: DomainSnapshot[Calendar]
    events: DomainSnapshot[CalendarEvent]
    emails: DomainSnapshot[EmailMessage]
    projects: tuple[Project, ...]
    calendar_rules: CalendarRuleSettings = field(default_factory=CalendarRuleSettings)
    calendar_selections: tuple[CalendarSourceSelection, ...] = ()
    calendar_preferences: tuple[CalendarRelevanceDecision, ...] = ()
    calendar_relationships: tuple[CalendarRelationshipDecision, ...] = ()
    calendar_tombstones: frozenset[str] = frozenset()
    calendar_relationship_observations: tuple[tuple[str, str, str], ...] = ()


@dataclass(frozen=True)
class TaskDetailSnapshot:
    task: Task
    description: str | None
    project: Project | None
    source_state: SourceState | None


@dataclass(frozen=True)
class StoredTaskNotesConfiguration:
    configuration: TaskNotesConfiguration
    scope_id: str
    updated_at: datetime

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


def _task_state_freshness(state: SourceState, snapshot_at: datetime) -> SourceState:
    if (
        state.last_success_at is not None
        and snapshot_at - state.last_success_at >= timedelta(seconds=TASK_FRESHNESS_SECONDS)
    ):
        return state.model_copy(update={"stale": True})
    return state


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


def _tasknotes_scope_is_current(
    connection: sqlite3.Connection, account_id: str, scope: str
) -> bool:
    row = connection.execute(
        """SELECT configuration_json, scope_id
           FROM tasknotes_configuration WHERE singleton_id = 1"""
    ).fetchone()
    if row is None or row["scope_id"] != scope:
        return False
    configuration = TaskNotesConfiguration.model_validate_json(row["configuration_json"])
    return configuration.enabled and configuration.source_key == account_id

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


def _task_from_row(row: sqlite3.Row) -> Task:
    return Task(
        id=row["id"],
        source=_source(row),
        title=row["title"],
        status=row["status"],
        source_status=row["source_status"],
        blocked=bool(row["blocked"]),
        priority=TaskPriority(row["priority"]) if row["priority"] is not None else None,
        source_priority=row["source_priority"],
        deadline=_temporal_value(row["deadline_kind"], row["deadline_value"]),
        planned_for=_date(row["planned_for"]),
        opportunity_for=_date(row["opportunity_for"]),
        project_id=row["project_id"],
        source_collection_ref=row["source_collection_ref"],
        source_location=row["source_location"],
        tags=json.loads(row["tags_json"]),
        source_created_at=_parse_datetime(row["source_created_at"]),
        source_updated_at=_parse_datetime(row["source_updated_at"]),
    )


def _read_tasks(connection: sqlite3.Connection) -> list[Task]:
    rows = connection.execute("SELECT * FROM task_records ORDER BY id").fetchall()
    return [_task_from_row(row) for row in rows]


def _upsert_task(
    connection: sqlite3.Connection,
    task: Task,
    *,
    replace_body: bool,
) -> None:
    deadline_kind, deadline_value = _temporal_columns(task.deadline)
    connection.execute(
        """INSERT INTO task_records (
            id, account_id, resource_kind, namespace, external_id, source_url,
            title, status, source_status, deadline_kind, deadline_value,
            planned_for, opportunity_for, project_id, source_collection_ref,
            source_updated_at, blocked, priority, source_priority, tags_json,
            source_created_at, source_location
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            source_updated_at=excluded.source_updated_at,
            blocked=excluded.blocked, priority=excluded.priority,
            source_priority=excluded.source_priority, tags_json=excluded.tags_json,
            source_created_at=excluded.source_created_at,
            source_location=excluded.source_location""",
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
            int(task.blocked),
            task.priority.value if task.priority else None,
            task.source_priority,
            json.dumps(task.tags, ensure_ascii=False, separators=(",", ":")),
            _timestamp(task.source_created_at),
            task.source_location,
        ),
    )
    if task.description is not None:
        connection.execute(
            """INSERT INTO task_bodies (task_id, description) VALUES (?, ?)
               ON CONFLICT(task_id) DO UPDATE SET description=excluded.description""",
            (task.id, task.description),
        )
    elif replace_body:
        connection.execute("DELETE FROM task_bodies WHERE task_id = ?", (task.id,))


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
        original_start = _temporal_value(row["original_start_kind"], row["original_start_value"])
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
                description=row["description"],
                location=row["location"],
                join_url=row["join_url"],
                participation=row["participation"],
                series_id=row["series_id"],
                original_start=original_start,
                equivalence_key=row["equivalence_key"],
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
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if self.path.parent.is_symlink() or self.path.is_symlink():
                raise OSError("SQLite storage path must not contain a symlink at its boundary")
            directory_metadata = self.path.parent.stat()
            if directory_metadata.st_uid != os.getuid():
                raise PermissionError("SQLite storage directory must be owned by the application user")
            os.chmod(self.path.parent, 0o700)
            if self.path.exists():
                file_metadata = self.path.stat()
                if not stat.S_ISREG(file_metadata.st_mode) or file_metadata.st_uid != os.getuid():
                    raise PermissionError("SQLite database must be a regular file owned by the application user")
                os.chmod(self.path, 0o600)
            connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
            os.chmod(self.path, 0o600)
        else:
            if not self.path.is_file() or self.path.is_symlink():
                raise sqlite3.OperationalError("database file is missing or unsafe")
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
                database.execute(
                    """UPDATE calendar_sync_generation SET generation = generation + 1
                       WHERE account_id = ?""",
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
                    _upsert_task(connection, task, replace_body=False)
                _upsert_states(connection, states)
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def reconcile_tasks(
        self,
        tasks: Sequence[Task],
        projects: Sequence[Project],
        project_mappings: Sequence[TaskProjectMapping],
        source_states: Sequence[SourceState],
        *,
        account_id: str,
        namespace: str,
        scope: str,
        complete: bool,
        require_current_tasknotes_scope: bool = False,
    ) -> bool:
        """Write one task-source reconciliation; return False if the scope was deselected."""
        task_values = [Task.model_validate(value) for value in tasks]
        project_values = [Project.model_validate(value) for value in projects]
        mapping_values = [TaskProjectMapping.model_validate(value) for value in project_mappings]
        states = _validate_states(source_states, "tasks", {(account_id, scope)})
        if len(states) != 1 or (states[0].account_id, states[0].scope) != (account_id, scope):
            raise ValueError("task reconciliation requires exactly one matching source state")
        if complete:
            if states[0].phase != SourcePhase.READY or states[0].last_success_at is None:
                raise ValueError("complete task reconciliation requires a successful source state")
            if any(
                task.source.account_id != account_id
                or task.source.namespace != namespace
                or _record_scope(task) != scope
                for task in task_values
            ):
                raise ValueError("task records must belong to the reconciled source scope")
            if len({task.source.external_id for task in task_values}) != len(task_values):
                raise ValueError("duplicate task identity in complete source scope")
            if any(
                mapping.account_id != account_id or mapping.namespace != namespace
                for mapping in mapping_values
            ):
                raise ValueError("project mappings must belong to the reconciled source")
        elif task_values or project_values or mapping_values:
            raise ValueError("incomplete task reads cannot write source records")
        elif states[0].phase == SourcePhase.READY:
            raise ValueError("incomplete task reads cannot advance source success")

        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                if require_current_tasknotes_scope and not _tasknotes_scope_is_current(
                    connection, account_id, scope
                ):
                    connection.execute("ROLLBACK")
                    return False
                if not complete:
                    previous = connection.execute(
                        """SELECT * FROM source_states
                           WHERE connection_id = ? AND capability = 'tasks' AND scope = ?""",
                        (states[0].connection_id, scope),
                    ).fetchone()
                    if previous is not None:
                        previous_state = _state(previous)
                        states = [
                            states[0].model_copy(
                                update={
                                    "last_success_at": previous_state.last_success_at,
                                    "covered_window": previous_state.covered_window,
                                    "stale": states[0].stale or previous_state.last_success_at is not None,
                                }
                            )
                        ]
                    _upsert_states(connection, states)
                else:
                    for project in project_values:
                        connection.execute(
                            """INSERT INTO projects (id, name, display_color) VALUES (?, ?, ?)
                               ON CONFLICT(id) DO UPDATE SET
                                   name=excluded.name, display_color=excluded.display_color""",
                            (project.id, project.name, project.display_color),
                        )
                    connection.execute(
                        "DELETE FROM task_project_mappings WHERE account_id = ? AND namespace = ?",
                        (account_id, namespace),
                    )
                    connection.executemany(
                        """INSERT INTO task_project_mappings
                           (account_id, namespace, external_ref, project_id)
                           VALUES (?, ?, ?, ?)""",
                        [
                            (mapping.account_id, mapping.namespace, mapping.external_ref, mapping.project_id)
                            for mapping in mapping_values
                        ],
                    )
                    for task in task_values:
                        _upsert_task(connection, task, replace_body=True)
                    ids = [task.id for task in task_values]
                    scope_sql = "COALESCE(source_collection_ref, namespace) = ?"
                    if ids:
                        placeholders = ",".join("?" for _ in ids)
                        connection.execute(
                            f"""DELETE FROM task_records WHERE account_id = ? AND {scope_sql}
                                AND id NOT IN ({placeholders})""",
                            (account_id, scope, *ids),
                        )
                    else:
                        connection.execute(
                            f"DELETE FROM task_records WHERE account_id = ? AND {scope_sql}",
                            (account_id, scope),
                        )
                    _upsert_states(connection, states)
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
        return True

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
                    original_kind, original_value = _temporal_columns(event.original_start)
                    connection.execute(
                        """INSERT INTO calendar_events (
                            id, account_id, resource_kind, namespace, external_id,
                            source_url, calendar_id, title, span_kind, start_at,
                            end_at, source_timezone, start_date, end_date_exclusive,
                            status, busy, source_updated_at, description, location,
                            join_url, participation, series_id, original_start_kind,
                            original_start_value, equivalence_key
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(account_id, resource_kind, namespace, external_id)
                        DO UPDATE SET id=excluded.id, source_url=excluded.source_url,
                            calendar_id=excluded.calendar_id, title=excluded.title,
                            span_kind=excluded.span_kind, start_at=excluded.start_at,
                            end_at=excluded.end_at, source_timezone=excluded.source_timezone,
                            start_date=excluded.start_date,
                            end_date_exclusive=excluded.end_date_exclusive,
                            status=excluded.status, busy=excluded.busy,
                            source_updated_at=excluded.source_updated_at,
                            description=excluded.description, location=excluded.location,
                            join_url=excluded.join_url, participation=excluded.participation,
                            series_id=excluded.series_id,
                            original_start_kind=excluded.original_start_kind,
                            original_start_value=excluded.original_start_value,
                            equivalence_key=excluded.equivalence_key""",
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
                            event.description,
                            event.location,
                            event.join_url,
                            event.participation.value if event.participation else None,
                            event.series_id,
                            original_kind,
                            original_value,
                            event.equivalence_key,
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
            if schema_version != SCHEMA_VERSION:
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
            captured = snapshot_at.astimezone(UTC)
            all_states = []
            for row in connection.execute(
                "SELECT * FROM source_states ORDER BY capability, account_id, scope, connection_id"
            ).fetchall():
                state = _state(row)
                if state.capability == "tasks":
                    state = _task_state_freshness(state, snapshot_at)
                dynamically_stale = (
                    state.capability == "calendars"
                    and state.last_success_at is not None
                    and captured - state.last_success_at.astimezone(UTC) > timedelta(seconds=300)
                )
                if dynamically_stale:
                    state = state.model_copy(update={"stale": True})
                all_states.append(state)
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
            settings_row = connection.execute(
                "SELECT * FROM calendar_rule_settings WHERE id = 1"
            ).fetchone()
            calendar_rules = CalendarRuleSettings(
                busy_rule_enabled=bool(settings_row["busy_rule_enabled"]),
                busy_markers=tuple(json.loads(settings_row["busy_markers_json"])),
                calendar_scope=tuple(json.loads(settings_row["calendar_scope_json"])),
            ) if settings_row else CalendarRuleSettings()
            calendar_selections = tuple(
                CalendarSourceSelection(
                    account_id=row["account_id"],
                    calendar_external_id=row["calendar_external_id"],
                    selected=bool(row["selected"]),
                    participating=bool(row["participating"]),
                )
                for row in connection.execute(
                    "SELECT * FROM calendar_selections ORDER BY account_id, calendar_external_id"
                ).fetchall()
            )
            calendar_preferences = tuple(
                CalendarRelevanceDecision(
                    event_id=row["identity"],
                    scope=row["scope"],
                    choice=row["relevance"],
                )
                for row in connection.execute(
                    "SELECT * FROM calendar_preferences ORDER BY identity, scope"
                ).fetchall()
            )
            calendar_relationships = tuple(
                CalendarRelationshipDecision(
                    left_id=row["left_identity"],
                    right_id=row["right_identity"],
                    scope=row["scope"],
                    kind=row["kind"],
                    accepted=bool(row["accepted"]),
                )
                for row in connection.execute(
                    """SELECT * FROM calendar_relationship_decisions
                       ORDER BY left_identity, right_identity, scope, kind"""
                ).fetchall()
            )
            calendar_tombstones = frozenset(
                row["event_id"]
                for row in connection.execute(
                    "SELECT event_id FROM calendar_tombstones WHERE observed_at >= ?",
                    ((captured - timedelta(days=90)).isoformat(),),
                ).fetchall()
            )
            calendar_relationship_observations = tuple(
                (row["block_event_id"], row["event_event_id"], row["observed_at"])
                for row in connection.execute(
                    """SELECT block_event_id, event_event_id, observed_at
                       FROM calendar_relationship_observations WHERE observed_at >= ?
                       ORDER BY observed_at DESC""",
                    ((captured - timedelta(days=90)).isoformat(),),
                ).fetchall()
            )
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
            calendar_rules=calendar_rules,
            calendar_selections=calendar_selections,
            calendar_preferences=calendar_preferences,
            calendar_relationships=calendar_relationships,
            calendar_tombstones=calendar_tombstones,
            calendar_relationship_observations=calendar_relationship_observations,
        )


    def tasknotes_configuration(self) -> StoredTaskNotesConfiguration | None:
        self.initialize()
        with closing(self._connect(create=False)) as connection:
            row = connection.execute(
                """SELECT configuration_json, scope_id, updated_at
                   FROM tasknotes_configuration WHERE singleton_id = 1"""
            ).fetchone()
        if row is None:
            return None
        return StoredTaskNotesConfiguration(
            configuration=TaskNotesConfiguration.model_validate_json(row["configuration_json"]),
            scope_id=row["scope_id"],
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    def save_tasknotes_configuration(
        self,
        configuration: TaskNotesConfiguration,
        updated_at: datetime | None = None,
    ) -> StoredTaskNotesConfiguration:
        value = TaskNotesConfiguration.model_validate(configuration)
        captured_at = (updated_at or datetime.now(UTC)).astimezone(UTC)
        self.initialize()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                previous = connection.execute(
                    """SELECT configuration_json, scope_id
                       FROM tasknotes_configuration WHERE singleton_id = 1"""
                ).fetchone()
                old_config = (
                    TaskNotesConfiguration.model_validate_json(previous["configuration_json"])
                    if previous is not None
                    else None
                )
                scope_id = _tasknotes_scope_id(value)
                if (
                    previous is not None
                    and old_config is not None
                    and _tasknotes_selection(old_config) == _tasknotes_selection(value)
                ):
                    scope_id = previous["scope_id"]
                changed_scope = previous is None or scope_id != previous["scope_id"]
                if previous is not None and (
                    changed_scope or (old_config is not None and old_config.enabled and not value.enabled)
                ):
                    old_source_key = old_config.source_key if old_config is not None else None
                    if old_source_key is not None:
                        connection.execute(
                            """UPDATE source_states
                               SET phase = 'disabled', stale = 1, error_code = NULL
                               WHERE capability = 'tasks' AND account_id = ? AND scope = ?""",
                            (old_source_key, previous["scope_id"]),
                        )
                connection.execute(
                    """INSERT INTO tasknotes_configuration
                       (singleton_id, configuration_json, scope_id, updated_at)
                       VALUES (1, ?, ?, ?)
                       ON CONFLICT(singleton_id) DO UPDATE SET
                           configuration_json=excluded.configuration_json,
                           scope_id=excluded.scope_id,
                           updated_at=excluded.updated_at""",
                    (value.model_dump_json(), scope_id, _timestamp(captured_at)),
                )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
        return StoredTaskNotesConfiguration(
            configuration=value,
            scope_id=scope_id,
            updated_at=captured_at,
        )

    def task_source_states(
        self,
        account_id: str,
        scope: str,
        snapshot_at: datetime,
    ) -> tuple[SourceState, ...]:
        self.initialize()
        with closing(self._connect(create=False)) as connection:
            rows = connection.execute(
                """SELECT * FROM source_states
                   WHERE capability = 'tasks' AND account_id = ? AND scope = ?
                   ORDER BY connection_id""",
                (account_id, scope),
            ).fetchall()
        return tuple(
            _task_state_freshness(_state(row), snapshot_at)
            for row in rows
        )

    def read_task_detail(
        self,
        task_id: str,
        snapshot_at: datetime,
    ) -> TaskDetailSnapshot | None:
        connection = self._connect(create=False)
        try:
            connection.execute("BEGIN")
            schema_version = connection.execute("PRAGMA user_version").fetchone()[0]
            if schema_version != SCHEMA_VERSION:
                raise sqlite3.DatabaseError("database schema is not current")
            row = connection.execute(
                "SELECT * FROM task_records WHERE id = ?",
                (task_id,),
            ).fetchone()
            if row is None:
                connection.execute("COMMIT")
                return None
            task = _task_from_row(row)
            state_rows = connection.execute(
                """SELECT * FROM source_states
                   WHERE capability = 'tasks' AND account_id = ? AND scope = ?
                   ORDER BY connection_id""",
                (task.source.account_id, _record_scope(task)),
            ).fetchall()
            states = [_task_state_freshness(_state(state_row), snapshot_at) for state_row in state_rows]
            active_states = [state for state in states if state.phase != SourcePhase.DISABLED]
            if not active_states:
                connection.execute("COMMIT")
                return None
            body_row = connection.execute(
                "SELECT description FROM task_bodies WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            project = None
            if task.project_id is not None:
                project_row = connection.execute(
                    "SELECT id, name, display_color FROM projects WHERE id = ?",
                    (task.project_id,),
                ).fetchone()
                if project_row is not None:
                    project = Project(**dict(project_row))
            connection.execute("COMMIT")
            return TaskDetailSnapshot(
                task=task,
                description=body_row["description"] if body_row is not None else None,
                project=project,
                source_state=active_states[0],
            )
        except (ValidationError, ValueError, TypeError, KeyError):
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise sqlite3.DatabaseError("stored task data is invalid") from None
        except Exception:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()
