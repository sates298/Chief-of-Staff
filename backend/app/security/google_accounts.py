from __future__ import annotations

import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from app.domain.accounts import GoogleAuthorization, SourceAccount
from app.integrations.google_auth import (
    GoogleAuthError,
    GoogleOAuthClient,
    has_required_scopes,
)
from app.persistence.sqlite import SQLiteStore
from app.security.credential_store import (
    CredentialStore,
    CredentialStoreCorrupt,
    CredentialStoreError,
    CredentialStoreLocked,
    CredentialStoreMissing,
)
from app.security.key_handoff import KeyHandoff


SESSION_TTL_SECONDS = 30 * 60
TRANSACTION_TTL_SECONDS = 10 * 60
MAX_BROWSER_SESSIONS = 64
MAX_PENDING_PER_SESSION = 4
ACCESS_TOKEN_SKEW_SECONDS = 30


class AuthorizationFailure(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class PendingAuthorization:
    state: str
    nonce: str
    code_verifier: str
    created_at: float
    account_id: str | None


@dataclass
class BrowserSession:
    csrf_token: str
    last_used: float
    pending: dict[str, PendingAuthorization] = field(default_factory=dict)


@dataclass(frozen=True)
class AccountView:
    id: str
    display_name: str
    authorization_status: str
    credential_status: str
    capabilities: tuple[str, ...]
    last_error_code: str | None
    revocation_unconfirmed: bool


class GoogleAccountService:
    """Coordinates one-user Google grants, files, SQLite metadata, and browser sessions."""

    def __init__(
        self,
        store: SQLiteStore,
        key_handoff: KeyHandoff,
        credential_store: CredentialStore,
        google: GoogleOAuthClient,
    ):
        self.store = store
        self.key_handoff = key_handoff
        self.credential_store = credential_store
        self.google = google
        # ponytail: one local lock serializes low-volume token, callback, and disconnect races.
        self._lock = threading.RLock()
        self._sessions: dict[str, BrowserSession] = {}
        self._access_tokens: dict[str, tuple[str, datetime]] = {}

    def _clean_sessions(self, now: float) -> None:
        expired = [
            session_id
            for session_id, session in self._sessions.items()
            if now - session.last_used > SESSION_TTL_SECONDS
        ]
        for session_id in expired:
            del self._sessions[session_id]
        for session in self._sessions.values():
            session.pending = {
                state: pending
                for state, pending in session.pending.items()
                if now - pending.created_at <= TRANSACTION_TTL_SECONDS
            }

    def browser_session(self, existing_id: str | None) -> tuple[str, str, bool]:
        now = time.monotonic()
        with self._lock:
            self._clean_sessions(now)
            if existing_id and existing_id in self._sessions:
                session = self._sessions[existing_id]
                session.last_used = now
                return existing_id, session.csrf_token, False
            if len(self._sessions) >= MAX_BROWSER_SESSIONS:
                raise AuthorizationFailure("browser_session_capacity")
            session_id = secrets.token_urlsafe(32)
            csrf_token = secrets.token_urlsafe(32)
            self._sessions[session_id] = BrowserSession(csrf_token, now)
            return session_id, csrf_token, True

    def csrf_matches(self, session_id: str | None, csrf_token: str | None) -> bool:
        if not session_id or not csrf_token:
            return False
        with self._lock:
            now = time.monotonic()
            self._clean_sessions(now)
            session = self._sessions.get(session_id)
            if session is None:
                return False
            session.last_used = now
            return secrets.compare_digest(session.csrf_token, csrf_token)

    def _require_key(self) -> bytes:
        key = self.key_handoff.get_key()
        if key is not None:
            return key
        if self.key_handoff.state == "unavailable":
            raise AuthorizationFailure("credential_store_unavailable")
        raise AuthorizationFailure("credential_store_locked")

    def _clear_pending(self, account_id: str) -> None:
        for session in self._sessions.values():
            session.pending = {
                state: pending
                for state, pending in session.pending.items()
                if pending.account_id is not None and pending.account_id != account_id
            }

    def begin_authorization(self, session_id: str, account_id: str | None) -> str:
        with self._lock:
            if not self.google.configured():
                raise AuthorizationFailure("client_config_missing")
            self._require_key()
            if account_id is not None:
                existing = self.store.get_google_authorization(account_id)
                if existing is None:
                    raise AuthorizationFailure("account_not_found")
                _, authorization = existing
                if authorization.status in ("disconnecting", "local_delete_failed"):
                    raise AuthorizationFailure("account_unavailable")
            now = time.monotonic()
            self._clean_sessions(now)
            session = self._sessions.get(session_id)
            if session is None:
                raise AuthorizationFailure("browser_session_expired")
            if len(session.pending) >= MAX_PENDING_PER_SESSION:
                oldest = min(session.pending, key=lambda state: session.pending[state].created_at)
                del session.pending[oldest]
            state = secrets.token_urlsafe(32)
            pending = PendingAuthorization(
                state=state,
                nonce=secrets.token_urlsafe(32),
                code_verifier=secrets.token_urlsafe(48),
                created_at=now,
                account_id=account_id,
            )
            try:
                url = self.google.authorization_url(
                    state=state,
                    nonce=pending.nonce,
                    code_verifier=pending.code_verifier,
                )
            except GoogleAuthError as error:
                raise AuthorizationFailure(error.code) from None
            session.pending[state] = pending
            session.last_used = now
            return url

    def complete_callback(
        self,
        session_id: str | None,
        *,
        state: str,
        code: str | None,
        error: str | None,
        error_subtype: str | None,
    ) -> str:
        if not session_id:
            raise AuthorizationFailure("browser_session_missing")
        with self._lock:
            now = time.monotonic()
            self._clean_sessions(now)
            session = self._sessions.get(session_id)
            pending = session.pending.pop(state, None) if session else None
            if pending is None or now - pending.created_at > TRANSACTION_TTL_SECONDS:
                raise AuthorizationFailure("authorization_state_invalid")
            if error is not None:
                result = (
                    "workspace_policy_blocked"
                    if error_subtype == "admin_policy_enforced" or error == "org_internal"
                    else "authorization_denied"
                )
                if pending.account_id:
                    self.store.mark_google_authorization_error(pending.account_id, result)
                return result
            if not code or len(code) > 4096:
                raise AuthorizationFailure("authorization_response_invalid")
            self._require_key()
            try:
                grant = self.google.exchange(
                    code,
                    state=pending.state,
                    code_verifier=pending.code_verifier,
                )
                identity = self.google.verify_identity(grant.id_token, nonce=pending.nonce)
            except GoogleAuthError as auth_error:
                if pending.account_id:
                    self.store.mark_google_authorization_error(
                        pending.account_id, auth_error.code
                    )
                raise AuthorizationFailure(auth_error.code) from None
            existing_account = self.store.find_google_account(identity.subject)
            if pending.account_id and (
                existing_account is None or existing_account.id != pending.account_id
            ):
                self.store.mark_google_authorization_error(pending.account_id, "wrong_account")
                raise AuthorizationFailure("wrong_account")
            previous = (
                self.store.get_google_authorization(existing_account.id)
                if existing_account is not None
                else None
            )
            previous_authorization = previous[1] if previous else None
            if previous_authorization and previous_authorization.status in (
                "disconnecting",
                "local_delete_failed",
            ):
                raise AuthorizationFailure("account_unavailable")
            account = (
                existing_account.model_copy(update={"display_name": identity.email})
                if existing_account is not None
                else SourceAccount(
                    id=str(uuid.uuid4()),
                    provider="google",
                    external_identity=identity.subject,
                    display_name=identity.email,
                    created_at=datetime.now(UTC),
                )
            )
            old_ref = previous_authorization.credential_ref if previous_authorization else None
            old_status = previous_authorization.status if previous_authorization else None
            credential_ref = (
                old_ref
                if old_ref and old_status != "disconnected"
                else str(uuid.uuid4())
            )
            stage_required = credential_ref != old_ref
            refresh_token = grant.refresh_token
            existing_token: str | None = None
            if old_ref and old_status == "connected":
                try:
                    existing_token = self.credential_store.read(old_ref)
                except CredentialStoreCorrupt:
                    if refresh_token is None:
                        raise AuthorizationFailure("credential_store_unavailable") from None
                    try:
                        self.credential_store.remove(old_ref)
                    except CredentialStoreError:
                        raise AuthorizationFailure("credential_store_unavailable") from None
                    credential_ref = str(uuid.uuid4())
                    stage_required = True
                except CredentialStoreMissing:
                    if refresh_token is None:
                        raise AuthorizationFailure("credential_store_unavailable") from None
                    credential_ref = str(uuid.uuid4())
                    stage_required = True
                except CredentialStoreError as store_error:
                    code = (
                        "credential_store_locked"
                        if isinstance(store_error, CredentialStoreLocked)
                        else "credential_store_unavailable"
                    )
                    raise AuthorizationFailure(code) from None
            elif old_ref and old_status != "disconnected":
                if refresh_token is None:
                    raise AuthorizationFailure("refresh_token_missing")
                try:
                    self.credential_store.read(old_ref)
                except CredentialStoreCorrupt:
                    try:
                        self.credential_store.remove(old_ref)
                    except CredentialStoreError:
                        raise AuthorizationFailure("credential_store_unavailable") from None
                    credential_ref = str(uuid.uuid4())
                    stage_required = True
                except CredentialStoreMissing:
                    credential_ref = str(uuid.uuid4())
                    stage_required = True
                except CredentialStoreError as store_error:
                    code = (
                        "credential_store_locked"
                        if isinstance(store_error, CredentialStoreLocked)
                        else "credential_store_unavailable"
                    )
                    raise AuthorizationFailure(code) from None
            elif old_ref:
                try:
                    self.credential_store.remove(old_ref)
                except CredentialStoreError:
                    raise AuthorizationFailure("credential_store_unavailable") from None
            if refresh_token is None:
                if old_status != "connected" or existing_token is None:
                    raise AuthorizationFailure("refresh_token_missing")
                try:
                    validated = self.google.refresh(existing_token)
                except GoogleAuthError as auth_error:
                    if auth_error.code == "invalid_grant":
                        self.store.mark_google_authorization_error(
                            account.id, auth_error.code, "reconnect_required"
                        )
                    elif auth_error.code == "workspace_policy_blocked":
                        self.store.mark_google_authorization_error(
                            account.id, auth_error.code, "policy_blocked"
                        )
                    else:
                        self.store.mark_google_authorization_error(
                            account.id, auth_error.code
                        )
                    self._access_tokens.pop(account.id, None)
                    raise AuthorizationFailure(auth_error.code) from None
                if (
                    not isinstance(validated.access_token, str)
                    or not validated.access_token
                    or not isinstance(validated.expires_at, datetime)
                    or validated.expires_at.tzinfo is None
                    or validated.expires_at <= datetime.now(UTC)
                ):
                    self.store.mark_google_authorization_error(
                        account.id, "provider_response_invalid"
                    )
                    self._access_tokens.pop(account.id, None)
                    raise AuthorizationFailure("provider_response_invalid")
                if validated.refresh_token and validated.refresh_token != existing_token:
                    try:
                        self.credential_store.write(
                            credential_ref, validated.refresh_token
                        )
                    except CredentialStoreError:
                        raise AuthorizationFailure("credential_store_unavailable") from None
                refresh_token = validated.refresh_token or existing_token
            authorization = GoogleAuthorization(
                id=previous_authorization.id if previous_authorization else str(uuid.uuid4()),
                account_id=account.id,
                credential_ref=credential_ref,
                status="connected",
                granted_scopes=tuple(sorted(grant.granted_scopes)),
                revocation_unconfirmed=(
                    previous_authorization.revocation_unconfirmed
                    if previous_authorization
                    else False
                ),
            )
            needs_staging = stage_required or old_status == "staging"
            if needs_staging:
                staged = authorization.model_copy(update={"status": "staging"})
                try:
                    account, _ = self.store.save_google_authorization(account, staged)
                except Exception:
                    raise AuthorizationFailure("authorization_persistence_failed") from None
            if grant.refresh_token is not None:
                try:
                    self.credential_store.write(credential_ref, grant.refresh_token)
                except CredentialStoreError:
                    raise AuthorizationFailure("credential_store_unavailable") from None
            if needs_staging:
                try:
                    self.store.complete_google_authorization(account.id)
                except Exception:
                    raise AuthorizationFailure("authorization_persistence_failed") from None
            else:
                try:
                    self.store.save_google_authorization(account, authorization)
                except Exception:
                    raise AuthorizationFailure("authorization_persistence_failed") from None
            self._access_tokens.pop(account.id, None)
            return "connected"

    def status(self) -> tuple[str, bool, tuple[AccountView, ...]]:
        with self._lock:
            key = self.key_handoff.get_key()
            key_state = (
                "unlocked" if key is not None
                else "unavailable" if self.key_handoff.state == "unavailable"
                else "locked"
            )
            client_configured = self.google.configured()
            views: list[AccountView] = []
            try:
                rows = self.store.list_google_authorizations()
            except Exception:
                raise AuthorizationFailure("account_metadata_unavailable") from None
            for account, authorization in rows:
                credential_status = authorization.status
                if authorization.status in (
                    "staging",
                    "connected",
                    "disconnected",
                    "reconnect_required",
                    "policy_blocked",
                ) and (
                    authorization.status != "disconnected"
                    or authorization.credential_ref is not None
                ):
                    if key is None:
                        credential_status = key_state
                    elif authorization.credential_ref is None:
                        credential_status = "unavailable"
                    else:
                        try:
                            self.credential_store.verify(authorization.credential_ref)
                            credential_status = "available"
                        except CredentialStoreError:
                            credential_status = "unavailable"
                views.append(
                    AccountView(
                        id=account.id,
                        display_name=account.display_name,
                        authorization_status=authorization.status,
                        credential_status=credential_status,
                        capabilities=("google_calendar_read",)
                        if has_required_scopes(authorization.granted_scopes)
                        and authorization.status == "connected"
                        else (),
                        last_error_code=authorization.last_error_code,
                        revocation_unconfirmed=authorization.revocation_unconfirmed,
                    )
                )
            return key_state, client_configured, tuple(views)

    def refresh_access_token(self, account_id: str) -> str:
        with self._lock:
            self._require_key()
            existing = self.store.get_google_authorization(account_id)
            if existing is None:
                raise AuthorizationFailure("account_not_found")
            _, authorization = existing
            if authorization.status != "connected" or authorization.credential_ref is None:
                raise AuthorizationFailure("reconnect_required")
            cached = self._access_tokens.get(account_id)
            if cached and cached[1] > datetime.now(UTC) + timedelta(
                seconds=ACCESS_TOKEN_SKEW_SECONDS
            ):
                return cached[0]
            try:
                refresh_token = self.credential_store.read(authorization.credential_ref)
                refreshed = self.google.refresh(refresh_token)
                if refreshed.refresh_token and refreshed.refresh_token != refresh_token:
                    self.credential_store.write(
                        authorization.credential_ref, refreshed.refresh_token
                    )
            except GoogleAuthError as error:
                if error.code == "invalid_grant":
                    self.store.mark_google_authorization_error(
                        account_id, error.code, "reconnect_required"
                    )
                elif error.code == "workspace_policy_blocked":
                    self.store.mark_google_authorization_error(
                        account_id, error.code, "policy_blocked"
                    )
                else:
                    self.store.mark_google_authorization_error(account_id, error.code)
                self._access_tokens.pop(account_id, None)
                raise AuthorizationFailure(error.code) from None
            except CredentialStoreError as error:
                self._access_tokens.pop(account_id, None)
                code = (
                    "credential_store_locked"
                    if isinstance(error, CredentialStoreLocked)
                    else "credential_store_unavailable"
                )
                raise AuthorizationFailure(code) from None
            if refreshed.expires_at <= datetime.now(UTC):
                raise AuthorizationFailure("provider_response_invalid")
            self._access_tokens[account_id] = (refreshed.access_token, refreshed.expires_at)
            return refreshed.access_token

    def disconnect(self, account_id: str) -> tuple[bool, bool]:
        """Return (local_deleted, remote_revocation_confirmed)."""
        with self._lock:
            existing = self.store.get_google_authorization(account_id)
            if existing is None:
                raise AuthorizationFailure("account_not_found")
            authorization = existing[1]
            self._access_tokens.pop(account_id, None)
            self._clear_pending(account_id)
            if authorization.status == "disconnected" and authorization.credential_ref is None:
                return True, not authorization.revocation_unconfirmed
            refresh_token: str | None = None
            if authorization.credential_ref and self.key_handoff.get_key() is not None:
                try:
                    refresh_token = self.credential_store.read(authorization.credential_ref)
                except CredentialStoreError:
                    refresh_token = None
            stopping = self.store.begin_google_disconnect(account_id)
            if stopping is None:
                raise AuthorizationFailure("account_not_found")
            credential_ref = stopping.credential_ref
            try:
                if credential_ref:
                    self.credential_store.remove(credential_ref)
            except CredentialStoreError:
                self.store.fail_google_local_delete(account_id)
                raise AuthorizationFailure("local_delete_failed") from None
            try:
                remote_confirmed = bool(
                    refresh_token and self.google.revoke(refresh_token)
                )
            except Exception:
                remote_confirmed = False
            self.store.finish_google_disconnect(
                account_id,
                revocation_unconfirmed=not remote_confirmed,
            )
            return True, remote_confirmed