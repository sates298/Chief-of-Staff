from __future__ import annotations

import json
import logging
from typing import Literal

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from app.api.integrations import (
    _COOKIE_NAME,
    _canonical_origin,
    _host_is_canonical,
    _origin_is_canonical,
    _safe_headers,
    _set_session_cookie,
    _wrong_host,
)
from app.domain.issues import IssueWorkflowMapping
from app.integrations.issues.service import IssueIntegrationError, IssueIntegrationService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/integrations/issues", tags=["issue integrations"])


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ConnectBody(_Body):
    provider: Literal["github", "gitlab"]
    base_url: str = Field(min_length=8, max_length=2048)
    api_root: str = Field(min_length=8, max_length=2048)
    web_root: str = Field(min_length=8, max_length=2048)
    issue_token: str = Field(min_length=1, max_length=8192)
    project_token: str | None = Field(default=None, max_length=8192)
    allow_private_network: bool = False
    ca_bundle_name: str | None = Field(default=None, max_length=255)


class ProjectCredentialBody(_Body):
    token: str = Field(min_length=1, max_length=8192)


class DiscoverBody(_Body):
    connection_id: str = Field(min_length=1, max_length=64)


class WorkflowBody(DiscoverBody):
    external_id: str = Field(min_length=1, max_length=512)
    path: str = Field(min_length=1, max_length=1024)

class NetworkPolicyBody(_Body):
    allow_private_network: bool
    ca_bundle_name: str | None = Field(default=None, max_length=255)
    expected_configuration_generation: int = Field(ge=0)


class ConfigureBody(WorkflowBody):
    project_id: str | None = Field(default=None, max_length=64)
    new_project_name: str | None = Field(default=None, max_length=160)
    workflow_kind: Literal["github_project_v2", "gitlab_board", "gitlab_native"] | None = None
    workflow_external_id: str | None = Field(default=None, max_length=1024)
    workflow_mappings: list[IssueWorkflowMapping] = Field(default_factory=list)
    expected_revision: int | None = Field(default=None, ge=1)

class SelectionBody(_Body):
    connection_id: str = Field(min_length=1, max_length=64)
    repository_id: str = Field(min_length=1, max_length=64)
    enabled: bool


def _service(request: Request) -> IssueIntegrationService:
    return request.app.state.issue_service


def _error(code: str, status_code: int = 400) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status_code, headers=_safe_headers())


def _error_response(error: IssueIntegrationError) -> JSONResponse:
    return _error(error.code, error.status_code)


def _cookie_session(request: Request) -> str | None:
    return request.cookies.get(_COOKIE_NAME)


def _csrf_ok(request: Request) -> bool:
    csrf = request.headers.get("x-csrf-token")
    return bool(
        csrf
        and request.app.state.google_accounts.csrf_matches(_cookie_session(request), csrf)
    )


def _request_header_ok(request: Request) -> bool:
    return request.headers.get("x-cos-request") == "integrations"


async def _read_body(request: Request) -> bytes | None:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        return None
    declared = request.headers.get("content-length")
    if declared and (not declared.isdigit() or int(declared) > 32768):
        return None
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 32768:
            return None
        body.extend(chunk)
    return bytes(body)


async def _validated_body(request: Request, model: type[_Body]) -> _Body | JSONResponse:
    raw = await _read_body(request)
    if raw is None:
        return _error("configuration_invalid", 422)
    try:
        return model.model_validate(json.loads(raw))
    except (json.JSONDecodeError, ValidationError, TypeError, ValueError):
        return _error("configuration_invalid", 422)


def _guard(request: Request, *, mutation: bool) -> Response | None:
    if not _host_is_canonical(request):
        return _wrong_host(request)
    if request.headers.get("origin") is not None and not _origin_is_canonical(request):
        return _error("origin_rejected", 403)
    if not _request_header_ok(request):
        return _error("integration_request_header_required", 403)
    if mutation and (not _origin_is_canonical(request) or not _csrf_ok(request)):
        return _error("csrf_rejected", 403)
    return None


def _connection_json(connection) -> dict[str, object]:
    return {
        "id": connection.id,
        "auth_state": connection.auth_state,
        "enabled": connection.enabled,
        "identity_active": connection.identity_active,
        "error_code": connection.error_code,
    }


