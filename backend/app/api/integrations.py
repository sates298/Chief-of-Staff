from __future__ import annotations

import hmac
import json
import logging
import os
import re
import secrets
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.api.local_security import (
    COOKIE_NAME as _COOKIE_NAME,
    canonical_origin as _canonical_origin,
    host_is_canonical as _host_is_canonical,
    origin_is_canonical as _origin_is_canonical,
    safe_headers as _safe_headers,
    set_session_cookie as _set_session_cookie,
    wrong_host_response as _wrong_host,
)

from app.security.google_accounts import AuthorizationFailure
from app.domain.common import Availability, SourcePhase
from app.domain.tasknotes import (
    TASKNOTES_PRESET_VERSION,
    TaskNotesConfiguration,
    TaskNotesMappings,
    TaskNotesStatus,
    tasknotes_v1_mappings,
)
from app.persistence.sqlite import (
    TaskNotesRevisionConflict,
    TaskNotesRootConflict,
    TaskNotesSourceLimitReached,
)

_TASKNOTES_COOKIE_NAME = "cos-tasknotes-session"


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/integrations", tags=["integrations"])
_CALLBACK_PATH = "/api/integrations/google/callback"
_RESULT_CODES = {
    "connected",
    "authorization_denied",
    "authorization_state_invalid",
    "authorization_response_invalid",
    "authorization_failed",
    "authorization_unavailable",
    "identity_token_invalid",
    "required_scopes_missing",
    "wrong_account",
    "refresh_token_missing",
    "credential_store_locked",
    "credential_store_unavailable",
    "client_config_missing",
    "client_config_unavailable",
    "provider_unavailable",
    "provider_response_invalid",
    "workspace_policy_blocked",
    "invalid_grant",
    "local_delete_failed",
    "authorization_persistence_failed",
    "account_unavailable",
    "account_not_found",
    "account_metadata_unavailable",
    "browser_session_missing",
    "browser_session_expired",
    "browser_session_capacity",
    "integration_request_header_required",
    "reconnect_required",
    "policy_blocked",
    "integration_unavailable",
    "canonical_host_required",
    "origin_rejected",
    "csrf_rejected",
    "configuration_invalid",
    "tasknotes_configuration_unavailable",
    "tasknotes_revision_conflict",
    "tasknotes_roots_overlap",
    "tasknotes_source_limit",
    "tasknotes_source_not_found",
}
_CALLBACK_QUERY_KEYS = {
    "state",
    "code",
    "error",
    "error_subtype",
    "error_description",
    "error_uri",
    "scope",
    "authuser",
    "prompt",
    "hd",
    "iss",
}


def _service(request: Request) -> GoogleAccountService:
    return request.app.state.google_accounts



def _error(code: str, status_code: int = 400) -> JSONResponse:
    safe_code = code if code in _RESULT_CODES else "integration_unavailable"
    return JSONResponse({"error": safe_code}, status_code=status_code, headers=_safe_headers())


def _result_redirect(request: Request, result: str) -> RedirectResponse:
    safe_result = result if result in _RESULT_CODES else "authorization_failed"
    location = f"{_canonical_origin(request)}/integrations?{urlencode({'result': safe_result})}"
    response = RedirectResponse(location, status_code=303, headers=_safe_headers())
    response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    return response




@router.get("")
def integrations_status(request: Request) -> Response:
    if not _host_is_canonical(request):
        return _wrong_host(request)
    if request.headers.get("x-cos-request") != "integrations":
        return _error("integration_request_header_required", 403)
    service = _service(request)
    try:
        session_id, csrf_token, _ = service.browser_session(
            request.cookies.get(_COOKIE_NAME)
        )
    except AuthorizationFailure as error:
        status_code = 429 if error.code == "browser_session_capacity" else 503
        return _error(error.code, status_code)
    try:
        key_status, client_configured, accounts = service.status()
    except AuthorizationFailure as error:
        return _error(error.code, 503)
    except Exception:
        logger.warning("Integration status unavailable")
        return _error("integration_unavailable", 503)
    response = JSONResponse(
        {
            "canonical_origin": _canonical_origin(request),
            "csrf_token": csrf_token,
            "vault_status": key_status,
            "client_configured": client_configured,
            "accounts": [
                {
                    "id": account.id,
                    "display_name": account.display_name,
                    "authorization_status": account.authorization_status,
                    "credential_status": account.credential_status,
                    "capabilities": list(account.capabilities),
                    "last_error_code": account.last_error_code,
                    "revocation_unconfirmed": account.revocation_unconfirmed,
                }
                for account in accounts
            ],
        },
        headers=_safe_headers(),
    )
    _set_session_cookie(response, request, session_id)
    return response


