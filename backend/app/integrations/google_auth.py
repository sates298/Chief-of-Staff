from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import math
import os
import stat
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import google.auth.exceptions
import google.auth.transport.requests
import google.oauth2.credentials
import google.oauth2.id_token
import requests
from google_auth_oauthlib.flow import Flow
from requests_oauthlib import OAuth2Session


GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_ACCESS_MANAGEMENT_URL = "https://myaccount.google.com/permissions"
CALENDAR_SCOPES = (
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
    "https://www.googleapis.com/auth/calendar.events.readonly",
)
IDENTITY_SCOPES = ("openid", "email")
GOOGLE_SCOPES = (*IDENTITY_SCOPES, *CALENDAR_SCOPES)
GOOGLE_EMAIL_SCOPE_ALIAS = "https://www.googleapis.com/auth/userinfo.email"
_ALLOWED_SCOPES = {*CALENDAR_SCOPES, "openid", "email", GOOGLE_EMAIL_SCOPE_ALIAS}
_REQUIRED_CALENDAR_SCOPES = set(CALENDAR_SCOPES)


def has_required_scopes(scopes: Iterable[str]) -> bool:
    granted = set(scopes)
    return (
        "openid" in granted
        and bool({"email", GOOGLE_EMAIL_SCOPE_ALIAS} & granted)
        and _REQUIRED_CALENDAR_SCOPES.issubset(granted)
        and granted.issubset(_ALLOWED_SCOPES)
    )


def _normalize_scopes(value: object) -> frozenset[str] | None:
    if isinstance(value, str):
        values = value.split()
    elif isinstance(value, (list, tuple)) and all(isinstance(item, str) for item in value):
        values = value
    else:
        return None
    scopes = frozenset(values)
    return scopes if scopes and all(scopes) else None


def _normalize_google_email_scope(response: requests.Response) -> requests.Response:
    """Normalize Google's documented email scope alias before OAuthlib validates scopes."""
    if "json" not in response.headers.get("content-type", "").lower():
        return response
    try:
        payload = response.json()
        raw_scope = payload.get("scope") if isinstance(payload, dict) else None
        if not isinstance(raw_scope, str):
            return response
        scopes = raw_scope.split()
        if GOOGLE_EMAIL_SCOPE_ALIAS not in scopes or "email" in scopes:
            return response
        payload["scope"] = " ".join(
            "email" if scope == GOOGLE_EMAIL_SCOPE_ALIAS else scope
            for scope in scopes
        )
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        response._content = body
        response.headers["Content-Length"] = str(len(body))
    except Exception:
        return response
    return response


logging.getLogger("requests_oauthlib.oauth2_session").disabled = True


NETWORK_TIMEOUT = (3.05, 8.0)


class GoogleAuthError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class GoogleGrant:
    access_token: str
    refresh_token: str | None
    id_token: str
    granted_scopes: frozenset[str]
    expires_at: datetime


@dataclass(frozen=True)
class GoogleIdentity:
    subject: str
    email: str


@dataclass(frozen=True)
class RefreshedAccess:
    access_token: str
    refresh_token: str | None
    expires_at: datetime


class _BoundedSession(requests.Session):
    def request(
        self, method: str | bytes, url: str | bytes, *args: Any, **kwargs: Any
    ) -> requests.Response:
        kwargs["timeout"] = NETWORK_TIMEOUT
        return super().request(method, url, *args, **kwargs)


class _BoundedOAuthSession(OAuth2Session):
    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.register_compliance_hook(
            "access_token_response", _normalize_google_email_scope
        )

    def request(
        self, method: str | bytes, url: str | bytes, *args: Any, **kwargs: Any
    ) -> requests.Response:
        kwargs["timeout"] = NETWORK_TIMEOUT
        return super().request(method, url, *args, **kwargs)


