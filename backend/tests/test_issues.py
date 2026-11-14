from __future__ import annotations

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock, patch
from uuid import NAMESPACE_URL, uuid5

from pydantic import ValidationError

from app.daily_brief.service import _task_groups, _task_metric
from app.domain.accounts import SourceAccount
from app.domain.common import Availability, SourcePhase, SourceRef, SourceState, entity_id
from app.domain.issues import (
    IssueAssignee,
    IssueConnection,
    IssueFact,
    IssueRepository,
    IssueRepositoryBatch,
    IssueWorkflowMapping,
    ProviderInstance,
    issue_assignment_eligible,
    issue_link_is_safe,
)
from app.domain.projects import Project
from app.integrations.issues.http import (
    ProviderAPIError,
    ProviderReadBudget,
    ReadOnlyProviderHTTP,
)
from app.domain.tasks import TaskStatus
from app.persistence.sqlite import (
    ISSUE_FRESHNESS_SECONDS,
    TASK_FRESHNESS_SECONDS,
    SQLiteStore,
    _task_state_freshness,
)


NOW = datetime(2026, 11, 10, 10, tzinfo=UTC)


def issue_fact(
    external_id: str,
    *,
    number: str = "12",
    title: str | None = None,
    description: str | None = "Synthetic issue body.",
    workflow: str | None = "active",
    assignees: tuple[IssueAssignee, ...] | None = (),
    source_state: str = "open",
    deadline: date | None = None,
    source_url: str | None = "https://gitlab.example.test/group/repo/-/issues/12",
) -> IssueFact:
    return IssueFact(
        external_id=external_id,
        number=number,
        title=title or f"Issue {external_id}",
        description=description,
        source_url=source_url,
        source_state=source_state,
        workflow_value=workflow,
        assignees=assignees,
        deadline=deadline,
    )


class IssueIdentityAndPersistenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "issues.sqlite3"
        self.store = SQLiteStore(self.path)
        self.store.initialize()
        self.store.write_projects([Project(id="cos-project", name="Synthetic CoS project")])
        self.instance = self.store.save_provider_instance(
            ProviderInstance(
                id="gitlab-instance",
                provider="gitlab",
                base_url="https://gitlab.example.test",
                api_root="https://gitlab.example.test/api/v4",
                web_root="https://gitlab.example.test",
                verified_at=NOW,
                created_at=NOW,
            )
        )
        self.connect("connection-a", "account-a", "principal-a")
        self.repository = self.store.configure_issue_repository(
            IssueRepository(
                id="repo-42",
                instance_id=self.instance.id,
                external_id="project-42",
                name="Synthetic repository",
                path="group/repo",
                web_path="group/repo",
                project_id="cos-project",
                workflow_kind="gitlab_board",
                workflow_external_id="board-7",
            ),
            [
                IssueWorkflowMapping(external_value="backlog", task_status=TaskStatus.BACKLOG),
                IssueWorkflowMapping(external_value="todo", task_status=TaskStatus.TODO),
                IssueWorkflowMapping(external_value="active", task_status=TaskStatus.IN_PROGRESS),
                IssueWorkflowMapping(external_value="done", task_status=TaskStatus.DONE),
            ],
            expected_revision=0,
        )
        self.store.set_issue_repository_selection("connection-a", self.repository.id, enabled=True)

    def connect(self, connection_id: str, account_id: str, principal_id: str) -> None:
        self.store.save_verified_issue_account(
            SourceAccount(
                id=account_id,
                provider="gitlab",
                external_identity=principal_id,
                display_name=principal_id,
                instance_id=self.instance.id,
                created_at=NOW,
            )
        )
        self.store.save_issue_connection(
            IssueConnection(
                id=connection_id,
                account_id=account_id,
                auth_kind="synthetic-local",
                enabled=True,
                identity_active=True,
                auth_state="connected",
                credential_ref=f"opaque:{connection_id}",
                verified_permissions=("read_api",),
            )
        )

    def disconnect(self, connection_id: str) -> None:
        connection = self.store.get_issue_connection(connection_id)
        assert connection is not None
        self.store.save_issue_connection(
            connection.model_copy(
                update={
                    "enabled": False,
                    "identity_active": False,
                    "auth_state": "disconnected",
                    "credential_ref": None,
                    "verified_permissions": (),
                }
            )
        )

    def cursor(self, connection_id: str = "connection-a"):
        return self.store.get_issue_reconciliation_cursor(connection_id, self.repository.id)

    def batch(
        self,
        cursor,
        facts: tuple[IssueFact, ...],
        *,
        issues_complete: bool = True,
        workflow_complete: bool = True,
        eligibility_complete: bool = True,
        issue_error_code: str | None = None,
        workflow_error_code: str | None = None,
    ) -> IssueRepositoryBatch:
        return IssueRepositoryBatch(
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
            facts=facts,
            issues_complete=issues_complete,
            workflow_complete=workflow_complete,
            eligibility_complete=eligibility_complete,
            issue_error_code=issue_error_code,
            workflow_error_code=workflow_error_code,
        )

    def task_id(self, external_id: str) -> str:
        return entity_id(
            SourceRef(
                instance_id=self.instance.id,
                resource_kind="task",
                namespace="issues",
                external_id=external_id,
            )
        )

    def test_repository_update_requires_revision_and_preserves_cached_mapping(self) -> None:
        fact = issue_fact("missing-configuration-revision")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (fact,))))

        with self.assertRaisesRegex(ValueError, "revision conflict"):
            self.store.configure_issue_repository(
                self.repository,
                [IssueWorkflowMapping(external_value="active", task_status=TaskStatus.TODO)],
            )

        current = self.store.get_issue_repository(self.repository.id)
        assert current is not None
        self.assertEqual(current.configuration_revision, self.repository.configuration_revision)
        detail = self.store.read_task_detail(self.task_id(fact.external_id), NOW)
        assert detail is not None
        self.assertEqual(detail.task.status, TaskStatus.IN_PROGRESS)

    def test_competing_repository_updates_keep_the_winning_mapping(self) -> None:
        fact = issue_fact("competing-configuration")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (fact,))))
        revision = self.repository.configuration_revision
        barrier = Barrier(2)

        def update(status: TaskStatus) -> tuple[TaskStatus, str, int | str]:
            barrier.wait(timeout=5)
            store = SQLiteStore(self.path)
            try:
                configured = store.configure_issue_repository(
                    self.repository,
                    [IssueWorkflowMapping(external_value="active", task_status=status)],
                    expected_revision=revision,
                )
            except ValueError as error:
                return status, "conflict", str(error)
            return status, "saved", configured.configuration_revision

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(update, (TaskStatus.TODO, TaskStatus.BACKLOG)))

        saved = [result for result in results if result[1] == "saved"]
        rejected = [result for result in results if result[1] == "conflict"]
        self.assertEqual(len(saved), 1)
        self.assertEqual(len(rejected), 1)
        self.assertEqual(rejected[0][2], "issue repository revision conflict")
        self.assertEqual(saved[0][2], revision + 1)
        current = self.store.get_issue_repository(self.repository.id)
        assert current is not None
        self.assertEqual(current.configuration_revision, revision + 1)
        detail = self.store.read_task_detail(self.task_id(fact.external_id), NOW)
        assert detail is not None
        self.assertEqual(detail.task.status, saved[0][0])

    def test_brief_hides_issue_until_changed_workflow_is_observed(self) -> None:
        fact = issue_fact("workflow-reconfigured")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (fact,))))
        mappings = [
            IssueWorkflowMapping(external_value="backlog", task_status=TaskStatus.BACKLOG),
            IssueWorkflowMapping(external_value="todo", task_status=TaskStatus.TODO),
            IssueWorkflowMapping(external_value="active", task_status=TaskStatus.IN_PROGRESS),
            IssueWorkflowMapping(external_value="done", task_status=TaskStatus.DONE),
        ]

        updated = self.store.configure_issue_repository(
            self.repository.model_copy(update={"workflow_external_id": "board-8"}),
            mappings,
            expected_revision=self.repository.configuration_revision,
        )
        self.assertEqual(updated.configuration_revision, self.repository.configuration_revision + 1)
        snapshot = self.store.read_snapshot(NOW)
        self.assertEqual(snapshot.tasks.items, [])
        self.assertFalse(snapshot.issue_coverage.exact_eligibility)
        detail = self.store.read_task_detail(self.task_id(fact.external_id), NOW)
        assert detail is not None
        self.assertTrue(detail.stale)
        self.assertEqual(detail.description, fact.description)

    def test_hidden_issue_projects_follow_selected_unfinished_cache(self) -> None:
        todo = issue_fact("project-color-todo", workflow="todo")
        self.assertTrue(
            self.store.reconcile_issue_repository(self.batch(self.cursor(), (todo,)))
        )

        snapshot = self.store.read_snapshot(NOW)
        self.assertEqual(snapshot.tasks.items, [])
        self.assertEqual(snapshot.active_task_project_ids, ("cos-project",))
        self.assertEqual([project.id for project in snapshot.projects], ["cos-project"])

        terminal = issue_fact(todo.external_id, workflow="done")
        self.assertTrue(
            self.store.reconcile_issue_repository(self.batch(self.cursor(), (terminal,)))
        )
        terminal_snapshot = self.store.read_snapshot(NOW)
        self.assertEqual(terminal_snapshot.active_task_project_ids, ())

        self.assertTrue(
            self.store.reconcile_issue_repository(self.batch(self.cursor(), (todo,)))
        )
        self.store.set_issue_repository_selection(
            "connection-a", self.repository.id, enabled=False
        )
        deselected_snapshot = self.store.read_snapshot(NOW)
        self.assertEqual(deselected_snapshot.active_task_project_ids, ())



    def test_instance_identity_preserves_account_uuid_contract_and_is_host_scoped(self) -> None:
        with self.assertRaises(ValidationError):
            SourceRef(
                account_id="account-a",
                instance_id=self.instance.id,
                resource_kind="task",
                namespace="issues",
                external_id="immutable-issue-id",
            )
        with self.assertRaises(ValidationError):
            SourceRef(
                resource_kind="task",
                namespace="issues",
                external_id="immutable-issue-id",
            )

        legacy = SourceRef(
            account_id="account-a",
            resource_kind="task",
            namespace="tasknotes",
            external_id="Tasks/Plan.md",
        )
        legacy_tuple = ["account-a", "task", "tasknotes", "Tasks/Plan.md"]
        legacy_expected = str(
            uuid5(NAMESPACE_URL, json.dumps(legacy_tuple, ensure_ascii=False, separators=(",", ":")))
        )
        self.assertEqual(entity_id(legacy), legacy_expected)

        issue = SourceRef(
            instance_id="gitlab-instance",
            resource_kind="task",
            namespace="issues",
            external_id="global-issue-id-9001",
            source_url="https://gitlab.example.test/group/repo/-/issues/12",
        )
        changed_observation = issue.model_copy(
            update={"source_url": "https://gitlab.example.test/renamed/repo/-/issues/99"}
        )
        same_external_id_other_host = SourceRef(
            instance_id="another-gitlab-instance",
            resource_kind="task",
            namespace="issues",
            external_id="global-issue-id-9001",
        )
        self.assertEqual(entity_id(issue), entity_id(changed_observation))
        self.assertNotEqual(entity_id(issue), entity_id(same_external_id_other_host))

    def test_github_com_instance_and_verified_personal_principal_are_supported(self) -> None:
        instance = self.store.save_provider_instance(
            ProviderInstance(
                id="github-com",
                provider="github",
                base_url="https://github.com",
                api_root="https://api.github.com",
                web_root="https://github.com",
                verified_at=NOW,
                created_at=NOW,
            )
        )
        account = self.store.save_verified_issue_account(
            SourceAccount(
                id="github-account",
                provider="github",
                external_identity="opaque-node-id",
                display_name="synthetic-principal",
                instance_id=instance.id,
                created_at=NOW,
            )
        )
        self.assertEqual(account.instance_id, instance.id)
        gitlab_source = SourceRef(
            instance_id=self.instance.id,
            resource_kind="task",
            namespace="issues",
            external_id="opaque-node-id",
        )
        github_source = SourceRef(
            instance_id=instance.id,
            resource_kind="task",
            namespace="issues",
            external_id="opaque-node-id",
        )
        self.assertNotEqual(entity_id(gitlab_source), entity_id(github_source))
        with self.assertRaises(ValidationError):
            ProviderInstance(
                id="unsupported-github-host",
                provider="github",
                base_url="https://github.example.test",
                api_root="https://github.example.test/api/v3",
                web_root="https://github.example.test",
                created_at=NOW,
            )

    def test_two_connections_deduplicate_issue_and_expose_union_detail_states(self) -> None:
        self.connect("connection-b", "account-b", "principal-b")
        self.store.set_issue_repository_selection("connection-b", self.repository.id, enabled=True)
        fact = issue_fact(
            "global-issue-9001",
            assignees=(
                IssueAssignee(external_id="principal-b", login="person-b"),
                IssueAssignee(external_id="colleague", login="colleague"),
            ),
        )

        first_cursor = self.cursor("connection-a")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(first_cursor, (fact,))))
        second_cursor = self.cursor("connection-b")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(second_cursor, (fact,))))

        snapshot = self.store.read_snapshot(NOW)
        self.assertEqual([task.id for task in snapshot.tasks.items], [self.task_id(fact.external_id)])
        detail = self.store.read_task_detail(self.task_id(fact.external_id), NOW)
        assert detail is not None
        self.assertEqual(detail.description, "Synthetic issue body.")
        self.assertIsNone(snapshot.tasks.items[0].description)
        self.assertEqual({state.connection_id for state in detail.source_states}, {"connection-a", "connection-b"})
        self.assertEqual(detail.issue.repository_path, "group/repo")
        self.assertEqual({item.external_id for item in detail.issue.assignees}, {"principal-b", "colleague"})
        self.assertTrue(all(state.account_id in {"account-a", "account-b"} for state in detail.source_states))

    def test_unverified_issue_source_url_is_removed_from_persisted_reads(self) -> None:
        fact = issue_fact(
            "unsafe-link",
            source_url="https://attacker.example/group/repo/-/issues/12",
        )
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (fact,))))

        snapshot = self.store.read_snapshot(NOW)
        self.assertIsNone(snapshot.tasks.items[0].source.source_url)
        detail = self.store.read_task_detail(self.task_id(fact.external_id), NOW)
        assert detail is not None
        self.assertIsNone(detail.task.source.source_url)

    def test_issue_assignment_distinguishes_unknown_unassigned_and_other_principal(self) -> None:
        self.assertIsNone(issue_assignment_eligible(None, {"principal-a"}))
        self.assertTrue(issue_assignment_eligible((), {"principal-a"}))
        self.assertTrue(
            issue_assignment_eligible(
                (IssueAssignee(external_id="principal-a"), IssueAssignee(external_id="colleague")),
                {"principal-a", "principal-b"},
            )
        )
        self.assertFalse(issue_assignment_eligible((IssueAssignee(external_id="outsider"),), {"principal-a"}))

    def test_only_in_progress_issue_enters_today_even_when_other_statuses_are_overdue(self) -> None:
        facts = (
            issue_fact("backlog-overdue", workflow="backlog", deadline=NOW.date() - timedelta(days=2)),
            issue_fact("todo-overdue", workflow="todo", deadline=NOW.date() - timedelta(days=1)),
            issue_fact("active-overdue", workflow="active", deadline=NOW.date() - timedelta(days=1)),
        )
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), facts)))

        snapshot = self.store.read_snapshot(NOW)
        self.assertEqual(
            {task.source.external_id for task in snapshot.tasks.items},
            {"active-overdue"},
        )
        for excluded in facts[:2]:
            detail = self.store.read_task_detail(self.task_id(excluded.external_id), NOW)
            assert detail is not None
        today, optional, future, pending_rules = _task_groups(
            list(snapshot.tasks.items), NOW.date(), "UTC"
        )
        self.assertEqual([task.source.external_id for task in today], ["active-overdue"])
        self.assertEqual(optional, [])
        self.assertEqual(future, [])
        self.assertEqual(pending_rules, [])

    def test_unknown_assignment_and_workflow_never_become_empty_or_exact_eligibility(self) -> None:
        existing = issue_fact(
            "known-before-unknown",
            description="Retained body.",
            assignees=(IssueAssignee(external_id="principal-a"),),
        )
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (existing,))))
        unknown_scope = self.batch(
            self.cursor(),
            (
                issue_fact("known-before-unknown", description="Must not replace retained body.", assignees=None),
                issue_fact("never-known-assignment", assignees=None),
                issue_fact("unknown-workflow", workflow="unmapped"),
            ),
            eligibility_complete=False,
        )
        self.assertTrue(self.store.reconcile_issue_repository(unknown_scope))

        snapshot = self.store.read_snapshot(NOW)
        self.assertEqual(snapshot.tasks.items, [])
        detail = self.store.read_task_detail(self.task_id("known-before-unknown"), NOW)
        assert detail is not None
        assert detail.issue is not None
        self.assertEqual(detail.description, "Retained body.")
        self.assertFalse(detail.issue.assignees_known)
        self.assertTrue(detail.stale)
        self.assertEqual([assignee.external_id for assignee in detail.issue.assignees], ["principal-a"])
        self.assertIsNone(self.store.read_task_detail(self.task_id("never-known-assignment"), NOW))
        self.assertFalse(snapshot.issue_coverage.exact_eligibility)
        self.assertFalse(snapshot.issue_coverage.eligibility_complete)
        _, _, _, pending_rules = _task_groups(list(snapshot.tasks.items), NOW.date(), "UTC")
        self.assertEqual(pending_rules, [])
        metric = _task_metric(Availability.PARTIAL, False, [], [], snapshot.issue_coverage.exact_eligibility)
        self.assertIsNone(metric.value)

        stable_id = detail.task.id
        recovered = issue_fact(
            "known-before-unknown",
            description="Recovered body.",
            assignees=(IssueAssignee(external_id="principal-a"),),
        )
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (recovered,))))
        recovered_snapshot = self.store.read_snapshot(NOW)
        self.assertEqual([task.id for task in recovered_snapshot.tasks.items], [stable_id])
        self.assertTrue(recovered_snapshot.issue_coverage.exact_eligibility)
        recovered_detail = self.store.read_task_detail(stable_id, NOW)
        assert recovered_detail is not None
        assert recovered_detail.issue is not None
        self.assertEqual(recovered_detail.description, "Recovered body.")
        self.assertFalse(recovered_detail.stale)
        self.assertTrue(recovered_detail.issue.assignees_known)

    def test_last_good_issue_projection_survives_attempt_and_failed_read(self) -> None:
        active = issue_fact("last-good-active")
        todo = issue_fact("last-good-todo", workflow="todo")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (active, todo))))
        task_id = self.task_id(active.external_id)
        initial_state = self.store.get_issue_repository_states(self.repository.id)[0]
        initial_snapshot = self.store.read_snapshot(NOW)
        self.assertEqual([task.id for task in initial_snapshot.tasks.items], [task_id])
        self.assertFalse(initial_snapshot.issue_coverage.stale)
        self.assertIsNotNone(self.store.read_task_detail(self.task_id(todo.external_id), NOW))

        attempt = self.cursor()
        pending_snapshot = self.store.read_snapshot(NOW)
        self.assertEqual([task.id for task in pending_snapshot.tasks.items], [task_id])
        pending_state = self.store.get_issue_repository_states(self.repository.id)[0]
        self.assertEqual(pending_state.issue_last_success_at, initial_state.issue_last_success_at)
        self.assertEqual(pending_state.workflow_last_success_at, initial_state.workflow_last_success_at)

        failed = self.batch(
            attempt,
            (),
            issues_complete=False,
            workflow_complete=False,
            eligibility_complete=False,
            issue_error_code="permission_denied",
            workflow_error_code="permission_denied",
        ).model_copy(update={"attempted_at": NOW + timedelta(minutes=1)})
        self.assertTrue(self.store.reconcile_issue_repository(failed))
        failed_snapshot = self.store.read_snapshot(NOW + timedelta(minutes=1))
        self.assertEqual([task.id for task in failed_snapshot.tasks.items], [task_id])
        self.assertFalse(failed_snapshot.issue_coverage.issues_complete)
        self.assertFalse(failed_snapshot.issue_coverage.workflow_complete)
        self.assertFalse(failed_snapshot.issue_coverage.eligibility_complete)
        self.assertTrue(failed_snapshot.issue_coverage.stale)
        failed_state = self.store.get_issue_repository_states(self.repository.id)[0]
        self.assertEqual(failed_state.issue_last_success_at, initial_state.issue_last_success_at)
        self.assertEqual(failed_state.workflow_last_success_at, initial_state.workflow_last_success_at)
        self.assertEqual(failed_state.issue_last_attempt_at, NOW + timedelta(minutes=1))
        detail = self.store.read_task_detail(task_id, NOW + timedelta(minutes=1))
        assert detail is not None
        self.assertTrue(detail.stale)
        self.assertEqual(detail.description, active.description)
        self.assertIsNotNone(self.store.read_task_detail(self.task_id(todo.external_id), NOW))

    def test_old_mapping_cursor_is_rejected_after_workflow_configuration_changes(self) -> None:
        fact = issue_fact("mapping-change-race")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (fact,))))
        stale_cursor = self.cursor()
        mappings = [
            IssueWorkflowMapping(external_value="backlog", task_status=TaskStatus.BACKLOG),
            IssueWorkflowMapping(external_value="todo", task_status=TaskStatus.TODO),
            IssueWorkflowMapping(external_value="active", task_status=TaskStatus.IN_PROGRESS),
            IssueWorkflowMapping(external_value="done", task_status=TaskStatus.DONE),
        ]
        self.store.configure_issue_repository(
            self.repository.model_copy(update={"workflow_external_id": "board-8"}),
            mappings,
            expected_revision=self.repository.configuration_revision,
        )

        stale_fact = issue_fact("mapping-change-race", description="Stale overwrite.")
        self.assertFalse(
            self.store.reconcile_issue_repository(self.batch(stale_cursor, (stale_fact,)))
        )
        detail = self.store.read_task_detail(self.task_id(fact.external_id), NOW)
        assert detail is not None
        self.assertEqual(detail.description, fact.description)
        self.assertTrue(detail.stale)


    def test_older_reconciliation_cannot_overwrite_newer_commit(self) -> None:
        initial = issue_fact("same-policy-attempt", description="Last good body.")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (initial,))))
        stale_cursor = self.cursor()
        latest_cursor = self.cursor()
        self.assertTrue(
            self.store.reconcile_issue_repository(self.batch(latest_cursor, (initial,)))
        )

        stale = issue_fact("same-policy-attempt", description="Stale response body.")
        self.assertFalse(self.store.reconcile_issue_repository(self.batch(stale_cursor, (stale,))))
        detail = self.store.read_task_detail(self.task_id(initial.external_id), NOW)
        assert detail is not None
        self.assertEqual(detail.description, "Last good body.")
        self.assertFalse(detail.stale)

    def test_older_cross_connection_reconciliation_cannot_overwrite_newer_commit(self) -> None:
        self.connect("connection-b", "account-b", "principal-b")
        self.store.set_issue_repository_selection(
            "connection-b", self.repository.id, enabled=True
        )
        initial = issue_fact("cross-connection-attempt", description="Initial body.")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (initial,))))
        self.assertTrue(
            self.store.reconcile_issue_repository(
                self.batch(self.cursor("connection-b"), (initial,))
            )
        )

        stale_cursor = self.cursor("connection-b")
        latest_cursor = self.cursor()
        latest = issue_fact("cross-connection-attempt", description="Committed body.")
        self.assertTrue(
            self.store.reconcile_issue_repository(self.batch(latest_cursor, (latest,)))
        )

        stale = issue_fact("cross-connection-attempt", description="Stale response body.")
        self.assertFalse(
            self.store.reconcile_issue_repository(self.batch(stale_cursor, (stale,)))
        )
        task_id = self.task_id(latest.external_id)
        detail = self.store.read_task_detail(task_id, NOW)
        assert detail is not None
        self.assertEqual(detail.description, "Committed body.")
        self.assertFalse(detail.stale)
        self.assertEqual([task.id for task in self.store.read_snapshot(NOW).tasks.items], [task_id])

    def test_stale_generation_cannot_restore_terminal_issue_and_reopen_keeps_identity(self) -> None:
        active = issue_fact("transition-issue", workflow="active")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (active,))))
        stable_id = self.task_id(active.external_id)

        stale_cursor = self.cursor()
        terminal_cursor = self.cursor()
        terminal = issue_fact("transition-issue", workflow="done", description="Terminal body.")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(terminal_cursor, (terminal,))))
        self.assertFalse(self.store.reconcile_issue_repository(self.batch(stale_cursor, (active,))))
        self.assertIsNone(self.store.read_task_detail(stable_id, NOW))

        reopened = issue_fact("transition-issue", workflow="active", description="Reopened body.")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (reopened,))))
        detail = self.store.read_task_detail(stable_id, NOW)
        assert detail is not None
        self.assertEqual(detail.task.id, stable_id)
        self.assertEqual(detail.description, "Reopened body.")

        closed = issue_fact("transition-issue", source_state="closed")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (closed,))))
        self.assertIsNone(self.store.read_task_detail(stable_id, NOW))

    def test_incomplete_reads_preserve_cache_and_complete_union_purges_last_observer(self) -> None:
        self.connect("connection-b", "account-b", "principal-b")
        self.store.set_issue_repository_selection("connection-b", self.repository.id, enabled=True)
        fact = issue_fact("shared-coverage")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (fact,))))
        self.assertTrue(
            self.store.reconcile_issue_repository(
                self.batch(self.cursor("connection-b"), (fact,))
            )
        )
        task_id = self.task_id(fact.external_id)

        incomplete = self.batch(
            self.cursor(),
            (),
            issues_complete=False,
            workflow_complete=False,
            eligibility_complete=False,
            issue_error_code="permission_denied",
            workflow_error_code="permission_denied",
        )
        self.assertTrue(self.store.reconcile_issue_repository(incomplete))
        snapshot = self.store.read_snapshot(NOW)
        self.assertEqual([task.id for task in snapshot.tasks.items], [task_id])
        self.assertTrue(snapshot.issue_coverage.stale)
        detail = self.store.read_task_detail(task_id, NOW)
        assert detail is not None
        self.assertTrue(any(state.stale for state in detail.source_states))
        self.assertFalse(detail.stale)

        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), ())))
        self.assertIsNotNone(self.store.read_task_detail(task_id, NOW))
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor("connection-b"), ())))
        self.assertIsNone(self.store.read_task_detail(task_id, NOW))

    def test_deselecting_repository_preserves_shared_issue_until_last_observer(self) -> None:
        self.connect("connection-b", "account-b", "principal-b")
        self.store.set_issue_repository_selection("connection-b", self.repository.id, enabled=True)
        fact = issue_fact("deselected-shared")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (fact,))))
        self.assertTrue(
            self.store.reconcile_issue_repository(
                self.batch(self.cursor("connection-b"), (fact,))
            )
        )
        task_id = self.task_id(fact.external_id)

        self.store.set_issue_repository_selection("connection-a", self.repository.id, enabled=False)
        detail = self.store.read_task_detail(task_id, NOW)
        assert detail is not None
        self.assertEqual([state.connection_id for state in detail.source_states], ["connection-b"])

        self.store.set_issue_repository_selection("connection-b", self.repository.id, enabled=False)
        self.assertIsNone(self.store.read_task_detail(task_id, NOW))

    def test_old_selection_cursor_is_rejected_but_alternative_coverage_survives(self) -> None:
        self.connect("connection-b", "account-b", "principal-b")
        self.store.set_issue_repository_selection("connection-b", self.repository.id, enabled=True)
        fact = issue_fact("selection-change-race")
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (fact,))))
        self.assertTrue(
            self.store.reconcile_issue_repository(
                self.batch(self.cursor("connection-b"), (fact,))
            )
        )
        task_id = self.task_id(fact.external_id)
        stale_cursor = self.cursor("connection-a")

        self.store.set_issue_repository_selection("connection-a", self.repository.id, enabled=False)
        self.assertFalse(self.store.reconcile_issue_repository(self.batch(stale_cursor, (fact,))))
        detail = self.store.read_task_detail(task_id, NOW)
        assert detail is not None
        self.assertEqual([state.connection_id for state in detail.source_states], ["connection-b"])
        self.assertEqual([task.id for task in self.store.read_snapshot(NOW).tasks.items], [task_id])

        self.store.set_issue_repository_selection("connection-b", self.repository.id, enabled=False)
        self.assertIsNone(self.store.read_task_detail(task_id, NOW))

    def test_disconnect_recalculates_identity_union_and_removes_local_reference(self) -> None:
        self.connect("connection-b", "account-b", "principal-b")
        self.store.set_issue_repository_selection("connection-b", self.repository.id, enabled=True)
        assigned_to_b = issue_fact(
            "assigned-to-disconnected-principal",
            assignees=(IssueAssignee(external_id="principal-b"),),
        )
        self.assertTrue(
            self.store.reconcile_issue_repository(self.batch(self.cursor(), (assigned_to_b,)))
        )
        self.assertTrue(
            self.store.reconcile_issue_repository(
                self.batch(self.cursor("connection-b"), (assigned_to_b,))
            )
        )

        stale_cursor = self.cursor("connection-b")
        self.disconnect("connection-b")
        connection = self.store.get_issue_connection("connection-b")
        assert connection is not None
        self.assertIsNone(connection.credential_ref)
        self.assertFalse(
            self.store.reconcile_issue_repository(
                self.batch(stale_cursor, (assigned_to_b,))
            )
        )
        self.assertIsNone(
            self.store.read_task_detail(self.task_id(assigned_to_b.external_id), NOW)
        )

    def test_verified_reassignment_outside_connected_identity_union_purges_body(self) -> None:
        fact = issue_fact(
            "reassigned",
            assignees=(IssueAssignee(external_id="principal-a"),),
        )
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (fact,))))
        reassigned = issue_fact(
            "reassigned",
            description="No longer eligible.",
            assignees=(IssueAssignee(external_id="outsider"),),
        )
        self.assertTrue(self.store.reconcile_issue_repository(self.batch(self.cursor(), (reassigned,))))
        self.assertIsNone(self.store.read_task_detail(self.task_id(fact.external_id), NOW))

    def test_provider_links_are_bound_to_verified_instance_repository_and_issue_number(self) -> None:
        safe = "https://gitlab.example.test/group/repo/-/issues/12"
        self.assertTrue(
            issue_link_is_safe(
                safe,
                provider="gitlab",
                web_root=self.instance.web_root,
                repository_web_path="group/repo",
                number="12",
            )
        )
        for unsafe in (
            "https://attacker.example/group/repo/-/issues/12",
            "https://gitlab.example.test/group/other/-/issues/12",
            "https://gitlab.example.test/group/repo/-/issues/13",
            "https://gitlab.example.test/group/repo/-/issues/12?redirect=https://attacker.example",
            "https://gitlab.example.test/group/%2e%2e/repo/-/issues/12",
        ):
            self.assertFalse(
                issue_link_is_safe(
                    unsafe,
                    provider="gitlab",
                    web_root=self.instance.web_root,
                    repository_web_path="group/repo",
                    number="12",
                ),
                unsafe,
            )

    def test_provider_specific_freshness_keeps_tasknotes_at_sixty_seconds(self) -> None:
        tasknotes = SourceState(
            connection_id="tasknotes:fixture",
            account_id="fixture",
            capability="tasks",
            scope="vault",
            phase=SourcePhase.READY,
            last_attempt_at=NOW,
            last_success_at=NOW,
        )
        self.assertEqual(TASK_FRESHNESS_SECONDS, 60)
        self.assertFalse(_task_state_freshness(tasknotes, NOW + timedelta(seconds=59)).stale)
        self.assertTrue(_task_state_freshness(tasknotes, NOW + timedelta(seconds=60)).stale)
        self.assertEqual(ISSUE_FRESHNESS_SECONDS, 300)
        self.assertFalse(_task_state_freshness(tasknotes, NOW + timedelta(seconds=299), "gitlab").stale)
        self.assertTrue(_task_state_freshness(tasknotes, NOW + timedelta(seconds=300), "gitlab").stale)