async def _read_csrf_form(request: Request) -> tuple[str, str | None] | None:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/x-www-form-urlencoded":
        return None
    declared_size = request.headers.get("content-length")
    if declared_size and (not declared_size.isdigit() or int(declared_size) > 2048):
        return None
    chunks = bytearray()
    async for chunk in request.stream():
        if len(chunks) + len(chunk) > 2048:
            return None
        chunks.extend(chunk)
    try:
        values = parse_qs(chunks.decode("ascii"), keep_blank_values=True, strict_parsing=True)
    except (UnicodeDecodeError, ValueError):
        return None
    if set(values) not in ({"csrf_token"}, {"csrf_token", "account_id"}):
        return None
    if any(len(items) != 1 for items in values.values()):
        return None
    csrf_token = values["csrf_token"][0]
    account_id = values.get("account_id", [None])[0]
    if not csrf_token or len(csrf_token) > 128 or (account_id and len(account_id) > 64):
        return None
    return csrf_token, account_id


@router.post("/google/authorize")
async def authorize_google(request: Request) -> Response:
    if not _host_is_canonical(request):
        return _wrong_host(request)
    if not _origin_is_canonical(request):
        return _error("origin_rejected", 403)
    form = await _read_csrf_form(request)
    session_id = request.cookies.get(_COOKIE_NAME)
    service = _service(request)
    # The service lock can be held across Google network I/O; never take it on the event loop.
    if (
        form is None
        or session_id is None
        or not await run_in_threadpool(service.csrf_matches, session_id, form[0])
    ):
        return _error("csrf_rejected", 403)
    account_id = form[1]
    if account_id:
        try:
            if str(uuid.UUID(account_id)) != account_id:
                return _error("account_not_found", 404)
        except ValueError:
            return _error("account_not_found", 404)
    try:
        url = await run_in_threadpool(service.begin_authorization, session_id, account_id)
    except AuthorizationFailure as error:
        return _result_redirect(request, error.code)
    except Exception:
        logger.warning("Google authorization could not be started")
        return _result_redirect(request, "authorization_failed")
    response = RedirectResponse(url, status_code=303, headers=_safe_headers())
    _set_session_cookie(response, request, session_id)
    return response


@router.get("/google/callback")
def google_callback(request: Request) -> Response:
    if not _host_is_canonical(request):
        return _wrong_host(request)
    query: dict[str, str] = {}
    for key, value in request.query_params.multi_items():
        if key not in _CALLBACK_QUERY_KEYS or key in query:
            return _result_redirect(request, "authorization_response_invalid")
        query[key] = value
    state = query.get("state", "")
    code = query.get("code")
    error = query.get("error")
    if (
        not state
        or len(state) > 256
        or (code is not None and len(code) > 4096)
        or (error is not None and len(error) > 128)
        or len(query.get("error_subtype", "")) > 128
        or any(len(value) > 2048 for value in query.values())
    ):
        return _result_redirect(request, "authorization_response_invalid")
    if (code is None) == (error is None):
        return _result_redirect(request, "authorization_response_invalid")
    try:
        result = _service(request).complete_callback(
            request.cookies.get(_COOKIE_NAME),
            state=state,
            code=code,
            error=error,
            error_subtype=query.get("error_subtype"),
        )
    except AuthorizationFailure as failure:
        result = failure.code
    except Exception:
        logger.warning("Google callback failed with an internal error")
        result = "authorization_failed"
    return _result_redirect(request, result)


