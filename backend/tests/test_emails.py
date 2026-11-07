import unittest
from datetime import datetime, timedelta, timezone

from pydantic import ValidationError

from app.domain.common import SourceRef, entity_id
from app.domain.emails import (
    EmailAddress,
    EmailAssessment,
    EmailAssessmentMethod,
    EmailCategory,
    EmailMessage,
)


def source(account_id: str = "account-1", external_id: str = "message-1") -> SourceRef:
    return SourceRef(
        account_id=account_id,
        resource_kind="email",
        namespace="mailbox",
        external_id=external_id,
    )


def message(**overrides: object) -> EmailMessage:
    values: dict[str, object] = {"id": entity_id(source()), "source": source()}
    values.update(overrides)
    return EmailMessage.model_validate(values)


class EmailMessageTests(unittest.TestCase):
    def test_unknown_and_blank_source_values_are_preserved(self) -> None:
        unknown = message()
        blank_subject = message(subject="")

        self.assertIsNone(unknown.subject)
        self.assertIsNone(unknown.sender)
        self.assertIsNone(unknown.received_at)
        self.assertEqual(blank_subject.subject, "")

    def test_canonical_identity_is_stable_and_account_scoped(self) -> None:
        first_source = source()
        same_source = source()
        other_account = source(account_id="account-2")

        first = EmailMessage(id=entity_id(first_source), source=first_source)
        repeated = EmailMessage(id=entity_id(same_source), source=same_source)
        separate = EmailMessage(id=entity_id(other_account), source=other_account)

        self.assertEqual(first.id, repeated.id)
        self.assertNotEqual(first.id, separate.id)

    def test_rejects_noncanonical_identity_and_non_email_source(self) -> None:
        with self.assertRaises(ValidationError):
            EmailMessage(id="wrong-id", source=source())

        calendar_source = SourceRef(
            account_id="account-1",
            resource_kind="calendar_event",
            namespace="calendar",
            external_id="message-1",
        )
        with self.assertRaises(ValidationError):
            EmailMessage(id=entity_id(calendar_source), source=calendar_source)

    def test_timestamps_require_aware_instants(self) -> None:
        received = datetime(2026, 11, 7, 12, 30, tzinfo=timezone(timedelta(hours=2)))
        updated = datetime(2026, 11, 7, 10, 30, tzinfo=timezone.utc)

        normalized = message(received_at=received, source_updated_at=updated)

        self.assertEqual(normalized.received_at, received)
        self.assertEqual(normalized.source_updated_at, updated)
        with self.assertRaises(ValidationError):
            message(received_at=datetime(2026, 11, 7, 12, 30))
        with self.assertRaises(ValidationError):
            message(source_updated_at=datetime(2026, 11, 7, 12, 30))

    def test_unclassified_assessment_rejects_known_category_and_assessed_time(self) -> None:
        with self.subTest(reason="known relevance without classification"):
            with self.assertRaises(ValidationError):
                EmailAssessment(
                    message_id="message-1",
                    category=EmailCategory.ACTION_REQUIRED,
                    method=EmailAssessmentMethod.UNCLASSIFIED,
                )

        with self.subTest(reason="timestamp without classification"):
            with self.assertRaises(ValidationError):
                EmailAssessment(
                    message_id="message-1",
                    category=EmailCategory.UNRECOGNIZED,
                    method=EmailAssessmentMethod.UNCLASSIFIED,
                    assessed_at=datetime(2026, 11, 7, tzinfo=timezone.utc),
                )

    def test_address_requires_nonblank_text_without_rewriting_it(self) -> None:
        address = EmailAddress(address=" sender@example.test ", display_name="Sender")

        self.assertEqual(address.address, " sender@example.test ")
        with self.assertRaises(ValidationError):
            EmailAddress(address=" \t ")

    def test_message_rejects_unmodeled_provider_payload(self) -> None:
        with self.assertRaises(ValidationError):
            message(provider_payload={"token": "secret"})


if __name__ == "__main__":
    unittest.main()
