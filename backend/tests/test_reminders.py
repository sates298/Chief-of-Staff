from __future__ import annotations

import asyncio
from contextlib import closing
import json
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import AppConfig
from app.daily_brief.service import _task_groups
from app.daily_brief.service import compose_daily_brief
from app.domain.common import SourcePhase, SourceRef, SourceState, entity_id
from app.domain.tasks import Task, TaskStatus
from app.domain.task_workspace import WorkWindow
from app.main import create_app
from app.persistence.backup import create_backup, restore_backup
from app.persistence.sqlite import SQLiteStore, TASK_WORK_WINDOWS_SCHEMA_VERSION, _MIGRATIONS
from test_integrations_api import asgi_request


class RemindersTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = AppConfig(sqlite_path=self.root / 'db.sqlite', credential_directory=self.root / 'credentials', key_handoff_path=self.root / 'handoff', oauth_client_path=self.root / 'missing', public_origin='http://127.0.0.1:8080')
        self.app = create_app(self.config)
        self.store = self.app.state.store
        self.store.initialize()
        _, headers, body = self.request('GET', '', browser=True)
        self.cookie = headers['set-cookie'].split(';', 1)[0]
        self.csrf = json.loads(body)['csrf_token']
        status, _, body = self.request('POST', '/pair', browser=True)
        self.assertEqual(status, 200)
        self.token = json.loads(body)['token']

    def request(self, method, path, *, browser=False, token=None, payload=None):
        headers = {}
        if browser:
            headers['X-CoS-Request'] = 'integrations'
            if hasattr(self, 'cookie'):
                headers.update({'Cookie': self.cookie, 'Origin': 'http://127.0.0.1:8080', 'X-CSRF-Token': self.csrf})
        else:
            headers['Authorization'] = 'Bearer ' + (token if token is not None else self.token)
        if payload is not None:
            headers['Content-Type'] = 'application/json'
        return asyncio.run(asgi_request(self.app, method, '/api/integrations/reminders' + path, headers=headers, body=json.dumps(payload).encode() if payload is not None else b''))

    def select_lists(self):
        self.assertEqual(self.request('POST', '/machine/catalog', payload={'lists': [{'id': 'one', 'name': 'Personal'}, {'id': 'two', 'name': 'Family'}]})[0], 200)
        for name in ('one', 'two'):
            self.assertEqual(self.request('PUT', '/lists/' + name, browser=True, payload={'selected': True})[0], 200)
        response = self.request('GET', '/machine/selection')
        return {row['list_id']: row for row in json.loads(response[2])['lists']}

    def upload(self, scope, selection, items, *, complete=True, order=1, token=None):
        return self.request('POST', '/machine/snapshot', token=token, payload={'list_id': scope, 'generation': selection['generation'], 'order': order, 'complete': complete, 'items': items})

    def test_scope_failure_empty_privacy_and_late_upload(self):
        selected = self.select_lists()
        today = datetime.now(UTC).date().isoformat()
        item = {'id': 'a', 'title': 'Synthetic', 'notes': '<script>secret</script>', 'deadline': {'kind': 'date', 'value': today}, 'priority': 0}
        self.assertEqual(self.upload('one', selected['one'], [item])[0], 200)
        self.assertEqual(self.upload('two', selected['two'], [dict(item, id='b')])[0], 200)
        self.assertEqual(self.upload('one', selected['one'], [], complete=False, order=2)[0], 200)
        self.assertEqual(self.upload('one', selected['one'], [item], order=1)[0], 409)
        snapshot = self.store.read_snapshot(datetime.now(UTC))
        self.assertEqual(len(snapshot.tasks.items), 2)
        self.assertTrue(next(s for s in snapshot.tasks.source_states if s.scope == 'one').stale)
        brief = compose_daily_brief(self.config, self.store).model_dump_json()
        self.assertNotIn('secret', brief)
        task = next(t for t in snapshot.tasks.items if t.source_collection_ref == 'one')
        status, _, body = asyncio.run(asgi_request(self.app, 'GET', '/api/tasks/' + task.id))
        self.assertEqual(status, 200)
        detail = json.loads(body)
        self.assertEqual(detail['description'], '<script>secret</script>')
        self.assertEqual(detail['reminders_list_name'], 'Personal')
        self.assertEqual(self.request('PUT', '/lists/one', browser=True, payload={'selected': False})[0], 200)
        self.assertEqual(self.upload('one', selected['one'], [item], order=3)[0], 409)
        self.assertEqual(self.request('PUT', '/lists/one', browser=True, payload={'selected': True})[0], 200)
        self.assertEqual(self.upload('one', selected['one'], [item], order=4)[0], 409)
        latest = {r['list_id']: r for r in json.loads(self.request('GET', '/machine/selection')[2])['lists']}
        self.assertEqual(self.upload('one', latest['one'], [])[0], 200)
        ready = next(s for s in self.store.read_snapshot(datetime.now(UTC)).tasks.source_states if s.scope == 'one')
        self.assertEqual(ready.phase, SourcePhase.READY)
        self.assertEqual(len(self.store.read_snapshot(datetime.now(UTC)).tasks.items), 1)
        self.assertEqual(self.upload('two', selected['two'], [], order=2, token='bad')[0], 401)
        self.assertEqual(self.request('POST', '/disconnect', browser=True)[0], 200)
        self.assertEqual(self.upload('two', selected['two'], [], order=2)[0], 401)

    def test_missing_helper_turns_pending_unavailable_and_old_success_stale(self):
        selected = self.select_lists()
        self.assertEqual(self.upload('one', selected['one'], [])[0], 200)
        future = self.store.read_snapshot(datetime.now(UTC) + timedelta(seconds=301))
        states = {state.scope: state for state in future.tasks.source_states}
        self.assertTrue(states['one'].stale)
        self.assertEqual(states['two'].phase, SourcePhase.ERROR)
        self.assertEqual(states['two'].error_code, 'helper_unavailable')

    def test_invalid_complete_snapshot_retains_prior_content_and_marks_failure(self):
        selected = self.select_lists()
        self.assertEqual(self.upload('one', selected['one'], [{'id': 'a', 'title': 'old', 'priority': 0}])[0], 200)
        invalid = [{'id': 'a', 'title': '', 'priority': 0}]
        self.assertEqual(self.upload('one', selected['one'], invalid, order=2)[0], 422)
        snapshot = self.store.read_snapshot(datetime.now(UTC))
        self.assertEqual([item.title for item in snapshot.tasks.items], ['old'])
        self.assertEqual(next(s for s in snapshot.tasks.source_states if s.scope == 'one').phase, SourcePhase.ERROR)

    def test_reselection_after_expired_catalog_rejects_old_generation(self):
        selected = self.select_lists()
        self.assertEqual(self.request('PUT', '/lists/one', browser=True, payload={'selected': False})[0], 200)
        with closing(sqlite3.connect(self.config.sqlite_path)) as db:
            db.execute("UPDATE reminders_lists SET discovered_at='2000-01-01T00:00:00+00:00' WHERE list_id='one'")
            db.commit()
        self.assertEqual(self.request('POST', '/machine/catalog', payload={'lists': []})[0], 200)
        self.assertEqual(self.request('POST', '/machine/catalog', payload={'lists': [{'id': 'one', 'name': 'Personal'}]})[0], 200)
        self.assertEqual(self.request('PUT', '/lists/one', browser=True, payload={'selected': True})[0], 200)
        self.assertEqual(self.upload('one', selected['one'], [], order=1)[0], 409)

    def test_issue_and_tasknotes_grouping_remains_distinct(self):
        day = datetime.now(ZoneInfo('Europe/Warsaw')).date()
        def task(owner, namespace, identifier, status):
            source = SourceRef(instance_id=owner if namespace == 'issues' else None, account_id=None if namespace == 'issues' else owner, resource_kind='task', namespace=namespace, external_id=identifier)
            return Task(id=entity_id(source), source=source, title=identifier, status=status)
        issue_active = task('instance', 'issues', 'issue-active', TaskStatus.IN_PROGRESS)
        issue_todo = task('instance', 'issues', 'issue-todo', TaskStatus.TODO)
        notes = task('account', 'tasknotes', 'notes', TaskStatus.TODO)
        reminders = task('account', 'apple_reminders', 'reminder', TaskStatus.TODO)
        today, optional, future, pending = _task_groups([issue_active, issue_todo, notes, reminders], day, 'Europe/Warsaw')
        self.assertEqual([item.title for item in today], ['issue-active'])
        self.assertEqual([item.title for item in optional], ['notes'])
        self.assertEqual(future, [])
        self.assertEqual(pending, [])

    def test_brief_policy_keeps_undated_and_far_future_only_in_store(self):
        selected = self.select_lists()
        today = datetime.now(ZoneInfo('Europe/Warsaw')).date()
        items = []
        for name, days in [('overdue', -1), ('today', 0), ('week', 7), ('later', 8), ('undated', None)]:
            value = {'id': name, 'title': name, 'priority': 0}
            if days is not None:
                value['deadline'] = {'kind': 'date', 'value': (today + timedelta(days=days)).isoformat()}
            items.append(value)
        self.assertEqual(self.upload('one', selected['one'], items)[0], 200)
        source = SourceRef(account_id='tasknotes-fixture', resource_kind='task', namespace='tasknotes', external_id='optional.md')
        task = Task(id=entity_id(source), source=source, title='tasknotes optional', status=TaskStatus.TODO)
        state = SourceState(connection_id='fixture', account_id='tasknotes-fixture', capability='tasks', scope='tasknotes', phase=SourcePhase.READY, last_success_at=datetime.now(UTC))
        self.store.reconcile_tasks([task], [], [], [state], account_id='tasknotes-fixture', namespace='tasknotes', scope='tasknotes', complete=True)
        brief = compose_daily_brief(self.config, self.store)
        self.assertEqual({t.title for t in brief.tasks.data.today}, {'overdue', 'today'})
        self.assertEqual({t.title for t in brief.tasks.data.future}, {'week'})
        self.assertEqual({t.title for t in brief.tasks.data.optional}, {'tasknotes optional'})
        self.assertEqual(brief.metrics.tasks.value, 2)
        self.assertEqual(len(self.store.read_snapshot(datetime.now(UTC)).tasks.items), 6)

    def test_floating_wall_time_and_explicit_zone_survive_storage(self):
        selected = self.select_lists()
        items = [
            {'id': 'floating', 'title': 'Floating', 'priority': 0, 'deadline': {'kind': 'floating', 'value': '2026-03-29T08:30:00'}},
            {'id': 'zoned', 'title': 'Zoned', 'priority': 0, 'deadline': {'kind': 'instant', 'value': '2026-03-29T08:30:00+02:00'}, 'deadline_source_timezone': 'Europe/Warsaw'},
        ]
        self.assertEqual(self.upload('one', selected['one'], items)[0], 200)
        values = {task.title: task for task in self.store.read_snapshot(datetime.now(UTC)).tasks.items}
        self.assertEqual(values['Floating'].deadline.kind, 'floating')
        self.assertEqual(values['Floating'].deadline.value.isoformat(), '2026-03-29T08:30:00')
        self.assertEqual(values['Zoned'].deadline_source_timezone, 'Europe/Warsaw')
        self.assertEqual(values['Zoned'].deadline.value.isoformat(), '2026-03-29T06:30:00+00:00')

    def test_workspace_shows_all_selected_reminders_and_preserves_local_windows(self):
        selected = self.select_lists()
        items = [
            {'id': 'floating', 'title': 'Far future', 'notes': 'private workspace note',
             'deadline': {'kind': 'floating', 'value': '2099-04-01T00:30:00'}},
            {'id': 'undated', 'title': 'No deadline'},
        ]
        self.assertEqual(self.upload('one', selected['one'], items)[0], 200)

        async def workspace():
            status, _, body = await asgi_request(
                self.app, 'GET', '/api/tasks', headers={'X-CoS-Request': 'tasks'}
            )
            self.assertEqual(status, 200)
            self.assertNotIn('private workspace note', body.decode())
            return json.loads(body)

        value = asyncio.run(workspace())
        tasks = {task['title']: task for task in value['tasks']}
        self.assertEqual(set(tasks), {'Far future', 'No deadline'})
        self.assertEqual(tasks['Far future']['deadline'],
                         {'kind': 'floating', 'value': '2099-04-01T00:30:00'})
        self.assertIsNone(tasks['No deadline']['deadline'])
        source = next(source for source in value['sources'] if source['id'] == tasks['Far future']['source_id'])
        self.assertEqual(source['label'], 'Apple Reminders · Personal')

        task_id = tasks['Far future']['id']
        window = {'start_date': '2099-03-29', 'end_date': '2099-04-01'}
        self.store.write_task_work_window(task_id, WorkWindow.model_validate(window))
        self.assertEqual(self.upload('one', selected['one'], [], complete=False, order=2)[0], 200)
        value = asyncio.run(workspace())
        self.assertEqual(next(task for task in value['tasks'] if task['id'] == task_id)['work_window'], window)
        self.assertEqual(next(source for source in value['sources'] if source['id'] == tasks['Far future']['source_id'])['availability'], 'partial')
        self.assertEqual(self.request('PUT', '/lists/one', browser=True, payload={'selected': False})[0], 200)
        self.assertEqual(asyncio.run(workspace())['tasks'], [])
        self.assertEqual(self.request('PUT', '/lists/one', browser=True, payload={'selected': True})[0], 200)
        latest = {r['list_id']: r for r in json.loads(self.request('GET', '/machine/selection')[2])['lists']}
        self.assertEqual(self.upload('one', latest['one'], items)[0], 200)
        self.assertIsNone(next(task for task in asyncio.run(workspace())['tasks'] if task['id'] == task_id)['work_window'])

    def test_restore_removes_pairing_and_reminder_content(self):
        selected = self.select_lists()
        self.assertEqual(self.upload('one', selected['one'], [{'id': 'a', 'title': 'Synthetic', 'notes': 'private', 'priority': 0}])[0], 200)
        backup = create_backup(self.config.sqlite_path, self.root / 'backups')
        target = self.root / 'restored.sqlite'
        restore_backup(backup, target, confirmed=True, backend_stopped=True)
        db = sqlite3.connect(target)
        try:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM reminders_pairing').fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM reminders_lists').fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM task_records WHERE namespace='apple_reminders'").fetchone()[0], 0)
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
        finally:
            db.close()

    def test_populated_previous_schema_preserves_account_foreign_keys(self):
        path = self.root / 'old.sqlite'
        db = sqlite3.connect(path)
        for index, migration in enumerate(_MIGRATIONS[:TASK_WORK_WINDOWS_SCHEMA_VERSION], 1):
            for statement in migration:
                db.execute(statement)
            db.execute(f'PRAGMA user_version={index}')
        db.execute("INSERT INTO source_accounts VALUES ('g','google','subject','Google','2026-01-01T00:00:00+00:00',NULL)")
        db.execute("INSERT INTO google_authorizations VALUES ('auth','g','credential','connected','[]',NULL,0)")
        db.execute("INSERT INTO calendar_discovery VALUES ('g','cal','calendar-id','Calendar',NULL,NULL,'2026-01-01T00:00:00+00:00')")
        db.execute("INSERT INTO calendar_selections VALUES ('g','cal',1,1)")
        db.execute("INSERT INTO provider_instances (id,provider,base_url,api_root,web_root,created_at) VALUES ('i','gitlab','https://example.test','https://example.test/api/v4','https://example.test','2026-01-01')")
        db.execute("INSERT INTO source_accounts VALUES ('issue','gitlab','principal','Issue','2026-01-01','i')")
        db.execute("INSERT INTO issue_connections (id,account_id,enabled,identity_active,auth_state,credential_ref) VALUES ('c','issue',1,1,'connected','ref')")
        db.execute(
            """INSERT INTO task_records (id, account_id, resource_kind, namespace, external_id, title, status)
               VALUES ('task', 'fixture', 'task', 'tasknotes', 'task.md', 'Task', 'todo')"""
        )
        db.execute("INSERT INTO task_work_windows VALUES ('task','2026-01-01','2026-01-03')")
        db.commit()
        db.close()
        path.chmod(0o600)
        restored = self.root / 'old-restored.sqlite'
        restore_backup(path, restored, confirmed=True, backend_stopped=True)
        with closing(sqlite3.connect(restored)) as restored_db:
            self.assertEqual(restored_db.execute('SELECT * FROM task_work_windows').fetchone(),
                             ('task', '2026-01-01', '2026-01-03'))
        SQLiteStore(path).initialize()
        db = sqlite3.connect(path)
        try:
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
            self.assertEqual(db.execute('SELECT credential_ref FROM google_authorizations').fetchone()[0], 'credential')
            self.assertEqual(db.execute('SELECT account_id FROM calendar_discovery').fetchone()[0], 'g')
            self.assertEqual(db.execute('SELECT account_id,credential_ref FROM issue_connections').fetchone(), ('issue', 'ref'))
            self.assertEqual(db.execute('SELECT * FROM task_work_windows').fetchone(),
                             ('task', '2026-01-01', '2026-01-03'))
        finally:
            db.close()
