from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, field_validator

_DEFAULT_TIMEZONE = "Europe/Warsaw"
_SUPPORTED_ENV = {"COS_SQLITE_PATH", "COS_TIMEZONE"}


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sqlite_path: Path = Path("data/daily-brief.sqlite3")
    timezone: str | None = _DEFAULT_TIMEZONE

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
    )