@router.delete("/accounts/{account_id}")
def disconnect_google(request: Request, account_id: str) -> Response:
    if not _host_is_canonical(request):
        return _wrong_host(request)
    if not _origin_is_canonical(request):
        return _error("origin_rejected", 403)
    try:
        if str(uuid.UUID(account_id)) != account_id:
            return _error("account_not_found", 404)
    except ValueError:
        return _error("account_not_found", 404)
    if not _service(request).csrf_matches(
        request.cookies.get(_COOKIE_NAME), request.headers.get("x-csrf-token")
    ):
        return _error("csrf_rejected", 403)
    try:
        local_deleted, remote_confirmed = _service(request).disconnect(account_id)
    except AuthorizationFailure as error:
        return _error(error.code, 404 if error.code == "account_not_found" else 503)
    except Exception:
        logger.warning("Google account disconnect failed")
        return _error("integration_unavailable", 503)
    if not local_deleted:
        return _error("local_delete_failed", 503)
    return JSONResponse(
        {
            "local_status": "removed",
            "remote_revocation": "confirmed" if remote_confirmed else "unconfirmed",
        },
        headers=_safe_headers(),
    )


def _tasknotes_source_status(
    request: Request, stored: object
) -> TaskNotesStatus:
    configuration = stored.configuration
    runtime = request.app.state.config.tasknotes_runtime
    states = (
        request.app.state.store.task_source_states(
            configuration.source_key, stored.scope_id, datetime.now(UTC)
        )
        if configuration.source_key is not None
        else ()
    )
    state = next(
        (
            item
            for item in states
            if item.connection_id == f"tasknotes:{configuration.source_key or 'source'}"
        ),
        None,
    )
    if not configuration.enabled:
        availability = Availability.DISABLED
        readiness = "disabled"
    elif state is None:
        availability = Availability.PENDING
        readiness = "pending"
    elif state.phase == SourcePhase.PENDING:
        availability = (
            Availability.PARTIAL
            if state.last_success_at is not None
            else Availability.PENDING
        )
        readiness = "partial" if state.last_success_at is not None else "pending"
    elif state.phase == SourcePhase.READY and not state.stale:
        availability = Availability.READY
        readiness = "ready"
    elif state.last_success_at is not None:
        availability = Availability.PARTIAL
        readiness = "partial"
    elif state.phase == SourcePhase.ERROR:
        availability = Availability.UNAVAILABLE
        readiness = {
            "task_root_mount_required": "mount_required",
            "task_root_mount_mismatch": "mount_mismatch",
            "task_root_mount_unavailable": "task_root_unavailable",
            "task_root_unavailable": "task_root_unavailable",
            "dependency_archive_mount_required": "dependency_archive_unavailable",
            "dependency_archive_mount_mismatch": "dependency_archive_unavailable",
            "dependency_archive_mount_unavailable": "dependency_archive_unavailable",
            "dependency_archive_unavailable": "dependency_archive_unavailable",
            "configuration_incomplete": "configuration_incomplete",
        }.get(state.error_code, "unavailable")
    else:
        availability = Availability.PENDING
        readiness = "pending"
    error_code = state.error_code if state is not None else None
    if not configuration.enabled or runtime == "host":
        mount_status = "not_applicable"
    elif error_code == "task_root_mount_mismatch":
        mount_status = "mismatch"
    elif error_code == "task_root_mount_required":
        mount_status = "required"
    elif state is not None and state.phase == SourcePhase.READY:
        mount_status = "mounted"
    else:
        mount_status = "unavailable"
    return TaskNotesStatus(
        integration_id=stored.integration_id,
        revision=stored.revision,
        preset_version=stored.preset_version,
        configuration=configuration,
        readiness=readiness,
        availability=availability,
        runtime=runtime,
        mount_status=mount_status,
        last_attempt_at=state.last_attempt_at if state is not None else None,
        last_success_at=state.last_success_at if state is not None else None,
        stale=state.stale if state is not None else False,
        error_code=error_code,
    )


def _tasknotes_aggregate_availability(
    statuses: list[TaskNotesStatus],
) -> Availability:
    if not statuses:
        return Availability.NOT_CONFIGURED
    enabled = [status for status in statuses if status.availability != Availability.DISABLED]
    if not enabled:
        return Availability.DISABLED
    if all(status.availability == Availability.READY for status in enabled):
        return Availability.READY
    if any(
        status.availability in {Availability.READY, Availability.PARTIAL}
        for status in enabled
    ):
        return Availability.PARTIAL
    if any(status.availability == Availability.UNAVAILABLE for status in enabled):
        return Availability.UNAVAILABLE
    return Availability.PENDING


