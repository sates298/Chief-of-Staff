from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

_SUPPORTED_ENV = {
    "COS_SQLITE_PATH",
    "COS_TIMEZONE",
    "COS_CREDENTIAL_DIRECTORY",
    "COS_KEY_HANDOFF_PATH",
    "COS_PUBLIC_ORIGIN",
    "COS_TASKNOTES_RUNTIME",
    "COS_TASKNOTES_MOUNT_MANIFEST",
    "COS_CALENDAR_DATA_ENABLED",
    "COS_CALENDAR_BACKUP_READY",
    "COS_TASKS_WORKSPACE_ISSUES_ENABLED",
    "COS_ISSUE_CA_BUNDLE_DIRECTORY",
}

_DEFAULT_TIMEZONE = "Europe/Warsaw"


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sqlite_path: Path = Path("data/daily-brief.sqlite3")
    timezone: str | None = _DEFAULT_TIMEZONE
    credential_directory: Path = Path("/var/lib/cos-secrets/credentials")
    key_handoff_path: Path = Path("/run/cos-key/unlock.key")
    oauth_client_path: Path = Path("/run/secrets/google_oauth_client")
    public_origin: str = "http://127.0.0.1:8080"
    tasknotes_runtime: Literal["host", "docker"] = "host"
    tasknotes_mount_manifest: Path | None = None
    calendar_data_enabled: bool = False
    calendar_backup_ready: bool = False
    tasks_workspace_issues_enabled: bool = False
    issue_ca_bundle_directory: Path | None = None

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

    @field_validator("tasknotes_mount_manifest", mode="before")
    @classmethod
    def tasknotes_manifest_path_is_absolute(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, (str, Path)):
            raise ValueError("TaskNotes mount manifest path must be absolute")
        path = Path(value)
        if not str(path).strip() or not path.is_absolute() or "\x00" in str(path):
            raise ValueError("TaskNotes mount manifest path must be absolute")
        return path
    @field_validator("issue_ca_bundle_directory", mode="before")
    @classmethod
    def issue_ca_directory_is_absolute(cls, value: object) -> object:
        if value is None or value == "":
            return None
        if not isinstance(value, (str, Path)):
            raise ValueError("issue CA directory must be an absolute path")
        path = Path(value)
        if not str(path).strip() or not path.is_absolute() or "\x00" in str(path):
            raise ValueError("issue CA directory must be an absolute path")
        return path

    @model_validator(mode="after")
    def docker_manifest_metadata_is_consistent(self) -> "AppConfig":
        if self.tasknotes_runtime != "docker" and self.tasknotes_mount_manifest is not None:
            raise ValueError("TaskNotes mount manifest is only valid in Docker runtime")
        return self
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


def _env_bool(values: Mapping[str, str], name: str) -> bool:
    raw = values.get(name, "false").strip().lower()
    if raw not in {"true", "false", "1", "0"}:
        raise ValueError(f"{name} must be true or false")
    return raw in {"true", "1"}


def load_config(environ: Mapping[str, str] | None = None) -> AppConfig:
    """Load supported COS settings and reject ignored COS options."""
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
        tasknotes_runtime=values.get("COS_TASKNOTES_RUNTIME", "host"),
        tasknotes_mount_manifest=values.get("COS_TASKNOTES_MOUNT_MANIFEST"),
        calendar_data_enabled=_env_bool(values, "COS_CALENDAR_DATA_ENABLED"),
        calendar_backup_ready=_env_bool(values, "COS_CALENDAR_BACKUP_READY"),
        tasks_workspace_issues_enabled=_env_bool(values, "COS_TASKS_WORKSPACE_ISSUES_ENABLED"),
        issue_ca_bundle_directory=values.get("COS_ISSUE_CA_BUNDLE_DIRECTORY"),
    )
