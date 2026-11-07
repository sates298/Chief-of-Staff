from enum import StrEnum

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.domain.common import SourceRef, entity_id


class EmailAddress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: str
    display_name: str | None = None

    @field_validator("address")
    @classmethod
    def require_nonempty_address(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("address must not be empty")
        return value


class EmailCategory(StrEnum):
    ACTION_REQUIRED = "action_required"
    WORTH_READING = "worth_reading"
    UNRECOGNIZED = "unrecognized"
    IGNORE = "ignore"


class EmailAssessmentMethod(StrEnum):
    UNCLASSIFIED = "unclassified"
    DETERMINISTIC_RULE = "deterministic_rule"
    AI = "ai"


class EmailAssessment(BaseModel):
    """Derived relevance, kept separate from provider-sourced message facts."""

    model_config = ConfigDict(extra="forbid")

    message_id: str
    category: EmailCategory
    method: EmailAssessmentMethod
    assessed_at: AwareDatetime | None = None
    reason: str | None = None

    @field_validator("message_id")
    @classmethod
    def require_nonempty_message_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message_id must not be empty")
        return value

    @model_validator(mode="after")
    def validate_unclassified_assessment(self) -> "EmailAssessment":
        if self.method == EmailAssessmentMethod.UNCLASSIFIED:
            if self.category != EmailCategory.UNRECOGNIZED:
                raise ValueError("unclassified assessments must be unrecognized")
            if self.assessed_at is not None:
                raise ValueError("unclassified assessments cannot have assessed_at")
        return self


class EmailMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    source: SourceRef
    subject: str | None = None
    sender: EmailAddress | None = None
    recipients: list[EmailAddress] = Field(default_factory=list)
    received_at: AwareDatetime | None = None
    preview: str | None = None
    source_updated_at: AwareDatetime | None = None

    @field_validator("id")
    @classmethod
    def require_nonempty_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("id must not be empty")
        return value

    @model_validator(mode="after")
    def validate_source_identity(self) -> "EmailMessage":
        if self.source.resource_kind != "email":
            raise ValueError("source resource_kind must be 'email'")
        if self.id != entity_id(self.source):
            raise ValueError("id must match the canonical source identity")
        return self
