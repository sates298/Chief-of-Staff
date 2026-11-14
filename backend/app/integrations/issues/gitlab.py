from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.domain.issues import IssueAssignee, IssueFact, IssueRepository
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
from app.domain.issues import ProviderInstance
from pathlib import Path


class GitLabClient:
    def __init__(
        self,
        instance: ProviderInstance,
        token: str,
        *,
        ca_directory: Path | None = None,
        budget: ProviderReadBudget | None = None,
    ) -> None:
        if instance.provider != "gitlab":
            raise ValueError("GitLab client requires a GitLab instance")
        self.instance = instance
        self.http = ReadOnlyProviderHTTP(
            instance,
            token,
            token_header="PRIVATE-TOKEN",
            ca_directory=ca_directory,
            budget=budget,
        )

    def close(self) -> None:
        self.http.close()

    def verify_identity(self) -> ProviderPrincipal:
        user = self.http.get_json("user").data
        if not isinstance(user, dict):
            raise ProviderAPIError("provider_response_invalid")
        external_id = user.get("id")
        username = user.get("username")
        if (
            isinstance(external_id, bool)
            or not isinstance(external_id, int)
            or external_id < 1
            or not isinstance(username, str)
            or not username.strip()
            or user.get("bot") is True
            or user.get("is_bot") is True
        ):
            raise ProviderAPIError("principal_unverified")
        display_name = user.get("name")
        if not isinstance(display_name, str) or not display_name.strip():
            display_name = username
        return ProviderPrincipal(str(external_id), username, display_name.strip())

    def discover_repositories(self) -> tuple[RepositoryCandidate, ...]:
        rows, _ = self._pages(
            "projects",
            params={
                "membership": "true",
                "simple": "true",
                "per_page": 100,
                "order_by": "id",
                "sort": "asc",
            },
        )
        candidates: list[RepositoryCandidate] = []
        for row in rows:
            if not isinstance(row, dict):
                raise ProviderAPIError("provider_response_invalid")
            external_id = row.get("id")
            name = row.get("name")
            path = row.get("path_with_namespace")
            if (
                isinstance(external_id, bool)
                or not isinstance(external_id, int)
                or external_id < 1
                or not isinstance(name, str)
                or not name.strip()
                or not isinstance(path, str)
                or not path.strip()
            ):
                raise ProviderAPIError("provider_response_invalid")
            candidates.append(
                RepositoryCandidate(
                    external_id=str(external_id),
                    name=name.strip(),
                    path=path.strip(),
                    web_path=path.strip(),
                )
            )
        return tuple(sorted(candidates, key=lambda item: item.path.casefold()))

    def discover_workflows(self, repository: IssueRepository) -> WorkflowDiscovery:
        project = self.http.get_json(f"projects/{api_segment(repository.external_id)}").data
        if not isinstance(project, dict) or not isinstance(project.get("namespace"), dict):
            raise ProviderAPIError("provider_response_invalid")
        workflows: list[WorkflowOption] = []
        for board_scope, board_path in self._board_scopes(project):
            boards, _ = self._pages(board_path, params={"per_page": 100})
            for board in boards:
                if not isinstance(board, dict) or not self._valid_id(board.get("id")):
                    raise ProviderAPIError("provider_response_invalid")
                expected_scope, expected_id = board_scope.rsplit(":", 1)
                owner = board.get("project" if expected_scope == "project" else "group")
                if not isinstance(owner, dict) or str(owner.get("id")) != expected_id:
                    raise ProviderAPIError("workflow_unverified")
                board_id = str(board["id"])
                lists_path = f"{board_path}/{api_segment(board_id)}/lists"
                lists, _ = self._pages(lists_path, params={"per_page": 100})
                values: list[WorkflowValue] = []
                for board_list in lists:
                    if not isinstance(board_list, dict) or not self._valid_id(board_list.get("id")):
                        raise ProviderAPIError("provider_response_invalid")
                    label = board_list.get("label")
                    status = board_list.get("status")
                    display = None
                    if isinstance(label, dict):
                        display = label.get("name")
                    if not isinstance(display, str) and isinstance(status, dict):
                        display = status.get("name")
                    if not isinstance(display, str) or not display.strip():
                        display = f"Lista {board_list['id']}"
                    values.append(WorkflowValue(str(board_list["id"]), display.strip()))
                if values:
                    board_name = board.get("name")
                    if not isinstance(board_name, str) or not board_name.strip():
                        board_name = f"Tablica {board_id}"
                    workflows.append(
                        WorkflowOption(
                            kind="gitlab_board",
                            external_id=f"{board_scope}:{board_id}",
                            label=board_name.strip(),
                            scope=board_scope,
                            values=tuple(values),
                        )
                    )
        diagnostics: list[str] = []
        try:
            native_values = self._discover_native_statuses(repository.path)
            if native_values:
                workflows.append(
                    WorkflowOption(
                        kind="gitlab_native",
                        external_id="native-status",
                        label="Bieżący status GitLab",
                        scope="selected-project",
                        values=native_values,
                    )
                )
            else:
                diagnostics.append("native_status_unverified")
        except ProviderAPIError as error:
            diagnostics.append(error.code)
        workflows.sort(key=lambda item: (item.kind, item.scope, item.label.casefold(), item.external_id))
        return WorkflowDiscovery(tuple(workflows), tuple(sorted(set(diagnostics))))

    def read_repository(self, repository: IssueRepository) -> RepositoryRead:
        try:
            rows, issue_retry = self._pages(
                f"projects/{api_segment(repository.external_id)}/issues",
                params={
                    "state": "all",
                    "scope": "all",
                    "issue_type": "issue",
                    "per_page": 100,
                    "order_by": "created_at",
                    "sort": "asc",
                },
            )
            facts = [self._issue_fact(row) for row in rows if isinstance(row, dict)]
            if len(facts) != len(rows):
                raise ProviderAPIError("provider_response_invalid")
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
        try:
            if repository.workflow_kind == "gitlab_board":
                status_by_id, workflow_retry, workflow_error = self._board_membership(
                    repository, rows, facts
                )
            elif repository.workflow_kind == "gitlab_native":
                status_by_iid, workflow_retry = self._native_statuses(repository, facts)
                status_by_id = {fact.external_id: status_by_iid.get(fact.number) for fact in facts}
                workflow_error = (
                    "workflow_ambiguous"
                    if any(status_by_id[fact.external_id] is None for fact in facts)
                    else None
                )
            else:
                raise ProviderAPIError("workflow_configuration_invalid")
            mapped = tuple(
                IssueFact.model_validate(
                    {
                        **fact.model_dump(),
                        "workflow_value": status_by_id.get(fact.external_id),
                        "workflow_observed": True,
                    }
                )
                for fact in facts
            )
            return RepositoryRead(
                facts=mapped,
                issues_complete=True,
                workflow_complete=workflow_error is None,
                eligibility_complete=eligibility_complete,
                workflow_error_code=workflow_error,
                retry_after_at=max(
                    (value for value in (issue_retry, workflow_retry) if value is not None),
                    default=None,
                ),
            )
        except ProviderAPIError as error:
            preserved = tuple(
                IssueFact.model_validate({**fact.model_dump(), "workflow_observed": False})
                for fact in facts
            )
            return RepositoryRead(
                facts=preserved,
                issues_complete=True,
                workflow_complete=False,
                eligibility_complete=eligibility_complete,
                workflow_error_code=error.code,
                retry_after_at=max(
                    (value for value in (issue_retry, error.retry_after_at) if value is not None),
                    default=None,
                ),
            )

    def _board_scopes(self, project: dict[str, Any]) -> tuple[tuple[str, str], ...]:
        project_id = str(project.get("id", ""))
        if not project_id.isdigit():
            raise ProviderAPIError("provider_response_invalid")
        scopes: list[tuple[str, str]] = [
            (f"project:{project_id}", f"projects/{api_segment(project_id)}/boards")
        ]
        namespace = project.get("namespace")
        if isinstance(namespace, dict) and namespace.get("kind") == "group":
            group_id = namespace.get("id")
            if self._valid_id(group_id):
                scopes.append(
                    (f"group:{group_id}", f"groups/{api_segment(str(group_id))}/boards")
                )
        return tuple(scopes)

    def _board_membership(
        self,
        repository: IssueRepository,
        issue_rows: list[Any],
        facts: list[IssueFact],
    ) -> tuple[dict[str, str | None], datetime | None, str | None]:
        selector = repository.workflow_external_id or ""
        parts = selector.split(":")
        if (
            len(parts) != 3
            or parts[0] not in {"project", "group"}
            or not parts[1].isdigit()
            or not parts[2].isdigit()
        ):
            raise ProviderAPIError("workflow_configuration_invalid")
        scope, scope_id, board_id = parts
        project_page = self.http.get_json(f"projects/{api_segment(repository.external_id)}")
        if (
            not isinstance(project_page.data, dict)
            or not isinstance(project_page.data.get("namespace"), dict)
        ):
            raise ProviderAPIError("provider_response_invalid")
        scopes = dict(self._board_scopes(project_page.data))
        board_path = scopes.get(f"{scope}:{scope_id}")
        if board_path is None:
            raise ProviderAPIError("workflow_configuration_invalid")
        prefix = f"{board_path}/{api_segment(board_id)}"
        board_page = self.http.get_json(prefix)
        board = board_page.data
        if not isinstance(board, dict) or str(board.get("id")) != board_id:
            raise ProviderAPIError("workflow_unverified")
        owner = board.get("project" if scope == "project" else "group")
        if not isinstance(owner, dict) or str(owner.get("id")) != scope_id:
            raise ProviderAPIError("workflow_unverified")
        if not all(field in board for field in ("assignee", "milestone", "labels", "weight")):
            raise ProviderAPIError("workflow_unverified")
        lists, list_retry = self._pages(f"{prefix}/lists", params={"per_page": 100})
        retry = max(
            (
                value
                for value in (project_page.retry_after_at, board_page.retry_after_at, list_retry)
                if value is not None
            ),
            default=None,
        )
        issue_rows_by_id: dict[str, dict[str, Any]] = {}
        for row in issue_rows:
            if not isinstance(row, dict) or not self._valid_id(row.get("id")):
                raise ProviderAPIError("provider_response_invalid")
            issue_rows_by_id[str(row["id"])] = row
        if len(issue_rows_by_id) != len(facts):
            raise ProviderAPIError("provider_response_invalid")
        needs_statuses = any(
            isinstance(item, dict) and isinstance(item.get("status"), dict)
            for item in lists
        )
        status_by_iid: dict[str, str | None] = {}
        if needs_statuses:
            status_by_iid, status_retry = self._native_statuses(repository, facts)
            retry = max((value for value in (retry, status_retry) if value is not None), default=None)
        else:
            status_retry = None

        result: dict[str, str | None] = {}
        ambiguous = unmapped = False
        for fact in facts:
            row = issue_rows_by_id[fact.external_id]
            if not self._matches_board_scope(board, row):
                result[fact.external_id] = None
                unmapped = True
                continue
            matching_lists = [
                str(item["id"])
                for item in lists
                if self._matches_board_list(item, row, status_by_iid.get(fact.number))
            ]
            if len(matching_lists) == 1:
                result[fact.external_id] = matching_lists[0]
            elif len(matching_lists) > 1:
                result[fact.external_id] = None
                ambiguous = True
            else:
                result[fact.external_id] = None
                unmapped = True
        error = "workflow_ambiguous" if ambiguous else "workflow_unmapped" if unmapped else None
        return result, retry, error

    def _matches_board_scope(self, board: dict[str, Any], issue: dict[str, Any]) -> bool:
        labels = issue.get("labels")
        if not isinstance(labels, list) or any(not isinstance(label, str) for label in labels):
            if board["labels"]:
                raise ProviderAPIError("workflow_unverified")
            labels = []
        board_labels = board["labels"]
        if not isinstance(board_labels, list):
            raise ProviderAPIError("workflow_unverified")
        scoped_label_names: set[str] = set()
        for label in board_labels:
            if not isinstance(label, dict) or not isinstance(label.get("name"), str):
                raise ProviderAPIError("workflow_unverified")
            scoped_label_names.add(label["name"])
        if not scoped_label_names.issubset(set(labels)):
            return False
        assignee = board["assignee"]
        if assignee is not None:
            if not isinstance(assignee, dict) or not self._valid_id(assignee.get("id")):
                raise ProviderAPIError("workflow_unverified")
            assignees = issue.get("assignees")
            if not isinstance(assignees, list):
                raise ProviderAPIError("workflow_unverified")
            if not any(
                isinstance(item, dict)
                and self._valid_id(item.get("id"))
                and item["id"] == assignee["id"]
                for item in assignees
            ):
                return False
        milestone = board["milestone"]
        if milestone is not None:
            if not isinstance(milestone, dict) or not self._valid_id(milestone.get("id")):
                raise ProviderAPIError("workflow_unverified")
            if "milestone" not in issue:
                raise ProviderAPIError("workflow_unverified")
            issue_milestone = issue.get("milestone")
            if not isinstance(issue_milestone, dict):
                return False
            if (
                not self._valid_id(issue_milestone.get("id"))
                or issue_milestone["id"] != milestone["id"]
            ):
                return False
        weight = board["weight"]
        if weight is not None:
            if type(weight) is not int or "weight" not in issue:
                raise ProviderAPIError("workflow_unverified")
            issue_weight = issue.get("weight")
            if issue_weight is not None and type(issue_weight) is not int:
                raise ProviderAPIError("workflow_unverified")
            if issue_weight != weight:
                return False
        return True

    def _matches_board_list(
        self, board_list: Any, issue: dict[str, Any], status_id: str | None
    ) -> bool:
        if not isinstance(board_list, dict) or not self._valid_id(board_list.get("id")):
            raise ProviderAPIError("provider_response_invalid")
        kind_fields = [
            name
            for name in ("label", "status", "assignee", "milestone", "iteration")
            if board_list.get(name) is not None
        ]
        if len(kind_fields) != 1:
            raise ProviderAPIError("workflow_unverified")
        kind = kind_fields[0]
        target = board_list[kind]
        if kind == "label":
            if not isinstance(target, dict) or not isinstance(target.get("name"), str):
                raise ProviderAPIError("workflow_unverified")
            labels = issue.get("labels")
            if not isinstance(labels, list) or any(not isinstance(label, str) for label in labels):
                raise ProviderAPIError("workflow_unverified")
            return target["name"] in labels
        if not isinstance(target, dict) or not self._valid_id(target.get("id")):
            raise ProviderAPIError("workflow_unverified")
        if kind == "status":
            return status_id == str(target["id"])
        if kind == "assignee":
            assignees = issue.get("assignees")
            if not isinstance(assignees, list):
                raise ProviderAPIError("workflow_unverified")
            return any(
                isinstance(item, dict)
                and self._valid_id(item.get("id"))
                and item["id"] == target["id"]
                for item in assignees
            )
        if kind not in issue:
            raise ProviderAPIError("workflow_unverified")
        issue_value = issue.get(kind)
        return (
            isinstance(issue_value, dict)
            and self._valid_id(issue_value.get("id"))
            and issue_value["id"] == target["id"]
        )


    def _discover_native_statuses(self, project_path: str) -> tuple[WorkflowValue, ...]:
        after: str | None = None
        values: dict[str, str] = {}
        pages = 0
        visited_cursors: set[str] = set()
        while True:
            pages += 1
            if pages > 1000:
                raise ProviderAPIError("provider_page_limit")
            query = """query GitLabProjectStatuses($fullPath: ID!, $after: String) {
              project(fullPath: $fullPath) {
                workItems(first: 100, after: $after) {
                  nodes { iid widgets { ... on WorkItemWidgetStatus { status { id name category } } } }
                  pageInfo { hasNextPage endCursor }
                }
              }
            }"""
            data = self.http.post_query(query, {"fullPath": project_path, "after": after})
            project = data.get("project")
            connection = project.get("workItems") if isinstance(project, dict) else None
            nodes = connection.get("nodes") if isinstance(connection, dict) else None
            if not isinstance(nodes, list):
                raise ProviderAPIError("native_status_unavailable")
            for item in nodes:
                if (
                    not isinstance(item, dict)
                    or not isinstance(item.get("iid"), str)
                    or not isinstance(item.get("widgets"), list)
                ):
                    raise ProviderAPIError("provider_response_invalid")
                for widget in item["widgets"]:
                    if not isinstance(widget, dict):
                        raise ProviderAPIError("provider_response_invalid")
                    status = widget.get("status")
                    if status is None:
                        continue
                    if (
                        not isinstance(status, dict)
                        or not isinstance(status.get("id"), str)
                        or not isinstance(status.get("name"), str)
                        or not status["id"]
                        or not status["name"].strip()
                    ):
                        raise ProviderAPIError("provider_response_invalid")
                    values[status["id"]] = status["name"].strip()
            page_info = connection.get("pageInfo")
            if (
                not isinstance(page_info, dict)
                or type(page_info.get("hasNextPage")) is not bool
            ):
                raise ProviderAPIError("provider_response_invalid")
            if not page_info["hasNextPage"]:
                break
            cursor = page_info.get("endCursor")
            if not isinstance(cursor, str) or not cursor or cursor in visited_cursors:
                raise ProviderAPIError("provider_pagination_incomplete")
            visited_cursors.add(cursor)
            after = cursor
        return tuple(WorkflowValue(key, value) for key, value in sorted(values.items()))

    def _native_statuses(
        self, repository: IssueRepository, facts: list[IssueFact]
    ) -> tuple[dict[str, str | None], datetime | None]:
        result: dict[str, str | None] = {}
        retry: datetime | None = None
        query = """query GitLabIssueStatuses($fullPath: ID!, $iids: [String!]) {
          project(fullPath: $fullPath) {
            workItems(iids: $iids, first: 100) {
              nodes { iid widgets { ... on WorkItemWidgetStatus { status { id } } } }
            }
          }
        }"""
        for offset in range(0, len(facts), 100):
            block = facts[offset : offset + 100]
            data = self.http.post_query(
                query,
                {"fullPath": repository.path, "iids": [fact.number for fact in block]},
            )
            retry = max(
                (value for value in (retry, self.http.last_retry_after_at) if value is not None),
                default=None,
            )
            project = data.get("project")
            connection = project.get("workItems") if isinstance(project, dict) else None
            nodes = connection.get("nodes") if isinstance(connection, dict) else None
            if not isinstance(nodes, list):
                raise ProviderAPIError("native_status_unavailable")
            found: set[str] = set()
            for item in nodes:
                if not isinstance(item, dict) or not isinstance(item.get("iid"), str):
                    raise ProviderAPIError("provider_response_invalid")
                iid = item["iid"]
                found.add(iid)
                widgets = item.get("widgets")
                if not isinstance(widgets, list):
                    raise ProviderAPIError("provider_response_invalid")
                statuses: list[str] = []
                for widget in widgets:
                    if not isinstance(widget, dict) or widget.get("status") is None:
                        continue
                    status = widget["status"]
                    if not isinstance(status, dict) or not isinstance(status.get("id"), str):
                        raise ProviderAPIError("provider_response_invalid")
                    statuses.append(status["id"])
                if not statuses:
                    raise ProviderAPIError("workflow_unmapped")
                if len(statuses) != 1:
                    raise ProviderAPIError("workflow_ambiguous")
                result[iid] = statuses[0]
            expected = {fact.number for fact in block}
            if found != expected:
                raise ProviderAPIError("workflow_incomplete")
        return result, retry

    def _issue_fact(self, row: dict[str, Any]) -> IssueFact:
        issue_type = row.get("issue_type", "issue")
        if issue_type != "issue":
            raise ProviderAPIError("provider_response_invalid")
        external_id = row.get("id")
        iid = row.get("iid")
        state = row.get("state")
        title = row.get("title")
        if (
            not self._valid_id(external_id)
            or not self._valid_id(iid)
            or state not in {"opened", "closed"}
            or not isinstance(title, str)
            or not title.strip()
        ):
            raise ProviderAPIError("provider_response_invalid")
        raw_assignees = row.get("assignees")
        assignees: tuple[IssueAssignee, ...] | None
        if not isinstance(raw_assignees, list):
            assignees = None
        else:
            parsed: list[IssueAssignee] = []
            for assignee in raw_assignees:
                if not isinstance(assignee, dict) or not self._valid_id(assignee.get("id")):
                    assignees = None
                    break
                parsed.append(
                    IssueAssignee(
                        external_id=str(assignee["id"]),
                        login=assignee.get("username") if isinstance(assignee.get("username"), str) else None,
                        display_name=assignee.get("name") if isinstance(assignee.get("name"), str) else None,
                    )
                )
            else:
                assignees = tuple(parsed)
        description = row.get("description")
        if description is not None and not isinstance(description, str):
            raise ProviderAPIError("provider_response_invalid")
        due_date = row.get("due_date")
        try:
            deadline = datetime.strptime(due_date, "%Y-%m-%d").date() if isinstance(due_date, str) else None
        except ValueError as exc:
            raise ProviderAPIError("provider_response_invalid") from exc
        source_url = row.get("web_url") if isinstance(row.get("web_url"), str) else None
        created = self._datetime(row.get("created_at"))
        updated = self._datetime(row.get("updated_at"))
        return IssueFact(
            external_id=str(external_id),
            number=str(iid),
            title=title.strip(),
            description=description,
            source_url=source_url,
            source_state="closed" if state == "closed" else "open",
            workflow_value=None,
            assignees=assignees,
            deadline=deadline,
            tags=tuple(
                label.strip()
                for label in row.get("labels", [])
                if isinstance(label, str) and label.strip()
            ) if isinstance(row.get("labels", []), list) else (),
            source_created_at=created,
            source_updated_at=updated,
        )

    def _pages(
        self,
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
            page = self.http.get_json(current, params=query)
            if not isinstance(page.data, list):
                raise ProviderAPIError("provider_response_invalid")
            values.extend(page.data)
            retry = max((value for value in (retry, page.retry_after_at) if value is not None), default=None)
            current = page.next_url
            query = None
            if current is None:
                return values, retry
        raise ProviderAPIError("provider_page_limit")

    @staticmethod
    def _valid_id(value: object) -> bool:
        return isinstance(value, int) and not isinstance(value, bool) and value > 0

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