def _tasknotes_read_guard(request: Request) -> Response | None:
    if not _host_is_canonical(request):
        return _wrong_host(request)
    if request.headers.get("x-cos-request") != "integrations":
        return _error("integration_request_header_required", 403)
    origin = request.headers.get("origin")
    if origin is not None and not _origin_is_canonical(request):
        return _error("origin_rejected", 403)
    return None


def _tasknotes_write_guard(request: Request) -> Response | None:
    if not _host_is_canonical(request):
        return _wrong_host(request)
    if not _origin_is_canonical(request):
        return _error("origin_rejected", 403)
    if request.headers.get("x-cos-request") != "integrations":
        return _error("integration_request_header_required", 403)
    if not _tasknotes_csrf_matches(request):
        return _error("csrf_rejected", 403)
    return None


def _tasknotes_csrf_token(request: Request) -> str:
    existing = request.cookies.get(_TASKNOTES_COOKIE_NAME, "")
    return existing if re.fullmatch(r"[A-Za-z0-9_-]{43}", existing) else secrets.token_urlsafe(32)


def _set_tasknotes_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        key=_TASKNOTES_COOKIE_NAME,
        value=token,
        max_age=30 * 60,
        httponly=True,
        secure=urlsplit(_canonical_origin(request)).scheme == "https",
        samesite="strict",
        path="/",
    )


def _tasknotes_csrf_matches(request: Request) -> bool:
    cookie = request.cookies.get(_TASKNOTES_COOKIE_NAME, "")
    header = request.headers.get("x-csrf-token", "")
    return bool(
        re.fullmatch(r"[A-Za-z0-9_-]{43}", cookie)
        and re.fullmatch(r"[A-Za-z0-9_-]{43}", header)
        and hmac.compare_digest(cookie, header)
    )


async def _tasknotes_request_body(request: Request) -> bytes | None:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        return None
    declared_size = request.headers.get("content-length")
    if declared_size and (not declared_size.isdigit() or int(declared_size) > 32768):
        return None
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 32768:
            return None
        body.extend(chunk)
    return bytes(body)


def _tasknotes_json_body(raw: bytes) -> dict[str, object] | None:
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _tasknotes_configuration_with_nested_archive_exclusion(
    configuration: TaskNotesConfiguration,
    *,
    previous: TaskNotesConfiguration | None = None,
    preserve_previous_exclusions: bool = False,
) -> TaskNotesConfiguration:
    exclusions = list(configuration.excluded_relative_paths)

    def nested_archive_relative(
        candidate: TaskNotesConfiguration | None,
    ) -> str | None:
        if (
            candidate is None
            or candidate.task_root is None
            or candidate.dependency_archive_root is None
        ):
            return None
        task_root = os.path.normpath(candidate.task_root)
        archive_root = os.path.normpath(candidate.dependency_archive_root)
        try:
            relative = Path(archive_root).relative_to(Path(task_root))
        except ValueError:
            return None
        if not relative.parts:
            raise ValueError("archive root cannot equal the task root")
        return relative.as_posix()

    previous_exclusion = nested_archive_relative(previous)
    current_exclusion = nested_archive_relative(configuration)
    if (
        previous_exclusion is not None
        and previous_exclusion != current_exclusion
        and previous_exclusion in exclusions
        and not preserve_previous_exclusions
    ):
        exclusions.remove(previous_exclusion)
    if current_exclusion is not None and current_exclusion not in exclusions:
        exclusions.append(current_exclusion)
    if exclusions == configuration.excluded_relative_paths:
        return configuration
    return configuration.model_copy(update={"excluded_relative_paths": exclusions})


def _tasknotes_mappings_preset(
    mappings: TaskNotesMappings, timezone: str | None
) -> str:
    expected = tasknotes_v1_mappings(timezone or "Europe/Warsaw")
    return TASKNOTES_PRESET_VERSION if mappings == expected else "custom"


def _tasknotes_status_response(
    request: Request, stored: object, csrf_token: str
) -> JSONResponse:
    status = _tasknotes_source_status(request, stored)
    response = JSONResponse(
        {
            "canonical_origin": _canonical_origin(request),
            "csrf_token": csrf_token,
            **status.model_dump(mode="json"),
        },
        headers={
            **_safe_headers(),
            "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
        },
    )
    _set_tasknotes_cookie(response, request, csrf_token)
    return response


