from __future__ import annotations

from pydantic import field_validator

from app.domain.common import StrictModel, _nonblank


class Project(StrictModel):
    id: str
    name: str
    display_color: str | None = None

    @field_validator("id", "name")
    @classmethod
    def identity_is_nonblank(cls, value: str) -> str:
        return _nonblank(value)
