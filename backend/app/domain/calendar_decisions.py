from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.common import StrictModel


class RelevanceChoice(str, Enum):
    RELEVANT = "relevant"
    IRRELEVANT = "irrelevant"


class CalendarCatalogItem(StrictModel):
    account_id: str
    calendar_external_id: str
    calendar_id: str
    name: str
    timezone: str | None = None
    access_role: str | None = None
    discovered_at: str
    selected: bool = False
    participating: bool = True


class RelationshipKind(str, Enum):
    EQUIVALENT = "equivalent"
    RESERVES = "reserves"
    SEPARATE = "separate"


class DecisionScope(str, Enum):
    OCCURRENCE = "occurrence"
    SERIES = "series"


class CalendarRuleSettings(StrictModel):
    busy_rule_enabled: bool = True
    busy_markers: tuple[str, ...] = ("busy",)
    calendar_scope: tuple[str, ...] = ()

    @field_validator("busy_markers")
    @classmethod
    def validate_markers(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        normalized = tuple(dict.fromkeys(marker.strip() for marker in value if marker.strip()))
        if len(normalized) > 20 or any(len(marker) > 80 for marker in normalized):
            raise ValueError("Busy markers must contain at most 20 values of at most 80 characters")
        return normalized

    @field_validator("calendar_scope")
    @classmethod
    def validate_calendar_scope(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        normalized = tuple(dict.fromkeys(item.strip() for item in value if item.strip()))
        if len(normalized) > 100 or any(len(item) > 256 for item in normalized):
            raise ValueError("Calendar scope is too large")
        return normalized


class CalendarRelevanceDecision(StrictModel):
    event_id: str
    scope: DecisionScope = DecisionScope.OCCURRENCE
    choice: RelevanceChoice | None


class CalendarRelationshipDecision(StrictModel):
    left_id: str
    right_id: str
    kind: RelationshipKind
    scope: DecisionScope = DecisionScope.OCCURRENCE
    accepted: bool = True

    @field_validator("left_id", "right_id")
    @classmethod
    def validate_ids(cls, value: str) -> str:
        if not value.strip() or len(value) > 512:
            raise ValueError("relationship identifiers must be non-empty and bounded")
        return value


    @model_validator(mode="after")
    def validate_pair(self) -> CalendarRelationshipDecision:
        if self.left_id == self.right_id:
            raise ValueError("a relationship requires two distinct event groups")
        return self
class CalendarSourceSelection(StrictModel):
    account_id: str
    calendar_external_id: str
    selected: bool
    participating: bool = True


class CalendarSettings(StrictModel):
    rules: CalendarRuleSettings = Field(default_factory=CalendarRuleSettings)
    selections: tuple[CalendarSourceSelection, ...] = ()
