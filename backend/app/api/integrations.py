from __future__ import annotations

import logging
import uuid
from urllib.parse import parse_qs, urlencode, urlsplit

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from app.security.google_accounts import AuthorizationFailure, GoogleAccountService


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/integrations", tags=["integrations"])
_COOKIE_NAME = "cos_browser_session"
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


def _safe_headers() -> dict[str, str]:
    return {
        "Cache-Control": "no-store, private",
        "Pragma": "no-cache",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
    }


def _canonical_origin(request: Request) -> str:
    return request.app.state.config.public_origin


def _host_is_canonical(request: Request) -> bool:
    expected = urlsplit(_canonical_origin(request)).netloc
    return request.headers.get("host", "").lower() == expected.lower()


def _origin_is_canonical(request: Request) -> bool:
    return request.headers.get("origin") == _canonical_origin(request)


def _wrong_host(request: Request) -> JSONResponse:
    return JSONResponse(
        {"error": "canonical_host_required", "canonical_origin": _canonical_origin(request)},
        status_code=421,
        headers=_safe_headers(),
    )


def _error(code: str, status_code: int = 400) -> JSONResponse:
    safe_code = code if code in _RESULT_CODES else "integration_unavailable"
    return JSONResponse({"error": safe_code}, status_code=status_code, headers=_safe_headers())


def _result_redirect(request: Request, result: str) -> RedirectResponse:
    safe_result = result if result in _RESULT_CODES else "authorization_failed"
    location = f"{_canonical_origin(request)}/integrations?{urlencode({'result': safe_result})}"
    response = RedirectResponse(location, status_code=303, headers=_safe_headers())
    response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    return response


def _set_session_cookie(response: Response, request: Request, session_id: str) -> None:
    response.set_cookie(
        key=_COOKIE_NAME,
        value=session_id,
        max_age=30 * 60,
        httponly=True,
        secure=urlsplit(_canonical_origin(request)).scheme == "https",
        samesite="lax",
        path="/",
    )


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