def _tasknotes_defaults(request: Request) -> dict[str, object]:
    timezone = request.app.state.config.timezone or "Europe/Warsaw"
    return {
        "preset_version": TASKNOTES_PRESET_VERSION,
        "timezone": timezone,
        "mappings": tasknotes_v1_mappings(timezone).model_dump(mode="json"),
    }


@router.get("/tasknotes")
def tasknotes_status(request: Request) -> Response:
    denied = _tasknotes_read_guard(request)
    if denied is not None:
        return denied
    try:
        stored_sources = request.app.state.store.tasknotes_configurations()
        statuses = [
            _tasknotes_source_status(request, stored) for stored in stored_sources
        ]
        csrf_token = _tasknotes_csrf_token(request)
        response = JSONResponse(
            {
                "canonical_origin": _canonical_origin(request),
                "csrf_token": csrf_token,
                "runtime": request.app.state.config.tasknotes_runtime,
                "availability": _tasknotes_aggregate_availability(statuses).value,
                "sources": [status.model_dump(mode="json") for status in statuses],
            },
            headers={
                **_safe_headers(),
                "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
            },
        )
        _set_tasknotes_cookie(response, request, csrf_token)
        return response
    except Exception:
        logger.warning("TaskNotes integration status unavailable")
        return _error("tasknotes_configuration_unavailable", 503)


@router.get("/tasknotes/defaults")
def tasknotes_defaults(request: Request) -> Response:
    denied = _tasknotes_read_guard(request)
    if denied is not None:
        return denied
    try:
        return JSONResponse(_tasknotes_defaults(request), headers=_safe_headers())
    except Exception:
        logger.warning("TaskNotes defaults unavailable")
        return _error("tasknotes_configuration_unavailable", 503)


@router.get("/tasknotes/{integration_id:path}")
def tasknotes_source(request: Request, integration_id: str) -> Response:
    denied = _tasknotes_read_guard(request)
    if denied is not None:
        return denied
    try:
        stored = request.app.state.store.tasknotes_configuration(integration_id)
    except Exception:
        logger.warning("TaskNotes source status unavailable")
        return _error("tasknotes_configuration_unavailable", 503)
    if stored is None:
        return _error("tasknotes_source_not_found", 404)
    return _tasknotes_status_response(request, stored, _tasknotes_csrf_token(request))


def _tasknotes_create_configuration(
    payload: dict[str, object],
    *,
    source_key: str,
    timezone: str | None,
) -> tuple[TaskNotesConfiguration, str]:
    allowed = {
        "task_root",
        "dependency_archive_root",
        "dependency_archive_prefix",
        "archive_relative_path",
        "excluded_relative_paths",
        "display_name",
        "vault_name",
        "source_relative_prefix",
        "installed_version",
        "mapping_overrides",
    }
    if set(payload) - allowed or not isinstance(payload.get("task_root"), str):
        raise ValueError("invalid TaskNotes source fields")
    mappings = tasknotes_v1_mappings(timezone or "Europe/Warsaw").model_dump()
    overrides = payload.get("mapping_overrides", {})
    if not isinstance(overrides, dict) or set(overrides) - set(mappings):
        raise ValueError("invalid TaskNotes mapping overrides")
    mappings.update(overrides)
    configuration_values: dict[str, object] = {
        key: payload[key]
        for key in allowed - {"mapping_overrides"}
        if key in payload
    }
    configuration_values.update(
        {
            "enabled": True,
            "source_key": source_key,
            "mappings": mappings,
        }
    )
    configuration = TaskNotesConfiguration.model_validate(configuration_values)
    if not configuration.has_required_mappings:
        raise ValueError("resolved TaskNotes mappings are incomplete")
    configuration = _tasknotes_configuration_with_nested_archive_exclusion(configuration)
    return configuration, _tasknotes_mappings_preset(configuration.mappings, timezone)


