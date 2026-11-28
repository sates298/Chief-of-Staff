from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool, ValidationError

from app.api.issues import _guard
from app.api.local_security import COOKIE_NAME, canonical_origin, issue_browser_session, safe_headers, set_session_cookie
from app.integrations.apple_reminders import ReminderCatalog, ReminderSnapshot
from app.integrations.reminders_store import RemindersError, RemindersStore

router = APIRouter(prefix='/api/integrations/reminders', tags=['reminders'])
MAX_UPLOAD = 4 * 1024 * 1024


class SelectionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected: StrictBool


def _store(request: Request) -> RemindersStore:
    return RemindersStore(request.app.state.store)


def _error(code: str, status: int) -> JSONResponse:
    return JSONResponse({'error': code}, status_code=status, headers=safe_headers())


def _machine(request: Request) -> str | Response:
    from urllib.parse import urlsplit
    origin = urlsplit(canonical_origin(request))
    if origin.scheme != 'http' or origin.hostname != '127.0.0.1' or request.headers.get('host', '').lower() != origin.netloc.lower():
        return _error('canonical_host_required', 421)
    if request.headers.get('origin') is not None or request.headers.get('cookie') is not None:
        return _error('machine_request_rejected', 403)
    auth = request.headers.get('authorization', '')
    if not auth.startswith('Bearer ') or len(auth) > 256:
        return _error('unauthorized', 401)
    return auth[7:]


async def _body(request: Request, model, limit: int, invalid_scope: list | None = None):
    if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
        return None
    declared = request.headers.get('content-length')
    if declared and (not declared.isdigit() or int(declared) > limit):
        return None
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            return None
        data.extend(chunk)
    payload = None
    try:
        payload = json.loads(data)
        return model.model_validate(payload)
    except (ValueError, TypeError, ValidationError):
        if invalid_scope is not None and isinstance(payload, dict):
            try:
                invalid_scope.append(ReminderSnapshot.model_validate({
                    'list_id': payload.get('list_id'),
                    'generation': payload.get('generation'),
                    'order': payload.get('order'),
                    'complete': False,
                    'items': [],
                }))
            except (ValueError, TypeError, ValidationError):
                pass
        return None


@router.get('')
def status(request: Request) -> Response:
    rejected = _guard(request, mutation=False)
    if rejected is not None:
        return rejected
    try:
        session, csrf, _ = issue_browser_session(request)
        payload = _store(request).status()
    except (sqlite3.Error, OSError, ValueError):
        return _error('integration_unavailable', 503)
    response = JSONResponse({'csrf_token': csrf, **payload}, headers=safe_headers())
    set_session_cookie(response, request, session)
    return response


@router.post('/pair')
def pair(request: Request) -> Response:
    rejected = _guard(request, mutation=True)
    if rejected is not None:
        return rejected
    try:
        token = _store(request).pair()
    except RemindersError:
        return _error('already_paired', 409)
    except (sqlite3.Error, OSError):
        return _error('integration_unavailable', 503)
    return JSONResponse({'token': token}, headers=safe_headers())


@router.post('/disconnect')
def disconnect(request: Request) -> Response:
    rejected = _guard(request, mutation=True)
    if rejected is not None:
        return rejected
    try:
        _store(request).disconnect()
    except (sqlite3.Error, OSError):
        return _error('integration_unavailable', 503)
    return JSONResponse({'ok': True}, headers=safe_headers())


@router.put('/lists/{list_id:path}')
async def select(list_id: str, request: Request) -> Response:
    rejected = _guard(request, mutation=True)
    if rejected is not None:
        return rejected
    body = await _body(request, SelectionBody, 8192)
    if body is None:
        return _error('invalid_selection', 422)
    try:
        _store(request).select(list_id, body.selected)
    except RemindersError:
        return _error('invalid_selection', 422)
    except (sqlite3.Error, OSError):
        return _error('integration_unavailable', 503)
    return JSONResponse({'ok': True}, headers=safe_headers())


@router.get('/machine/selection')
def selection(request: Request) -> Response:
    token = _machine(request)
    if isinstance(token, Response):
        return token
    try:
        value = _store(request).selection(token)
    except RemindersError:
        return _error('unauthorized', 401)
    except (sqlite3.Error, OSError):
        return _error('integration_unavailable', 503)
    return JSONResponse({'lists': value}, headers=safe_headers())


@router.post('/machine/catalog')
async def catalog(request: Request) -> Response:
    token = _machine(request)
    if isinstance(token, Response):
        return token
    value = await _body(request, ReminderCatalog, 1024 * 1024)
    if value is None:
        return _error('invalid_catalog', 422)
    try:
        _store(request).catalog(token, value)
    except RemindersError:
        return _error('unauthorized', 401)
    except (sqlite3.Error, OSError):
        return _error('integration_unavailable', 503)
    return JSONResponse({'ok': True}, headers=safe_headers())


@router.post('/machine/snapshot')
async def snapshot(request: Request) -> Response:
    token = _machine(request)
    if isinstance(token, Response):
        return token
    invalid_scope: list[ReminderSnapshot] = []
    value = await _body(request, ReminderSnapshot, MAX_UPLOAD, invalid_scope)
    if value is None:
        if invalid_scope:
            try:
                _store(request).snapshot(token, invalid_scope[0])
            except RemindersError as exc:
                return _error(str(exc), 401 if str(exc) == 'unauthorized' else 409)
            except (sqlite3.Error, OSError, ValueError):
                return _error('integration_unavailable', 503)
        return _error('invalid_snapshot', 422)
    try:
        _store(request).snapshot(token, value)
    except RemindersError as exc:
        return _error(str(exc), 401 if str(exc) == 'unauthorized' else 409)
    except (sqlite3.Error, OSError, ValueError):
        return _error('integration_unavailable', 503)
    return JSONResponse({'ok': True}, headers=safe_headers())
