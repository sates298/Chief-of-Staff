from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, datetime, timedelta

from app.domain.common import SourcePhase, SourceRef, SourceState, entity_id
from app.domain.tasks import Task, TaskPriority, TaskStatus
from app.integrations.apple_reminders import ReminderCatalog, ReminderSnapshot
from app.persistence.sqlite import SQLiteStore, _state, _task_state_freshness, _upsert_states, _upsert_task


class RemindersError(Exception):
    pass


class RemindersStore:
    def __init__(self, store: SQLiteStore):
        self.store = store

    @staticmethod
    def _authorize(db: sqlite3.Connection, token: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM reminders_pairing WHERE id = 1").fetchone()
        digest = hashlib.sha256(token.encode()).hexdigest()
        expected = row["token_digest"] if row else "0" * 64
        if not hmac.compare_digest(digest, expected) or row is None:
            raise RemindersError("unauthorized")
        return row

    def pair(self) -> str:
        token = secrets.token_urlsafe(48)
        account = str(uuid.uuid4())
        now = datetime.now(UTC).isoformat()
        with closing(self.store._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                if db.execute("SELECT 1 FROM reminders_pairing").fetchone():
                    raise RemindersError("already_paired")
                db.execute("INSERT INTO source_accounts VALUES (?, 'apple_reminders', ?, 'Apple Reminders', ?, NULL)", (account, account, now))
                db.execute("INSERT INTO reminders_pairing VALUES (1, ?, ?, 1)", (account, hashlib.sha256(token.encode()).hexdigest()))
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
        return token

    def disconnect(self) -> None:
        with closing(self.store._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute("SELECT account_id FROM reminders_pairing WHERE id=1").fetchone()
                if row:
                    db.execute("DELETE FROM task_records WHERE account_id=? AND namespace='apple_reminders'", (row[0],))
                    db.execute("DELETE FROM source_states WHERE account_id=? AND connection_id='apple_reminders'", (row[0],))
                    db.execute("DELETE FROM reminders_lists")
                    db.execute("DELETE FROM reminders_pairing")
                    db.execute("DELETE FROM source_accounts WHERE id=?", (row[0],))
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise

    def status(self) -> dict:
        now = datetime.now(UTC)
        with closing(self.store._connect(create=False)) as db:
            db.execute("BEGIN")
            paired = db.execute("SELECT 1 FROM reminders_pairing").fetchone() is not None
            rows = db.execute("SELECT * FROM reminders_lists ORDER BY name, list_id").fetchall()
            states = {r["scope"]: _task_state_freshness(_state(r), now) for r in db.execute("SELECT * FROM source_states WHERE connection_id='apple_reminders' AND capability='tasks'")}
            result = [{"id": r["list_id"], "name": r["name"], "selected": bool(r["selected"]), "generation": r["generation"], "discovered_at": r["discovered_at"], "state": states[r["list_id"]].model_dump(mode="json") if r["list_id"] in states else None} for r in rows if r["selected"] or datetime.fromisoformat(r["discovered_at"]) >= now - timedelta(minutes=5)]
            db.execute("COMMIT")
        return {"paired": paired, "lists": result}

    def catalog(self, token: str, catalog: ReminderCatalog) -> None:
        now = datetime.now(UTC).isoformat()
        with closing(self.store._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                self._authorize(db, token)
                for item in catalog.lists:
                    db.execute("INSERT INTO reminders_lists (list_id,name,discovered_at,generation) VALUES (?,?,?,1) ON CONFLICT(list_id) DO UPDATE SET name=excluded.name, discovered_at=excluded.discovered_at", (item.id, item.name, now))
                db.execute("DELETE FROM reminders_lists WHERE selected=0 AND discovered_at < ?", ((datetime.now(UTC)-timedelta(minutes=5)).isoformat(),))
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise

    def select(self, list_id: str, selected: bool) -> None:
        now = datetime.now(UTC)
        with closing(self.store._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                pairing = db.execute("SELECT * FROM reminders_pairing WHERE id=1").fetchone()
                row = db.execute("SELECT * FROM reminders_lists WHERE list_id=?", (list_id,)).fetchone()
                if not pairing or not row or (selected and datetime.fromisoformat(row["discovered_at"]) < now-timedelta(minutes=5)):
                    raise RemindersError("list_unavailable")
                if bool(row["selected"]) != selected:
                    generation = pairing["generation"] + 1
                    db.execute("UPDATE reminders_pairing SET generation=? WHERE id=1", (generation,))
                    db.execute("UPDATE reminders_lists SET selected=?, generation=?, last_order=0 WHERE list_id=?", (int(selected), generation, list_id))
                    db.execute("DELETE FROM task_records WHERE account_id=? AND namespace='apple_reminders' AND source_collection_ref=?", (pairing["account_id"], list_id))
                    db.execute("DELETE FROM source_states WHERE account_id=? AND connection_id='apple_reminders' AND capability='tasks' AND scope=?", (pairing["account_id"], list_id))
                    if selected:
                        _upsert_states(db, [SourceState(connection_id='apple_reminders', account_id=pairing['account_id'], capability='tasks', scope=list_id, phase=SourcePhase.PENDING, last_attempt_at=now)])
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
    def selection(self, token: str) -> list[dict]:
        with closing(self.store._connect(create=False)) as db:
            self._authorize(db, token)
            return [dict(row) for row in db.execute("SELECT list_id, generation, last_order FROM reminders_lists WHERE selected=1 ORDER BY list_id")]

    def snapshot(self, token: str, snapshot: ReminderSnapshot) -> None:
        if not snapshot.complete and snapshot.items:
            raise RemindersError("invalid_snapshot")
        now = datetime.now(UTC)
        with closing(self.store._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                pairing = self._authorize(db, token)
                row = db.execute("SELECT * FROM reminders_lists WHERE list_id=?", (snapshot.list_id,)).fetchone()
                if not row or not row['selected'] or row['generation'] != snapshot.generation or snapshot.order <= row['last_order']:
                    raise RemindersError("stale_snapshot")
                db.execute("UPDATE reminders_lists SET last_order=? WHERE list_id=?", (snapshot.order, snapshot.list_id))
                prior = db.execute("SELECT * FROM source_states WHERE connection_id='apple_reminders' AND capability='tasks' AND account_id=? AND scope=?", (pairing['account_id'], snapshot.list_id)).fetchone()
                success = now if snapshot.complete else (_state(prior).last_success_at if prior else None)
                if snapshot.complete:
                    ids = []
                    for item in snapshot.items:
                        source = SourceRef(account_id=pairing['account_id'], resource_kind='task', namespace='apple_reminders', external_id=json.dumps([snapshot.list_id, item.id], ensure_ascii=False, separators=(',', ':')))
                        priority = None if item.priority == 0 else TaskPriority.HIGH if item.priority <= 4 else TaskPriority.NORMAL if item.priority == 5 else TaskPriority.LOW
                        task = Task(id=entity_id(source), source=source, title=item.title, description=item.notes, status=TaskStatus.TODO, source_status='incomplete', priority=priority, source_priority=str(item.priority) if item.priority else None, deadline=item.deadline, deadline_source_timezone=item.deadline_source_timezone, source_collection_ref=snapshot.list_id)
                        _upsert_task(db, task, replace_body=True)
                        ids.append(task.id)
                    old = db.execute("SELECT id FROM task_records WHERE account_id=? AND namespace='apple_reminders' AND source_collection_ref=?", (pairing['account_id'], snapshot.list_id)).fetchall()
                    keep = set(ids)
                    db.executemany("DELETE FROM task_records WHERE id=?", [(r[0],) for r in old if r[0] not in keep])
                state = SourceState(connection_id='apple_reminders', account_id=pairing['account_id'], capability='tasks', scope=snapshot.list_id, phase=SourcePhase.READY if snapshot.complete else SourcePhase.ERROR, last_attempt_at=now, last_success_at=success, stale=not snapshot.complete and success is not None, error_code=None if snapshot.complete else 'source_read_failed')
                _upsert_states(db, [state])
                db.execute("COMMIT")
            except Exception:
                db.execute("ROLLBACK")
                raise
