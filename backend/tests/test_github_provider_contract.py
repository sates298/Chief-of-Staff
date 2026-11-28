from __future__ import annotations

import json
import tempfile
import unittest
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import requests
from requests.structures import CaseInsensitiveDict

from app.config import AppConfig
from app.domain.issues import IssueRepository, ProviderInstance
from app.integrations.issues.github import GitHubClient
from app.integrations.issues.http import ProviderAPIError
from app.integrations.issues.service import IssueIntegrationError, IssueIntegrationService
from app.persistence.sqlite import SQLiteStore
from app.security.key_handoff import KeyHandoff, receive_key


NOW = datetime(2026, 11, 10, 10, tzinfo=UTC)


class StubSession:
    """Replace only the provider's external HTTP transport."""

    def __init__(self, boundary: HTTPBoundary) -> None:
        self.boundary = boundary
        self.headers: dict[str, str] = {}
        self.trust_env = True
        self.verify: bool | str = True

    def mount(self, prefix: str, adapter: object) -> None:
        pass

    def request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        return self.boundary.request(self, method, url, kwargs)

    def close(self) -> None:
        pass


class HTTPBoundary:
    def __init__(
        self,
        responder: Callable[
            [str, str, dict[str, Any] | None, dict[str, Any] | None, dict[str, str]],
            requests.Response,
        ],
    ) -> None:
        self.responder = responder
        self.requests: list[dict[str, Any]] = []

    def new_session(self) -> StubSession:
        return StubSession(self)

    def request(
        self,
        session: StubSession,
        method: str,
        url: str,
        kwargs: dict[str, Any],
    ) -> requests.Response:
        params = kwargs.get("params")
        json_body = kwargs.get("json")
        request = {
            "method": method,
            "url": url,
            "params": params,
            "json": json_body,
            "headers": dict(session.headers),
        }
        self.requests.append(request)
        return self.responder(method, url, params, json_body, dict(session.headers))


def response(
    data: Any,
    *,
    status: int = 200,
    headers: dict[str, str] | None = None,
    next_url: str | None = None,
) -> requests.Response:
    result = requests.Response()
    result.status_code = status
    response_headers = CaseInsensitiveDict(headers or {})
    if next_url is not None:
        response_headers["Link"] = f'<{next_url}>; rel="next"'
    result.headers = response_headers
    result._content = json.dumps(data).encode("utf-8")
    result._content_consumed = True
    return result


def instance() -> ProviderInstance:
    return ProviderInstance(
        id="github-instance",
        provider="github",
        base_url="https://github.com",
        api_root="https://api.github.com",
        web_root="https://github.com",
        created_at=NOW,
    )


def repository(
    *,
    workflow_external_id: str | None = None,
    external_id: str = "R_repo",
) -> IssueRepository:
    return IssueRepository(
        id="repository-record",
        instance_id="github-instance",
        external_id=external_id,
        name="Roadmap",
        path="acme/roadmap",
        web_path="acme/roadmap",
        workflow_kind="github_project_v2" if workflow_external_id is not None else None,
        workflow_external_id=workflow_external_id,
    )


def raw_repository(node_id: str, path: str) -> dict[str, Any]:
    return {"node_id": node_id, "name": path.split("/")[-1], "full_name": path}


def raw_issue(
    node_id: str,
    number: int,
    *,
    title: str | None = None,
    body: str | None = "Synthetic issue body.",
    assignees: Any = (),
    include_assignees: bool = True,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "node_id": node_id,
        "number": number,
        "state": "open",
        "title": title or f"Issue {number}",
        "body": body,
        "html_url": f"https://github.com/acme/roadmap/issues/{number}",
        "created_at": "2026-11-09T10:00:00Z",
        "updated_at": "2026-11-10T09:00:00Z",
    }
    if include_assignees:
        row["assignees"] = assignees
    if extra:
        row.update(extra)
    return row


def graphql_response(data: dict[str, Any], *, errors: list[dict[str, Any]] | None = None) -> requests.Response:
    result: dict[str, Any] = {"data": data}
    if errors is not None:
        result["errors"] = errors
    return response(result)


