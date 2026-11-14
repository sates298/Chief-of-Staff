from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.domain.issues import IssueFact


@dataclass(frozen=True)
class ProviderPrincipal:
    external_identity: str
    login: str
    display_name: str
    verified_permissions: tuple[str, ...] = ()


@dataclass(frozen=True)
class RepositoryCandidate:
    external_id: str
    name: str
    path: str
    web_path: str


@dataclass(frozen=True)
class WorkflowValue:
    external_value: str
    label: str


@dataclass(frozen=True)
class WorkflowOption:
    kind: str
    external_id: str
    label: str
    scope: str
    values: tuple[WorkflowValue, ...]


@dataclass(frozen=True)
class WorkflowDiscovery:
    workflows: tuple[WorkflowOption, ...]
    diagnostics: tuple[str, ...] = ()


@dataclass(frozen=True)
class RepositoryRead:
    facts: tuple[IssueFact, ...]
    issues_complete: bool
    workflow_complete: bool
    eligibility_complete: bool
    issue_error_code: str | None = None
    workflow_error_code: str | None = None
    retry_after_at: datetime | None = None