def _code_verifier_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _expiry(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _known_provider_error(error: BaseException) -> str | None:
    text = " ".join(str(part) for part in getattr(error, "args", ())).lower()
    if "admin_policy_enforced" in text or "org_internal" in text:
        return "workspace_policy_blocked"
    if "invalid_grant" in text:
        return "invalid_grant"
    if isinstance(error, Warning) and "scope has changed" in text:
        return "required_scopes_missing"
    return None


class GoogleOAuthClient:
    """Google-only OAuth/OIDC client with fixed Google endpoints and bounded I/O."""

    def __init__(self, client_file: Path, redirect_uri: str):
        self.client_file = Path(client_file)
        self.redirect_uri = redirect_uri

    def _client(self) -> tuple[str, str, dict[str, str]]:
        descriptor = -1
        try:
            descriptor = os.open(
                self.client_file,
                os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
            )
            info = os.fstat(descriptor)
            if (
                not stat.S_ISREG(info.st_mode)
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.geteuid()
            ):
                raise GoogleAuthError("client_config_unavailable")
            contents = bytearray()
            while len(contents) <= 65536:
                chunk = os.read(descriptor, min(8192, 65537 - len(contents)))
                if not chunk:
                    break
                contents.extend(chunk)
            if len(contents) > 65536:
                raise GoogleAuthError("client_config_unavailable")
            parsed = json.loads(contents)
            desktop = parsed.get("installed") if isinstance(parsed, dict) else None
            client_id = desktop.get("client_id") if isinstance(desktop, dict) else None
            client_secret = desktop.get("client_secret") if isinstance(desktop, dict) else None
            if (
                not isinstance(client_id, str)
                or not client_id
                or not isinstance(client_secret, str)
                or not client_secret
            ):
                raise GoogleAuthError("client_config_unavailable")
        except GoogleAuthError:
            raise
        except (OSError, UnicodeError, ValueError, TypeError):
            raise GoogleAuthError("client_config_unavailable") from None
        finally:
            if descriptor >= 0:
                os.close(descriptor)

        # Ignore endpoint fields in the file; only fixed Google endpoints are trusted.
        client_config = {
            "client_id": client_id,
            "client_secret": client_secret,
            "auth_uri": GOOGLE_AUTH_URL,
            "token_uri": GOOGLE_TOKEN_URL,
            "redirect_uris": [self.redirect_uri],
        }
        return client_id, client_secret, client_config

    def configured(self) -> bool:
        try:
            self._client()
        except GoogleAuthError:
            return False
        return True

    def authorization_url(
        self, *, state: str, nonce: str, code_verifier: str
    ) -> str:
        client_id, _, client_config = self._client()
        session = _BoundedOAuthSession(
            client_id=client_id,
            scope=list(GOOGLE_SCOPES),
            redirect_uri=self.redirect_uri,
            state=state,
        )
        flow = Flow(
            session,
            "installed",
            {"installed": client_config},
            redirect_uri=self.redirect_uri,
            code_verifier=code_verifier,
        )
        try:
            url, returned_state = flow.authorization_url(
                state=state,
                code_challenge=_code_verifier_challenge(code_verifier),
                code_challenge_method="S256",
                nonce=nonce,
                access_type="offline",
                prompt="consent",
            )
        except Exception:
            raise GoogleAuthError("authorization_unavailable") from None
        if returned_state != state:
            raise GoogleAuthError("authorization_unavailable")
        return url

    def exchange(self, code: str, *, state: str, code_verifier: str) -> GoogleGrant:
        client_id, _, client_config = self._client()
        session = _BoundedOAuthSession(
            client_id=client_id,
            scope=list(GOOGLE_SCOPES),
            redirect_uri=self.redirect_uri,
            state=state,
        )
        flow = Flow(
            session,
            "installed",
            {"installed": client_config},
            redirect_uri=self.redirect_uri,
            code_verifier=code_verifier,
        )
        try:
            token = flow.fetch_token(code=code, code_verifier=code_verifier)
        except requests.RequestException:
            raise GoogleAuthError("provider_unavailable") from None
        except Exception as error:
            known = _known_provider_error(error)
            raise GoogleAuthError(known or "authorization_failed") from None
        access_token = token.get("access_token")
        id_token = token.get("id_token")
        granted_scopes = _normalize_scopes(token.get("scope"))
        expires_in = token.get("expires_in")
        if (
            not isinstance(access_token, str)
            or not access_token
            or not isinstance(id_token, str)
            or not id_token
            or granted_scopes is None
            or isinstance(expires_in, bool)
            or not isinstance(expires_in, (int, float))
            or not math.isfinite(float(expires_in))
            or expires_in <= 0
            or expires_in > 86400
        ):
            raise GoogleAuthError("authorization_response_invalid")
        if not has_required_scopes(granted_scopes):
            raise GoogleAuthError("required_scopes_missing")
        refresh_token = token.get("refresh_token")
        if refresh_token is not None and (not isinstance(refresh_token, str) or not refresh_token):
            raise GoogleAuthError("authorization_response_invalid")
        return GoogleGrant(
            access_token=access_token,
            refresh_token=refresh_token,
            id_token=id_token,
            granted_scopes=granted_scopes,
            expires_at=datetime.now(UTC) + timedelta(seconds=float(expires_in)),
        )

    def verify_identity(self, id_token: str, *, nonce: str) -> GoogleIdentity:
        client_id, _, _ = self._client()
        session = _BoundedSession()
        request = google.auth.transport.requests.Request(session=session)
        try:
            claims = google.oauth2.id_token.verify_oauth2_token(
                id_token,
                request,
                audience=client_id,
                clock_skew_in_seconds=30,
            )
        except Exception:
            raise GoogleAuthError("identity_token_invalid") from None
        subject = claims.get("sub")
        email = claims.get("email")
        if (
            not isinstance(subject, str)
            or not subject
            or not isinstance(email, str)
            or not email
            or claims.get("email_verified") is not True
            or not isinstance(claims.get("nonce"), str)
            or not hmac.compare_digest(claims["nonce"], nonce)
        ):
            raise GoogleAuthError("identity_token_invalid")
        return GoogleIdentity(subject=subject, email=email)

    def refresh(self, refresh_token: str) -> RefreshedAccess:
        client_id, client_secret, _ = self._client()
        credentials = google.oauth2.credentials.Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri=GOOGLE_TOKEN_URL,
            client_id=client_id,
            client_secret=client_secret,
            scopes=list(GOOGLE_SCOPES),
        )
        request = google.auth.transport.requests.Request(session=_BoundedSession())
        try:
            credentials.refresh(request)
        except requests.RequestException:
            raise GoogleAuthError("provider_unavailable") from None
        except google.auth.exceptions.RefreshError as error:
            known = _known_provider_error(error)
            raise GoogleAuthError(known or "provider_unavailable") from None
        except Exception:
            raise GoogleAuthError("provider_unavailable") from None
        if not credentials.token:
            raise GoogleAuthError("provider_response_invalid")
        return RefreshedAccess(
            access_token=credentials.token,
            refresh_token=credentials.refresh_token,
            expires_at=_expiry(credentials.expiry),
        )

    def revoke(self, refresh_token: str) -> bool:
        try:
            response = requests.post(
                GOOGLE_REVOKE_URL,
                data={"token": refresh_token},
                timeout=NETWORK_TIMEOUT,
            )
        except requests.RequestException:
            return False
        return response.status_code == 200