class GitHubProviderContractTests(unittest.TestCase):
    def make_client(
        self,
        responder: Callable[
            [str, str, dict[str, Any] | None, dict[str, Any] | None, dict[str, str]],
            requests.Response,
        ],
        *,
        issues_token: str = "synthetic-issues-token",
        projects_token: str | None = None,
    ) -> tuple[GitHubClient, HTTPBoundary]:
        boundary = HTTPBoundary(responder)
        session_patch = patch(
            "app.integrations.issues.http.requests.Session",
            side_effect=boundary.new_session,
        )
        session_patch.start()
        self.addCleanup(session_patch.stop)
        client = GitHubClient(instance(), issues_token, projects_token=projects_token)
        self.addCleanup(client.close)
        return client, boundary

    @staticmethod
    def assert_api_error(test: unittest.TestCase, expected_code: str, call: Callable[[], Any]) -> None:
        with test.assertRaises(ProviderAPIError) as raised:
            call()
        test.assertEqual(raised.exception.code, expected_code)

    def test_paginated_issues_preserve_ids_bodies_assignees_and_unknown_assignment(self) -> None:
        def respond(method, url, params, json_body, headers):
            path = urlsplit(url).path
            if method == "GET" and path == "/repos/acme/roadmap":
                return response(raw_repository("R_repo", "acme/roadmap"))
            if method == "GET" and path == "/repos/acme/roadmap/issues" and not urlsplit(url).query:
                return response(
                    [
                        raw_issue(
                            "I_one",
                            1,
                            body="First body, unchanged.",
                            assignees=[
                                {"node_id": "U_me", "login": "me"},
                                {"node_id": "U_colleague", "login": "colleague"},
                            ],
                        ),
                        raw_issue(
                            "PR_2",
                            2,
                            extra={"pull_request": {"url": "https://api.github.com/repos/acme/roadmap/pulls/2"}},
                        ),
                    ],
                    next_url="https://api.github.com/repos/acme/roadmap/issues?page=2",
                )
            if method == "GET" and path == "/repos/acme/roadmap/issues" and parse_qs(urlsplit(url).query).get("page") == ["2"]:
                return response(
                    [
                        raw_issue("I_two", 3, body="Second page body.", assignees=[]),
                        raw_issue("I_unknown", 4, body="Assignment metadata absent.", include_assignees=False),
                    ]
                )
            raise AssertionError(f"Unexpected synthetic provider request: {method} {url}")

        client, _ = self.make_client(respond)
        result = client.read_repository(repository())

        self.assertTrue(result.issues_complete)
        self.assertFalse(result.workflow_complete)
        self.assertFalse(result.eligibility_complete)
        self.assertEqual(result.workflow_error_code, "workflow_unconfigured")
        self.assertEqual([fact.external_id for fact in result.facts], ["I_one", "I_two", "I_unknown"])
        self.assertEqual(result.facts[0].description, "First body, unchanged.")
        self.assertEqual(
            [(assignee.external_id, assignee.login) for assignee in result.facts[0].assignees or ()],
            [("U_me", "me"), ("U_colleague", "colleague")],
        )
        self.assertEqual(result.facts[1].description, "Second page body.")
        self.assertEqual(result.facts[1].assignees, ())
        self.assertIsNone(result.facts[2].assignees)

    def test_same_repository_title_does_not_merge_distinct_node_ids_or_paths(self) -> None:
        def respond(method, url, params, json_body, headers):
            path = urlsplit(url).path
            if method == "GET" and path == "/user/repos" and not urlsplit(url).query:
                return response(
                    [raw_repository("R_team_a", "team-a/roadmap")],
                    next_url="https://api.github.com/user/repos?page=2",
                )
            if method == "GET" and path == "/user/repos" and parse_qs(urlsplit(url).query).get("page") == ["2"]:
                return response([raw_repository("R_team_b", "team-b/roadmap")])
            raise AssertionError(f"Unexpected synthetic provider request: {method} {url}")

        client, _ = self.make_client(respond)
        candidates = client.discover_repositories()

        self.assertEqual(
            [(candidate.external_id, candidate.name, candidate.path) for candidate in candidates],
            [("R_team_a", "roadmap", "team-a/roadmap"), ("R_team_b", "roadmap", "team-b/roadmap")],
        )

    def test_reused_repository_path_with_a_new_node_id_is_not_imported(self) -> None:
        def respond(method, url, params, json_body, headers):
            path = urlsplit(url).path
            if method == "GET" and path == "/repos/acme/roadmap":
                return response(raw_repository("R_replacement", "acme/roadmap"))
            if method == "GET" and path == "/repos/acme/roadmap/issues":
                return response([raw_issue("I_from_replacement", 1, assignees=[])])
            raise AssertionError(f"Unexpected synthetic provider request: {method} {url}")

        client, boundary = self.make_client(respond)
        result = client.read_repository(repository(external_id="R_original"))

        self.assertEqual(result.facts, ())
        self.assertFalse(result.issues_complete)
        self.assertEqual(
            [urlsplit(request["url"]).path for request in boundary.requests],
            ["/repos/acme/roadmap"],
        )

    def test_missing_projects_credential_keeps_issue_import_unmapped(self) -> None:
        def respond(method, url, params, json_body, headers):
            path = urlsplit(url).path
            if method == "GET" and path == "/repos/acme/roadmap":
                return response(raw_repository("R_repo", "acme/roadmap"))
            if method == "GET" and path == "/repos/acme/roadmap/issues":
                return response([raw_issue("I_open", 5, assignees=[])])
            raise AssertionError(f"Unexpected synthetic provider request: {method} {url}")

        client, boundary = self.make_client(respond)
        result = client.read_repository(repository(workflow_external_id="P_selected|F_status"))

        self.assertEqual(len(boundary.requests), 2)
        self.assertTrue(result.issues_complete)
        self.assertFalse(result.workflow_complete)
        self.assertEqual(result.workflow_error_code, "project_credential_required")
        self.assertEqual(len(result.facts), 1)
        self.assertIsNone(result.facts[0].workflow_value)
        self.assertFalse(result.facts[0].workflow_observed)

    def test_missing_selected_project_item_is_unmapped_not_complete(self) -> None:
        def respond(method, url, params, json_body, headers):
            path = urlsplit(url).path
            if method == "GET" and path == "/repos/acme/roadmap":
                return response(raw_repository("R_repo", "acme/roadmap"))
            if method == "GET" and path == "/repos/acme/roadmap/issues":
                return response([raw_issue("I_missing", 6, assignees=[])])
            if method == "POST":
                return graphql_response(
                    {
                        "node": {
                            "closed": False,
                            "items": {
                                "nodes": [],
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                            },
                        }
                    }
                )
            raise AssertionError(f"Unexpected synthetic provider request: {method} {url}")

        client, _ = self.make_client(respond, projects_token="synthetic-projects-token")
        result = client.read_repository(
            repository(workflow_external_id="P_selected|F_status")
        )

        self.assertTrue(result.issues_complete)
        self.assertFalse(result.workflow_complete)
        self.assertEqual(result.workflow_error_code, "workflow_unmapped")
        self.assertEqual(len(result.facts), 1)
        self.assertTrue(result.facts[0].workflow_observed)
        self.assertIsNone(result.facts[0].workflow_value)


    def test_duplicate_selected_project_statuses_are_indeterminate(self) -> None:
        def respond(method, url, params, json_body, headers):
            path = urlsplit(url).path
            if method == "GET" and path == "/repos/acme/roadmap":
                return response(raw_repository("R_repo", "acme/roadmap"))
            if method == "GET" and path == "/repos/acme/roadmap/issues":
                return response([raw_issue("I_ambiguous", 7, assignees=[])])
            if method == "POST":
                return graphql_response(
                    {
                        "node": {
                            "closed": False,
                            "items": {
                                "nodes": [
                                    {
                                        "id": "PVTI_1",
                                        "isArchived": False,
                                        "content": {
                                            "__typename": "Issue",
                                            "id": "I_ambiguous",
                                            "number": 7,
                                            "repository": {"id": "R_repo"},
                                        },
                                        "fieldValues": {
                                            "nodes": [
                                                {"optionId": "O_active", "field": {"id": "F_status"}},
                                                {"optionId": "O_todo", "field": {"id": "F_status"}},
                                            ],
                                            "pageInfo": {
                                                "hasNextPage": False,
                                                "endCursor": None,
                                            },
                                        },
                                    }
                                ],
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                            },
                        }
                    }
                )
            raise AssertionError(f"Unexpected synthetic provider request: {method} {url}")

        client, _ = self.make_client(respond, projects_token="synthetic-projects-token")
        result = client.read_repository(
            repository(workflow_external_id="P_selected|F_status")
        )

        self.assertTrue(result.issues_complete)
        self.assertFalse(result.workflow_complete)
        self.assertEqual(result.workflow_error_code, "workflow_ambiguous")
        self.assertTrue(result.facts[0].workflow_observed)
        self.assertIsNone(result.facts[0].workflow_value)

    def test_workflow_discovery_keeps_user_and_organization_field_and_option_ids(self) -> None:
        def respond(method, url, params, json_body, headers):
            self.assertEqual(method, "POST")
            query = json_body["query"]
            variables = json_body["variables"]
            if "GitHubUserProjects" in query:
                return graphql_response(
                    {
                        "viewer": {
                            "projectsV2": {
                                "nodes": [{"id": "P_user", "title": "Personal plan"}],
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                            }
                        }
                    }
                )
            if "GitHubOrganizationProjects" in query:
                self.assertEqual(variables["login"], "acme")
                return graphql_response(
                    {
                        "organization": {
                            "projectsV2": {
                                "nodes": [{"id": "P_org", "title": "Team plan"}],
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                            }
                        }
                    }
                )
            if "GitHubProjectFields" in query and variables["projectId"] == "P_user":
                return graphql_response(
                    {
                        "node": {
                            "fields": {
                                "nodes": [
                                    {
                                        "id": "F_user_status",
                                        "name": "Status",
                                        "options": [
                                            {"id": "O_user_active", "name": "In Progress"},
                                            {"id": "O_user_done", "name": "Done"},
                                        ],
                                    }
                                ],
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                            }
                        }
                    }
                )
            if "GitHubProjectFields" in query and variables["projectId"] == "P_org":
                if variables["after"] is None:
                    return graphql_response(
                        {
                            "node": {
                                "fields": {
                                    "nodes": [],
                                    "pageInfo": {"hasNextPage": True, "endCursor": "org-fields-2"},
                                }
                            }
                        }
                    )
                self.assertEqual(variables["after"], "org-fields-2")
                return graphql_response(
                    {
                        "node": {
                            "fields": {
                                "nodes": [
                                    {
                                        "id": "F_org_status",
                                        "name": "State",
                                        "options": [
                                            {"id": "O_org_active", "name": "In progress"},
                                            {"id": "O_org_done", "name": "Done"},
                                        ],
                                    }
                                ],
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                            }
                        }
                    }
                )
            raise AssertionError(f"Unexpected synthetic GraphQL query: {query} {variables}")

        client, _ = self.make_client(respond, projects_token="synthetic-projects-token")
        discovery = client.discover_workflows(repository())

        self.assertEqual(discovery.diagnostics, ())
        workflows = {workflow.external_id: workflow for workflow in discovery.workflows}
        self.assertEqual(set(workflows), {"P_user|F_user_status", "P_org|F_org_status"})
        self.assertEqual(workflows["P_user|F_user_status"].scope, "user")
        self.assertEqual(workflows["P_user|F_user_status"].values[0].external_value, "O_user_active")
        self.assertEqual(workflows["P_org|F_org_status"].scope, "organization:acme")
        self.assertEqual(
            [(value.external_value, value.label) for value in workflows["P_org|F_org_status"].values],
            [("O_org_active", "In progress"), ("O_org_done", "Done")],
        )

    def test_selected_project_status_uses_nested_pages_and_ignores_nonissue_or_unrelated_items(self) -> None:
        def respond(method, url, params, json_body, headers):
            path = urlsplit(url).path
            if method == "GET" and path == "/repos/acme/roadmap":
                return response(raw_repository("R_repo", "acme/roadmap"))
            if method == "GET" and path == "/repos/acme/roadmap/issues":
                return response(
                    [
                        raw_issue("I_active", 1, assignees=[]),
                        raw_issue("I_archived", 2, assignees=[]),
                        raw_issue("I_redacted", 3, assignees=[]),
                        raw_issue("I_missing", 4, assignees=[]),
                    ]
                )
            self.assertEqual(method, "POST")
            query = json_body["query"]
            variables = json_body["variables"]
            if "GitHubProjectItemFieldValues" in query:
                self.assertEqual(variables, {"itemId": "ITEM_active", "after": "field-values-2"})
                return graphql_response(
                    {
                        "node": {
                            "fieldValues": {
                                "nodes": [
                                    {"optionId": "O_active", "field": {"id": "F_status"}},
                                    {"optionId": "O_unrelated", "field": {"id": "F_priority"}},
                                ],
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                            }
                        }
                    }
                )
            self.assertIn("GitHubProjectIssueStatuses", query)
            if variables["projectId"] != "P_selected":
                return graphql_response(
                    {
                        "node": {
                            "closed": False,
                            "items": {
                                "nodes": [
                                    {
                                        "id": "ITEM_active",
                                        "isArchived": False,
                                        "content": {
                                            "__typename": "Issue",
                                            "id": "I_active",
                                            "number": 1,
                                            "repository": {"id": "R_repo"},
                                        },
                                        "fieldValues": {
                                            "nodes": [
                                                {"optionId": "O_wrong_project", "field": {"id": "F_status"}}
                                            ],
                                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                                        },
                                    }
                                ],
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                            },
                        }
                    }
                )
            if variables["after"] is None:
                return graphql_response(
                    {
                        "node": {
                            "closed": False,
                            "items": {
                                "nodes": [
                                    {
                                        "id": "ITEM_active",
                                        "isArchived": False,
                                        "content": {
                                            "__typename": "Issue",
                                            "id": "I_active",
                                            "number": 1,
                                            "repository": {"id": "R_repo"},
                                        },
                                        "fieldValues": {
                                            "nodes": [],
                                            "pageInfo": {"hasNextPage": True, "endCursor": "field-values-2"},
                                        },
                                    },
                                    {
                                        "id": "ITEM_pull_request",
                                        "isArchived": False,
                                        "content": {"__typename": "PullRequest", "id": "PR_1"},
                                        "fieldValues": {
                                            "nodes": [],
                                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                                        },
                                    },
                                    {
                                        "id": "ITEM_draft",
                                        "isArchived": False,
                                        "content": {"__typename": "DraftIssue", "id": "DRAFT_1"},
                                        "fieldValues": {
                                            "nodes": [],
                                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                                        },
                                    },
                                ],
                                "pageInfo": {"hasNextPage": True, "endCursor": "project-items-2"},
                            },
                        }
                    }
                )
            self.assertEqual(variables["after"], "project-items-2")
            return graphql_response(
                {
                    "node": {
                        "closed": False,
                        "items": {
                            "nodes": [
                                {
                                    "id": "ITEM_archived",
                                    "isArchived": True,
                                    "content": {
                                        "__typename": "Issue",
                                        "id": "I_archived",
                                        "number": 2,
                                        "repository": {"id": "R_repo"},
                                    },
                                    "fieldValues": {
                                        "nodes": [],
                                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                                    },
                                },
                                {
                                    "id": "ITEM_redacted",
                                    "isArchived": False,
                                    "content": None,
                                    "fieldValues": {
                                        "nodes": [],
                                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                                    },
                                },
                                {
                                    "id": "ITEM_wrong_repository",
                                    "isArchived": False,
                                    "content": {
                                        "__typename": "Issue",
                                        "id": "I_redacted",
                                        "number": 3,
                                        "repository": {"id": "R_unselected"},
                                    },
                                    "fieldValues": {
                                        "nodes": [
                                            {"optionId": "O_wrong_repository", "field": {"id": "F_status"}}
                                        ],
                                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                                    },
                                },
                            ],
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                        },
                    }
                }
            )

        client, boundary = self.make_client(respond, projects_token="synthetic-projects-token")
        result = client.read_repository(repository(workflow_external_id="P_selected|F_status"))

        status_requests = [
            request["json"]["variables"]["projectId"]
            for request in boundary.requests
            if request["method"] == "POST"
            and "GitHubProjectIssueStatuses" in request["json"]["query"]
        ]
        self.assertEqual(status_requests, ["P_selected", "P_selected"])
        self.assertTrue(result.issues_complete)
        self.assertFalse(result.workflow_complete)
        self.assertEqual(result.workflow_error_code, "workflow_archived_items")
        self.assertEqual(
            [fact.external_id for fact in result.facts],
            ["I_active", "I_archived", "I_redacted", "I_missing"],
        )
        facts = {fact.external_id: fact for fact in result.facts}
        self.assertEqual(facts["I_active"].workflow_value, "O_active")
        self.assertTrue(facts["I_active"].workflow_observed)
        self.assertIsNone(facts["I_archived"].workflow_value)
        self.assertFalse(facts["I_archived"].workflow_observed)
        self.assertEqual(facts["I_archived"].source_state, "open")
        self.assertIsNone(facts["I_redacted"].workflow_value)
        self.assertTrue(facts["I_redacted"].workflow_observed)
        self.assertIsNone(facts["I_missing"].workflow_value)
        self.assertTrue(facts["I_missing"].workflow_observed)
        self.assertEqual(facts["I_missing"].source_state, "open")

    def test_rest_quota_failure_on_later_page_is_incomplete_with_retry_time(self) -> None:
        retry_at = "Tue, 10 Nov 2026 11:00:00 GMT"

        def respond(method, url, params, json_body, headers):
            path = urlsplit(url).path
            if method == "GET" and path == "/repos/acme/roadmap":
                return response(raw_repository("R_repo", "acme/roadmap"))
            if method == "GET" and path == "/repos/acme/roadmap/issues" and not urlsplit(url).query:
                return response(
                    [raw_issue("I_page_one", 1, assignees=[])],
                    next_url="https://api.github.com/repos/acme/roadmap/issues?page=2",
                )
            if method == "GET" and path == "/repos/acme/roadmap/issues":
                return response(
                    {"message": "API rate limit exceeded"},
                    status=429,
                    headers={"Retry-After": retry_at},
                )
            raise AssertionError(f"Unexpected synthetic provider request: {method} {url}")

        client, _ = self.make_client(respond)
        result = client.read_repository(repository())

        self.assertEqual(result.facts, ())
        self.assertFalse(result.issues_complete)
        self.assertFalse(result.workflow_complete)
        self.assertFalse(result.eligibility_complete)
        self.assertEqual(result.issue_error_code, "rate_limited")
        self.assertEqual(result.workflow_error_code, "rate_limited")
        self.assertEqual(result.retry_after_at, datetime(2026, 11, 10, 11, tzinfo=UTC))

    def test_graphql_partial_errors_preserve_issue_facts_and_incomplete_workflow(self) -> None:
        def respond(method, url, params, json_body, headers):
            path = urlsplit(url).path
            if method == "GET" and path == "/repos/acme/roadmap":
                return response(raw_repository("R_repo", "acme/roadmap"))
            if method == "GET" and path == "/repos/acme/roadmap/issues":
                return response([raw_issue("I_open", 7, assignees=[])])
            return graphql_response(
                {"node": {"closed": False, "items": {"nodes": [], "pageInfo": {"hasNextPage": False}}}},
                errors=[{"message": "Synthetic partial GraphQL failure"}],
            )

        client, _ = self.make_client(respond, projects_token="synthetic-projects-token")
        result = client.read_repository(repository(workflow_external_id="P_selected|F_status"))

        self.assertTrue(result.issues_complete)
        self.assertFalse(result.workflow_complete)
        self.assertEqual(result.workflow_error_code, "provider_partial")
        self.assertEqual([fact.external_id for fact in result.facts], ["I_open"])
        self.assertFalse(result.facts[0].workflow_observed)
        self.assertIsNone(result.facts[0].workflow_value)

    def test_graphql_quota_failure_preserves_issues_and_retry_deadline(self) -> None:
        retry_at = datetime(2026, 11, 10, 11, tzinfo=UTC)
        reset_epoch = str(int(retry_at.timestamp()))

        def respond(method, url, params, json_body, headers):
            path = urlsplit(url).path
            if method == "GET" and path == "/repos/acme/roadmap":
                return response(raw_repository("R_repo", "acme/roadmap"))
            if method == "GET" and path == "/repos/acme/roadmap/issues":
                return response([raw_issue("I_open", 8, assignees=[])])
            return response(
                {"message": "API rate limit exceeded"},
                status=403,
                headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": reset_epoch},
            )

        client, _ = self.make_client(respond, projects_token="synthetic-projects-token")
        result = client.read_repository(repository(workflow_external_id="P_selected|F_status"))

        self.assertTrue(result.issues_complete)
        self.assertFalse(result.workflow_complete)
        self.assertEqual(result.workflow_error_code, "rate_limited")
        self.assertEqual(result.retry_after_at, retry_at)
        self.assertEqual([fact.external_id for fact in result.facts], ["I_open"])
        self.assertFalse(result.facts[0].workflow_observed)

    def test_malformed_project_item_keeps_issue_and_marks_workflow_incomplete(self) -> None:
        def respond(method, url, params, json_body, headers):
            path = urlsplit(url).path
            if method == "GET" and path == "/repos/acme/roadmap":
                return response(raw_repository("R_repo", "acme/roadmap"))
            if method == "GET" and path == "/repos/acme/roadmap/issues":
                return response([raw_issue("I_open", 9, assignees=[])])
            return graphql_response(
                {
                    "node": {
                        "closed": False,
                        "items": {
                            "nodes": [
                                {
                                    "id": "ITEM_malformed",
                                    "isArchived": False,
                                    "content": {
                                        "__typename": "Issue",
                                        "id": "I_open",
                                        "number": 9,
                                        "repository": {"id": "R_repo"},
                                    },
                                }
                            ],
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                        },
                    }
                }
            )

        client, _ = self.make_client(respond, projects_token="synthetic-projects-token")
        result = client.read_repository(repository(workflow_external_id="P_selected|F_status"))

        self.assertTrue(result.issues_complete)
        self.assertFalse(result.workflow_complete)
        self.assertEqual(result.workflow_error_code, "provider_response_invalid")
        self.assertEqual(len(result.facts), 1)
        self.assertEqual(result.facts[0].source_state, "open")
        self.assertFalse(result.facts[0].workflow_observed)
        self.assertIsNone(result.facts[0].workflow_value)

    def test_fine_grained_issues_and_read_only_projects_credentials_still_work(self) -> None:
        def respond(method, url, params, json_body, headers):
            self.assertEqual(urlsplit(url).path, "/user")
            token = headers["Authorization"]
            if token == "Bearer synthetic-issues-token":
                scopes = ""
            elif token == "Bearer synthetic-projects-token":
                scopes = "read:project"
            else:
                raise AssertionError(f"Unexpected synthetic credential: {token}")
            return response(
                {"node_id": "U_human", "login": "human", "type": "User"},
                headers={"X-OAuth-Scopes": scopes},
            )

        client, _ = self.make_client(respond, projects_token="synthetic-projects-token")
        issue_principal = client.verify_issues_identity()
        project_principal = client.verify_projects_identity()

        self.assertEqual(issue_principal.external_identity, "U_human")
        self.assertEqual(project_principal.external_identity, "U_human")
        self.assertEqual(issue_principal.verified_permissions, ())
        self.assertEqual(project_principal.verified_permissions, ("read:project",))

    def test_scoped_oauth_app_tokens_cannot_substitute_for_classic_pats(self) -> None:
        def respond(method, url, params, json_body, headers):
            token = headers["Authorization"]
            scopes = "repo" if token == "Bearer gho_synthetic-issues-token" else "read:project, repo"
            return response(
                {"node_id": "U_human", "login": "human", "type": "User"},
                headers={"X-OAuth-Scopes": scopes},
            )

        client, _ = self.make_client(
            respond, issues_token="gho_synthetic-issues-token", projects_token="gho_synthetic-projects-token"
        )
        self.assert_api_error(
            self,
            "issues_credential_unsupported",
            client.verify_issues_identity,
        )
        self.assert_api_error(self, "project_permission_unverified", client.verify_projects_identity)

    def test_classic_pat_with_repo_and_project_reads_private_issue_and_status(self) -> None:
        token = "ghp_synthetic-classic"
        page_info = {"hasNextPage": False, "endCursor": None}

        def respond(method, url, params, json_body, headers):
            self.assertEqual(headers["Authorization"], f"Bearer {token}")
            match method, urlsplit(url).path:
                case "GET", "/user":
                    return response(
                        {"node_id": "U_classic", "login": "human", "type": "User"},
                        headers={"X-OAuth-Scopes": "project, repo, read:org"},
                    )
                case "GET", "/repos/acme/roadmap":
                    return response({**raw_repository("R_repo", "acme/roadmap"), "private": True})
                case "GET", "/repos/acme/roadmap/issues":
                    return response([raw_issue("I_private", 7, assignees=[])])
                case "POST", "/graphql":
                    self.assertTrue(json_body["query"].startswith("query "))
                    self.assertEqual(json_body["variables"]["projectId"], "P_selected")
                    return graphql_response({"node": {
                        "closed": False,
                        "items": {"pageInfo": page_info, "nodes": [{
                            "id": "ITEM_private",
                            "isArchived": False,
                            "content": {"__typename": "Issue", "id": "I_private", "number": 7, "repository": {"id": "R_repo"}},
                            "fieldValues": {"pageInfo": page_info, "nodes": [
                                {"optionId": "O_active", "field": {"id": "F_status"}},
                            ]},
                        }]},
                    }})
            raise AssertionError(f"Unexpected synthetic provider request: {method} {url}")

        client, _ = self.make_client(respond, issues_token=token, projects_token=token)
        self.assertEqual(client.verify_issues_identity().external_identity, "U_classic")
        self.assertEqual(client.verify_projects_identity().external_identity, "U_classic")
        result = client.read_repository(repository(workflow_external_id="P_selected|F_status"))

        self.assertTrue(result.issues_complete)
        self.assertTrue(result.workflow_complete)
        self.assertEqual([(fact.external_id, fact.workflow_value) for fact in result.facts], [("I_private", "O_active")])

    def test_classic_pat_without_repo_cannot_connect_as_issue_credential(self) -> None:
        def respond(method, url, params, json_body, headers):
            return response({"node_id": "U_classic", "login": "human", "type": "User"})

        client, _ = self.make_client(respond, issues_token="ghp_synthetic-classic")
        self.assert_api_error(self, "issues_credential_unsupported", client.verify_issues_identity)

    def test_invalid_and_bot_principals_are_rejected(self) -> None:
        def invalid_response(method, url, params, json_body, headers):
            return response({"node_id": "U_without_login", "login": "", "type": "User"})

        invalid_client, _ = self.make_client(invalid_response)
        self.assert_api_error(self, "principal_unverified", invalid_client.verify_issues_identity)

        def bot_response(method, url, params, json_body, headers):
            return response({"node_id": "BOT_1", "login": "automation[bot]", "type": "Bot"})

        bot_client, _ = self.make_client(bot_response)
        self.assert_api_error(self, "principal_unverified", bot_client.verify_issues_identity)

    def test_project_credential_for_a_different_principal_cannot_connect(self) -> None:
        def respond(method, url, params, json_body, headers):
            token = headers["Authorization"]
            if token == "Bearer synthetic-issues-token":
                principal = {"node_id": "U_issues", "login": "issues-user", "type": "User"}
                scopes = ""
            else:
                principal = {"node_id": "U_projects", "login": "projects-user", "type": "User"}
                scopes = "read:project"
            return response(principal, headers={"X-OAuth-Scopes": scopes})

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / "issues.sqlite3"
            key_directory = root / "key"
            key_directory.mkdir(mode=0o700)
            key_path = key_directory / "unlock.key"
            receive_key(key_path, BytesIO(bytes(range(32))))
            store = SQLiteStore(database)
            store.initialize()
            config = AppConfig(
                sqlite_path=database,
                credential_directory=root / "credentials",
                key_handoff_path=key_path,
            )
            service = IssueIntegrationService(store, KeyHandoff(key_path), config)
            boundary = HTTPBoundary(respond)
            session_patch = patch(
                "app.integrations.issues.http.requests.Session",
                side_effect=boundary.new_session,
            )
            session_patch.start()
            self.addCleanup(session_patch.stop)

            with self.assertRaises(IssueIntegrationError) as raised:
                service.connect(
                    provider="github",
                    base_url="https://github.com",
                    api_root="https://api.github.com",
                    web_root="https://github.com",
                    issue_token="synthetic-issues-token",
                    project_token="synthetic-projects-token",
                )

        self.assertEqual(raised.exception.code, "wrong_project_credential_identity")


if __name__ == "__main__":
    unittest.main()