@router.post("/tasknotes")
async def create_tasknotes_source(request: Request) -> Response:
    denied = _tasknotes_write_guard(request)
    if denied is not None:
        return denied
    body = await _tasknotes_request_body(request)
    payload = _tasknotes_json_body(body) if body is not None else None
    if payload is None:
        return _error("configuration_invalid", 422)
    integration_id = f"tasknotes-{uuid.uuid4().hex}"
    try:
        configuration, preset_version = _tasknotes_create_configuration(
            payload,
            source_key=integration_id,
            timezone=request.app.state.config.timezone,
        )
        stored = await run_in_threadpool(
            request.app.state.store.create_tasknotes_configuration,
            integration_id,
            configuration,
            preset_version=preset_version,
        )
    except ValidationError:
        return _error("configuration_invalid", 422)
    except ValueError:
        return _error("configuration_invalid", 422)
    except TaskNotesRootConflict:
        return _error("tasknotes_roots_overlap", 409)
    except TaskNotesSourceLimitReached:
        return _error("tasknotes_source_limit", 409)
    except Exception:
        logger.warning("TaskNotes source could not be created")
        return _error("tasknotes_configuration_unavailable", 503)
    return _tasknotes_status_response(
        request, stored, _tasknotes_csrf_token(request)
    )


@router.patch("/tasknotes/{integration_id:path}")
async def update_tasknotes_source(request: Request, integration_id: str) -> Response:
    denied = _tasknotes_write_guard(request)
    if denied is not None:
        return denied
    body = await _tasknotes_request_body(request)
    payload = _tasknotes_json_body(body) if body is not None else None
    if payload is None or set(payload) - {
        "revision",
        "enabled",
        "task_root",
        "dependency_archive_root",
        "dependency_archive_prefix",
        "archive_relative_path",
        "excluded_relative_paths",
        "display_name",
        "vault_name",
        "source_relative_prefix",
        "installed_version",
        "mappings",
        "reset_mappings",
    }:
        return _error("configuration_invalid", 422)
    revision = payload.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        return _error("configuration_invalid", 422)
    stored = await run_in_threadpool(
        request.app.state.store.tasknotes_configuration, integration_id
    )
    if stored is None:
        return _error("tasknotes_source_not_found", 404)
    reset = payload.get("reset_mappings", False)
    if not isinstance(reset, bool) or (reset and "mappings" in payload):
        return _error("configuration_invalid", 422)
    values = stored.configuration.model_dump()
    for field in (
        "enabled",
        "task_root",
        "dependency_archive_root",
        "dependency_archive_prefix",
        "archive_relative_path",
        "excluded_relative_paths",
        "display_name",
        "vault_name",
        "source_relative_prefix",
        "installed_version",
    ):
        if field in payload:
            values[field] = payload[field]
    if reset:
        mappings = tasknotes_v1_mappings(
            request.app.state.config.timezone or "Europe/Warsaw"
        )
        values["mappings"] = mappings.model_dump()
        preset_version = TASKNOTES_PRESET_VERSION
    elif "mappings" in payload:
        if not isinstance(payload["mappings"], dict):
            return _error("configuration_invalid", 422)
        current_mappings = stored.configuration.mappings.model_dump()
        merged_mappings = {**current_mappings, **payload["mappings"]}
        try:
            mappings = TaskNotesMappings.model_validate(merged_mappings)
        except ValidationError:
            return _error("configuration_invalid", 422)
        values["mappings"] = mappings.model_dump()
        preset_version = _tasknotes_mappings_preset(
            mappings, request.app.state.config.timezone
        )
    else:
        preset_version = stored.preset_version
    try:
        configuration = TaskNotesConfiguration.model_validate(values)
        if not configuration.has_required_mappings:
            return _error("configuration_invalid", 422)
        configuration = _tasknotes_configuration_with_nested_archive_exclusion(
            configuration,
            previous=stored.configuration,
            preserve_previous_exclusions=(
                "excluded_relative_paths" in payload
                and payload["excluded_relative_paths"]
                != stored.configuration.excluded_relative_paths
            ),
        )
        updated = await run_in_threadpool(
            request.app.state.store.save_tasknotes_configuration,
            integration_id,
            configuration,
            expected_revision=revision,
            preset_version=preset_version,
        )
    except ValidationError:
        return _error("configuration_invalid", 422)
    except ValueError:
        return _error("configuration_invalid", 422)
    except TaskNotesRevisionConflict:
        return _error("tasknotes_revision_conflict", 409)
    except TaskNotesRootConflict:
        return _error("tasknotes_roots_overlap", 409)
    except KeyError:
        return _error("tasknotes_source_not_found", 404)
    except Exception:
        logger.warning("TaskNotes source could not be updated")
        return _error("tasknotes_configuration_unavailable", 503)
    return _tasknotes_status_response(
        request, updated, _tasknotes_csrf_token(request)
    )
