from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.domain.issues import IssueAssignee, IssueFact, IssueRepository, ProviderInstance
from app.integrations.issues.http import (
    ProviderAPIError,
    ProviderPage,
    ProviderReadBudget,
    ReadOnlyProviderHTTP,
    api_segment,
)
from app.integrations.issues.types import (
    ProviderPrincipal,
    RepositoryCandidate,
    RepositoryRead,
    WorkflowDiscovery,
    WorkflowOption,
    WorkflowValue,
)

_GITHUB_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}


class GitHubClient:
    def __init__(
        self,
        instance: ProviderInstance,
        issues_token: str,
        *,
        projects_token: str | None = None,
        ca_directory: Path | None = None,
        budget: ProviderReadBudget | None = None,
    ) -> None:
        if instance.provider != "github":
            raise ValueError("GitHub client requires a GitHub.com instance")
        read_budget = budget or ProviderReadBudget.bounded()
        self.instance = instance
        self._issues_is_classic_pat = issues_token.startswith("ghp_")
        self._projects_is_classic_pat = bool(projects_token and projects_token.startswith("ghp_"))
        self.issues_http = ReadOnlyProviderHTTP(
            instance,
            f"Bearer {issues_token}",
            token_header="Authorization",
            ca_directory=ca_directory,
            extra_headers=_GITHUB_HEADERS,
            budget=read_budget,
        )
        self.projects_http = (
            ReadOnlyProviderHTTP(
                instance,
                f"Bearer {projects_token}",
                token_header="Authorization",
                ca_directory=ca_directory,
                extra_headers=_GITHUB_HEADERS,
                budget=read_budget,
            )
            if projects_token
            else None
        )

    def close(self) -> None:
        self.issues_http.close()
        if self.projects_http is not None:
            self.projects_http.close()

    def verify_issues_identity(self) -> ProviderPrincipal:
        return self._verify_identity(
            self.issues_http, require_project_scope=False, classic_pat=self._issues_is_classic_pat
        )

    def verify_projects_identity(self) -> ProviderPrincipal:
        if self.projects_http is None:
            raise ProviderAPIError("project_credential_required")
        return self._verify_identity(
            self.projects_http, require_project_scope=True, classic_pat=self._projects_is_classic_pat
        )

    def discover_repositories(self) -> tuple[RepositoryCandidate, ...]:
        rows, _ = self._rest_pages(
            self.issues_http,
            "user/repos",
            params={
                "per_page": 100,
                "sort": "full_name",
                "direction": "asc",
                "affiliation": "owner,collaborator,organization_member",
            },
        )
        candidates: list[RepositoryCandidate] = []
        for row in rows:
            candidate = self._repository_candidate(row)
            if candidate is not None:
                candidates.append(candidate)
        return tuple(sorted(candidates, key=lambda item: item.path.casefold()))

    def verify_repository(self, path: str) -> RepositoryCandidate:
        owner, name = self._repository_path(path)
        row = self.issues_http.get_json(f"repos/{api_segment(owner)}/{api_segment(name)}").data
        candidate = self._repository_candidate(row)
        if candidate is None or candidate.path.casefold() != f"{owner}/{name}".casefold():
            raise ProviderAPIError("repository_unverified")
        return candidate

    def discover_workflows(self, repository: IssueRepository) -> WorkflowDiscovery:
        http = self.projects_http
        if http is None:
            return WorkflowDiscovery((), ("project_credential_required",))
        project_candidates, diagnostics = self._project_candidates(repository.path)
        workflows: list[WorkflowOption] = []
        for project_id, title, scope in project_candidates:
            fields = self._project_fields(project_id)
            for field_id, field_name, options in fields:
                if not options:
                    continue
                workflows.append(
                    WorkflowOption(
                        kind="github_project_v2",
                        external_id=f"{project_id}|{field_id}",
                        label=f"{title} · {field_name}",
                        scope=scope,
                        values=tuple(WorkflowValue(option_id, option_name) for option_id, option_name in options),
                    )
                )
        workflows.sort(key=lambda item: (item.scope, item.label.casefold(), item.external_id))
        return WorkflowDiscovery(tuple(workflows), tuple(sorted(set(diagnostics))))

    def read_repository(self, repository: IssueRepository) -> RepositoryRead:
        try:
            verified_repository = self.verify_repository(repository.path)
            if verified_repository.external_id != repository.external_id:
                raise ProviderAPIError("repository_identity_changed")
            rows, issue_retry = self._rest_pages(
                self.issues_http,
                f"repos/{self._repository_path_url(repository.path)}/issues",
                params={"state": "all", "per_page": 100, "sort": "updated", "direction": "asc"},
            )
            facts = [
                fact
                for row in rows
                if (fact := self._issue_fact(row)) is not None
            ]
        except ProviderAPIError as error:
            return RepositoryRead(
                facts=(),
                issues_complete=False,
                workflow_complete=False,
                eligibility_complete=False,
                issue_error_code=error.code,
                workflow_error_code=error.code,
                retry_after_at=error.retry_after_at,
            )
        eligibility_complete = all(fact.assignees is not None for fact in facts)
        if repository.workflow_kind is None:
            return RepositoryRead(
                facts=tuple(
                    IssueFact.model_validate({**fact.model_dump(), "workflow_observed": False})
                    for fact in facts
                ),
                issues_complete=True,
                workflow_complete=False,
                eligibility_complete=eligibility_complete,
                workflow_error_code="workflow_unconfigured",
                retry_after_at=issue_retry,
            )
        if repository.workflow_kind != "github_project_v2":
            return RepositoryRead(
                facts=tuple(
                    IssueFact.model_validate({**fact.model_dump(), "workflow_observed": False})
                    for fact in facts
                ),
                issues_complete=True,
                workflow_complete=False,
                eligibility_complete=eligibility_complete,
                workflow_error_code="workflow_configuration_invalid",
                retry_after_at=issue_retry,
            )
        try:
            status_by_id, archived, workflow_retry, workflow_error = self._project_statuses(
                repository, facts
            )
            mapped = tuple(
                IssueFact.model_validate(
                    {
                        **fact.model_dump(),
                        "workflow_value": status_by_id.get(fact.external_id),
                        "workflow_observed": fact.external_id not in archived,
                    }
                )
                for fact in facts
            )
            return RepositoryRead(
                facts=mapped,
                issues_complete=True,
                workflow_complete=workflow_error is None and not archived,
                eligibility_complete=eligibility_complete,
                workflow_error_code=workflow_error or ("workflow_archived_items" if archived else None),
                retry_after_at=max(
                    (value for value in (issue_retry, workflow_retry) if value is not None),
                    default=None,
                ),
            )
        except ProviderAPIError as error:
            return RepositoryRead(
                facts=tuple(
                    IssueFact.model_validate({**fact.model_dump(), "workflow_observed": False})
                    for fact in facts
                ),
                issues_complete=True,
                workflow_complete=False,
                eligibility_complete=eligibility_complete,
                workflow_error_code=error.code,
                retry_after_at=max(
                    (value for value in (issue_retry, error.retry_after_at) if value is not None),
                    default=None,
                ),
            )

    def _verify_identity(
        self, http: ReadOnlyProviderHTTP, *, require_project_scope: bool, classic_pat: bool
    ) -> ProviderPrincipal:
        page = http.get_json("user")
        user = page.data
        if not isinstance(user, dict):
            raise ProviderAPIError("provider_response_invalid")
        node_id = user.get("node_id")
        login = user.get("login")
        principal_type = user.get("type")
        if (
            not isinstance(node_id, str)
            or not node_id
            or not isinstance(login, str)
            or not login
            or principal_type != "User"
            or login.casefold().endswith("[bot]")
        ):
            raise ProviderAPIError("principal_unverified")
        scopes = page.oauth_scopes
        classic_repo = classic_pat and "repo" in scopes
        if require_project_scope:
            if scopes != ("read:project",) and not (
                classic_repo and ("read:project" in scopes or "project" in scopes)
            ):
                raise ProviderAPIError("project_permission_unverified")
        elif not classic_repo and (classic_pat or scopes):
            raise ProviderAPIError("issues_credential_unsupported")
        return ProviderPrincipal(node_id, login, login, scopes)

    def _project_candidates(
        self, repository_path: str
    ) -> tuple[list[tuple[str, str, str]], list[str]]:
        http = self.projects_http
        if http is None:
            raise ProviderAPIError("project_credential_required")
        user_projects, user_retry = self._graphql_pages(
            http,
            """query GitHubUserProjects($after: String) {
              rateLimit { cost remaining resetAt }
              viewer { projectsV2(first: 100, after: $after) {
                nodes { id title number url closed }
                pageInfo { hasNextPage endCursor }
              } }
            }""",
            lambda data: data.get("viewer", {}).get("projectsV2")
            if isinstance(data.get("viewer"), dict)
            else None,
        )
        owner = repository_path.split("/", 1)[0]
        diagnostics: list[str] = []
        try:
            organization_projects, _ = self._graphql_pages(
                http,
                """query GitHubOrganizationProjects($login: String!, $after: String) {
                  rateLimit { cost remaining resetAt }
                  organization(login: $login) { projectsV2(first: 100, after: $after) {
                    nodes { id title number url closed }
                    pageInfo { hasNextPage endCursor }
                  } }
                }""",
                lambda data: data.get("organization", {}).get("projectsV2")
                if isinstance(data.get("organization"), dict)
                else None,
                initial_variables={"login": owner},
            )
        except ProviderAPIError as error:
            organization_projects = []
            diagnostics.append(error.code)
        result: list[tuple[str, str, str]] = []
        for project in user_projects:
            parsed = self._project_identity(project)
            if parsed is not None:
                result.append((parsed[0], parsed[1], "user"))
        for project in organization_projects:
            parsed = self._project_identity(project)
            if parsed is not None:
                result.append((parsed[0], parsed[1], f"organization:{owner}"))
        if not result and user_retry is not None:
            diagnostics.append("project_discovery_incomplete")
        return result, diagnostics

    def _project_fields(self, project_id: str) -> list[tuple[str, str, list[tuple[str, str]]]]:
        http = self.projects_http
        if http is None:
            raise ProviderAPIError("project_credential_required")
        query = """query GitHubProjectFields($projectId: ID!, $after: String) {
          rateLimit { cost remaining resetAt }
          node(id: $projectId) { ... on ProjectV2 { fields(first: 100, after: $after) {
            nodes { ... on ProjectV2SingleSelectField { id name options { id name } } }
            pageInfo { hasNextPage endCursor }
          } } }
        }"""
        rows, _ = self._graphql_pages(
            http,
            query,
            lambda data: data.get("node", {}).get("fields")
            if isinstance(data.get("node"), dict)
            else None,
            initial_variables={"projectId": project_id},
        )
        fields: list[tuple[str, str, list[tuple[str, str]]]] = []
        for row in rows:
            if not isinstance(row, dict):
                raise ProviderAPIError("provider_response_invalid")
            field_id = row.get("id")
            name = row.get("name")
            options = row.get("options")
            if not isinstance(field_id, str) or not isinstance(name, str) or not isinstance(options, list):
                continue
            parsed_options = [
                (option["id"], option["name"])
                for option in options
                if isinstance(option, dict)
                and isinstance(option.get("id"), str)
                and isinstance(option.get("name"), str)
            ]
            fields.append((field_id, name, parsed_options))
        return fields

    def _project_statuses(
        self, repository: IssueRepository, facts: list[IssueFact]
    ) -> tuple[dict[str, str | None], set[str], datetime | None, str | None]:
        http = self.projects_http
        if http is None:
            raise ProviderAPIError("project_credential_required")
        selector = repository.workflow_external_id or ""
        project_id, separator, field_id = selector.partition("|")
        if not separator or not project_id or not field_id:
            raise ProviderAPIError("workflow_configuration_invalid")
        query = """query GitHubProjectIssueStatuses($projectId: ID!, $after: String) {
          rateLimit { cost remaining resetAt }
          node(id: $projectId) { ... on ProjectV2 {
            closed
            items(first: 100, after: $after) {
              nodes {
                id isArchived
                content { __typename ... on Issue { id number repository { id } } ... on PullRequest { id } }
                fieldValues(first: 100) {
                  nodes { ... on ProjectV2ItemFieldSingleSelectValue { optionId field { ... on ProjectV2SingleSelectField { id } } } }
                  pageInfo { hasNextPage endCursor }
                }
              }
              pageInfo { hasNextPage endCursor }
            }
          } }
        }"""
        after: str | None = None
        issue_statuses: dict[str, set[str]] = {}
        archived: set[str] = set()
        retry: datetime | None = None
        visited: set[str] = set()
        for _ in range(1000):
            data = http.post_query(query, {"projectId": project_id, "after": after})
            retry = max(
                (value for value in (retry, http.last_retry_after_at) if value is not None),
                default=None,
            )
            project = data.get("node")
            if not isinstance(project, dict) or not isinstance(project.get("items"), dict):
                raise ProviderAPIError("project_unavailable")
            if project.get("closed") is True:
                raise ProviderAPIError("project_closed")
            items = project["items"]
            nodes = items.get("nodes")
            if not isinstance(nodes, list):
                raise ProviderAPIError("provider_response_invalid")
            for item in nodes:
                if not isinstance(item, dict) or not isinstance(item.get("fieldValues"), dict):
                    raise ProviderAPIError("provider_response_invalid")
                content = item.get("content")
                if not isinstance(content, dict) or content.get("__typename") != "Issue":
                    continue
                issue_node_id = content.get("id")
                repo_content = content.get("repository")
                if (
                    not isinstance(issue_node_id, str)
                    or not issue_node_id
                    or not isinstance(repo_content, dict)
                    or not isinstance(repo_content.get("id"), str)
                ):
                    raise ProviderAPIError("project_issue_identity_unverified")
                if repo_content.get("id") != repository.external_id:
                    continue
                if item.get("isArchived") is True:
                    archived.add(issue_node_id)
                    continue
                if item.get("isArchived") is not False:
                    raise ProviderAPIError("provider_response_invalid")
                field_values, item_retry = self._item_field_values(item)
                retry = max((value for value in (retry, item_retry) if value is not None), default=None)
                for value in field_values:
                    if value.get("field_id") == field_id and value.get("option_id"):
                        issue_statuses.setdefault(issue_node_id, set()).add(value["option_id"])
            page_info = items.get("pageInfo")
            if not isinstance(page_info, dict):
                raise ProviderAPIError("provider_response_invalid")
            if page_info.get("hasNextPage") is not True:
                break
            after = page_info.get("endCursor")
            if not isinstance(after, str) or not after or after in visited:
                raise ProviderAPIError("provider_pagination_incomplete")
            visited.add(after)
        else:
            raise ProviderAPIError("provider_page_limit")
        archived_ids = archived.intersection(fact.external_id for fact in facts)
        mapped: dict[str, str | None] = {}
        missing = ambiguous = False
        for fact in facts:
            if fact.external_id in archived_ids:
                continue
            values = issue_statuses.get(fact.external_id, set())
            if len(values) == 1:
                mapped[fact.external_id] = next(iter(values))
            else:
                mapped[fact.external_id] = None
                ambiguous = ambiguous or len(values) > 1
                missing = missing or not values
        error = (
            "workflow_archived_items"
            if archived_ids
            else "workflow_ambiguous"
            if ambiguous
            else "workflow_unmapped"
            if missing
            else None
        )
        return mapped, archived_ids, retry, error

    def _item_field_values(
        self, item: dict[str, Any]
    ) -> tuple[list[dict[str, str | None]], datetime | None]:
        connection = item["fieldValues"]
        rows = connection.get("nodes")
        if not isinstance(rows, list):
            raise ProviderAPIError("provider_response_invalid")
        values = self._parse_field_values(rows)
        retry: datetime | None = None
        page_info = connection.get("pageInfo")
        if not isinstance(page_info, dict):
            raise ProviderAPIError("provider_response_invalid")
        if page_info.get("hasNextPage") is not True:
            return values, retry
        item_id = item.get("id")
        if not isinstance(item_id, str):
            raise ProviderAPIError("provider_response_invalid")
        after = page_info.get("endCursor")
        if not isinstance(after, str) or not after:
            raise ProviderAPIError("provider_pagination_incomplete")
        query = """query GitHubProjectItemFieldValues($itemId: ID!, $after: String) {
          rateLimit { cost remaining resetAt }
          node(id: $itemId) { ... on ProjectV2Item {
            fieldValues(first: 100, after: $after) {
              nodes { ... on ProjectV2ItemFieldSingleSelectValue { optionId field { ... on ProjectV2SingleSelectField { id } } } }
              pageInfo { hasNextPage endCursor }
            }
          } }
        }"""
        http = self.projects_http
        if http is None:
            raise ProviderAPIError("project_credential_required")
        visited: set[str] = set()
        for _ in range(1000):
            data = http.post_query(query, {"itemId": item_id, "after": after})
            retry = max(
                (value for value in (retry, http.last_retry_after_at) if value is not None),
                default=None,
            )
            node = data.get("node")
            values_page = node.get("fieldValues") if isinstance(node, dict) else None
            page_rows = values_page.get("nodes") if isinstance(values_page, dict) else None
            page_info = values_page.get("pageInfo") if isinstance(values_page, dict) else None
            if not isinstance(page_rows, list) or not isinstance(page_info, dict):
                raise ProviderAPIError("provider_response_invalid")
            values.extend(self._parse_field_values(page_rows))
            if page_info.get("hasNextPage") is not True:
                return values, retry
            after = page_info.get("endCursor")
            if not isinstance(after, str) or not after or after in visited:
                raise ProviderAPIError("provider_pagination_incomplete")
            visited.add(after)
        raise ProviderAPIError("provider_page_limit")

    @staticmethod
    def _parse_field_values(rows: list[Any]) -> list[dict[str, str | None]]:
        values: list[dict[str, str | None]] = []
        for row in rows:
            if not isinstance(row, dict):
                raise ProviderAPIError("provider_response_invalid")
            field = row.get("field")
            if isinstance(field, dict) and isinstance(field.get("id"), str):
                values.append(
                    {
                        "field_id": field["id"],
                        "option_id": row.get("optionId") if isinstance(row.get("optionId"), str) else None,
                    }
                )
        return values

    def _rest_pages(
        self,
        http: ReadOnlyProviderHTTP,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> tuple[list[Any], datetime | None]:
        current: str | None = path
        query = params
        values: list[Any] = []
        retry: datetime | None = None
        visited: set[str] = set()
        for _ in range(1000):
            if current is None or current in visited:
                raise ProviderAPIError("provider_pagination_incomplete")
            visited.add(current)
            page = http.get_json(current, params=query)
            if not isinstance(page.data, list):
                raise ProviderAPIError("provider_response_invalid")
            values.extend(page.data)
            retry = max((value for value in (retry, page.retry_after_at) if value is not None), default=None)
            current = page.next_url
            query = None
            if current is None:
                return values, retry
        raise ProviderAPIError("provider_page_limit")

    def _graphql_pages(
        self,
        http: ReadOnlyProviderHTTP,
        query: str,
        connection_from_data,
        *,
        initial_variables: dict[str, Any] | None = None,
    ) -> tuple[list[Any], datetime | None]:
        values: list[Any] = []
        after: str | None = None
        retry: datetime | None = None
        visited: set[str] = set()
        for _ in range(1000):
            variables = {**(initial_variables or {}), "after": after}
            data = http.post_query(query, variables)
            retry = max(
                (value for value in (retry, http.last_retry_after_at) if value is not None),
                default=None,
            )
            connection = connection_from_data(data)
            if not isinstance(connection, dict) or not isinstance(connection.get("nodes"), list):
                raise ProviderAPIError("provider_response_invalid")
            values.extend(connection["nodes"])
            page_info = connection.get("pageInfo")
            if not isinstance(page_info, dict):
                raise ProviderAPIError("provider_response_invalid")
            if page_info.get("hasNextPage") is not True:
                return values, retry
            after = page_info.get("endCursor")
            if not isinstance(after, str) or not after or after in visited:
                raise ProviderAPIError("provider_pagination_incomplete")
            visited.add(after)
        raise ProviderAPIError("provider_page_limit")

    @staticmethod
    def _project_identity(project: Any) -> tuple[str, str] | None:
        if not isinstance(project, dict):
            raise ProviderAPIError("provider_response_invalid")
        project_id = project.get("id")
        title = project.get("title")
        if not isinstance(project_id, str) or not project_id or not isinstance(title, str) or not title:
            return None
        return project_id, title

    @staticmethod
    def _repository_candidate(row: Any) -> RepositoryCandidate | None:
        if not isinstance(row, dict):
            raise ProviderAPIError("provider_response_invalid")
        node_id = row.get("node_id")
        name = row.get("name")
        path = row.get("full_name")
        if not isinstance(node_id, str) or not isinstance(name, str) or not isinstance(path, str):
            return None
        return RepositoryCandidate(
            external_id=node_id,
            name=name,
            path=path,
            web_path=path,
        )

    @staticmethod
    def _issue_fact(row: Any) -> IssueFact | None:
        if not isinstance(row, dict):
            raise ProviderAPIError("provider_response_invalid")
        if "pull_request" in row:
            return None
        node_id = row.get("node_id")
        number = row.get("number")
        state = row.get("state")
        title = row.get("title")
        body = row.get("body")
        assignee_rows = row.get("assignees")
        if (
            not isinstance(node_id, str)
            or not node_id
            or isinstance(number, bool)
            or not isinstance(number, int)
            or number < 1
            or state not in {"open", "closed"}
            or not isinstance(title, str)
            or (body is not None and not isinstance(body, str))
        ):
            raise ProviderAPIError("provider_response_invalid")
        assignees: tuple[IssueAssignee, ...] | None
        if not isinstance(assignee_rows, list):
            assignees = None
        else:
            parsed: list[IssueAssignee] = []
            for assignee in assignee_rows:
                if not isinstance(assignee, dict):
                    assignees = None
                    break
                principal = assignee.get("node_id")
                login = assignee.get("login")
                if not isinstance(principal, str) or not principal or not isinstance(login, str):
                    assignees = None
                    break
                parsed.append(IssueAssignee(external_id=principal, login=login, display_name=login))
            else:
                assignees = tuple(parsed)
        created = GitHubClient._datetime(row.get("created_at"))
        updated = GitHubClient._datetime(row.get("updated_at"))
        return IssueFact(
            external_id=node_id,
            number=str(number),
            title=title,
            description=body,
            source_url=row.get("html_url") if isinstance(row.get("html_url"), str) else None,
            source_state=state,
            workflow_value=None,
            assignees=assignees,
            source_created_at=created,
            source_updated_at=updated,
        )

    @staticmethod
    def _repository_path(path: str) -> tuple[str, str]:
        parts = path.split("/")
        if len(parts) != 2 or any(not part or part in {".", ".."} for part in parts):
            raise ProviderAPIError("repository_path_invalid")
        return parts[0], parts[1]

    @classmethod
    def _repository_path_url(cls, path: str) -> str:
        owner, name = cls._repository_path(path)
        return f"{api_segment(owner)}/{api_segment(name)}"

    @staticmethod
    def _datetime(value: object) -> datetime | None:
        if not isinstance(value, str):
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ProviderAPIError("provider_response_invalid") from exc
        if parsed.tzinfo is None:
            raise ProviderAPIError("provider_response_invalid")
        return parsed.astimezone(UTC)
