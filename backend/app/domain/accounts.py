from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import field_validator

from app.domain.common import StrictModel, _nonblank


Provider = Literal["google", "tasknotes"]
AuthorizationStatus = Literal[
    "staging",
    "connected",
    "disconnected",
    "disconnecting",
    "local_delete_failed",
    "reconnect_required",
    "policy_blocked",
]


class SourceAccount(StrictModel):
    id: str
    provider: Provider
    external_identity: str
    display_name: str
    created_at: datetime

    @field_validator("id", "external_identity", "display_name")
    @classmethod
    def identity_is_nonblank(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("created_at")
    @classmethod
    def timestamp_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return value.astimezone(UTC)


class GoogleAuthorization(StrictModel):
    id: str
    account_id: str
    credential_ref: str | None
    status: AuthorizationStatus
    granted_scopes: tuple[str, ...] = ()
    last_error_code: str | None = None
    revocation_unconfirmed: bool = False

    @field_validator("id", "account_id")
    @classmethod
    def identity_is_nonblank(cls, value: str) -> str:
        return _nonblank(value)

    @field_validator("credential_ref", "last_error_code")
    @classmethod
    def optional_text_is_nonblank(cls, value: str | None) -> str | None:
        return _nonblank(value) if value is not None else None

    @field_validator("granted_scopes")
    @classmethod
    def scopes_are_unique_and_nonblank(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sorted({_nonblank(scope) for scope in value}))