@router.get("")
def status(request: Request) -> Response:
    rejected = _guard(request, mutation=False)
    if rejected is not None:
        return rejected
    try:
        session_id, csrf_token, _ = request.app.state.google_accounts.browser_session(
            _cookie_session(request)
        )
        payload = _service(request).status()
    except Exception as exc:
        logger.warning("Issue integration status unavailable (%s)", type(exc).__name__)
        return _error("integration_unavailable", 503)
    response = JSONResponse(
        {"canonical_origin": _canonical_origin(request), "csrf_token": csrf_token, **payload},
        headers={**_safe_headers(), "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'"},
    )
    _set_session_cookie(response, request, session_id)
    return response



@router.put("/instances/{instance_id}/network-policy")
async def update_network_policy(request: Request, instance_id: str) -> Response:
    rejected = _guard(request, mutation=True)
    if rejected is not None:
        return rejected
    body = await _validated_body(request, NetworkPolicyBody)
    if isinstance(body, Response):
        return body
    try:
        instance = await run_in_threadpool(
            _service(request).update_network_policy,
            instance_id,
            allow_private_network=body.allow_private_network,
            ca_bundle_name=body.ca_bundle_name,
            expected_configuration_generation=body.expected_configuration_generation,
        )
        _service(request).wake()
    except IssueIntegrationError as exc:
        return _error_response(exc)
    except Exception as exc:
        logger.warning("Provider network policy update failed (%s)", type(exc).__name__)
        return _error("integration_unavailable", 503)
    return JSONResponse(
        {
            "instance_id": instance.id,
            "allow_private_network": instance.allow_private_network,
            "ca_bundle_name": instance.ca_bundle_name,
            "configuration_generation": instance.configuration_generation,
        },
        headers=_safe_headers(),
    )
@router.post("/connections")
async def connect(request: Request) -> Response:
    rejected = _guard(request, mutation=True)
    if rejected is not None:
        return rejected
    body = await _validated_body(request, ConnectBody)
    if isinstance(body, Response):
        return body
    try:
        connection = await run_in_threadpool(
            _service(request).connect,
            provider=body.provider,
            base_url=body.base_url,
            api_root=body.api_root,
            web_root=body.web_root,
            issue_token=body.issue_token,
            project_token=body.project_token,
            allow_private_network=body.allow_private_network,
            ca_bundle_name=body.ca_bundle_name,
        )
        _service(request).wake()
    except IssueIntegrationError as exc:
        return _error_response(exc)
    except Exception as exc:
        logger.warning("Issue provider connection failed (%s)", type(exc).__name__)
        return _error("integration_unavailable", 503)
    return JSONResponse(_connection_json(connection), status_code=201, headers=_safe_headers())


@router.post("/connections/{connection_id}/github-project-credential")
async def add_project_credential(request: Request, connection_id: str) -> Response:
    rejected = _guard(request, mutation=True)
    if rejected is not None:
        return rejected
    body = await _validated_body(request, ProjectCredentialBody)
    if isinstance(body, Response):
        return body
    try:
        connection = await run_in_threadpool(
            _service(request).add_github_project_credential, connection_id, body.token
        )
        _service(request).wake()
    except IssueIntegrationError as exc:
        return _error_response(exc)
    except Exception as exc:
        logger.warning("GitHub Project credential setup failed (%s)", type(exc).__name__)
        return _error("integration_unavailable", 503)
    return JSONResponse(_connection_json(connection), headers=_safe_headers())


@router.post("/repositories/discover")
async def discover(request: Request) -> Response:
    rejected = _guard(request, mutation=True)
    if rejected is not None:
        return rejected
    body = await _validated_body(request, DiscoverBody)
    if isinstance(body, Response):
        return body
    try:
        candidates = await run_in_threadpool(_service(request).discover_repositories, body.connection_id)
    except IssueIntegrationError as exc:
        return _error_response(exc)
    except Exception as exc:
        logger.warning("Issue repository discovery failed (%s)", type(exc).__name__)
        return _error("integration_unavailable", 503)
    return JSONResponse(
        {"repositories": [candidate.__dict__ for candidate in candidates]},
        headers=_safe_headers(),
    )


