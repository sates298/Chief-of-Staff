from __future__ import annotations

import time
import ipaddress
import json
import threading
import socket
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit, urlunsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3 import HTTPSConnectionPool

from app.domain.issues import ProviderInstance

_MAX_RESPONSE_BYTES = 16 * 1024 * 1024


class ProviderAPIError(Exception):
    def __init__(self, code: str, *, retry_after_at: datetime | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.retry_after_at = retry_after_at


@dataclass(frozen=True)
class ProviderPage:
    data: Any
    next_url: str | None = None
    retry_after_at: datetime | None = None
    oauth_scopes: tuple[str, ...] = ()

@dataclass
class ProviderReadBudget:
    deadline: float
    request_count: int = 0
    graphql_cost: int = 0
    graphql_remaining: int | None = None
    graphql_reset_at: datetime | None = None
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    @classmethod
    def bounded(cls) -> ProviderReadBudget:
        return cls(time.monotonic() + 180)

    def claim(self, *, quota_scope: str = "provider") -> float:
        with self.lock:
            remaining = self.deadline - time.monotonic()
            now = datetime.now(UTC)
            if quota_scope == "github_graphql":
                if self.graphql_reset_at is not None and self.graphql_reset_at <= now:
                    self.graphql_cost = 0
                    self.graphql_remaining = None
                    self.graphql_reset_at = None
                if (
                    self.graphql_reset_at is not None
                    and self.graphql_reset_at > now
                    and self.graphql_remaining == 0
                ):
                    raise ProviderAPIError("rate_limited", retry_after_at=self.graphql_reset_at)
                if self.graphql_cost >= 4500:
                    raise ProviderAPIError(
                        "provider_read_budget_exhausted",
                        retry_after_at=self.graphql_reset_at,
                    )
            if remaining <= 0 or self.request_count >= 2000:
                raise ProviderAPIError("provider_read_budget_exhausted")
            self.request_count += 1
            return remaining

    def record_graphql_usage(
        self, cost: int, remaining: int, reset_at: datetime
    ) -> None:
        with self.lock:
            now = datetime.now(UTC)
            if self.graphql_reset_at is None or self.graphql_reset_at <= now:
                self.graphql_cost = 0
            self.graphql_reset_at = reset_at
            self.graphql_cost += cost
            self.graphql_remaining = remaining


def _safe_addresses(host: str, port: int, allow_private: bool) -> tuple[str, ...]:
    try:
        results = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ProviderAPIError("provider_unavailable") from exc
    addresses = tuple(dict.fromkeys(result[4][0] for result in results))
    if not addresses:
        raise ProviderAPIError("provider_unavailable")
    for raw in addresses:
        try:
            address = ipaddress.ip_address(raw)
        except ValueError as exc:
            raise ProviderAPIError("network_policy_blocked") from exc
        if address.is_loopback or address.is_link_local or address.is_multicast or address.is_unspecified or address.is_reserved:
            raise ProviderAPIError("network_policy_blocked")
        if address.is_global:
            continue
        if not allow_private or not address.is_private:
            raise ProviderAPIError("network_policy_blocked")
    return addresses


class _PinnedHTTPSAdapter(HTTPAdapter):
    def __init__(self, instance: ProviderInstance) -> None:
        super().__init__(max_retries=0, pool_connections=4, pool_maxsize=4)
        self._instance = instance
        self._api = urlsplit(instance.api_root)

    def get_connection(self, url: str, proxies: dict[str, str] | None = None) -> HTTPSConnectionPool:
        if proxies:
            raise ProviderAPIError("proxy_policy_blocked")
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.hostname != self._api.hostname
            or parsed.port != self._api.port
        ):
            raise ProviderAPIError("network_policy_blocked")
        addresses = _safe_addresses(
            parsed.hostname,
            parsed.port or 443,
            self._instance.allow_private_network,
        )
        return self.poolmanager.connection_from_host(
            addresses[0],
            port=parsed.port or 443,
            scheme="https",
            pool_kwargs={
                "server_hostname": parsed.hostname,
                "assert_hostname": parsed.hostname,
            },
        )


