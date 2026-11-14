from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

from app.config import AppConfig
from app.domain.accounts import SourceAccount
from app.domain.issues import (
    IssueConnection,
    IssueRepository,
    IssueRepositoryBatch,
    IssueWorkflowMapping,
    ProviderInstance,
)
from app.domain.tasks import TaskStatus
from app.integrations.issues.github import GitHubClient
from app.integrations.issues.gitlab import GitLabClient
from app.integrations.issues.http import ProviderAPIError, ProviderReadBudget
from app.integrations.issues.types import RepositoryCandidate, RepositoryRead, WorkflowDiscovery
from app.persistence.sqlite import IssueSyncTarget, SQLiteStore
from app.security.credential_store import (
    CredentialStore,
    CredentialStoreCorrupt,
    CredentialStoreError,
    CredentialStoreLocked,
    CredentialStoreMissing,
    CredentialStoreUnavailable,
)
from app.security.key_handoff import KeyHandoff

logger = logging.getLogger(__name__)

_ISSUE_POLL_SECONDS = 240
_FAILURE_RETRY_SECONDS = 60
_MAX_PROVIDER_TOKEN = 8192


class IssueIntegrationError(Exception):
    def __init__(self, code: str, status_code: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code


class IssueIntegrationService:
    """Credential-safe management and bounded synchronization of selected issue repositories."""

    def __init__(self, store: SQLiteStore, key_handoff: KeyHandoff, config: AppConfig) -> None:
        self.store = store
        self.key_handoff = key_handoff
        self.config = config
        self._wake: asyncio.Event | None = None
        self._stop: asyncio.Event | None = None
        self._scheduler: asyncio.Task[None] | None = None
        self._target_locks: dict[tuple[str, str], threading.Lock] = {}
        self._target_locks_lock = threading.Lock()
        self._provider_budgets: dict[str, ProviderReadBudget] = {}

    def _provider_budget(self, account_id: str) -> ProviderReadBudget:
        with self._target_locks_lock:
            budget = self._provider_budgets.get(account_id)
            if budget is None or budget.deadline <= time.monotonic():
                budget = ProviderReadBudget.bounded()
                self._provider_budgets[account_id] = budget
            return budget

    def _credential_store(self, instance_id: str, kind: str) -> CredentialStore:
        context = f"issue.{kind}.{instance_id}"
        return CredentialStore(self.config.credential_directory, self.key_handoff.get_key, context)

    def _require_unlocked(self) -> None:
        state = self.key_handoff.state
        if state == "locked":
            raise IssueIntegrationError("credential_store_locked", 503)
        if state != "unlocked":
            raise IssueIntegrationError("credential_store_unavailable", 503)

    @staticmethod
    def _check_token(token: str, *, optional: bool = False) -> None:
        if optional and token == "":
            return
        if (
            not isinstance(token, str)
            or not token
            or len(token) > _MAX_PROVIDER_TOKEN
            or any(ord(character) < 0x20 or ord(character) == 0x7F for character in token)
        ):
            raise IssueIntegrationError("configuration_invalid", 422)

    @staticmethod
    def _instance_id(provider: str, base_url: str) -> str:
        return str(uuid5(NAMESPACE_URL, f"cos-issue-instance:{provider}:{base_url}"))

    @staticmethod
    def _account_id(instance_id: str, provider: str, external_identity: str) -> str:
        return str(uuid5(NAMESPACE_URL, f"cos-issue-account:{instance_id}:{provider}:{external_identity}"))

    @staticmethod
    def _connection_id(account_id: str) -> str:
        return str(uuid5(NAMESPACE_URL, f"cos-issue-connection:{account_id}"))

    def _instance(self, provider: str, base_url: str, api_root: str, web_root: str,
                  allow_private_network: bool, ca_bundle_name: str | None) -> ProviderInstance:
        now = datetime.now(UTC)
        return ProviderInstance(
            id=self._instance_id(provider, base_url),
            provider=provider,
            base_url=base_url,
            api_root=api_root,
            web_root=web_root,
            verified_at=None,
            created_at=now,
            allow_private_network=allow_private_network,
            ca_bundle_name=ca_bundle_name,
        )

    def _check_existing_instance(self, candidate: ProviderInstance) -> None:
        existing = self.store.get_provider_instance(candidate.id)
        if existing is None:
            return
        if (
            existing.provider != candidate.provider
            or existing.base_url != candidate.base_url
            or existing.api_root != candidate.api_root
            or existing.web_root != candidate.web_root
            or existing.allow_private_network != candidate.allow_private_network
            or existing.ca_bundle_name != candidate.ca_bundle_name
        ):
            raise IssueIntegrationError("instance_policy_change_requires_reconnect", 409)

    def _make_client(self, instance: ProviderInstance, connection: IssueConnection) -> GitLabClient | GitHubClient:
        kind = "gitlab" if instance.provider == "gitlab" else "github_issues"
        if connection.credential_ref is None:
            raise IssueIntegrationError("reconnect_required", 409)
        try:
            issue_token = self._credential_store(instance.id, kind).read(connection.credential_ref)
            project_token = None
            if connection.workflow_credential_ref is not None:
                project_token = self._credential_store(instance.id, "github_projects").read(
                    connection.workflow_credential_ref
                )
        except CredentialStoreLocked as exc:
            raise IssueIntegrationError("credential_store_locked", 503) from exc
        except CredentialStoreMissing as exc:
            raise IssueIntegrationError("reconnect_required", 409) from exc
        except CredentialStoreCorrupt as exc:
            raise IssueIntegrationError("credential_store_corrupt", 503) from exc
        except CredentialStoreUnavailable as exc:
            raise IssueIntegrationError("credential_store_unavailable", 503) from exc
        try:
            if instance.provider == "gitlab":
                return GitLabClient(
                    instance,
                    issue_token,
                    ca_directory=self.config.issue_ca_bundle_directory,
                    budget=self._provider_budget(connection.account_id),
                )
            return GitHubClient(
                instance,
                issue_token,
                projects_token=project_token,
                ca_directory=self.config.issue_ca_bundle_directory,
                budget=self._provider_budget(connection.account_id),
            )
        except ProviderAPIError as exc:
            raise IssueIntegrationError(exc.code, 422) from exc

    @staticmethod
    def _close_client(client: GitLabClient | GitHubClient) -> None:
        client.close()

    def connect(
        self,
        *,
        provider: str,
        base_url: str,
        api_root: str,
        web_root: str,
        issue_token: str,
        project_token: str | None = None,
        allow_private_network: bool = False,
        ca_bundle_name: str | None = None,
    ) -> IssueConnection:
        self._require_unlocked()
        self._check_token(issue_token)
        if project_token is not None:
            self._check_token(project_token)
        if provider not in ("gitlab", "github") or (provider == "gitlab" and project_token):
            raise IssueIntegrationError("configuration_invalid", 422)
        try:
            candidate_instance = self._instance(
                provider, base_url, api_root, web_root, allow_private_network, ca_bundle_name
            )
        except ValueError as exc:
            raise IssueIntegrationError("configuration_invalid", 422) from exc
        self._check_existing_instance(candidate_instance)
        verifier: GitLabClient | GitHubClient | None = None
        try:
            if provider == "gitlab":
                verifier = GitLabClient(
                    candidate_instance, issue_token, ca_directory=self.config.issue_ca_bundle_directory
                )
            else:
                verifier = GitHubClient(
                    candidate_instance,
                    issue_token,
                    projects_token=project_token,
                    ca_directory=self.config.issue_ca_bundle_directory,
                )
            if isinstance(verifier, GitLabClient):
                principal = verifier.verify_identity()
            else:
                principal = verifier.verify_issues_identity()
                if project_token:
                    project_principal = verifier.verify_projects_identity()
                    if project_principal.external_identity != principal.external_identity:
                        raise ProviderAPIError("wrong_project_credential_identity")
        except ProviderAPIError as exc:
            status_code = 403 if exc.code.startswith("permission") or exc.code.startswith("wrong_") else 400
            raise IssueIntegrationError(exc.code, status_code) from exc
        finally:
            if verifier is not None:
                self._close_client(verifier)

        verified_instance = self.store.save_provider_instance(
            candidate_instance.model_copy(update={"verified_at": datetime.now(UTC)})
        )
        account = self.store.save_verified_issue_account(
            SourceAccount(
                id=self._account_id(verified_instance.id, provider, principal.external_identity),
                provider=provider,
                external_identity=principal.external_identity,
                display_name=principal.display_name,
                instance_id=verified_instance.id,
                created_at=datetime.now(UTC),
            )
        )
        connection_id = self._connection_id(account.id)
        issue_ref = str(uuid4())
        project_ref = str(uuid4()) if project_token else None
        issue_kind = "gitlab" if provider == "gitlab" else "github_issues"
        issue_store = self._credential_store(verified_instance.id, issue_kind)
        project_store = self._credential_store(verified_instance.id, "github_projects")
        try:
            issue_store.write(issue_ref, issue_token)
            if project_token and project_ref:
                project_store.write(project_ref, project_token)
            saved = self.store.save_issue_connection(
                IssueConnection(
                    id=connection_id,
                    account_id=account.id,
                    auth_kind="personal_access_token",
                    enabled=True,
                    identity_active=True,
                    auth_state="connected",
                    credential_ref=issue_ref,
                    workflow_credential_ref=project_ref,
                    verified_permissions=principal.verified_permissions,
                )
            )
        except Exception as exc:
            for credential_store, reference in ((issue_store, issue_ref), (project_store, project_ref)):
                if reference is not None:
                    try:
                        credential_store.remove(reference)
                    except CredentialStoreError:
                        pass
            if isinstance(exc, IssueIntegrationError):
                raise
            if isinstance(exc, CredentialStoreLocked):
                raise IssueIntegrationError("credential_store_locked", 503) from exc
            if isinstance(exc, CredentialStoreError):
                raise IssueIntegrationError("credential_store_unavailable", 503) from exc
            raise
        self._drain_cleanup()
        return saved

    def add_github_project_credential(self, connection_id: str, token: str) -> IssueConnection:
        self._require_unlocked()
        self._check_token(token)
        connection, account, instance = self._connection_scope(connection_id)
        if instance.provider != "github" or connection.credential_ref is None:
            raise IssueIntegrationError("configuration_invalid", 422)
        try:
            issue_token = self._credential_store(instance.id, "github_issues").read(
                connection.credential_ref
            )
            client = GitHubClient(
                instance,
                issue_token,
                projects_token=token,
                ca_directory=self.config.issue_ca_bundle_directory,
                budget=self._provider_budget(connection.account_id),
            )
        except CredentialStoreError as exc:
            raise self._credential_error(exc) from exc
        try:
            issue_principal = client.verify_issues_identity()
            project_principal = client.verify_projects_identity()
        except ProviderAPIError as exc:
            raise IssueIntegrationError(exc.code, 403) from exc
        finally:
            client.close()
        if issue_principal.external_identity != account.external_identity or project_principal.external_identity != account.external_identity:
            raise IssueIntegrationError("wrong_project_credential_identity", 403)
        reference = str(uuid4())
        credential_store = self._credential_store(instance.id, "github_projects")
        try:
            credential_store.write(reference, token)
            saved = self.store.save_issue_connection(
                connection.model_copy(
                    update={
                        "auth_state": "connected",
                        "enabled": True,
                        "identity_active": True,
                        "workflow_credential_ref": reference,
                        "error_code": None,
                    }
                )
            )
        except CredentialStoreError as exc:
            try:
                credential_store.remove(reference)
            except CredentialStoreError:
                pass
            raise self._credential_error(exc) from exc
        self._drain_cleanup()
        return saved

    @staticmethod
    def _credential_error(error: CredentialStoreError) -> IssueIntegrationError:
        if isinstance(error, CredentialStoreLocked):
            return IssueIntegrationError("credential_store_locked", 503)
        if isinstance(error, CredentialStoreMissing):
            return IssueIntegrationError("reconnect_required", 409)
        if isinstance(error, CredentialStoreCorrupt):
            return IssueIntegrationError("credential_store_corrupt", 503)
        return IssueIntegrationError("credential_store_unavailable", 503)

    def _connection_scope(
        self, connection_id: str
    ) -> tuple[IssueConnection, SourceAccount, ProviderInstance]:
        for connection, account, instance in self.store.list_issue_connections():
            if connection.id == connection_id:
                return connection, account, instance
        raise IssueIntegrationError("connection_not_found", 404)

    def _candidate(
        self, connection_id: str, external_id: str, path: str
    ) -> tuple[GitLabClient | GitHubClient, ProviderInstance, RepositoryCandidate]:
        connection, account, instance = self._connection_scope(connection_id)
        if connection.auth_state != "connected" or not connection.enabled or not connection.identity_active:
            raise IssueIntegrationError("reconnect_required", 409)
        client = self._make_client(instance, connection)
        try:
            candidates = client.discover_repositories()
        except ProviderAPIError as exc:
            self._close_client(client)
            raise IssueIntegrationError(exc.code, 403 if exc.code == "permission_denied" else 400) from exc
        candidate = next(
            (item for item in candidates if item.external_id == external_id and item.path == path),
            None,
        )
        if candidate is None:
            self._close_client(client)
            raise IssueIntegrationError("repository_unverified", 404)
        return client, instance, candidate

    def discover_repositories(self, connection_id: str) -> tuple[RepositoryCandidate, ...]:
        connection, _, instance = self._connection_scope(connection_id)
        if connection.auth_state != "connected" or not connection.enabled or not connection.identity_active:
            raise IssueIntegrationError("reconnect_required", 409)
        client = self._make_client(instance, connection)
        try:
            return client.discover_repositories()
        except ProviderAPIError as exc:
            raise IssueIntegrationError(exc.code, 403 if exc.code == "permission_denied" else 400) from exc
        finally:
            self._close_client(client)

    def discover_workflows(
        self, connection_id: str, external_id: str, path: str
    ) -> WorkflowDiscovery:
        client, instance, candidate = self._candidate(connection_id, external_id, path)
        try:
            repository = self._candidate_repository(instance, candidate)
            return client.discover_workflows(repository)
        except ProviderAPIError as exc:
            raise IssueIntegrationError(exc.code, 403 if exc.code == "permission_denied" else 400) from exc
        finally:
            self._close_client(client)

    @staticmethod
    def _candidate_repository(instance: ProviderInstance, candidate: RepositoryCandidate) -> IssueRepository:
        return IssueRepository(
            id=str(uuid5(NAMESPACE_URL, f"cos-issue-repository:{instance.id}:{candidate.external_id}")),
            instance_id=instance.id,
            external_id=candidate.external_id,
            name=candidate.name,
            path=candidate.path,
            web_path=candidate.web_path,
        )

    def configure_repository(
        self,
        *,
        connection_id: str,
        external_id: str,
        path: str,
        project_id: str | None,
        new_project_name: str | None,
        workflow_kind: str | None,
        workflow_external_id: str | None,
        workflow_mappings: tuple[IssueWorkflowMapping, ...],
        expected_revision: int | None,
    ) -> IssueRepository:
        client, instance, candidate = self._candidate(connection_id, external_id, path)
        try:
            options = client.discover_workflows(self._candidate_repository(instance, candidate))
        except ProviderAPIError as exc:
            raise IssueIntegrationError(exc.code, 403 if exc.code == "permission_denied" else 400) from exc
        finally:
            self._close_client(client)
        if workflow_kind is None or workflow_external_id is None:
            if workflow_kind is not None or workflow_external_id is not None or workflow_mappings:
                raise IssueIntegrationError("configuration_invalid", 422)
        else:
            selected = next(
                (option for option in options.workflows
                 if option.kind == workflow_kind and option.external_id == workflow_external_id),
                None,
            )
            if selected is None:
                raise IssueIntegrationError("workflow_unverified", 422)
            valid_values = {value.external_value for value in selected.values}
            if any(mapping.external_value not in valid_values for mapping in workflow_mappings):
                raise IssueIntegrationError("workflow_mapping_unverified", 422)
        if project_id is None and not new_project_name:
            raise IssueIntegrationError("project_mapping_required", 422)
        current = next(
            (repository for repository in self.store.list_issue_repositories(instance.id)
             if repository.external_id == candidate.external_id),
            None,
        )
        repository = self._candidate_repository(instance, candidate).model_copy(
            update={
                "id": current.id if current else self._candidate_repository(instance, candidate).id,
                "project_id": project_id,
                "workflow_kind": workflow_kind,
                "workflow_external_id": workflow_external_id,
                "configuration_revision": current.configuration_revision if current else 1,
            }
        )
        try:
            return self.store.configure_issue_repository(
                repository,
                workflow_mappings,
                expected_revision=expected_revision,
                new_project_name=new_project_name,
            )
        except ValueError as exc:
            message = str(exc)
            if "revision conflict" in message:
                raise IssueIntegrationError("configuration_conflict", 409) from exc
            raise IssueIntegrationError("configuration_invalid", 422) from exc

    def set_selection(self, connection_id: str, repository_id: str, enabled: bool) -> None:
        try:
            self.store.set_issue_repository_selection(connection_id, repository_id, enabled=enabled)
        except KeyError as exc:
            raise IssueIntegrationError("repository_not_found", 404) from exc
        except ValueError as exc:
            raise IssueIntegrationError("repository_configuration_required", 409) from exc

    def disconnect(self, connection_id: str) -> None:
        connection, _, _ = self._connection_scope(connection_id)
        if connection.auth_state == "disconnected":
            self._drain_cleanup()
            return
        try:
            self.store.save_issue_connection(
                connection.model_copy(
                    update={
                        "enabled": False,
                        "identity_active": False,
                        "auth_state": "disconnected",
                        "credential_ref": None,
                        "workflow_credential_ref": None,
                        "error_code": None,
                    }
                )
            )
        except ValueError as exc:
            raise IssueIntegrationError("disconnect_failed", 503) from exc
        self._drain_cleanup()

    def _drain_cleanup(self) -> bool:
        all_removed = True
        for cleanup in self.store.list_issue_credential_cleanup():
            credential_store = self._credential_store(cleanup.instance_id, cleanup.credential_kind)
            try:
                credential_store.remove(cleanup.credential_ref)
                self.store.complete_issue_credential_cleanup(cleanup.id)
            except CredentialStoreError:
                all_removed = False
                self.store.mark_issue_credential_cleanup_failed(cleanup.id)
        return all_removed


    def _credential_state(self, instance_id: str, kind: str, reference: str | None,
                          key_state: str, *, optional: bool = False) -> str:
        if reference is None:
            return "not_configured" if optional else "missing"
        if key_state == "locked":
            return "locked"
        if key_state != "unlocked":
            return "unavailable"
        try:
            self._credential_store(instance_id, kind).verify(reference)
        except CredentialStoreMissing:
            return "missing"
        except CredentialStoreCorrupt:
            return "corrupt"
        except CredentialStoreLocked:
            return "locked"
        except CredentialStoreUnavailable:
            return "unavailable"
        return "stored"


    def update_network_policy(
        self,
        instance_id: str,
        *,
        allow_private_network: bool,
        ca_bundle_name: str | None,
        expected_configuration_generation: int,
    ) -> ProviderInstance:
        instance = self.store.get_provider_instance(instance_id)
        if instance is None or instance.verified_at is None:
            raise IssueIntegrationError("instance_not_found", 404)
        try:
            return self.store.update_provider_instance_network_policy(
                instance_id,
                allow_private_network=allow_private_network,
                ca_bundle_name=ca_bundle_name,
                expected_configuration_generation=expected_configuration_generation,
            )
        except KeyError as exc:
            raise IssueIntegrationError("instance_not_found", 404) from exc
        except ValueError as exc:
            if "revision conflict" in str(exc):
                raise IssueIntegrationError("configuration_conflict", 409) from exc
            raise IssueIntegrationError("configuration_invalid", 422) from exc

    def status(self) -> dict[str, Any]:
        key_state = self.key_handoff.state
        projects = {project.id: project.name for project in self.store.list_projects()}
        instances = {instance.id: instance for instance in self.store.list_provider_instances()}
        connections: list[dict[str, Any]] = []
        repositories: list[dict[str, Any]] = []
        state_by_key = {}
        for connection, account, instance in self.store.list_issue_connections():
            connections.append(
                {
                    "id": connection.id,
                    "provider": instance.provider,
                    "instance_id": instance.id,
                    "base_url": instance.base_url,
                    "display_name": account.display_name,
                    "external_identity": account.external_identity,
                    "enabled": connection.enabled,
                    "identity_active": connection.identity_active,
                    "auth_state": connection.auth_state,
                    "error_code": connection.error_code,
                    "credential_state": self._credential_state(
                        instance.id,
                        "gitlab" if instance.provider == "gitlab" else "github_issues",
                        connection.credential_ref,
                        key_state,
                    ),
                    "project_credential_state": self._credential_state(
                        instance.id,
                        "github_projects",
                        connection.workflow_credential_ref,
                        key_state,
                        optional=True,
                    ),
                    "verified_permissions": list(connection.verified_permissions),
                }
            )
            for state in self.store.get_issue_repository_states_for_connection(connection.id):
                state_by_key[(connection.id, state.repository_id)] = state
            selections = self.store.issue_repository_selections(connection.id)
            for repository in self.store.list_issue_repositories(instance.id):
                mappings = self.store.get_issue_workflow_mappings(repository.id)
                selected = selections.get(repository.id, False)
                state = state_by_key.get((connection.id, repository.id))
                repositories.append(
                    {
                        "id": repository.id,
                        "connection_id": connection.id,
                        "instance_id": instance.id,
                        "provider": instance.provider,
                        "name": repository.name,
                        "external_id": repository.external_id,
                        "path": repository.path,
                        "web_path": repository.web_path,
                        "project_id": repository.project_id,
                        "project_name": projects.get(repository.project_id) if repository.project_id else None,
                        "workflow_kind": repository.workflow_kind,
                        "workflow_external_id": repository.workflow_external_id,
                        "workflow_mappings": [mapping.model_dump(mode="json") for mapping in mappings],
                        "configuration_revision": repository.configuration_revision,
                        "selected": selected,
                        "state": state.model_dump(mode="json") if state else None,
                    }
                )
        return {
            "key_status": key_state,
            "instances": [
                {
                    "id": instance.id,
                    "provider": instance.provider,
                    "base_url": instance.base_url,
                    "verified": instance.verified_at is not None,
                    "allow_private_network": instance.allow_private_network,
                    "ca_bundle_name": instance.ca_bundle_name,
                    "configuration_generation": instance.configuration_generation,
                }
                for instance in instances.values()
            ],
            "connections": connections,
            "projects": [{"id": project_id, "name": name} for project_id, name in projects.items()],
            "repositories": repositories,
            "workflow_mappings_available": [status.value for status in TaskStatus if status != TaskStatus.UNKNOWN],
        }

    def refresh_connection(self, connection_id: str) -> int:
        targets = [target for target in self.store.list_issue_sync_targets() if target.connection.id == connection_id]
        if not targets:
            raise IssueIntegrationError("no_selected_repositories", 409)
        if any(
            (retry := self.store.issue_principal_retry_after(target.instance.id, target.account.external_identity))
            is not None and retry > datetime.now(UTC)
            for target in targets
        ):
            raise IssueIntegrationError("provider_rate_limited", 429)
        completed = 0
        for target in targets:
            if self._sync_target(target, force=True):
                completed += 1
        return completed

    def _target_lock(self, instance_id: str, repository_id: str) -> threading.Lock:
        key = (instance_id, repository_id)
        with self._target_locks_lock:
            return self._target_locks.setdefault(key, threading.Lock())

    def _sync_target(self, target: IssueSyncTarget, *, force: bool = False) -> bool:
        lock = self._target_lock(target.instance.id, target.repository.id)
        with lock:
            instance = self.store.get_provider_instance(target.instance.id)
            connection = self.store.get_issue_connection(target.connection.id)
            repository = self.store.get_issue_repository(target.repository.id)
            if (
                instance is None
                or connection is None
                or repository is None
                or instance.verified_at is None
                or connection.account_id != target.account.id
                or not connection.enabled
                or not connection.identity_active
                or connection.auth_state != "connected"
                or not self.store.issue_repository_selections(connection.id).get(repository.id, False)
            ):
                return False
            state = next(
                (item for item in self.store.get_issue_repository_states(repository.id)
                 if item.connection_id == connection.id),
                None,
            )
            target = IssueSyncTarget(instance, target.account, connection, repository, state)
            now = datetime.now(UTC)
            retry = self.store.issue_principal_retry_after(
                target.instance.id, target.account.external_identity
            )
            if retry is not None and retry > now:
                return False
            policy_changed = state is None or (
                state.configuration_generation != instance.configuration_generation
                or state.identity_generation != instance.identity_generation
                or state.data_generation != instance.data_generation
                or state.connection_generation != connection.generation
                or state.repository_revision != repository.configuration_revision
            )
            if not force and not policy_changed and state is not None:
                last_attempt = state.issue_last_attempt_at
                if last_attempt is not None:
                    workflow_failure = (
                        state.workflow_phase == "error"
                        and state.workflow_error_code not in {"workflow_unconfigured", "workflow_unmapped"}
                    )
                    wait = (
                        _FAILURE_RETRY_SECONDS
                        if state.issue_phase == "error" or workflow_failure
                        else _ISSUE_POLL_SECONDS
                    )
                    if now - last_attempt < timedelta(seconds=wait):
                        return False
            cursor = self.store.get_issue_reconciliation_cursor(target.connection.id, target.repository.id)
            if (
                cursor.configuration_generation != instance.configuration_generation
                or cursor.identity_generation != instance.identity_generation
                or cursor.data_generation != instance.data_generation
                or cursor.connection_generation != connection.generation
                or cursor.repository_revision != repository.configuration_revision
                or (state is not None and cursor.selection_generation != state.selection_generation)
            ):
                return False
            read_result = None
            client: GitLabClient | GitHubClient | None = None
            error_code: str | None = None
            retry_after_at: datetime | None = None
            try:
                client = self._make_client(target.instance, target.connection)
                read_result = client.read_repository(target.repository)
            except IssueIntegrationError as exc:
                error_code = exc.code
            except ProviderAPIError as exc:
                error_code = exc.code
                retry_after_at = exc.retry_after_at
            except Exception as exc:
                logger.warning("Issue provider read failed (%s)", type(exc).__name__)
                error_code = "provider_unavailable"
            finally:
                if client is not None:
                    self._close_client(client)
            if read_result is None:
                read_result = _failed_repository_read(
                    error_code or "provider_unavailable",
                    retry_after_at=retry_after_at,
                )
            batch = IssueRepositoryBatch(
                connection_id=target.connection.id,
                repository_id=target.repository.id,
                configuration_generation=cursor.configuration_generation,
                identity_generation=cursor.identity_generation,
                data_generation=cursor.data_generation,
                connection_generation=cursor.connection_generation,
                attempt_generation=cursor.attempt_generation,
                commit_generation=cursor.commit_generation,
                selection_generation=cursor.selection_generation,
                repository_revision=cursor.repository_revision,
                attempted_at=now,
                retry_after_at=read_result.retry_after_at,
                facts=read_result.facts,
                issues_complete=read_result.issues_complete,
                workflow_complete=read_result.workflow_complete,
                eligibility_complete=read_result.eligibility_complete,
                issue_error_code=read_result.issue_error_code,
                workflow_error_code=read_result.workflow_error_code,
            )
            committed = self.store.reconcile_issue_repository(batch)
            if committed and read_result.issue_error_code == "authorization_expired":
                current = self.store.get_issue_connection(target.connection.id)
                if current is not None and current.auth_state == "connected":
                    self.store.save_issue_connection(
                        current.model_copy(update={"auth_state": "expired", "error_code": "authorization_expired"})
                    )
            elif committed and read_result.workflow_error_code == "authorization_expired":
                current = self.store.get_issue_connection(target.connection.id)
                if current is not None and current.auth_state == "connected":
                    self.store.save_issue_connection(
                        current.model_copy(update={"error_code": "project_credential_expired"})
                    )
            return committed

    async def start(self) -> None:
        if self._scheduler is not None:
            return
        self._wake = asyncio.Event()
        self._stop = asyncio.Event()
        await asyncio.to_thread(self._drain_cleanup)
        self._scheduler = asyncio.create_task(self._run_scheduler(), name="issue-integrations-sync")

    async def stop(self) -> None:
        if self._scheduler is None:
            return
        assert self._stop is not None
        self._stop.set()
        if self._wake is not None:
            self._wake.set()
        await self._scheduler
        self._scheduler = None
        self._stop = None
        self._wake = None

    def wake(self) -> None:
        if self._wake is not None:
            self._wake.set()

    async def _run_scheduler(self) -> None:
        assert self._wake is not None and self._stop is not None
        while not self._stop.is_set():
            try:
                await asyncio.to_thread(self._sync_due)
            except Exception as exc:
                logger.warning("Issue synchronization pass failed (%s)", type(exc).__name__)
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=_ISSUE_POLL_SECONDS)
            except TimeoutError:
                pass
            self._wake.clear()

    def _sync_due(self) -> None:
        self._drain_cleanup()
        for target in self.store.list_issue_sync_targets():
            if self._stop is not None and self._stop.is_set():
                return
            try:
                self._sync_target(target)
            except Exception as exc:
                logger.warning("Issue repository synchronization failed (%s)", type(exc).__name__)

    def resume_cleanup(self) -> bool:
        return self._drain_cleanup()


def _failed_repository_read(
    code: str, *, retry_after_at: datetime | None = None
) -> RepositoryRead:
    return RepositoryRead(
        facts=(),
        issues_complete=False,
        workflow_complete=False,
        eligibility_complete=False,
        issue_error_code=code,
        workflow_error_code=code,
        retry_after_at=retry_after_at,
    )
