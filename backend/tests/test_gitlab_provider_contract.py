from __future__ import annotations

import json
import unittest
from datetime import UTC, date, datetime
from typing import Any
from unittest.mock import patch

import requests

from app.domain.issues import IssueAssignee, IssueRepository, ProviderInstance
from app.integrations.issues.gitlab import GitLabClient
from app.integrations.issues.http import ProviderAPIError, ProviderPage
from app.integrations.issues.types import WorkflowOption, WorkflowValue


NOW = datetime(2026, 11, 10, 10, tzinfo=UTC)
NEXT_ISSUES_PAGE = "https://gitlab.example.test/api/v4/projects/42/issues?page=2"
OMIT_ASSIGNEES = object()


class ScriptedGitLabHTTP:
    """Synthetic responses at the provider transport boundary; never performs I/O."""

    def __init__(
        self,
        *,
        get_pages: dict[str, list[ProviderPage | ProviderAPIError]] | None = None,
        query_pages: list[dict[str, Any] | ProviderAPIError] | None = None,
    ) -> None:
        self.get_pages = {path: list(pages) for path, pages in (get_pages or {}).items()}
        self.query_pages = list(query_pages or [])
        self.get_calls: list[tuple[str, dict[str, Any] | None]] = []
        self.query_calls: list[tuple[str, dict[str, Any]]] = []
        self.last_retry_after_at: datetime | None = None

    def get_json(
        self, path: str, *, params: dict[str, Any] | None = None
    ) -> ProviderPage:
        self.get_calls.append((path, dict(params) if params is not None else None))
        pages = self.get_pages.get(path)
        if not pages:
            raise AssertionError(f"No synthetic GitLab response configured for {path}")
        result = pages.pop(0)
        if isinstance(result, ProviderAPIError):
            self.last_retry_after_at = result.retry_after_at
            raise result
        self.last_retry_after_at = result.retry_after_at
        return result

    def post_query(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        self.query_calls.append((query, dict(variables)))
        if not self.query_pages:
            raise AssertionError("No synthetic GitLab GraphQL response configured")
        result = self.query_pages.pop(0)
        if isinstance(result, ProviderAPIError):
            self.last_retry_after_at = result.retry_after_at
            raise result
        self.last_retry_after_at = None
        return result

    def close(self) -> None:
        pass


def page(
    data: Any,
    *,
    next_url: str | None = None,
    retry_after_at: datetime | None = None,
) -> ProviderPage:
    return ProviderPage(data=data, next_url=next_url, retry_after_at=retry_after_at)


def raw_issue(
    external_id: int,
    iid: int,
    *,
    title: str | None = None,
    description: str | None = "Synthetic issue body.",
    state: str = "opened",
    due_date: str | None = "2026-12-03",
    assignees: object = (),
    issue_type: str = "issue",
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": external_id,
        "iid": iid,
        "issue_type": issue_type,
        "state": state,
        "title": title or f"Issue {iid}",
        "description": description,
        "web_url": f"https://gitlab.example.test/group/selected/-/issues/{iid}",
        "due_date": due_date,
        "created_at": "2026-11-09T14:30:00+02:00",
        "updated_at": "2026-11-09T12:45:00Z",
        "labels": ["customer-visible", "", 7],
    }
    if assignees is not OMIT_ASSIGNEES:
        row["assignees"] = list(assignees) if isinstance(assignees, tuple) else assignees
    return row


def raw_assignee(external_id: int, username: str, name: str) -> dict[str, Any]:
    return {"id": external_id, "username": username, "name": name}


class GitLabProviderContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.instance = ProviderInstance(
            id="synthetic-gitlab-instance",
            provider="gitlab",
            base_url="https://gitlab.example.test",
            api_root="https://gitlab.example.test/api/v4",
            web_root="https://gitlab.example.test",
            created_at=NOW,
        )

    def make_client(self, transport: ScriptedGitLabHTTP) -> GitLabClient:
        # Replace only the external HTTP boundary; GitLabClient and normalization stay real.
        with patch(
            "app.integrations.issues.gitlab.ReadOnlyProviderHTTP",
            return_value=transport,
        ):
            return GitLabClient(self.instance, "synthetic-fixture-token")

    def repository(
        self,
        *,
        workflow_kind: str | None = None,
        workflow_external_id: str | None = None,
    ) -> IssueRepository:
        return IssueRepository(
            id="selected-repository",
            instance_id=self.instance.id,
            external_id="42",
            name="Selected",
            path="group/selected",
            web_path="group/selected",
            workflow_kind=workflow_kind,
            workflow_external_id=workflow_external_id,
        )

    def test_native_workflow_discovery_uses_graphql_outside_the_rest_api_root(self) -> None:
        for base_url in (
            "https://gitlab.com",
            "https://gitlab.example.test/gitlab",
            "https://gitlab.example.test:8443/tools/gitlab",
        ):
            with self.subTest(base_url=base_url):
                instance = ProviderInstance(
                    id=self.instance.id,
                    provider="gitlab",
                    base_url=base_url,
                    api_root=f"{base_url}/api/v4",
                    web_root=base_url,
                    created_at=NOW,
                )
                client = GitLabClient(instance, "synthetic-fixture-token")
                self.addCleanup(client.close)

                def respond(method: str, url: str, **kwargs: Any) -> requests.Response:
                    status_code = 200
                    if method == "GET" and url == f"{base_url}/api/v4/projects/42":
                        payload: Any = {"id": 42, "namespace": {"kind": "user"}}
                    elif method == "GET" and url == f"{base_url}/api/v4/projects/42/boards":
                        payload = []
                    elif method == "POST" and url == f"{base_url}/api/graphql":
                        payload = {
                            "data": {
                                "project": {
                                    "workItems": {
                                        "nodes": [{
                                            "iid": "11",
                                            "widgets": [{
                                                "status": {
                                                    "id": "gid://gitlab/WorkItems::Statuses::SystemDefined/2",
                                                    "name": "In progress",
                                                    "category": "in_progress",
                                                }
                                            }],
                                        }],
                                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                                    }
                                }
                            }
                        }
                    else:
                        status_code = 404
                        payload = {"message": "404 Not Found"}
                    response = requests.Response()
                    response.status_code = status_code
                    response._content = json.dumps(payload).encode()
                    response._content_consumed = True
                    return response

                with patch.object(client.http._session, "request", side_effect=respond):
                    discovery = client.discover_workflows(self.repository())

                self.assertEqual(discovery.diagnostics, ())
                self.assertEqual(
                    [(workflow.kind, workflow.values) for workflow in discovery.workflows],
                    [(
                        "gitlab_native",
                        (WorkflowValue(
                            "gid://gitlab/WorkItems::Statuses::SystemDefined/2", "In progress"
                        ),),
                    )],
                )

    def test_issue_acquisition_succeeds_with_provider_supported_ordering(self) -> None:
        client = GitLabClient(self.instance, "synthetic-fixture-token")
        self.addCleanup(client.close)
        supported_orderings = {
            "created_at", "due_date", "label_priority", "milestone_due", "popularity",
            "priority", "relative_position", "updated_at", "weight",
        }

        def respond(method: str, url: str, **kwargs: Any) -> requests.Response:
            self.assertEqual(method, "GET")
            self.assertEqual(url, f"{self.instance.api_root}/projects/42/issues")
            params = kwargs.get("params") or {}
            response = requests.Response()
            if params.get("order_by", "created_at") not in supported_orderings:
                response.status_code = 400
                payload: Any = {"error": "order_by does not have a valid value"}
            else:
                response.status_code = 200
                payload = [raw_issue(5101, 11, description="Selected issue body.", assignees=[])]
            response._content = json.dumps(payload).encode()
            response._content_consumed = True
            return response

        with patch.object(client.http._session, "request", side_effect=respond):
            result = client.read_repository(self.repository())

        self.assertTrue(result.issues_complete)
        self.assertTrue(result.eligibility_complete)
        self.assertIsNone(result.issue_error_code)
        self.assertEqual(
            [(fact.external_id, fact.description) for fact in result.facts],
            [("5101", "Selected issue body.")],
        )
        self.assertEqual(result.workflow_error_code, "workflow_unconfigured")

    def test_selected_project_pages_preserve_issue_identity_content_dates_and_assignees(self) -> None:
        body = "First paragraph.\n\nSecond paragraph with *raw Markdown*."
        rows_first = [
            raw_issue(
                5101,
                11,
                description=body,
                due_date="2026-12-03",
                assignees=[raw_assignee(7, "me", "Me Example")],
            ),
            raw_issue(5102, 12, assignees=[]),
            raw_issue(
                5103,
                13,
                assignees=[
                    raw_assignee(7, "me", "Me Example"),
                    raw_assignee(8, "colleague", "Colleague Example"),
                ],
            ),
        ]
        rows_second = [
            raw_issue(5201, 14, assignees=[raw_assignee(9, "other", "Other Person")]),
            raw_issue(5202, 15, assignees=OMIT_ASSIGNEES),
            raw_issue(5203, 16, state="closed", due_date=None, assignees=[]),
        ]
        transport = ScriptedGitLabHTTP(
            get_pages={
                "projects/42/issues": [page(rows_first, next_url=NEXT_ISSUES_PAGE)],
                NEXT_ISSUES_PAGE: [page(rows_second)],
            }
        )

        result = self.make_client(transport).read_repository(self.repository())

        facts = {fact.external_id: fact for fact in result.facts}
        self.assertTrue(result.issues_complete)
        self.assertEqual(set(facts), {"5101", "5102", "5103", "5201", "5202", "5203"})
        self.assertEqual(facts["5101"].number, "11")
        self.assertEqual(facts["5101"].description, body)
        self.assertEqual(facts["5101"].deadline, date(2026, 12, 3))
        self.assertEqual(
            facts["5101"].source_created_at,
            datetime(2026, 11, 9, 12, 30, tzinfo=UTC),
        )
        self.assertEqual(facts["5101"].source_state, "open")
        self.assertEqual(
            facts["5101"].assignees,
            (IssueAssignee(external_id="7", login="me", display_name="Me Example"),),
        )
        self.assertEqual(facts["5102"].assignees, ())
        self.assertEqual(
            facts["5103"].assignees,
            (
                IssueAssignee(external_id="7", login="me", display_name="Me Example"),
                IssueAssignee(external_id="8", login="colleague", display_name="Colleague Example"),
            ),
        )
        self.assertEqual(tuple(item.external_id for item in facts["5201"].assignees or ()), ("9",))
        self.assertIsNone(facts["5202"].assignees)
        self.assertEqual(facts["5203"].source_state, "closed")
        self.assertIsNone(facts["5203"].deadline)
        self.assertFalse(result.eligibility_complete)
        self.assertEqual(transport.get_calls[0][0], "projects/42/issues")
        self.assertEqual(transport.get_calls[1], (NEXT_ISSUES_PAGE, None))

    def test_missing_workflow_keeps_issues_unconfigured_and_unobserved(self) -> None:
        transport = ScriptedGitLabHTTP(
            get_pages={"projects/42/issues": [page([raw_issue(6101, 21, assignees=[])])]}
        )

        result = self.make_client(transport).read_repository(self.repository())

        self.assertTrue(result.issues_complete)
        self.assertFalse(result.workflow_complete)
        self.assertEqual(result.workflow_error_code, "workflow_unconfigured")
        self.assertEqual(len(result.facts), 1)
        self.assertIsNone(result.facts[0].workflow_value)
        self.assertFalse(result.facts[0].workflow_observed)

    def test_workflow_discovery_keeps_project_and_group_board_scopes_and_label_values(self) -> None:
        transport = ScriptedGitLabHTTP(
            get_pages={
                "projects/42": [
                    page({"id": 42, "namespace": {"kind": "group", "id": 6}})
                ],
                "projects/42/boards": [
                    page([{"id": 7, "name": "Project board", "project": {"id": 42}}])
                ],
                "projects/42/boards/7/lists": [
                    page([{"id": 701, "label": {"name": "In Progress"}}])
                ],
                "groups/6/boards": [
                    page([{"id": 8, "name": "Group board", "group": {"id": 6}}])
                ],
                "groups/6/boards/8/lists": [
                    page([{"id": 801, "label": {"name": "Ready"}}])
                ],
            },
            query_pages=[
                {
                    "project": {
                        "workItems": {
                            "nodes": [],
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                        }
                    }
                }
            ],
        )

        result = self.make_client(transport).discover_workflows(self.repository())

        workflows = {(workflow.scope, workflow.external_id): workflow for workflow in result.workflows}
        project = workflows[("project:42", "project:7")]
        group = workflows[("group:6", "group:8")]
        self.assertEqual(project.kind, "gitlab_board")
        self.assertEqual(project.values, (WorkflowValue("701", "In Progress"),))
        self.assertEqual(group.values, (WorkflowValue("801", "Ready"),))

    def test_selected_group_board_uses_documented_lists_and_surfaces_ambiguity(self) -> None:
        selected_issues = [
            raw_issue(7101, 31, assignees=[]),
            raw_issue(7102, 32, assignees=[]),
            raw_issue(7103, 33, assignees=[]),
        ]
        selected_issues[0]["labels"] = ["In Progress", "Backlog"]
        selected_issues[1]["labels"] = ["In Progress"]
        selected_issues[2]["labels"] = []
        transport = ScriptedGitLabHTTP(
            get_pages={
                "projects/42": [
                    page({"id": 42, "namespace": {"kind": "group", "id": 6}})
                ],
                "projects/42/issues": [page(selected_issues)],
                "groups/6/boards/9": [
                    page(
                        {
                            "id": 9,
                            "group": {"id": 6},
                            "assignee": None,
                            "milestone": None,
                            "labels": [],
                            "weight": None,
                        }
                    )
                ],
                "groups/6/boards/9/lists": [
                    page(
                        [
                            {"id": 91, "label": {"name": "In Progress"}},
                            {"id": 92, "label": {"name": "Backlog"}},
                        ]
                    )
                ],
            }
        )

        result = self.make_client(transport).read_repository(
            self.repository(workflow_kind="gitlab_board", workflow_external_id="group:6:9")
        )

        facts = {fact.external_id: fact for fact in result.facts}
        self.assertFalse(result.workflow_complete)
        self.assertEqual(result.workflow_error_code, "workflow_ambiguous")
        self.assertEqual(facts["7102"].workflow_value, "91")
        self.assertTrue(facts["7101"].workflow_observed)
        self.assertIsNone(facts["7101"].workflow_value)
        self.assertTrue(facts["7103"].workflow_observed)
        self.assertIsNone(facts["7103"].workflow_value)
        self.assertEqual(
            [path for path, _ in transport.get_calls if "/boards/" in path],
            ["groups/6/boards/9", "groups/6/boards/9/lists"],
        )

    def test_board_filters_apply_assignee_milestone_labels_and_weight(self) -> None:
        selected_issues = [
            raw_issue(7201, 41, assignees=[raw_assignee(7, "me", "Me")]),
            raw_issue(7202, 42, assignees=[raw_assignee(8, "other", "Other")]),
        ]
        for issue in selected_issues:
            issue["labels"] = ["board-scope", "Doing"]
            issue["milestone"] = {"id": 18}
            issue["weight"] = 2
        transport = ScriptedGitLabHTTP(
            get_pages={
                "projects/42": [
                    page({"id": 42, "namespace": {"kind": "group", "id": 6}})
                ],
                "projects/42/issues": [page(selected_issues)],
                "projects/42/boards/7": [
                    page(
                        {
                            "id": 7,
                            "project": {"id": 42},
                            "assignee": {"id": 7},
                            "milestone": {"id": 18},
                            "labels": [{"id": 501, "name": "board-scope"}],
                            "weight": 2,
                        }
                    )
                ],
                "projects/42/boards/7/lists": [
                    page([{"id": 701, "label": {"name": "Doing"}}])
                ],
            }
        )

        result = self.make_client(transport).read_repository(
            self.repository(workflow_kind="gitlab_board", workflow_external_id="project:42:7")
        )

        facts = {fact.external_id: fact for fact in result.facts}
        self.assertFalse(result.workflow_complete)
        self.assertEqual(result.workflow_error_code, "workflow_unmapped")
        self.assertEqual(facts["7201"].workflow_value, "701")
        self.assertTrue(facts["7202"].workflow_observed)
        self.assertIsNone(facts["7202"].workflow_value)


    def test_native_status_discovery_includes_every_graphql_page(self) -> None:
        transport = ScriptedGitLabHTTP(
            get_pages={
                "projects/42": [page({"id": 42, "namespace": {"kind": "user", "id": 5}})],
                "projects/42/boards": [page([])],
            },
            query_pages=[
                {
                    "project": {
                        "workItems": {
                            "nodes": [
                                {
                                    "iid": "31",
                                    "widgets": [
                                        {"status": {"id": "status-active", "name": "In Progress"}}
                                    ],
                                }
                            ],
                            "pageInfo": {"hasNextPage": True, "endCursor": "cursor-1"},
                        }
                    }
                },
                {
                    "project": {
                        "workItems": {
                            "nodes": [
                                {
                                    "iid": "32",
                                    "widgets": [
                                        {"status": {"id": "status-todo", "name": "To Do"}}
                                    ],
                                }
                            ],
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                        }
                    }
                },
            ],
        )

        result = self.make_client(transport).discover_workflows(self.repository())

        native = next(workflow for workflow in result.workflows if workflow.kind == "gitlab_native")
        self.assertEqual(native.scope, "selected-project")
        self.assertEqual(
            native.values,
            (
                WorkflowValue("status-active", "In Progress"),
                WorkflowValue("status-todo", "To Do"),
            ),
        )
        self.assertEqual([variables["after"] for _, variables in transport.query_calls], [None, "cursor-1"])


    def test_native_status_discovery_rejects_unverifiable_page_completion(self) -> None:
        transport = ScriptedGitLabHTTP(
            get_pages={
                "projects/42": [page({"id": 42, "namespace": {"kind": "user", "id": 5}})],
                "projects/42/boards": [page([])],
            },
            query_pages=[
                {
                    "project": {
                        "workItems": {
                            "nodes": [
                                {
                                    "iid": "31",
                                    "widgets": [
                                        {"status": {"id": "status-active", "name": "In Progress"}}
                                    ],
                                }
                            ]
                        }
                    }
                }
            ],
        )

        result = self.make_client(transport).discover_workflows(self.repository())

        self.assertFalse(any(workflow.kind == "gitlab_native" for workflow in result.workflows))
        self.assertIn("provider_response_invalid", result.diagnostics)


    def test_native_status_discovery_rejects_repeated_cursors(self) -> None:
        repeated_page = {
            "project": {
                "workItems": {
                    "nodes": [],
                    "pageInfo": {"hasNextPage": True, "endCursor": "same-cursor"},
                }
            }
        }
        transport = ScriptedGitLabHTTP(
            get_pages={
                "projects/42": [page({"id": 42, "namespace": {"kind": "user", "id": 5}})],
                "projects/42/boards": [page([])],
            },
            query_pages=[repeated_page, repeated_page],
        )

        result = self.make_client(transport).discover_workflows(self.repository())

        self.assertFalse(any(workflow.kind == "gitlab_native" for workflow in result.workflows))
        self.assertIn("provider_pagination_incomplete", result.diagnostics)

    def test_second_issue_page_permission_failure_is_incomplete(self) -> None:
        transport = ScriptedGitLabHTTP(
            get_pages={
                "projects/42/issues": [
                    page([raw_issue(8101, 41, assignees=[])], next_url=NEXT_ISSUES_PAGE)
                ],
                NEXT_ISSUES_PAGE: [ProviderAPIError("permission_denied")],
            }
        )

        result = self.make_client(transport).read_repository(self.repository())

        self.assertEqual(result.facts, ())
        self.assertFalse(result.issues_complete)
        self.assertFalse(result.workflow_complete)
        self.assertFalse(result.eligibility_complete)
        self.assertEqual(result.issue_error_code, "permission_denied")
        self.assertEqual(result.workflow_error_code, "permission_denied")

    def test_rate_limit_keeps_repository_incomplete_and_exposes_retry_time(self) -> None:
        retry_at = datetime(2026, 11, 10, 10, 5, tzinfo=UTC)
        transport = ScriptedGitLabHTTP(
            get_pages={
                "projects/42/issues": [
                    ProviderAPIError("rate_limited", retry_after_at=retry_at)
                ]
            }
        )

        result = self.make_client(transport).read_repository(self.repository())

        self.assertFalse(result.issues_complete)
        self.assertFalse(result.workflow_complete)
        self.assertEqual(result.issue_error_code, "rate_limited")
        self.assertEqual(result.retry_after_at, retry_at)

    def test_partial_workflow_failure_preserves_issue_facts_without_observed_status(self) -> None:
        retry_at = datetime(2026, 11, 10, 10, 6, tzinfo=UTC)
        transport = ScriptedGitLabHTTP(
            get_pages={"projects/42/issues": [page([raw_issue(9101, 51, assignees=[])])]},
            query_pages=[ProviderAPIError("provider_partial", retry_after_at=retry_at)],
        )

        result = self.make_client(transport).read_repository(
            self.repository(workflow_kind="gitlab_native", workflow_external_id="native-status")
        )

        self.assertTrue(result.issues_complete)
        self.assertFalse(result.workflow_complete)
        self.assertTrue(result.eligibility_complete)
        self.assertEqual(result.workflow_error_code, "provider_partial")
        self.assertEqual(result.retry_after_at, retry_at)
        self.assertEqual(len(result.facts), 1)
        self.assertFalse(result.facts[0].workflow_observed)
        self.assertIsNone(result.facts[0].workflow_value)

    def test_invalid_board_project_metadata_preserves_unmapped_issue_facts(self) -> None:
        transport = ScriptedGitLabHTTP(
            get_pages={
                "projects/42/issues": [page([raw_issue(9301, 53, assignees=[])])],
                "projects/42": [page(None)],
            }
        )

        result = self.make_client(transport).read_repository(
            self.repository(
                workflow_kind="gitlab_board",
                workflow_external_id="project:42:7",
            )
        )

        self.assertTrue(result.issues_complete)
        self.assertFalse(result.workflow_complete)
        self.assertEqual(result.workflow_error_code, "provider_response_invalid")
        self.assertEqual([fact.external_id for fact in result.facts], ["9301"])
        self.assertFalse(result.facts[0].workflow_observed)
        self.assertIsNone(result.facts[0].workflow_value)


    def test_native_status_absence_and_conflict_are_not_reported_complete(self) -> None:
        cases = (
            ([], "workflow_unmapped"),
            (
                [
                    {"status": {"id": "status-active"}},
                    {"status": {"id": "status-done"}},
                ],
                "workflow_ambiguous",
            ),
        )
        for widgets, expected_error in cases:
            with self.subTest(expected_error=expected_error):
                transport = ScriptedGitLabHTTP(
                    get_pages={
                        "projects/42/issues": [page([raw_issue(9201, 52, assignees=[])])]
                    },
                    query_pages=[
                        {
                            "project": {
                                "workItems": {
                                    "nodes": [{"iid": "52", "widgets": widgets}]
                                }
                            }
                        }
                    ],
                )

                result = self.make_client(transport).read_repository(
                    self.repository(
                        workflow_kind="gitlab_native",
                        workflow_external_id="native-status",
                    )
                )

                self.assertTrue(result.issues_complete)
                self.assertFalse(result.workflow_complete)
                self.assertEqual(result.workflow_error_code, expected_error)
                self.assertFalse(result.facts[0].workflow_observed)
                self.assertIsNone(result.facts[0].workflow_value)

    def test_non_issue_work_item_kind_is_not_imported_as_an_issue(self) -> None:
        transport = ScriptedGitLabHTTP(
            get_pages={
                "projects/42/issues": [
                    page([raw_issue(10101, 61, issue_type="incident", assignees=[])])
                ]
            }
        )

        result = self.make_client(transport).read_repository(self.repository())

        self.assertEqual(result.facts, ())
        self.assertFalse(result.issues_complete)
        self.assertEqual(result.issue_error_code, "provider_response_invalid")

    def test_malformed_and_bot_personal_identities_are_rejected(self) -> None:
        cases = (
            (None, "provider_response_invalid"),
            ({"id": True, "username": "person", "name": "Person"}, "principal_unverified"),
            ({"id": 0, "username": "person", "name": "Person"}, "principal_unverified"),
            ({"id": 7, "username": "  ", "name": "Person"}, "principal_unverified"),
            ({"id": 7, "username": "automation", "name": "Automation", "bot": True}, "principal_unverified"),
            ({"id": 8, "username": "automation", "name": "Automation", "is_bot": True}, "principal_unverified"),
        )
        for payload, expected_code in cases:
            with self.subTest(payload=payload):
                transport = ScriptedGitLabHTTP(get_pages={"user": [page(payload)]})
                client = self.make_client(transport)

                with self.assertRaises(ProviderAPIError) as raised:
                    client.verify_identity()

                self.assertEqual(raised.exception.code, expected_code)


if __name__ == "__main__":
    unittest.main()