def _ca_bundle_path(instance: ProviderInstance, directory: Path | None) -> str | bool:
    if instance.ca_bundle_name is None:
        return True
    if directory is None:
        raise ProviderAPIError("ca_bundle_unavailable")
    try:
        root = directory.resolve(strict=True)
        candidate = root / instance.ca_bundle_name
        if candidate.is_symlink() or not candidate.is_file():
            raise ProviderAPIError("ca_bundle_unavailable")
        resolved = candidate.resolve(strict=True)
        if resolved.parent != root:
            raise ProviderAPIError("ca_bundle_unavailable")
    except OSError as exc:
        raise ProviderAPIError("ca_bundle_unavailable") from exc
    return str(resolved)


class ReadOnlyProviderHTTP:
    """HTTPS-only provider transport with pinned DNS, redirects, proxy env, and writes disabled."""

    def __init__(
        self,
        instance: ProviderInstance,
        token: str,
        *,
        token_header: str,
        ca_directory: Path | None = None,
        extra_headers: dict[str, str] | None = None,
        budget: ProviderReadBudget | None = None,
    ) -> None:
        if not token or len(token) > 8192:
            raise ProviderAPIError("credential_invalid")
        self.instance = instance
        self._api = urlsplit(instance.api_root)
        self._base_path = self._api.path.rstrip("/")
        self.last_retry_after_at: datetime | None = None
        self._budget = budget or ProviderReadBudget.bounded()
        self._session = requests.Session()
        self._session.trust_env = False
        self._session.verify = _ca_bundle_path(instance, ca_directory)
        self._session.mount("https://", _PinnedHTTPSAdapter(instance))
        self._session.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": "Chief-of-Staff/issue-readonly",
                token_header: token,
                **(extra_headers or {}),
            }
        )

    def close(self) -> None:
        self._session.close()

    def _url(self, path_or_url: str) -> str:
        parsed = urlsplit(path_or_url)
        if parsed.scheme or parsed.netloc:
            if (
                parsed.scheme != "https"
                or parsed.hostname != self._api.hostname
                or parsed.port != self._api.port
                or parsed.username is not None
                or parsed.password is not None
                or parsed.fragment
            ):
                raise ProviderAPIError("pagination_host_rejected")
            path = parsed.path
            query = parsed.query
        else:
            path = self._base_path + "/" + path_or_url.lstrip("/")
            query = ""
        decoded = unquote(path)
        if (
            not path.startswith(self._base_path + "/")
            or any(part in (".", "..") for part in decoded.split("/"))
            or "\\" in decoded
        ):
            raise ProviderAPIError("provider_path_rejected")
        return urlunsplit(("https", self._api.netloc, path, query, ""))

    def get_json(
        self, path_or_url: str, *, params: dict[str, Any] | None = None
    ) -> ProviderPage:
        page = self._request_json("GET", path_or_url, params=params)
        self.last_retry_after_at = page.retry_after_at
        return page

    def post_query(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        normalized = query.lstrip().lower()
        if not normalized.startswith("query") or "mutation" in normalized:
            raise ProviderAPIError("provider_operation_rejected")
        quota_scope = "github_graphql" if self.instance.provider == "github" else "provider"
        page = self._request_json(
            "POST",
            "graphql",
            json_body={"query": query, "variables": variables},
            quota_scope=quota_scope,
        )
        self.last_retry_after_at = page.retry_after_at
        result = page.data
        if not isinstance(result, dict):
            raise ProviderAPIError("provider_response_invalid")
        if result.get("errors"):
            raise ProviderAPIError("provider_partial", retry_after_at=page.retry_after_at)
        data = result.get("data")
        if not isinstance(data, dict):
            raise ProviderAPIError("provider_response_invalid")
        rate_limit = data.get("rateLimit")
        if rate_limit is not None:
            if not isinstance(rate_limit, dict):
                raise ProviderAPIError("provider_response_invalid")
            cost = rate_limit.get("cost")
            remaining = rate_limit.get("remaining")
            reset_raw = rate_limit.get("resetAt")
            if type(cost) is not int or type(remaining) is not int or not isinstance(reset_raw, str):
                raise ProviderAPIError("provider_response_invalid")
            try:
                reset_at = datetime.fromisoformat(reset_raw.replace("Z", "+00:00")).astimezone(UTC)
            except (ValueError, OverflowError) as exc:
                raise ProviderAPIError("provider_response_invalid") from exc
            self._budget.record_graphql_usage(cost, remaining, reset_at)
            if remaining == 0:
                self.last_retry_after_at = max(
                    (
                        value
                        for value in (self.last_retry_after_at, reset_at)
                        if value is not None
                    ),
                    default=None,
                )
        return data


    def _request_json(
        self,
        method: str,
        path_or_url: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        quota_scope: str = "provider",
    ) -> ProviderPage:
        if method not in {"GET", "POST"} or (method == "POST" and json_body is None):
            raise ProviderAPIError("provider_operation_rejected")
        remaining = self._budget.claim(quota_scope=quota_scope)
        if (
            method == "POST"
            and path_or_url == "graphql"
            and self.instance.provider == "gitlab"
        ):
            url = f"{self.instance.base_url}/api/graphql"
        else:
            url = self._url(path_or_url)
        response: requests.Response | None = None
        try:
            response = self._session.request(
                method,
                url,
                params=params,
                json=json_body,
                allow_redirects=False,
                timeout=(min(5, remaining), min(20, remaining)),
                stream=True,
            )
            if 300 <= response.status_code < 400:
                raise ProviderAPIError("redirect_rejected")
            if response.status_code == 400:
                raise ProviderAPIError("provider_request_invalid")
            if response.status_code in (401, 403, 404, 429):
                code = "authorization_expired" if response.status_code == 401 else "permission_denied"
                retry_at = _retry_after(response.headers)
                if response.status_code == 429 or (
                    response.status_code == 403
                    and (
                        response.headers.get("X-RateLimit-Remaining")
                        or response.headers.get("RateLimit-Remaining")
                    ) == "0"
                ):
                    code = "rate_limited"
                raise ProviderAPIError(code, retry_after_at=retry_at)
            if response.status_code < 200 or response.status_code >= 300:
                raise ProviderAPIError("provider_unavailable")
            declared_size = response.headers.get("Content-Length")
            if declared_size and declared_size.isdigit() and int(declared_size) > _MAX_RESPONSE_BYTES:
                raise ProviderAPIError("provider_response_too_large")
            chunks: list[bytes] = []
            size = 0
            for chunk in response.iter_content(64 * 1024):
                if not chunk:
                    continue
                if time.monotonic() > self._budget.deadline:
                    raise ProviderAPIError("provider_read_budget_exhausted")
                size += len(chunk)
                if size > _MAX_RESPONSE_BYTES:
                    raise ProviderAPIError("provider_response_too_large")
                chunks.append(chunk)
            try:
                data = json.loads(b"".join(chunks))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ProviderAPIError("provider_response_invalid") from exc
            next_link = response.links.get("next", {}).get("url")
            return ProviderPage(
                data=data,
                next_url=next_link,
                retry_after_at=_retry_after(response.headers),
                oauth_scopes=tuple(
                    scope.strip()
                    for scope in response.headers.get("X-OAuth-Scopes", "").split(",")
                    if scope.strip()
                ),
            )
        except ProviderAPIError:
            raise
        except requests.Timeout as exc:
            raise ProviderAPIError("provider_timeout") from exc
        except requests.RequestException as exc:
            raise ProviderAPIError("provider_unavailable") from exc
        finally:
            if response is not None:
                response.close()


def _retry_after(headers: requests.structures.CaseInsensitiveDict[str]) -> datetime | None:
    raw = headers.get("Retry-After")
    if raw:
        try:
            return datetime.now(UTC) + timedelta(seconds=max(0, int(raw)))
        except ValueError:
            try:
                value = parsedate_to_datetime(raw)
                return value.astimezone(UTC)
            except (TypeError, ValueError, OverflowError):
                pass
    reset_time = headers.get("RateLimit-ResetTime")
    if reset_time:
        try:
            return parsedate_to_datetime(reset_time).astimezone(UTC)
        except (TypeError, ValueError, OverflowError):
            pass
    remaining = headers.get("X-RateLimit-Remaining") or headers.get("RateLimit-Remaining")
    reset = headers.get("X-RateLimit-Reset") or headers.get("RateLimit-Reset")
    if remaining == "0" and reset:
        try:
            return datetime.fromtimestamp(int(reset), UTC)
        except (ValueError, OverflowError):
            pass
    return None


def api_segment(value: str) -> str:
    return quote(value, safe="")
