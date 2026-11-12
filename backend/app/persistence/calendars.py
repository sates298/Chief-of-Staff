from __future__ import annotations

import json
import os
import sqlite3
import stat
from contextlib import closing
from datetime import UTC, date, datetime, time, timedelta
from typing import Iterable, Sequence
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from app.domain.calendar_decisions import (
    CalendarCatalogItem,
    CalendarRelationshipDecision,
    CalendarRuleSettings,
    CalendarSourceSelection,
    DecisionScope,
    RelationshipKind,
)
from app.domain.calendars import AllDaySpan, Calendar, CalendarEvent, TimedSpan
from app.domain.common import CoverageWindow, InstantValue, SourcePhase, SourceState
from app.persistence import sqlite as persistence
from app.persistence.sqlite import SQLiteStore


class CalendarPersistence:
    """Calendar-specific transactions over the shared SQLite database."""

    def __init__(self, store: SQLiteStore):
        self.store = store

    def catalog(self, account_id: str | None = None) -> tuple[CalendarCatalogItem, ...]:
        self.store.initialize()
        with closing(self.store._connect(create=False)) as database:
            query = """SELECT d.*, s.selected, s.participating
                       FROM calendar_discovery AS d
                       LEFT JOIN calendar_selections AS s
                         ON s.account_id = d.account_id
                        AND s.calendar_external_id = d.calendar_external_id"""
            values: tuple[str, ...] = ()
            if account_id is not None:
                query += " WHERE d.account_id = ?"
                values = (account_id,)
            rows = database.execute(query + " ORDER BY d.account_id, d.name, d.calendar_external_id", values).fetchall()
        return tuple(
            CalendarCatalogItem(
                account_id=row["account_id"],
                calendar_external_id=row["calendar_external_id"],
                calendar_id=row["calendar_id"],
                name=row["name"],
                timezone=row["timezone"],
                access_role=row["access_role"],
                discovered_at=row["discovered_at"],
                selected=bool(row["selected"]),
                participating=bool(row["participating"]) if row["selected"] is not None else True,
            )
            for row in rows
        )

    def save_discovery(
        self,
        account_id: str,
        entries: Sequence[tuple[Calendar, str | None]],
        discovered_at: datetime,
    ) -> tuple[CalendarCatalogItem, ...]:
        values = [Calendar.model_validate(calendar) for calendar, _ in entries]
        if any(calendar.source.account_id != account_id for calendar in values):
            raise ValueError("discovered calendars must belong to the authorized account")
        if len(values) > 1000:
            raise ValueError("calendar discovery exceeded its bounded result")
        self.store.initialize()
        with closing(self.store._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                authorization = database.execute(
                    "SELECT status FROM google_authorizations WHERE account_id = ?",
                    (account_id,),
                ).fetchone()
                if authorization is None or authorization["status"] != "connected":
                    raise ValueError("Google account is not connected")
                for calendar, (_, access_role) in zip(values, entries):
                    database.execute(
                        """INSERT INTO calendar_discovery
                           (account_id, calendar_external_id, calendar_id, name, timezone,
                            access_role, discovered_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?)
                           ON CONFLICT(account_id, calendar_external_id) DO UPDATE SET
                            calendar_id=excluded.calendar_id, name=excluded.name,
                            timezone=excluded.timezone, access_role=excluded.access_role,
                            discovered_at=excluded.discovered_at""",
                        (
                            account_id,
                            calendar.source.external_id,
                            calendar.id,
                            calendar.name,
                            calendar.timezone,
                            access_role,
                            discovered_at.astimezone(UTC).isoformat(),
                        ),
                    )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return self.catalog(account_id)

    def set_selections(
        self,
        account_id: str,
        selections: Sequence[CalendarSourceSelection],
        changed_at: datetime,
    ) -> tuple[CalendarCatalogItem, ...]:
        values = [CalendarSourceSelection.model_validate(item) for item in selections]
        if len(values) > 1000 or len({item.calendar_external_id for item in values}) != len(values):
            raise ValueError("calendar selections must be unique and bounded")
        if any(item.account_id != account_id for item in values):
            raise ValueError("calendar selection account mismatch")
        self.store.initialize()
        with closing(self.store._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                authorization = database.execute(
                    "SELECT status FROM google_authorizations WHERE account_id = ?",
                    (account_id,),
                ).fetchone()
                if authorization is None or authorization["status"] != "connected":
                    raise ValueError("Google account is not connected")
                discovered = {
                    row["calendar_external_id"]: row
                    for row in database.execute(
                        "SELECT calendar_external_id, calendar_id FROM calendar_discovery WHERE account_id = ?",
                        (account_id,),
                    ).fetchall()
                }
                if any(item.calendar_external_id not in discovered for item in values):
                    raise ValueError("calendar selection must reference a discovered calendar")
                chosen = {item.calendar_external_id: item for item in values}
                for external_id, entry in discovered.items():
                    choice = chosen.get(external_id)
                    selected = bool(choice and choice.selected)
                    participating = bool(choice and choice.participating) if selected else False
                    database.execute(
                        """INSERT INTO calendar_selections
                           (account_id, calendar_external_id, selected, participating)
                           VALUES (?, ?, ?, ?)
                           ON CONFLICT(account_id, calendar_external_id) DO UPDATE SET
                            selected=excluded.selected, participating=excluded.participating""",
                        (account_id, external_id, int(selected), int(participating)),
                    )
                    calendar_id = entry["calendar_id"]
                    previous = database.execute(
                        """SELECT * FROM source_states WHERE connection_id = ?
                           AND capability = 'calendars' AND scope = ?""",
                        (account_id, calendar_id),
                    ).fetchone()
                    last_success = datetime.fromisoformat(previous["last_success_at"]) if previous and previous["last_success_at"] else None
                    window = persistence._state_window(previous) if previous else None
                    phase = SourcePhase.DISABLED if not selected else SourcePhase.PENDING
                    state = SourceState(
                        connection_id=account_id,
                        account_id=account_id,
                        capability="calendars",
                        scope=calendar_id,
                        phase=phase,
                        last_attempt_at=datetime.fromisoformat(previous["last_attempt_at"]) if previous and previous["last_attempt_at"] else None,
                        last_success_at=last_success,
                        covered_window=window,
                        stale=bool(last_success),
                        error_code=None,
                    )
                    persistence._upsert_states(database, (state,))
                    database.execute(
                        """INSERT INTO calendar_sync_generation (account_id, calendar_id, generation)
                           VALUES (?, ?, 1)
                           ON CONFLICT(account_id, calendar_id) DO UPDATE SET generation=generation+1""",
                        (account_id, calendar_id),
                    )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return self.catalog(account_id)

    def set_rules(self, settings: CalendarRuleSettings) -> CalendarRuleSettings:
        value = CalendarRuleSettings.model_validate(settings)
        self.store.initialize()
        with closing(self.store._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                active = {
                    row["calendar_id"]
                    for row in database.execute(
                        """SELECT d.calendar_id FROM calendar_discovery d
                           JOIN calendar_selections s USING (account_id, calendar_external_id)
                           WHERE s.selected = 1 AND s.participating = 1"""
                    ).fetchall()
                }
                if any(calendar_id not in active for calendar_id in value.calendar_scope):
                    raise ValueError("rule scope must use selected participating calendars")
                database.execute(
                    """INSERT INTO calendar_rule_settings
                       (id, busy_rule_enabled, busy_markers_json, calendar_scope_json)
                       VALUES (1, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET
                        busy_rule_enabled=excluded.busy_rule_enabled,
                        busy_markers_json=excluded.busy_markers_json,
                        calendar_scope_json=excluded.calendar_scope_json""",
                    (
                        int(value.busy_rule_enabled),
                        json.dumps(value.busy_markers, ensure_ascii=False, separators=(",", ":")),
                        json.dumps(value.calendar_scope, separators=(",", ":")),
                    ),
                )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise
        return value

    def generation(self, account_id: str, calendar_id: str) -> int:
        self.store.initialize()
        with closing(self.store._connect(create=False)) as database:
            row = database.execute(
                "SELECT generation FROM calendar_sync_generation WHERE account_id = ? AND calendar_id = ?",
                (account_id, calendar_id),
            ).fetchone()
        return int(row["generation"]) if row else 0

    def record_failure(
        self,
        account_id: str,
        calendar: CalendarCatalogItem,
        error_code: str,
        attempted_at: datetime,
        expected_generation: int,
    ) -> None:
        self.store.initialize()
        with closing(self.store._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                authorization = database.execute(
                    "SELECT status FROM google_authorizations WHERE account_id = ?",
                    (account_id,),
                ).fetchone()
                selection = database.execute(
                    """SELECT selected FROM calendar_selections
                       WHERE account_id = ? AND calendar_external_id = ?""",
                    (account_id, calendar.calendar_external_id),
                ).fetchone()
                generation = database.execute(
                    "SELECT generation FROM calendar_sync_generation WHERE account_id = ? AND calendar_id = ?",
                    (account_id, calendar.calendar_id),
                ).fetchone()
                if (
                    authorization is None
                    or authorization["status"] != "connected"
                    or selection is None
                    or not selection["selected"]
                    or (generation["generation"] if generation else 0) != expected_generation
                ):
                    database.execute("ROLLBACK")
                    return
                previous = database.execute(
                    """SELECT * FROM source_states WHERE connection_id = ?
                       AND capability = 'calendars' AND scope = ?""",
                    (account_id, calendar.calendar_id),
                ).fetchone()
                success = datetime.fromisoformat(previous["last_success_at"]) if previous and previous["last_success_at"] else None
                state = SourceState(
                    connection_id=account_id,
                    account_id=account_id,
                    capability="calendars",
                    scope=calendar.calendar_id,
                    phase=SourcePhase.ERROR,
                    last_attempt_at=attempted_at,
                    last_success_at=success,
                    covered_window=persistence._state_window(previous) if previous else None,
                    stale=bool(success),
                    error_code=error_code,
                )
                persistence._upsert_states(database, (state,))
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise

    def reconcile(
        self,
        calendar: Calendar,
        events: Sequence[CalendarEvent],
        cancelled_event_ids: Iterable[str],
        start: datetime,
        end: datetime,
        completed_at: datetime,
        expected_generation: int,
    ) -> bool:
        calendar = Calendar.model_validate(calendar)
        event_values = [CalendarEvent.model_validate(item) for item in events]
        cancelled_ids = tuple(dict.fromkeys(cancelled_event_ids))
        if any(
            event.calendar_id != calendar.id or event.source.account_id != calendar.source.account_id
            for event in event_values
        ):
            raise ValueError("reconciled events must belong to the selected calendar")
        if start.tzinfo is None or end.tzinfo is None or end <= start:
            raise ValueError("reconciliation requires a positive aware coverage window")
        account_id = calendar.source.account_id
        calendar_external_id = calendar.source.external_id
        self.store.initialize()
        with closing(self.store._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                authorization = database.execute(
                    "SELECT status FROM google_authorizations WHERE account_id = ?",
                    (account_id,),
                ).fetchone()
                selection = database.execute(
                    """SELECT selected FROM calendar_selections
                       WHERE account_id = ? AND calendar_external_id = ?""",
                    (account_id, calendar_external_id),
                ).fetchone()
                generation = database.execute(
                    "SELECT generation FROM calendar_sync_generation WHERE account_id = ? AND calendar_id = ?",
                    (account_id, calendar.id),
                ).fetchone()
                if (
                    authorization is None
                    or authorization["status"] != "connected"
                    or selection is None
                    or not selection["selected"]
                    or (generation["generation"] if generation else 0) != expected_generation
                ):
                    database.execute("ROLLBACK")
                    return False

                database.execute(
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
                        *persistence._source_values(calendar.source),
                        calendar.name,
                        calendar.timezone,
                        persistence._timestamp(calendar.source_updated_at),
                    ),
                )
                existing = database.execute(
                    "SELECT * FROM calendar_events WHERE calendar_id = ?",
                    (calendar.id,),
                ).fetchall()
                for row in existing:
                    database.execute(
                        """INSERT INTO calendar_event_observations
                           (event_id, account_id, calendar_id, span_kind, start_at, end_at,
                            start_date, end_date_exclusive, status, observed_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                           ON CONFLICT(event_id) DO UPDATE SET
                            span_kind=excluded.span_kind, start_at=excluded.start_at,
                            end_at=excluded.end_at, start_date=excluded.start_date,
                            end_date_exclusive=excluded.end_date_exclusive,
                            status=excluded.status, observed_at=excluded.observed_at""",
                        (
                            row["id"], row["account_id"], row["calendar_id"], row["span_kind"],
                            row["start_at"], row["end_at"], row["start_date"],
                            row["end_date_exclusive"], row["status"],
                            completed_at.astimezone(UTC).isoformat(),
                        ),
                    )
                self._upsert_events(database, event_values, completed_at)
                for event_id in cancelled_ids:
                    previous = database.execute(
                        "SELECT * FROM calendar_events WHERE id = ? AND calendar_id = ?",
                        (event_id, calendar.id),
                    ).fetchone()
                    if previous is not None:
                        database.execute(
                            "UPDATE calendar_events SET status = 'canceled' WHERE id = ?",
                            (event_id,),
                        )
                        database.execute(
                            """UPDATE calendar_event_observations SET status = 'canceled', observed_at = ?
                               WHERE event_id = ?""",
                            (completed_at.astimezone(UTC).isoformat(), event_id),
                        )
                    database.execute(
                        """INSERT INTO calendar_tombstones
                           (event_id, account_id, calendar_id, source_external_id, observed_at)
                           VALUES (?, ?, ?, ?, ?)
                           ON CONFLICT(event_id) DO UPDATE SET observed_at=excluded.observed_at""",
                        (event_id, account_id, calendar.id, event_id, completed_at.astimezone(UTC).isoformat()),
                    )
                keep_ids = {event.id for event in event_values} | set(cancelled_ids)
                missing_ids = {row["id"] for row in existing} - keep_ids
                if missing_ids:
                    marks = ",".join("?" for _ in missing_ids)
                    database.execute(
                        f"UPDATE calendar_event_observations SET status='missing' WHERE event_id IN ({marks})",
                        tuple(sorted(missing_ids)),
                    )
                if keep_ids:
                    placeholders = ",".join("?" for _ in keep_ids)
                    database.execute(
                        f"DELETE FROM calendar_events WHERE calendar_id = ? AND id NOT IN ({placeholders})",
                        (calendar.id, *sorted(keep_ids)),
                    )
                else:
                    database.execute("DELETE FROM calendar_events WHERE calendar_id = ?", (calendar.id,))
                database.execute(
                    "DELETE FROM calendar_tombstones WHERE observed_at < ?",
                    ((completed_at.astimezone(UTC) - timedelta(days=90)).isoformat(),),
                )
                database.execute(
                    """DELETE FROM calendar_event_observations WHERE event_id IN (
                       SELECT event_id FROM calendar_event_observations
                       ORDER BY observed_at DESC LIMIT -1 OFFSET 10000)"""
                )
                window = CoverageWindow(start=InstantValue(value=start), end=InstantValue(value=end))
                state = SourceState(
                    connection_id=account_id,
                    account_id=account_id,
                    capability="calendars",
                    scope=calendar.id,
                    phase=SourcePhase.READY,
                    last_attempt_at=completed_at,
                    last_success_at=completed_at,
                    covered_window=window,
                    stale=False,
                    error_code=None,
                )
                persistence._upsert_states(database, (state,))
                database.execute("COMMIT")
                return True
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise

    @staticmethod
    def _upsert_events(
        database: sqlite3.Connection,
        events: Sequence[CalendarEvent],
        observed_at: datetime,
    ) -> None:
        for event in events:
            timed = isinstance(event.span, TimedSpan)
            row = database.execute(
                "SELECT account_id FROM calendars WHERE id = ?",
                (event.calendar_id,),
            ).fetchone()
            if row is None or row["account_id"] != event.source.account_id:
                raise ValueError("event/calendar source mismatch")
            original_kind, original_value = persistence._temporal_columns(event.original_start)
            database.execute(
                """INSERT INTO calendar_events (
                    id, account_id, resource_kind, namespace, external_id, source_url,
                    calendar_id, title, span_kind, start_at, end_at, source_timezone,
                    start_date, end_date_exclusive, status, busy, source_updated_at,
                    description, location, join_url, participation, series_id,
                    original_start_kind, original_start_value, equivalence_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_id, resource_kind, namespace, external_id)
                DO UPDATE SET id=excluded.id, source_url=excluded.source_url,
                    calendar_id=excluded.calendar_id, title=excluded.title,
                    span_kind=excluded.span_kind, start_at=excluded.start_at,
                    end_at=excluded.end_at, source_timezone=excluded.source_timezone,
                    start_date=excluded.start_date, end_date_exclusive=excluded.end_date_exclusive,
                    status=excluded.status, busy=excluded.busy,
                    source_updated_at=excluded.source_updated_at,
                    description=excluded.description, location=excluded.location,
                    join_url=excluded.join_url, participation=excluded.participation,
                    series_id=excluded.series_id, original_start_kind=excluded.original_start_kind,
                    original_start_value=excluded.original_start_value,
                    equivalence_key=excluded.equivalence_key""",
                (
                    event.id, *persistence._source_values(event.source), event.calendar_id,
                    event.title, event.span.kind,
                    persistence._timestamp(event.span.start_at) if timed else None,
                    persistence._timestamp(event.span.end_at) if timed else None,
                    event.span.source_timezone if timed else None,
                    event.span.start_date.isoformat() if isinstance(event.span, AllDaySpan) else None,
                    event.span.end_date_exclusive.isoformat() if isinstance(event.span, AllDaySpan) else None,
                    event.status.value, None if event.busy is None else int(event.busy),
                    persistence._timestamp(event.source_updated_at), event.description,
                    event.location, event.join_url,
                    event.participation.value if event.participation else None,
                    event.series_id, original_kind, original_value, event.equivalence_key,
                ),
            )
            database.execute(
                """INSERT INTO calendar_event_observations
                   (event_id, account_id, calendar_id, span_kind, start_at, end_at,
                    start_date, end_date_exclusive, status, observed_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(event_id) DO UPDATE SET
                    span_kind=excluded.span_kind, start_at=excluded.start_at,
                    end_at=excluded.end_at, start_date=excluded.start_date,
                    end_date_exclusive=excluded.end_date_exclusive,
                    status=excluded.status, observed_at=excluded.observed_at""",
                (
                    event.id, event.source.account_id, event.calendar_id, event.span.kind,
                    persistence._timestamp(event.span.start_at) if timed else None,
                    persistence._timestamp(event.span.end_at) if timed else None,
                    event.span.start_date.isoformat() if isinstance(event.span, AllDaySpan) else None,
                    event.span.end_date_exclusive.isoformat() if isinstance(event.span, AllDaySpan) else None,
                    event.status.value, observed_at.astimezone(UTC).isoformat(),
                ),
            )

    def observe_relationships(
        self,
        pairs: Sequence[tuple[CalendarEvent, CalendarEvent]],
        observed_at: datetime,
    ) -> None:
        self.store.initialize()
        timestamp = observed_at.astimezone(UTC).isoformat()
        with closing(self.store._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                database.executemany(
                    """INSERT INTO calendar_relationship_observations
                       (block_event_id, event_event_id, block_account_id, block_calendar_id,
                        event_account_id, event_calendar_id, observed_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(block_event_id, event_event_id) DO UPDATE SET
                        block_account_id=excluded.block_account_id,
                        block_calendar_id=excluded.block_calendar_id,
                        event_account_id=excluded.event_account_id,
                        event_calendar_id=excluded.event_calendar_id,
                        observed_at=excluded.observed_at""",
                    [
                        (
                            block.id,
                            event.id,
                            block.source.account_id,
                            block.calendar_id,
                            event.source.account_id,
                            event.calendar_id,
                            timestamp,
                        )
                        for block, event in pairs
                    ],
                )
                database.execute(
                    "DELETE FROM calendar_relationship_observations WHERE observed_at < ?",
                    ((observed_at.astimezone(UTC) - timedelta(days=90)).isoformat(),),
                )
                database.execute(
                    """DELETE FROM calendar_relationship_observations
                       WHERE rowid IN (
                         SELECT rowid FROM calendar_relationship_observations
                         ORDER BY observed_at DESC, block_event_id, event_event_id
                         LIMIT -1 OFFSET 10000
                       )"""
                )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise

    def clear_source_data(self, account_id: str, calendar_id: str, cleared_at: datetime) -> bool:
        self.store.initialize()
        with closing(self.store._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                selected = database.execute(
                    """SELECT d.calendar_external_id FROM calendar_discovery d
                       WHERE d.account_id = ? AND d.calendar_id = ?""",
                    (account_id, calendar_id),
                ).fetchone()
                if selected is None:
                    database.execute("ROLLBACK")
                    return False
                rows = database.execute(
                    "SELECT id, series_id, equivalence_key FROM calendar_events WHERE calendar_id = ?",
                    (calendar_id,),
                ).fetchall()
                identities = {row["id"] for row in rows}
                identities.update(
                    row["identity"]
                    for row in database.execute(
                        "SELECT identity FROM calendar_decision_sources WHERE account_id = ? AND calendar_id = ?",
                        (account_id, calendar_id),
                    ).fetchall()
                )
                series = {row["series_id"] for row in rows if row["series_id"]}
                equivalences = {row["equivalence_key"] for row in rows if row["equivalence_key"]}
                for key in equivalences:
                    identities.update(
                        row["id"] for row in database.execute(
                            "SELECT id FROM calendar_events WHERE equivalence_key = ?", (key,)
                        ).fetchall()
                    )
                identities.update(series)
                identity_values = sorted(identities)
                for offset in range(0, len(identity_values), 400):
                    batch = identity_values[offset:offset + 400]
                    marks = ",".join("?" for _ in batch)
                    database.execute(
                        f"DELETE FROM calendar_preferences WHERE identity IN ({marks})",
                        batch,
                    )
                    database.execute(
                        f"""DELETE FROM calendar_relationship_decisions
                            WHERE left_identity IN ({marks}) OR right_identity IN ({marks})""",
                        (*batch, *batch),
                    )
                    database.execute(
                        f"DELETE FROM calendar_decision_sources WHERE identity IN ({marks})",
                        batch,
                    )
                database.execute(
                    "DELETE FROM calendar_decision_sources WHERE account_id = ? AND calendar_id = ?",
                    (account_id, calendar_id),
                )
                database.execute(
                    """DELETE FROM calendar_relationship_observations
                       WHERE (block_account_id = ? AND block_calendar_id = ?)
                          OR (event_account_id = ? AND event_calendar_id = ?)""",
                    (account_id, calendar_id, account_id, calendar_id),
                )
                database.execute(
                    """UPDATE calendar_selections SET selected=0, participating=0
                       WHERE account_id = ? AND calendar_external_id = ?""",
                    (account_id, selected["calendar_external_id"]),
                )
                database.execute("DELETE FROM calendar_events WHERE calendar_id = ?", (calendar_id,))
                database.execute("DELETE FROM calendar_tombstones WHERE calendar_id = ?", (calendar_id,))
                database.execute("DELETE FROM calendar_event_observations WHERE calendar_id = ?", (calendar_id,))
                database.execute(
                    """UPDATE calendar_sync_generation SET generation=generation+1
                       WHERE account_id = ? AND calendar_id = ?""",
                    (account_id, calendar_id),
                )
                database.execute(
                    """UPDATE source_states SET phase='disabled', last_attempt_at=?,
                       last_success_at=NULL, window_start_kind=NULL, window_start_value=NULL,
                       window_end_kind=NULL, window_end_value=NULL, stale=0, error_code=NULL
                       WHERE connection_id=? AND capability='calendars' AND scope=?""",
                    (cleared_at.astimezone(UTC).isoformat(), account_id, calendar_id),
                )
                database.execute("COMMIT")
                return True
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise

    def save_relationship(
        self,
        decision: CalendarRelationshipDecision,
        source_scopes: Sequence[tuple[str, str, str]] = (),
    ) -> None:
        value = CalendarRelationshipDecision.model_validate(decision)
        left, right = (
            (value.left_id, value.right_id)
            if value.kind == RelationshipKind.RESERVES
            else tuple(sorted((value.left_id, value.right_id)))
        )
        self.store.initialize()
        with closing(self.store._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                database.execute(
                    """INSERT INTO calendar_relationship_decisions
                       (left_identity, right_identity, scope, kind, accepted)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(left_identity, right_identity, scope, kind)
                       DO UPDATE SET accepted=excluded.accepted""",
                    (left, right, value.scope.value, value.kind.value, int(value.accepted)),
                )
                database.executemany(
                    """INSERT OR IGNORE INTO calendar_decision_sources
                       (identity, account_id, calendar_id) VALUES (?, ?, ?)""",
                    [(identity, account_id, calendar_id) for identity, account_id, calendar_id in source_scopes],
                )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise

    def save_preference(
        self,
        identity: str,
        scope: DecisionScope,
        choice: str | None,
        source_scopes: Sequence[tuple[str, str]] = (),
    ) -> None:
        if choice not in (None, "relevant", "irrelevant"):
            raise ValueError("invalid relevance choice")
        if not identity or len(identity) > 512:
            raise ValueError("invalid calendar identity")
        self.store.initialize()
        with closing(self.store._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                if choice is None:
                    database.execute(
                        "DELETE FROM calendar_preferences WHERE identity = ? AND scope = ?",
                        (identity, scope.value),
                    )
                else:
                    database.execute(
                        """INSERT INTO calendar_preferences (identity, scope, relevance)
                           VALUES (?, ?, ?) ON CONFLICT(identity, scope)
                           DO UPDATE SET relevance=excluded.relevance""",
                        (identity, scope.value, choice),
                    )
                database.executemany(
                    """INSERT OR IGNORE INTO calendar_decision_sources
                       (identity, account_id, calendar_id) VALUES (?, ?, ?)""",
                    [(identity, account_id, calendar_id) for account_id, calendar_id in source_scopes],
                )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise

    def reset_relationship(
        self,
        left_id: str,
        right_id: str,
        scope: DecisionScope,
        kind: RelationshipKind,
    ) -> None:
        left, right = (
            (left_id, right_id)
            if kind == RelationshipKind.RESERVES
            else tuple(sorted((left_id, right_id)))
        )
        self.store.initialize()
        with closing(self.store._connect()) as database:
            database.execute(
                """DELETE FROM calendar_relationship_decisions
                   WHERE scope = ? AND kind = ? AND left_identity = ? AND right_identity = ?""",
                (scope.value, kind.value, left, right),
            )

    def private_storage_ready(self) -> bool:
        path = self.store.path
        try:
            if path.is_symlink() or path.parent.is_symlink():
                return False
            directory = path.parent.stat()
            file = path.stat()
        except OSError:
            return False
        return (
            directory.st_uid == os.getuid()
            and stat.S_IMODE(directory.st_mode) & 0o077 == 0
            and stat.S_ISREG(file.st_mode)
            and file.st_uid == os.getuid()
            and stat.S_IMODE(file.st_mode) & 0o077 == 0
        )

    def expire_content(
        self,
        window_start: datetime,
        window_end: datetime,
        *,
        default_timezone: str,
        now: datetime,
    ) -> None:
        start = window_start.astimezone(UTC)
        end = window_end.astimezone(UTC)
        self.store.initialize()
        with closing(self.store._connect()) as database:
            database.execute("BEGIN IMMEDIATE")
            try:
                expired: list[str] = []
                rows = database.execute(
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
                        zone = ZoneInfo(row["timezone"] or default_timezone)
                        span_start = datetime.combine(
                            date.fromisoformat(row["start_date"]), time.min, tzinfo=zone
                        ).astimezone(UTC)
                        span_end = datetime.combine(
                            date.fromisoformat(row["end_date_exclusive"]), time.min, tzinfo=zone
                        ).astimezone(UTC)
                        keep = span_start < end and start < span_end
                    if not keep:
                        expired.append(row["id"])
                for event_id in expired:
                    related = database.execute(
                        """SELECT 1 FROM calendar_relationship_decisions
                           WHERE kind = 'reserves' AND accepted = 1
                             AND (left_identity = ? OR right_identity = ?) LIMIT 1""",
                        (event_id, event_id),
                    ).fetchone()
                    if not related:
                        database.execute(
                            "DELETE FROM calendar_event_observations WHERE event_id = ?",
                            (event_id,),
                        )
                    database.execute("DELETE FROM calendar_events WHERE id = ?", (event_id,))
                cutoff = (now.astimezone(UTC) - timedelta(days=90)).isoformat()
                database.execute("DELETE FROM calendar_tombstones WHERE observed_at < ?", (cutoff,))
                database.execute(
                    "DELETE FROM calendar_event_observations WHERE observed_at < ?",
                    (cutoff,),
                )
                database.execute("COMMIT")
            except Exception:
                if database.in_transaction:
                    database.execute("ROLLBACK")
                raise

    def ensure_account_available(self, account_id: str) -> bool:
        self.store.initialize()
        with closing(self.store._connect(create=False)) as database:
            row = database.execute(
                "SELECT status FROM google_authorizations WHERE account_id = ?",
                (account_id,),
            ).fetchone()
        return bool(row and row["status"] == "connected")
