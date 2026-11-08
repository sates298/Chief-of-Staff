from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel, ConfigDict, field_validator

_DEFAULT_TIMEZONE = "Europe/Warsaw"
_SUPPORTED_ENV = {
    "COS_SQLITE_PATH",
    "COS_TIMEZONE",
    "COS_CREDENTIAL_DIRECTORY",
    "COS_KEY_HANDOFF_PATH",
    "COS_PUBLIC_ORIGIN",
}


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sqlite_path: Path = Path("data/daily-brief.sqlite3")
    timezone: str | None = _DEFAULT_TIMEZONE
    credential_directory: Path = Path("/var/lib/cos-secrets/credentials")
    key_handoff_path: Path = Path("/run/cos-key/unlock.key")
    oauth_client_path: Path = Path("/run/secrets/google_oauth_client")
    public_origin: str = "http://127.0.0.1:8080"

    @field_validator("sqlite_path", mode="before")
    @classmethod
    def sqlite_path_is_nonblank(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            raise ValueError("sqlite_path must not be blank")
        return value

    @field_validator("timezone")
    @classmethod
    def timezone_is_valid_iana(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                ZoneInfo(value)
            except (ValueError, ZoneInfoNotFoundError) as exc:
                raise ValueError("timezone must be a valid IANA zone") from exc
        return value

    @field_validator("credential_directory", "key_handoff_path", "oauth_client_path", mode="before")
    @classmethod
    def secret_paths_are_nonblank(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            raise ValueError("credential paths must not be blank")
        return value

    @field_validator("public_origin")
    @classmethod
    def public_origin_is_loopback_http(cls, value: str) -> str:
        try:
            parsed = urlsplit(value)
            port = parsed.port
        except ValueError:
            raise ValueError("public_origin must be a loopback HTTP origin with an explicit port") from None
        if (
            parsed.scheme != "http"
            or parsed.hostname != "127.0.0.1"
            or port is None
            or parsed.path
            or parsed.query
            or parsed.fragment
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ValueError("public_origin must be a loopback HTTP origin with an explicit port")
        return value

    @property
    def google_callback_uri(self) -> str:
        return f"{self.public_origin}/api/integrations/google/callback"


def load_config(environ: Mapping[str, str] | None = None) -> AppConfig:
    """Load the supported COS environment settings; reject ignored COS options."""
    values = os.environ if environ is None else environ
    unsupported = sorted(
        key for key in values if key.startswith("COS_") and key not in _SUPPORTED_ENV
    )
    if unsupported:
        names = ", ".join(unsupported)
        raise ValueError(f"unsupported COS configuration: {names}")
    return AppConfig(
        sqlite_path=values.get("COS_SQLITE_PATH", "data/daily-brief.sqlite3"),
        timezone=values.get("COS_TIMEZONE") or _DEFAULT_TIMEZONE,
        credential_directory=values.get(
            "COS_CREDENTIAL_DIRECTORY", "/var/lib/cos-secrets/credentials"
        ),
        key_handoff_path=values.get(
            "COS_KEY_HANDOFF_PATH", "/run/cos-key/unlock.key"
        ),
        public_origin=values.get("COS_PUBLIC_ORIGIN") or "http://127.0.0.1:8080",
    )