@router.post("/workflows/discover")
async def discover_workflows(request: Request) -> Response:
    rejected = _guard(request, mutation=True)
    if rejected is not None:
        return rejected
    body = await _validated_body(request, WorkflowBody)
    if isinstance(body, Response):
        return body
    try:
        discovery = await run_in_threadpool(
            _service(request).discover_workflows,
            body.connection_id,
            body.external_id,
            body.path,
        )
    except IssueIntegrationError as exc:
        return _error_response(exc)
    except Exception as exc:
        logger.warning("Issue workflow discovery failed (%s)", type(exc).__name__)
        return _error("integration_unavailable", 503)
    return JSONResponse(
        {
            "workflows": [
                {
                    "kind": option.kind,
                    "external_id": option.external_id,
                    "label": option.label,
                    "scope": option.scope,
                    "values": [value.__dict__ for value in option.values],
                }
                for option in discovery.workflows
            ],
            "diagnostics": list(discovery.diagnostics),
        },
        headers=_safe_headers(),
    )


@router.put("/repositories/configuration")
async def configure_repository(request: Request) -> Response:
    rejected = _guard(request, mutation=True)
    if rejected is not None:
        return rejected
    body = await _validated_body(request, ConfigureBody)
    if isinstance(body, Response):
        return body
    try:
        repository = await run_in_threadpool(
            _service(request).configure_repository,
            connection_id=body.connection_id,
            external_id=body.external_id,
            path=body.path,
            project_id=body.project_id,
            new_project_name=body.new_project_name,
            workflow_kind=body.workflow_kind,
            workflow_external_id=body.workflow_external_id,
            workflow_mappings=tuple(body.workflow_mappings),
            expected_revision=body.expected_revision,
        )
        _service(request).wake()
    except IssueIntegrationError as exc:
        return _error_response(exc)
    except Exception as exc:
        logger.warning("Issue repository configuration failed (%s)", type(exc).__name__)
        return _error("integration_unavailable", 503)
    return JSONResponse(repository.model_dump(mode="json"), headers=_safe_headers())


@router.put("/repositories/selection")
async def select_repository(request: Request) -> Response:
    rejected = _guard(request, mutation=True)
    if rejected is not None:
        return rejected
    body = await _validated_body(request, SelectionBody)
    if isinstance(body, Response):
        return body
    try:
        await run_in_threadpool(
            _service(request).set_selection,
            body.connection_id,
            body.repository_id,
            body.enabled,
        )
        _service(request).wake()
    except IssueIntegrationError as exc:
        return _error_response(exc)
    except Exception as exc:
        logger.warning("Issue repository selection failed (%s)", type(exc).__name__)
        return _error("integration_unavailable", 503)
    return JSONResponse({"selected": body.enabled}, headers=_safe_headers())


@router.post("/connections/{connection_id}/refresh")
async def refresh(request: Request, connection_id: str) -> Response:
    rejected = _guard(request, mutation=True)
    if rejected is not None:
        return rejected
    try:
        count = await run_in_threadpool(_service(request).refresh_connection, connection_id)
    except IssueIntegrationError as exc:
        return _error_response(exc)
    except Exception as exc:
        logger.warning("Issue refresh failed (%s)", type(exc).__name__)
        return _error("integration_unavailable", 503)
    return JSONResponse({"repositories_attempted": count}, headers=_safe_headers())


@router.delete("/connections/{connection_id}")
async def disconnect(request: Request, connection_id: str) -> Response:
    rejected = _guard(request, mutation=True)
    if rejected is not None:
        return rejected
    try:
        await run_in_threadpool(_service(request).disconnect, connection_id)
    except IssueIntegrationError as exc:
        return _error_response(exc)
    except Exception as exc:
        logger.warning("Issue provider disconnect failed (%s)", type(exc).__name__)
        return _error("integration_unavailable", 503)
    _service(request).wake()
    status = _service(request).status()
    connection = next((item for item in status["connections"] if item["id"] == connection_id), None)
    local_status = "delete_failed" if connection and connection["error_code"] == "local_delete_failed" else "removed"
    response_code = 503 if local_status == "delete_failed" else 200
    return JSONResponse({"local_status": local_status}, status_code=response_code, headers=_safe_headers())
