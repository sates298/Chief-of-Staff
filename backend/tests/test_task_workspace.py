from datetime import date, timedelta
from pathlib import Path
import tempfile
import sqlite3
import unittest

from app.domain.common import SourcePhase, SourceState
from app.domain.task_workspace import WorkWindow
from fastapi import HTTPException, Request, Response
from app.api.tasks import task_workspace
from app.config import AppConfig
from types import SimpleNamespace
from unittest.mock import patch
from app.persistence.sqlite import SQLiteStore
from app.persistence import sqlite as persistence
import test_issues
import test_tasknotes
import asyncio
import json
import test_integrations_api
from app.main import create_app

NOW = test_issues.NOW


class TaskWorkspaceTests(unittest.TestCase):
    def test_issue_planning_through_asgi(self):
        fixture = test_issues.IssueIdentityAndPersistenceTests(methodName="test_repository_update_requires_revision_and_preserves_cached_mapping")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.assertTrue(fixture.store.reconcile_issue_repository(fixture.batch(fixture.cursor(), (test_issues.issue_fact("unknown", workflow=None),))))
        app = create_app(AppConfig())
        app.state.store = fixture.store
        def request(method, path, **kwargs):
            return asyncio.run(test_integrations_api.asgi_request(app, method, path, **kwargs))
        status, headers, body = request("GET", "/api/tasks/planning-session", headers={"x-cos-request": "tasks"})
        self.assertEqual(status, 200)
        request_headers = {
            "x-cos-request": "tasks", "origin": "http://127.0.0.1:8080",
            "cookie": headers["set-cookie"].split(";", 1)[0], "x-csrf-token": json.loads(body)["csrf_token"],
        }
        path = f"/api/tasks/{fixture.task_id('unknown')}/work-window"
        for start, end in [("2026-11-07", "2026-11-07"), ("2026-11-08", "2026-11-09")]:
            status, _, body = request("PUT", path, headers=request_headers, body=json.dumps({"start_date": start, "end_date": end}).encode())
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["work_window"], {"start_date": start, "end_date": end})
        status, _, body = request("DELETE", path, headers=request_headers)
        self.assertEqual(status, 200)
        self.assertIsNone(json.loads(body)["work_window"])

    def test_issue_window_survives_failure_and_restart_but_not_purge(self):
        fixture = test_issues.IssueIdentityAndPersistenceTests(methodName="test_repository_update_requires_revision_and_preserves_cached_mapping")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.assertTrue(fixture.store.reconcile_issue_repository(fixture.batch(fixture.cursor(), (test_issues.issue_fact("unknown", workflow=None),))))
        task_id = fixture.task_id("unknown")
        window = WorkWindow(start_date=date(2026, 11, 7), end_date=date(2026, 11, 8))
        before = fixture.store.read_snapshot(NOW)
        fixture.store.write_task_work_window(task_id, window)
        self.assertEqual(fixture.store.read_snapshot(NOW), before)
        restarted = SQLiteStore(fixture.path)
        self.assertEqual(restarted.read_task_workspace(NOW, "Europe/Warsaw").tasks[0].work_window, window)
        changed = WorkWindow(start_date=date(2026, 11, 9), end_date=date(2026, 11, 9))
        restarted.write_task_work_window(task_id, changed)
        failed = fixture.batch(fixture.cursor(), (), issues_complete=False, workflow_complete=False, eligibility_complete=False, issue_error_code="provider_unavailable")
        self.assertTrue(fixture.store.reconcile_issue_repository(failed))
        self.assertEqual(restarted.read_task_workspace(NOW, "Europe/Warsaw").tasks[0].work_window, changed)
        restarted.write_task_work_window(task_id, None)
        self.assertIsNone(restarted.read_task_workspace(NOW, "Europe/Warsaw").tasks[0].work_window)
        restarted.write_task_work_window(task_id, window)
        fixture.store.set_issue_repository_selection("connection-a", fixture.repository.id, enabled=False)
        with self.assertRaises(LookupError):
            restarted.write_task_work_window(task_id, window)
        with sqlite3.connect(fixture.path) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM task_work_windows").fetchone()[0], 0)

    def test_issue_stages_dedup_failure_and_deselection(self):
        fixture = test_issues.IssueIdentityAndPersistenceTests(methodName="test_repository_update_requires_revision_and_preserves_cached_mapping")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.connect("connection-b", "account-b", "principal-b")
        fixture.store.set_issue_repository_selection("connection-b", fixture.repository.id, enabled=True)
        facts = (test_issues.issue_fact("active"), test_issues.issue_fact("backlog", workflow="backlog"), test_issues.issue_fact("unknown", workflow=None))
        self.assertTrue(fixture.store.reconcile_issue_repository(fixture.batch(fixture.cursor(), facts)))
        self.assertTrue(fixture.store.reconcile_issue_repository(fixture.batch(fixture.cursor("connection-b"), facts)))
        result = fixture.store.read_task_workspace(NOW, "Europe/Warsaw")
        self.assertEqual({task.status.value for task in result.tasks}, {"in_progress", "backlog", "unknown"})
        self.assertEqual(len(result.tasks), 3)
        self.assertTrue(result.sources[0].count_incomplete)
        self.assertNotIn("Synthetic issue body", result.model_dump_json())
        self.assertEqual(fixture.store.read_task_detail(fixture.task_id("active"), NOW).description, "Synthetic issue body.")
        failed = fixture.batch(fixture.cursor(), (), issues_complete=False, workflow_complete=False, eligibility_complete=False, issue_error_code="provider_unavailable")
        self.assertTrue(fixture.store.reconcile_issue_repository(failed))
        failed_view = fixture.store.read_task_workspace(NOW, "Europe/Warsaw")
        self.assertEqual(len(failed_view.tasks), 3)
        self.assertEqual(failed_view.availability.value, "partial")
        stale = fixture.store.read_task_workspace(NOW + timedelta(seconds=301), "Europe/Warsaw")
        self.assertEqual(stale.availability.value, "partial")
        fixture.store.set_issue_repository_selection("connection-a", fixture.repository.id, enabled=False)
        fixture.store.set_issue_repository_selection("connection-b", fixture.repository.id, enabled=False)
        self.assertEqual(fixture.store.read_task_workspace(NOW, "Europe/Warsaw").tasks, [])

    def test_brief_query_only_materializes_authoritative_active_issues(self):
        fixture = test_issues.IssueIdentityAndPersistenceTests(methodName="test_repository_update_requires_revision_and_preserves_cached_mapping")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        facts = (test_issues.issue_fact("active"),) + tuple(
            test_issues.issue_fact(f"{stage}-{index}", workflow=stage)
            for stage in ("todo", "backlog") for index in range(100)
        )
        self.assertTrue(fixture.store.reconcile_issue_repository(fixture.batch(fixture.cursor(), facts)))
        observed = []
        original = persistence._eligible_issue_rows
        def capture(*args, **kwargs):
            rows = original(*args, **kwargs)
            observed.append((kwargs.get("brief_only", False), len(rows)))
            return rows
        with patch.object(persistence, "_eligible_issue_rows", side_effect=capture):
            brief = fixture.store.read_snapshot(NOW)
            workspace = fixture.store.read_task_workspace(NOW, "Europe/Warsaw")
        self.assertEqual(observed, [(True, 1), (False, 201)])
        self.assertEqual([task.id for task in brief.tasks.items], [fixture.task_id("active")])
        self.assertEqual(len(workspace.tasks), 201)

    def test_issue_projection_in_mixed_cache(self):
        fixture = test_issues.IssueIdentityAndPersistenceTests(methodName="test_repository_update_requires_revision_and_preserves_cached_mapping")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.connect("connection-b", "account-b", "principal-b")
        fixture.store.set_issue_repository_selection("connection-b", fixture.repository.id, enabled=True)
        fact = test_issues.issue_fact("active")
        self.assertTrue(fixture.store.reconcile_issue_repository(fixture.batch(fixture.cursor(), (fact,))))
        self.assertTrue(fixture.store.reconcile_issue_repository(fixture.batch(fixture.cursor("connection-b"), (fact,))))
        issue_only = fixture.store.read_task_workspace(NOW, "Europe/Warsaw")
        self.assertEqual(len(issue_only.tasks), 1)

        notes = test_tasknotes.TaskNotesTests(methodName="test_explicit_mapping_reads_metadata_body_project_and_safe_source_link")
        notes.setUp()
        self.addCleanup(notes.doCleanups)
        notes.write_task("a.md")
        source = notes.create_source(fixture.store, notes.configuration(notes.root), "fixture-source")
        scan = notes.reader.read(source.configuration, scope_id=source.scope_id, namespace=source.namespace, observed_at=NOW)
        state = SourceState(connection_id="tasknotes:fixture-source", account_id="fixture-source", capability="tasks", scope=source.scope_id, phase=SourcePhase.READY, last_success_at=NOW, stale=False)
        self.assertTrue(fixture.store.reconcile_tasks(scan.tasks, scan.projects, scan.project_mappings, [state], account_id="fixture-source", namespace=source.namespace, scope=source.scope_id, complete=True))
        brief_before = fixture.store.read_snapshot(NOW)
        detail_before = fixture.store.read_task_detail(fixture.task_id("active"), NOW)
        on = fixture.store.read_task_workspace(NOW, "Europe/Warsaw")
        self.assertEqual(len(on.tasks), 2)
        self.assertEqual(len(on.sources), 2)
        self.assertIn("cos-project", {project.id for project in on.projects})
        self.assertEqual(fixture.store.read_snapshot(NOW), brief_before)
        self.assertEqual(fixture.store.read_task_detail(fixture.task_id("active"), NOW), detail_before)

    def test_missing_workflow_does_not_inherit_old_active_status(self):
        fixture = test_issues.IssueIdentityAndPersistenceTests(methodName="test_repository_update_requires_revision_and_preserves_cached_mapping")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.assertTrue(fixture.store.reconcile_issue_repository(fixture.batch(fixture.cursor(), (test_issues.issue_fact("active"),))))
        with sqlite3.connect(fixture.path) as connection:
            connection.execute("UPDATE issue_facts SET workflow_status = NULL WHERE task_id = ?", (fixture.task_id("active"),))
        result = fixture.store.read_task_workspace(NOW, "Europe/Warsaw")
        self.assertEqual(result.tasks[0].status.value, "unknown")
        self.assertTrue(result.sources[0].count_incomplete)
        self.assertEqual(fixture.store.read_task_detail(fixture.task_id("active"), NOW).task.status.value, "unknown")
        self.assertNotIn(fixture.task_id("active"), {task.id for task in fixture.store.read_snapshot(NOW).tasks.items})

    def test_selected_tasknotes_scope_and_body_privacy(self):
        fixture = test_tasknotes.TaskNotesTests(methodName="test_explicit_mapping_reads_metadata_body_project_and_safe_source_link")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.write_task("a.md")
        with tempfile.TemporaryDirectory() as temporary:
            store = SQLiteStore(Path(temporary) / "workspace.sqlite")
            store.initialize()
            source = fixture.create_source(store, fixture.configuration(fixture.root), "fixture-source")
            scan = fixture.reader.read(source.configuration, scope_id=source.scope_id, namespace=source.namespace, observed_at=NOW)
            state = SourceState(connection_id="tasknotes:fixture-source", account_id="fixture-source", capability="tasks", scope=source.scope_id, phase=SourcePhase.READY, last_success_at=NOW, stale=False)
            self.assertTrue(store.reconcile_tasks(scan.tasks, scan.projects, scan.project_mappings, [state], account_id="fixture-source", namespace=source.namespace, scope=source.scope_id, complete=True))
            result = store.read_task_workspace(NOW, "Europe/Warsaw")
            self.assertEqual(len(result.tasks), 1)
            self.assertNotIn("Synthetic task body", result.model_dump_json())
            self.assertEqual(store.read_task_detail(result.tasks[0].id, NOW).description, "Synthetic task body.")
            self.assertEqual(store.read_task_workspace(NOW + timedelta(seconds=60), "Europe/Warsaw").availability.value, "partial")
            task_id = result.tasks[0].id
            window = WorkWindow(start_date=date(2026, 11, 7), end_date=date(2026, 11, 7))
            store.write_task_work_window(task_id, window)
            with sqlite3.connect(Path(temporary) / "workspace.sqlite") as connection:
                connection.execute("UPDATE task_records SET status = 'done' WHERE id = ?", (task_id,))
            with self.assertRaises(PermissionError):
                store.write_task_work_window(task_id, window)
            store.write_task_work_window(task_id, None)
            store.save_tasknotes_configuration("fixture-source", source.configuration.model_copy(update={"enabled": False}), expected_revision=source.revision, preset_version="custom", updated_at=NOW)
            disabled = store.read_task_workspace(NOW, "Europe/Warsaw")
            self.assertEqual(disabled.availability.value, "disabled")
            self.assertEqual(disabled.tasks, [])

    def test_workspace_request_guards_and_storage_failure(self):
        class BrokenStore:
            def read_task_workspace(self, *_args, **_kwargs):
                raise sqlite3.OperationalError("private storage detail")

        app = SimpleNamespace(state=SimpleNamespace(config=AppConfig(), store=BrokenStore()))
        def request(headers):
            return Request({"type": "http", "app": app, "headers": [(key.encode(), value.encode()) for key, value in headers.items()]})
        self.assertEqual(task_workspace(request({"host": "attacker"}), Response()).status_code, 421)
        self.assertEqual(task_workspace(request({"host": "127.0.0.1:8080"}), Response()).status_code, 403)
        self.assertEqual(task_workspace(request({"host": "127.0.0.1:8080", "origin": "http://attacker", "x-cos-request": "tasks"}), Response()).status_code, 403)
        with self.assertRaises(HTTPException) as error:
            task_workspace(request({"host": "127.0.0.1:8080", "x-cos-request": "tasks"}), Response())
        self.assertEqual(error.exception.status_code, 503)
        self.assertNotIn("private storage detail", str(error.exception.detail))

    def test_empty_database_is_not_configured(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = SQLiteStore(Path(temporary) / "workspace.sqlite")
            store.initialize()
            result = store.read_task_workspace(NOW, "Europe/Warsaw")
            self.assertEqual(result.availability.value, "not_configured")
            self.assertEqual(result.tasks, [])


if __name__ == "__main__":
    unittest.main()
