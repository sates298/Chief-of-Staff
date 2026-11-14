from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import AwareDatetime, field_validator, model_validator

from app.domain.common import StrictModel, _nonblank
from app.domain.tasks import TaskStatus


IssueProvider = Literal["github", "gitlab"]
IssueWorkflowKind = Literal["github_project_v2", "gitlab_board", "gitlab_native"]
IssueReadPhase = Literal["pending", "ready", "error", "disabled"]
IssueAuthState = Literal[
    "pending",
    "connected",
    "expired",
    "reconnect_required",
    "disconnected",
    "policy_blocked",
]


class ProviderInstance(StrictModel):
    id: str
    provider: IssueProvider
    base_url: str
    api_root: str
    web_root: str
    verified_at: AwareDatetime | None = None
    created_at: AwareDatetime
    configuration_generation: int = 0
    identity_generation: int = 0
    data_generation: int = 0
    allow_private_network: bool = False
    ca_bundle_name: str | None = None

    @field_validator("id", "base_url", "api_root", "web_root")
    @classmethod
    def identity_is_nonblank(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("ca_bundle_name")
    @classmethod
    def ca_bundle_is_safe_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if (
            not value
            or value in {".", ".."}
            or "/" in value
            or "\\" in value
            or not all(char.isalnum() or char in "._-" for char in value)
        ):
            raise ValueError("CA bundle must be a safe configured filename")
        return value

    @field_validator("created_at", "verified_at")
    @classmethod
    def timestamps_are_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value is not None else None

    @field_validator("configuration_generation", "identity_generation", "data_generation")
    @classmethod
    def generations_are_nonnegative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("generation must be nonnegative")
        return value

    @model_validator(mode="after")
    def validate_endpoints(self) -> ProviderInstance:
        parsed = []
        for value in (self.base_url, self.api_root, self.web_root):
            url = urlsplit(value)
            if (
                url.scheme != "https"
                or not url.hostname
                or url.hostname != url.hostname.lower()
                or url.username is not None
                or url.password is not None
                or url.query
                or url.fragment
                or url.path.endswith("/")
                or any(part in (".", "..") for part in unquote(url.path).split("/"))
                or "\\" in unquote(url.path)
                or url.port == 443
            ):
                raise ValueError("provider endpoints must be canonical HTTPS URLs")
            parsed.append(url)
        same_authority = all(
            (url.hostname, url.port) == (parsed[0].hostname, parsed[0].port)
            for url in parsed
        )
        github_pair = (
            self.provider == "github"
            and self.base_url == "https://github.com"
            and self.api_root == "https://api.github.com"
            and self.web_root == "https://github.com"
        )
        if not same_authority and not github_pair:
            raise ValueError("provider endpoints must belong to the same verified instance")
        if self.provider == "gitlab":
            base_path = parsed[0].path.rstrip("/")
            if (
                parsed[2].path != parsed[0].path
                or parsed[1].path != f"{base_path}/api/v4"
            ):
                raise ValueError("GitLab endpoints must use the instance web root and API v4 root")
        if self.provider == "github" and not github_pair:
            raise ValueError("GitHub issue instances are GitHub.com only")
        if self.provider == "github" and (self.allow_private_network or self.ca_bundle_name):
            raise ValueError("GitHub.com cannot use custom instance network policy")
        return self


class IssueConnection(StrictModel):
    id: str
    account_id: str
    auth_kind: str | None = None
    enabled: bool = False
    identity_active: bool = False
    auth_state: IssueAuthState = "pending"
    credential_ref: str | None = None
    workflow_credential_ref: str | None = None
    verified_permissions: tuple[str, ...] = ()
    error_code: str | None = None
    generation: int = 0

    @field_validator("id", "account_id")
    @classmethod
    def identity_is_nonblank(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator(
        "auth_kind", "credential_ref", "workflow_credential_ref", "error_code"
    )
    @classmethod
    def optional_text_is_nonblank(cls, value: str | None) -> str | None:
        return _nonblank(value) if value is not None else None

    @field_validator("verified_permissions")
    @classmethod
    def permissions_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sorted({_nonblank(permission) for permission in value}))
    @field_validator("generation")
    @classmethod
    def connection_generation_is_nonnegative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("generation must be nonnegative")
        return value


class IssueRepository(StrictModel):
    id: str
    instance_id: str
    external_id: str
    name: str
    path: str
    web_path: str
    project_id: str | None = None
    workflow_kind: IssueWorkflowKind | None = None
    workflow_external_id: str | None = None
    configuration_revision: int = 1

    @field_validator("id", "instance_id", "external_id", "name", "path", "web_path")
    @classmethod
    def identity_is_nonblank(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("project_id", "workflow_external_id")
    @classmethod
    def optional_identity_is_nonblank(cls, value: str | None) -> str | None:
        return _nonblank(value) if value is not None else None

    @field_validator("configuration_revision")
    @classmethod
    def revision_is_positive(cls, value: int) -> int:
        if value < 1:
            raise ValueError("configuration_revision must be positive")
        return value

    @model_validator(mode="after")
    def validate_workflow_selector(self) -> IssueRepository:
        if (self.workflow_kind is None) != (self.workflow_external_id is None):
            raise ValueError("workflow kind and selector must be configured together")
        return self



class IssueWorkflowMapping(StrictModel):
    external_value: str
    task_status: TaskStatus

    @field_validator("external_value")
    @classmethod
    def workflow_value_is_nonblank(cls, value: str) -> str:
        return _nonblank(value)

    @model_validator(mode="after")
    def status_is_known(self) -> IssueWorkflowMapping:
        if self.task_status == TaskStatus.UNKNOWN:
            raise ValueError("workflow mappings cannot target an unknown status")
        return self


class IssueReconciliationCursor(StrictModel):
    connection_id: str
    repository_id: str
    configuration_generation: int
    identity_generation: int
    data_generation: int
    connection_generation: int
    attempt_generation: int
    selection_generation: int
    commit_generation: int
    repository_revision: int

    @field_validator("connection_id", "repository_id")
    @classmethod
    def identity_is_nonblank(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("attempt_generation")
    @classmethod
    def attempt_generation_is_positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("attempt generation must be positive")
        return value

    @field_validator("commit_generation")
    @classmethod
    def commit_generation_is_nonnegative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("commit generation must be nonnegative")
        return value


class IssueObservation(StrictModel):
    task_id: str
    connection_id: str
    repository_id: str
    observed_at: AwareDatetime
    configuration_generation: int
    identity_generation: int
    data_generation: int
    connection_generation: int
    selection_generation: int
    repository_revision: int

    @field_validator("task_id", "connection_id", "repository_id")
    @classmethod
    def identity_is_nonblank(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("observed_at")
    @classmethod
    def timestamp_is_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)

    @field_validator(
        "configuration_generation",
        "identity_generation",
        "data_generation",
        "connection_generation",
        "selection_generation",
        "repository_revision",
    )
    @classmethod
    def generations_are_nonnegative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("generation must be nonnegative")
        return value



class IssueAssignee(StrictModel):
    external_id: str
    login: str | None = None
    display_name: str | None = None

    @field_validator("external_id")
    @classmethod
    def principal_id_is_nonblank(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("login", "display_name")
    @classmethod
    def optional_display_is_nonblank(cls, value: str | None) -> str | None:
        return _nonblank(value) if value is not None else None


class IssueFact(StrictModel):
    external_id: str
    number: str
    title: str
    description: str | None
    source_url: str | None = None
    source_state: Literal["open", "closed"]
    workflow_value: str | None = None
    workflow_observed: bool = True
    assignees: tuple[IssueAssignee, ...] | None
    deadline: date | None = None
    tags: tuple[str, ...] = ()
    source_created_at: AwareDatetime | None = None
    source_updated_at: AwareDatetime | None = None

    @field_validator("external_id", "number", "title")
    @classmethod
    def required_text_is_nonblank(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("number")
    @classmethod
    def issue_number_is_numeric(cls, value: str) -> str:
        if not value.isdigit() or int(value) < 1:
            raise ValueError("issue number must be a positive decimal integer")
        return value

    @field_validator("source_url", "workflow_value")
    @classmethod
    def optional_text_is_nonblank(cls, value: str | None) -> str | None:
        return _nonblank(value) if value is not None else None

    @field_validator("source_created_at", "source_updated_at")
    @classmethod
    def timestamps_are_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value is not None else None

    @field_validator("tags")
    @classmethod
    def tags_are_unique_and_nonblank(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sorted({_nonblank(tag) for tag in value}))

    @model_validator(mode="after")
    def validate_assignees(self) -> IssueFact:
        if self.assignees is not None:
            ids = [assignee.external_id for assignee in self.assignees]
            if len(ids) != len(set(ids)):
                raise ValueError("issue assignee IDs must be unique")
        return self


class IssueRepositoryBatch(StrictModel):
    connection_id: str
    repository_id: str
    configuration_generation: int
    identity_generation: int
    data_generation: int
    connection_generation: int
    attempt_generation: int
    commit_generation: int
    selection_generation: int
    repository_revision: int
    attempted_at: AwareDatetime
    retry_after_at: AwareDatetime | None = None
    facts: tuple[IssueFact, ...] = ()
    issues_complete: bool
    workflow_complete: bool
    eligibility_complete: bool
    issue_error_code: str | None = None
    workflow_error_code: str | None = None

    @field_validator("connection_id", "repository_id")
    @classmethod
    def identity_is_nonblank(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator(
        "configuration_generation",
        "identity_generation",
        "data_generation",
        "connection_generation",
        "repository_revision",
        "commit_generation",
        "selection_generation",
    )
    @classmethod
    def generations_are_nonnegative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("generation must be nonnegative")
        return value

    @field_validator("attempt_generation")
    @classmethod
    def attempt_generation_is_positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("attempt generation must be positive")
        return value

    @field_validator("attempted_at")
    @classmethod
    def timestamp_is_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)
    @field_validator("retry_after_at")
    @classmethod
    def retry_timestamp_is_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value is not None else None


    @field_validator("issue_error_code", "workflow_error_code")
    @classmethod
    def errors_are_safe_codes(cls, value: str | None) -> str | None:
        if value is not None and (not value.isascii() or not value.replace("_", "").isalnum()):
            raise ValueError("error codes must be safe identifiers")
        return value

    @model_validator(mode="after")
    def check_complete_state(self) -> IssueRepositoryBatch:
        if self.issues_complete and self.issue_error_code is not None:
            raise ValueError("complete issue reads cannot carry an issue error")
        if self.workflow_complete and self.workflow_error_code is not None:
            raise ValueError("complete workflow reads cannot carry a workflow error")
        if self.eligibility_complete and any(fact.assignees is None for fact in self.facts):
            raise ValueError("unknown assignment data cannot be complete")
        issue_ids = [fact.external_id for fact in self.facts]
        if len(issue_ids) != len(set(issue_ids)):
            raise ValueError("issue IDs in one repository batch must be unique")
        return self


class IssueRepositoryState(StrictModel):
    connection_id: str
    account_id: str
    repository_id: str
    issue_phase: IssueReadPhase
    workflow_phase: IssueReadPhase
    selection_generation: int = 0
    configuration_generation: int = 0
    identity_generation: int = 0
    data_generation: int = 0
    connection_generation: int | None = None
    repository_revision: int = 1
    issue_last_attempt_at: AwareDatetime | None = None
    issue_last_success_at: AwareDatetime | None = None
    workflow_last_attempt_at: AwareDatetime | None = None
    workflow_last_success_at: AwareDatetime | None = None
    issues_complete: bool = False
    workflow_complete: bool = False
    eligibility_complete: bool = False
    issue_error_code: str | None = None
    workflow_error_code: str | None = None
    retry_after_at: AwareDatetime | None = None
    workflow_configured: bool = False

    @field_validator(
        "configuration_generation",
        "identity_generation",
        "data_generation",
        "selection_generation",
        "repository_revision",
    )
    @classmethod
    def generations_are_nonnegative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("generation must be nonnegative")
        return value

    @field_validator("connection_generation")
    @classmethod
    def optional_connection_generation_is_nonnegative(cls, value: int | None) -> int | None:
        if value is not None and value < 0:
            raise ValueError("generation must be nonnegative")
        return value
    @field_validator("retry_after_at")
    @classmethod
    def retry_timestamp_is_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value is not None else None


class IssueCoverage(StrictModel):
    selected_scopes: int = 0
    issues_complete: bool = True
    workflow_complete: bool = True
    eligibility_complete: bool = True
    unknown_workflow: bool = False
    stale: bool = False

    @model_validator(mode="after")
    def check_empty_coverage(self) -> IssueCoverage:
        if self.selected_scopes < 0:
            raise ValueError("selected_scopes must be nonnegative")
        return self

    @property
    def exact_eligibility(self) -> bool:
        return (
            self.selected_scopes == 0
            or self.issues_complete
            and self.workflow_complete
            and self.eligibility_complete
            and not self.unknown_workflow
        )


class IssueProvenance(StrictModel):
    provider: IssueProvider
    instance_id: str
    instance_web_root: str
    repository_id: str
    repository_external_id: str
    repository_path: str
    repository_web_path: str
    issue_external_id: str
    number: str
    source_state: Literal["open", "closed"]
    workflow_value: str | None = None
    assignees: tuple[IssueAssignee, ...] = ()
    assignees_known: bool = True


def issue_assignment_eligible(
    assignees: tuple[IssueAssignee, ...] | None,
    connected_principal_ids: set[str],
) -> bool | None:
    if assignees is None:
        return None
    return not assignees or any(
        assignee.external_id in connected_principal_ids for assignee in assignees
    )


def issue_workflow_status(
    workflow_value: str | None, mappings: dict[str, TaskStatus]
) -> TaskStatus:
    return mappings.get(workflow_value, TaskStatus.UNKNOWN) if workflow_value is not None else TaskStatus.UNKNOWN


def issue_link_is_safe(
    value: str | None,
    *,
    provider: IssueProvider,
    web_root: str,
    repository_web_path: str,
    number: str,
) -> bool:
    if value is None or not number.isdigit() or int(number) < 1:
        return False
    try:
        parsed = urlsplit(value)
        root = urlsplit(web_root)
        parsed_port = parsed.port or (443 if parsed.scheme == "https" else None)
        root_port = root.port or (443 if root.scheme == "https" else None)
        path = unquote(parsed.path)
        root_path = unquote(root.path).rstrip("/")
        repository_path = unquote(repository_web_path).strip("/")
    except ValueError:
        return False
    if (
        parsed.scheme != "https"
        or root.scheme != "https"
        or parsed.hostname is None
        or root.hostname is None
        or parsed.hostname.lower() != root.hostname.lower()
        or parsed_port != root_port
        or parsed.username is not None
        or parsed.password is not None
        or root.username is not None
        or root.password is not None
        or parsed.query
        or parsed.fragment
        or root.query
        or root.fragment
        or "\\" in path
        or "\\" in repository_path
        or "%" in path
        or "%" in repository_path
        or any(part in (".", "..") for part in path.split("/"))
    ):
        return False
    repository_parts = repository_path.split("/")
    if not repository_path or any(part in ("", ".", "..") for part in repository_parts):
        return False
    root_prefix = root_path.lstrip("/")
    repository_prefix = (
        f"/{repository_path}"
        if repository_path == root_prefix or repository_path.startswith(f"{root_prefix}/")
        else f"{root_path}/{repository_path}".replace("//", "/")
    )
    suffix = f"/issues/{number}" if provider == "github" else f"/-/issues/{number}"
    return path == f"{repository_prefix.rstrip('/')}{suffix}"
