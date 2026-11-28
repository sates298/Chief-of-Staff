from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator

from app.domain.common import StrictModel
from app.domain.tasks import TaskDeadline


class ReminderList(StrictModel):
    id: str = Field(min_length=1, max_length=1024)
    name: str = Field(min_length=1, max_length=1024)


class ReminderItem(StrictModel):
    id: str = Field(min_length=1, max_length=1024)
    title: str = Field(min_length=1, max_length=4096)
    notes: str | None = Field(default=None, max_length=262144)
    deadline: TaskDeadline | None = None
    deadline_source_timezone: str | None = Field(default=None, max_length=128)
    priority: Literal[0, 1, 2, 3, 4, 5, 6, 7, 8, 9] = 0


class ReminderSnapshot(StrictModel):
    list_id: str = Field(min_length=1, max_length=1024)
    generation: int = Field(ge=1, le=9223372036854775806)
    order: int = Field(ge=1, le=9223372036854775806)
    complete: bool
    items: list[ReminderItem] = Field(default_factory=list, max_length=10000)

    @field_validator("items")
    @classmethod
    def unique_items(cls, items: list[ReminderItem]) -> list[ReminderItem]:
        if len({item.id for item in items}) != len(items):
            raise ValueError("duplicate reminder identifier")
        return items


class ReminderCatalog(StrictModel):
    lists: list[ReminderList] = Field(max_length=1000)

    @field_validator("lists")
    @classmethod
    def unique_lists(cls, lists: list[ReminderList]) -> list[ReminderList]:
        if len({item.id for item in lists}) != len(lists):
            raise ValueError("duplicate list identifier")
        return lists