class ProviderReadBudgetTests(unittest.TestCase):
    def test_one_principal_budget_caps_concurrent_requests_across_clients(self) -> None:
        budget = ProviderReadBudget.bounded()

        def claim() -> bool:
            try:
                budget.claim()
                return True
            except ProviderAPIError:
                return False

        with ThreadPoolExecutor(max_workers=16) as pool:
            accepted = list(pool.map(lambda _: claim(), range(2500)))

        self.assertEqual(sum(accepted), 2000)
        self.assertEqual(budget.request_count, 2000)

    def test_graphql_cost_and_reset_pause_only_graphql_reads(self) -> None:
        budget = ProviderReadBudget.bounded()
        reset_at = datetime.now(UTC) + timedelta(seconds=60)
        budget.record_graphql_usage(120, 0, reset_at)

        with self.assertRaises(ProviderAPIError) as limited:
            budget.claim(quota_scope="github_graphql")
        self.assertEqual(limited.exception.code, "rate_limited")
        self.assertEqual(limited.exception.retry_after_at, reset_at)
        budget.claim(quota_scope="provider")

        cost_limited = ProviderReadBudget.bounded()
        cost_limited.record_graphql_usage(4500, 100, reset_at)
        with self.assertRaises(ProviderAPIError) as exhausted:
            cost_limited.claim(quota_scope="github_graphql")
        self.assertEqual(exhausted.exception.code, "provider_read_budget_exhausted")



class ProviderHTTPRateLimitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.instance = ProviderInstance(
            id="synthetic-gitlab-rate-limit",
            provider="gitlab",
            base_url="https://gitlab.example.test",
            api_root="https://gitlab.example.test/api/v4",
            web_root="https://gitlab.example.test",
            created_at=NOW,
        )

    def test_invalid_provider_request_is_distinct_from_outage_and_access_denial(self) -> None:
        http = ReadOnlyProviderHTTP(
            self.instance, "synthetic-token", token_header="PRIVATE-TOKEN"
        )
        self.addCleanup(http.close)
        for status_code, expected_error in (
            (400, "provider_request_invalid"),
            (503, "provider_unavailable"),
            (403, "permission_denied"),
            (404, "permission_denied"),
        ):
            with self.subTest(status_code=status_code):
                response = Mock()
                response.status_code = status_code
                response.headers = {}
                with patch.object(http._session, "request", return_value=response):
                    with self.assertRaises(ProviderAPIError) as raised:
                        http.get_json("projects/42/issues")

                self.assertEqual(raised.exception.code, expected_error)

    def test_gitlab_reset_headers_mark_403_and_success_responses_rate_limited(self) -> None:
        retry_at = (datetime.now(UTC) + timedelta(seconds=120)).replace(microsecond=0)
        reset_epoch = str(int(retry_at.timestamp()))
        http = ReadOnlyProviderHTTP(
            self.instance, "synthetic-token", token_header="PRIVATE-TOKEN"
        )
        denied = Mock()
        denied.status_code = 403
        denied.headers = {
            "RateLimit-Remaining": "0",
            "RateLimit-Reset": reset_epoch,
        }
        denied.close = Mock()
        try:
            with patch.object(http._session, "request", return_value=denied):
                with self.assertRaises(ProviderAPIError) as raised:
                    http.get_json("user")
            self.assertEqual(raised.exception.code, "rate_limited")
            self.assertEqual(raised.exception.retry_after_at, retry_at)

            successful = Mock()
            successful.status_code = 200
            successful.headers = {
                "RateLimit-Remaining": "0",
                "RateLimit-Reset": reset_epoch,
            }
            successful.links = {}
            successful.iter_content.return_value = [b"{}"]
            successful.close = Mock()
            with patch.object(http._session, "request", return_value=successful):
                page = http.get_json("user")
            self.assertEqual(page.data, {})
            self.assertEqual(page.retry_after_at, retry_at)
        finally:
            http.close()

    def test_transport_rejects_cross_host_paths_mutations_redirects_and_proxies(self) -> None:
        http = ReadOnlyProviderHTTP(
            self.instance, "synthetic-token", token_header="PRIVATE-TOKEN"
        )
        try:
            with patch.object(http._session, "request") as request:
                with self.assertRaises(ProviderAPIError) as cross_host:
                    http.get_json("https://attacker.example/api/v4/user")
                self.assertEqual(cross_host.exception.code, "pagination_host_rejected")

                with self.assertRaises(ProviderAPIError) as traversal:
                    http.get_json("https://gitlab.example.test/api/v4/%2e%2e/admin")
                self.assertEqual(traversal.exception.code, "provider_path_rejected")

                for path in (
                    "https://gitlab.example.test/api/graphql",
                    "https://gitlab.example.test/api/graphql/other",
                    "https://gitlab.example.test/api/v4/%2e%2e/graphql",
                ):
                    with self.subTest(path=path):
                        with self.assertRaises(ProviderAPIError) as outside_rest:
                            http.get_json(path)
                        self.assertEqual(outside_rest.exception.code, "provider_path_rejected")

                with self.assertRaises(ProviderAPIError) as mutation:
                    http.post_query("mutation { deleteIssue }", {})
                self.assertEqual(mutation.exception.code, "provider_operation_rejected")
                request.assert_not_called()

            redirect = Mock()
            redirect.status_code = 302
            redirect.close = Mock()
            with patch.object(http._session, "request", return_value=redirect):
                with self.assertRaises(ProviderAPIError) as rejected:
                    http.get_json("user")
            self.assertEqual(rejected.exception.code, "redirect_rejected")

            adapter = http._session.get_adapter("https://")
            with self.assertRaises(ProviderAPIError) as proxy:
                adapter.get_connection(
                    "https://gitlab.example.test/api/v4/user",
                    proxies={"https": "http://127.0.0.1:8080"},
                )
            self.assertEqual(proxy.exception.code, "proxy_policy_blocked")
        finally:
            http.close()


if __name__ == "__main__":
    unittest.main()
