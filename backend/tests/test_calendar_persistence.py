from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
import sqlite3
import tempfile
import unittest
import uuid

from app.domain.accounts import GoogleAuthorization, SourceAccount
from app.domain.calendar_agenda import group_events, infer_reservations
from app.domain.calendar_decisions import (
    CalendarRelationshipDecision,
    CalendarSourceSelection,
    DecisionScope,
    RelevanceChoice,
    RelationshipKind,
)
from app.domain.calendars import Calendar, CalendarEvent, EventStatus, TimedSpan
from app.domain.common import SourceRef, entity_id
from app.persistence.backup import create_backup, restore_backup
from app.persistence.calendars import CalendarPersistence
from app.persistence.sqlite import SQLiteStore


NOW = datetime(2026, 11, 7, 9, tzinfo=UTC)


class CalendarPersistenceBehaviorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "calendar.sqlite3"
        self.store = SQLiteStore(self.path)
        self.store.initialize()
        self.account_id = str(uuid.uuid4())
        account = SourceAccount(
            id=self.account_id,
            provider="google",
            external_identity="google-subject",
            display_name="Calendar account",
            created_at=NOW,
        )
        authorization = GoogleAuthorization(
            id=str(uuid.uuid4()),
            account_id=self.account_id,
            credential_ref=str(uuid.uuid4()),
            status="connected",
            granted_scopes=(
                "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
                "https://www.googleapis.com/auth/calendar.events.readonly",
            ),
        )
        self.store.save_google_authorization(account, authorization)
        source = SourceRef(
            account_id=self.account_id,
            resource_kind="calendar",
            namespace="google-calendar",
            external_id="calendar-1",
        )
        self.calendar = Calendar(
            id=entity_id(source),
            source=source,
            name="Primary",
            timezone="Europe/Warsaw",
        )
        self.persistence = CalendarPersistence(self.store)
        self.persistence.save_discovery(
            self.account_id,
            ((self.calendar, "owner"),),
            NOW,
        )
        self.persistence.set_selections(
            self.account_id,
            (CalendarSourceSelection(
                account_id=self.account_id,
                calendar_external_id="calendar-1",
                selected=True,
                participating=True,
            ),),
            NOW,
        )
        self.generation = self.persistence.generation(self.account_id, self.calendar.id)

    def make_event(self, external_id: str = "event-1") -> CalendarEvent:
        source = SourceRef(
            account_id=self.account_id,
            resource_kind="calendar_event",
            namespace=self.calendar.source.external_id,
            external_id=external_id,
        )
        return CalendarEvent(
            id=entity_id(source),
            source=source,
            calendar_id=self.calendar.id,
            title="Event",
            span=TimedSpan(
                start_at=datetime(2026, 11, 7, 10, tzinfo=UTC),
                end_at=datetime(2026, 11, 7, 11, tzinfo=UTC),
                source_timezone="Europe/Warsaw",
            ),
            status=EventStatus.CONFIRMED,
        )

    def reconcile(self, events, completed_at: datetime = NOW, generation: int | None = None) -> bool:
        return self.persistence.reconcile(
            self.calendar,
            events,
            (),
            datetime(2026, 10, 31, tzinfo=UTC),
            datetime(2026, 12, 8, tzinfo=UTC),
            completed_at,
            self.generation if generation is None else generation,
        )

    def test_failed_attempt_preserves_cached_event_and_last_success(self) -> None:
        event = self.make_event()
        self.assertTrue(self.reconcile((event,)))
        catalog = self.persistence.catalog(self.account_id)[0]

        self.persistence.record_failure(
            self.account_id,
            catalog,
            "provider_unavailable",
            NOW + timedelta(seconds=5),
            self.generation,
        )
        snapshot = self.store.read_snapshot(NOW + timedelta(seconds=5))

        self.assertEqual([item.id for item in snapshot.events.items], [event.id])
        self.assertEqual(snapshot.events.source_states[0].last_success_at, NOW)
        self.assertEqual(snapshot.events.source_states[0].phase.value, "error")

    def test_source_clear_invalidates_inflight_reconcile_and_deletes_local_decisions(self) -> None:
        event = self.make_event()
        self.assertTrue(self.reconcile((event,)))
        self.persistence.save_preference(
            event.id,
            DecisionScope.OCCURRENCE,
            RelevanceChoice.IRRELEVANT.value,
            ((self.account_id, self.calendar.id),),
        )
        self.persistence.save_relationship(
            CalendarRelationshipDecision(
                left_id="busy-block-id",
                right_id=event.id,
                kind=RelationshipKind.RESERVES,
            ),
            (
                ("busy-block-id", self.account_id, self.calendar.id),
                (event.id, self.account_id, self.calendar.id),
            ),
        )
        captured_generation = self.generation

        self.assertTrue(self.persistence.clear_source_data(
            self.account_id,
            self.calendar.id,
            NOW + timedelta(minutes=1),
        ))
        self.assertFalse(self.reconcile((self.make_event("late-event"),), generation=captured_generation))
        snapshot = self.store.read_snapshot(NOW + timedelta(minutes=2))

        self.assertEqual(snapshot.events.items, [])
        self.assertEqual(snapshot.calendar_preferences, ())
        self.assertEqual(snapshot.calendar_relationships, ())
        self.assertEqual(snapshot.events.source_states[0].phase.value, "disabled")

    def test_reset_relationship_removes_only_the_selected_saved_decision(self) -> None:
        event = self.make_event()
        other_id = str(uuid.uuid4())
        block_id = str(uuid.uuid4())
        self.persistence.save_relationship(
            CalendarRelationshipDecision(
                left_id=event.id,
                right_id=other_id,
                kind=RelationshipKind.SEPARATE,
            ),
        )
        self.persistence.save_relationship(
            CalendarRelationshipDecision(
                left_id=block_id,
                right_id=event.id,
                kind=RelationshipKind.RESERVES,
            ),
        )

        self.persistence.reset_relationship(
            block_id,
            event.id,
            DecisionScope.OCCURRENCE,
            RelationshipKind.RESERVES,
        )

        snapshot = self.store.read_snapshot(NOW)
        self.assertEqual(
            [
                (frozenset((item.left_id, item.right_id)), item.kind)
                for item in snapshot.calendar_relationships
            ],
            [(frozenset((other_id, event.id)), RelationshipKind.SEPARATE)],
        )

    def test_rule_observations_keep_only_the_most_recent_bounded_set(self) -> None:
        with closing(self.store._connect()) as database:
            database.executemany(
                """INSERT INTO calendar_relationship_observations
                   (block_event_id, event_event_id, block_account_id, block_calendar_id,
                    event_account_id, event_calendar_id, observed_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        f"block-{index}",
                        f"event-{index}",
                        self.account_id,
                        self.calendar.id,
                        self.account_id,
                        self.calendar.id,
                        NOW.isoformat(),
                    )
                    for index in range(10_001)
                ],
            )

        self.persistence.observe_relationships((), NOW)

        with closing(self.store._connect(create=False)) as database:
            count = database.execute(
                "SELECT COUNT(*) FROM calendar_relationship_observations"
            ).fetchone()[0]
        self.assertEqual(count, 10_000)

    def test_deselection_hides_but_does_not_delete_cached_event(self) -> None:
        event = self.make_event()
        self.assertTrue(self.reconcile((event,)))
        self.persistence.set_selections(
            self.account_id,
            (CalendarSourceSelection(
                account_id=self.account_id,
                calendar_external_id="calendar-1",
                selected=False,
                participating=False,
            ),),
            NOW + timedelta(minutes=1),
        )
        snapshot = self.store.read_snapshot(NOW + timedelta(minutes=2))
        with closing(self.store._connect(create=False)) as database:
            stored_count = database.execute(
                "SELECT COUNT(*) FROM calendar_events WHERE id = ?",
                (event.id,),
            ).fetchone()[0]

        self.assertEqual(snapshot.events.items, [])
        self.assertEqual(stored_count, 1)


    def test_disabled_source_rejects_inflight_reconciliation(self) -> None:
        captured_generation = self.generation
        self.persistence.set_selections(
            self.account_id,
            (CalendarSourceSelection(
                account_id=self.account_id,
                calendar_external_id="calendar-1",
                selected=False,
                participating=False,
            ),),
            NOW + timedelta(minutes=1),
        )

        committed = self.reconcile(
            (self.make_event("late-event"),),
            completed_at=NOW + timedelta(minutes=2),
            generation=captured_generation,
        )
        snapshot = self.store.read_snapshot(NOW + timedelta(minutes=3))

        self.assertFalse(committed)
        self.assertEqual(snapshot.events.items, [])
        self.assertEqual(snapshot.events.source_states[0].phase.value, "disabled")

    def test_reenabled_source_rejects_old_inflight_generation(self) -> None:
        captured_generation = self.generation
        self.persistence.set_selections(
            self.account_id,
            (CalendarSourceSelection(
                account_id=self.account_id,
                calendar_external_id="calendar-1",
                selected=False,
                participating=False,
            ),),
            NOW + timedelta(minutes=1),
        )
        self.persistence.set_selections(
            self.account_id,
            (CalendarSourceSelection(
                account_id=self.account_id,
                calendar_external_id="calendar-1",
                selected=True,
                participating=True,
            ),),
            NOW + timedelta(minutes=2),
        )

        committed = self.reconcile(
            (self.make_event("stale-event"),),
            completed_at=NOW + timedelta(minutes=3),
            generation=captured_generation,
        )
        snapshot = self.store.read_snapshot(NOW + timedelta(minutes=4))

        self.assertFalse(committed)
        self.assertEqual(snapshot.events.items, [])
        self.assertEqual(snapshot.events.source_states[0].phase.value, "pending")

    def test_retention_prunes_expired_content_without_forgetting_relationship_override(self) -> None:
        current = self.make_event("current")
        expired = self.make_event("expired").model_copy(update={
            "span": TimedSpan(
                start_at=datetime(2024, 1, 1, 10, tzinfo=UTC),
                end_at=datetime(2024, 1, 1, 11, tzinfo=UTC),
            ),
        })
        block = self.make_event("block")
        self.assertTrue(self.reconcile((current, expired, block)))
        relationship = CalendarRelationshipDecision(
            left_id=block.id,
            right_id=expired.id,
            kind=RelationshipKind.RESERVES,
        )
        self.persistence.save_relationship(relationship)

        self.assertTrue(self.reconcile(
            (current, block), completed_at=NOW + timedelta(minutes=1),
        ))
        snapshot = self.store.read_snapshot(NOW + timedelta(minutes=2))

        self.assertEqual({event.id for event in snapshot.events.items}, {current.id, block.id})
        self.assertIn(relationship, snapshot.calendar_relationships)

    def test_backup_restore_expires_provider_content_and_preserves_decisions_pending_coverage(self) -> None:
        current = self.make_event("current")
        expired = self.make_event("expired").model_copy(update={
            "span": TimedSpan(
                start_at=datetime(2024, 1, 1, 10, tzinfo=UTC),
                end_at=datetime(2024, 1, 1, 11, tzinfo=UTC),
            ),
        })
        block = self.make_event("block")
        self.assertTrue(self.reconcile((current, expired, block)))
        relationship = CalendarRelationshipDecision(
            left_id=block.id,
            right_id=expired.id,
            kind=RelationshipKind.RESERVES,
        )
        self.persistence.save_relationship(
            relationship,
            (
                (block.id, self.account_id, self.calendar.id),
                (expired.id, self.account_id, self.calendar.id),
            ),
        )
        self.path.chmod(0o600)
        backup_directory = Path(self.temporary.name) / "backups"
        backup = create_backup(self.path, backup_directory, now=NOW)
        restored_path = Path(self.temporary.name) / "restored.sqlite3"

        restore_backup(
            backup,
            restored_path,
            confirmed=True,
            backend_stopped=True,
            now=NOW,
        )
        restored = SQLiteStore(restored_path)
        restored.initialize()
        snapshot = restored.read_snapshot(NOW)

        self.assertEqual({event.id for event in snapshot.events.items}, {current.id, block.id})
        self.assertIn(relationship, snapshot.calendar_relationships)
        self.assertEqual(snapshot.events.source_states[0].phase.value, "pending")
        self.assertTrue(snapshot.events.source_states[0].stale)

    def test_restore_rejects_backup_with_an_incompatible_schema(self) -> None:
        backup_path = Path(self.temporary.name) / "invalid-backup.sqlite3"
        with closing(sqlite3.connect(backup_path)):
            pass
        backup_path.chmod(0o600)
        restored_path = Path(self.temporary.name) / "invalid-restore.sqlite3"

        with self.assertRaises(ValueError):
            restore_backup(
                backup_path,
                restored_path,
                confirmed=True,
                backend_stopped=True,
            )

        self.assertFalse(restored_path.exists())

    def test_reopened_store_retains_calendar_content_and_local_override(self) -> None:
        event = self.make_event("restart")
        relationship = CalendarRelationshipDecision(
            left_id="busy-block-id",
            right_id=event.id,
            kind=RelationshipKind.RESERVES,
        )
        self.assertTrue(self.reconcile((event,)))
        self.persistence.save_relationship(relationship)

        reopened = SQLiteStore(self.path)
        reopened.initialize()
        snapshot = reopened.read_snapshot(NOW)

        self.assertEqual([item.id for item in snapshot.events.items], [event.id])
        self.assertIn(relationship, snapshot.calendar_relationships)

    def test_resetting_saved_rejection_allows_automatic_reservation_again(self) -> None:
        block = self.make_event("busy").model_copy(update={
            "title": "Busy block",
            "span": TimedSpan(
                start_at=datetime(2026, 11, 7, 8, tzinfo=UTC),
                end_at=datetime(2026, 11, 7, 12, tzinfo=UTC),
            ),
        })
        target = self.make_event("target").model_copy(update={
            "span": TimedSpan(
                start_at=datetime(2026, 11, 7, 9, tzinfo=UTC),
                end_at=datetime(2026, 11, 7, 10, tzinfo=UTC),
            ),
        })
        self.assertTrue(self.reconcile((block, target)))
        rejected = CalendarRelationshipDecision(
            left_id=block.id,
            right_id=target.id,
            kind=RelationshipKind.RESERVES,
            accepted=False,
        )
        self.persistence.save_relationship(rejected)
        before_reset = self.store.read_snapshot(NOW)
        before_groups = group_events(before_reset.events.items, before_reset.calendar_relationships)
        before, _ = infer_reservations(
            before_groups,
            before_reset.calendars.items,
            before_reset.calendar_rules,
            ((self.calendar.id, True),),
            "Europe/Warsaw",
            before_reset.calendar_relationships,
        )
        self.persistence.reset_relationship(
            block.id,
            target.id,
            DecisionScope.OCCURRENCE,
            RelationshipKind.RESERVES,
        )
        after_reset = self.store.read_snapshot(NOW)
        after_groups = group_events(after_reset.events.items, after_reset.calendar_relationships)
        after, _ = infer_reservations(
            after_groups,
            after_reset.calendars.items,
            after_reset.calendar_rules,
            ((self.calendar.id, True),),
            "Europe/Warsaw",
            after_reset.calendar_relationships,
        )

        self.assertEqual(before, ())
        self.assertEqual(
            [(link.block_group_id, link.event_group_id) for link in after],
            [(block.id, target.id)],
        )

    def test_calendar_failure_isolated_from_other_source_and_restart(self) -> None:
        second_source = SourceRef(
            account_id=self.account_id,
            resource_kind="calendar",
            namespace="google-calendar",
            external_id="calendar-2",
        )
        second_calendar = Calendar(
            id=entity_id(second_source),
            source=second_source,
            name="Secondary",
            timezone="Europe/Warsaw",
        )
        self.persistence.save_discovery(
            self.account_id, ((second_calendar, "owner"),), NOW,
        )
        self.persistence.set_selections(
            self.account_id,
            (
                CalendarSourceSelection(
                    account_id=self.account_id,
                    calendar_external_id="calendar-1",
                    selected=True,
                    participating=True,
                ),
                CalendarSourceSelection(
                    account_id=self.account_id,
                    calendar_external_id="calendar-2",
                    selected=True,
                    participating=True,
                ),
            ),
            NOW,
        )
        self.generation = self.persistence.generation(self.account_id, self.calendar.id)
        second_generation = self.persistence.generation(self.account_id, second_calendar.id)
        first_event = self.make_event("first-calendar-event")
        second_source_ref = SourceRef(
            account_id=self.account_id,
            resource_kind="calendar_event",
            namespace="calendar-2",
            external_id="second-calendar-event",
        )
        second_event = CalendarEvent(
            id=entity_id(second_source_ref),
            source=second_source_ref,
            calendar_id=second_calendar.id,
            title="Secondary event",
            span=TimedSpan(
                start_at=datetime(2026, 11, 7, 13, tzinfo=UTC),
                end_at=datetime(2026, 11, 7, 14, tzinfo=UTC),
            ),
            status=EventStatus.CONFIRMED,
        )
        self.assertTrue(self.reconcile((first_event,)))
        self.assertTrue(self.persistence.reconcile(
            second_calendar,
            (second_event,),
            (),
            datetime(2026, 10, 31, tzinfo=UTC),
            datetime(2026, 12, 8, tzinfo=UTC),
            NOW,
            second_generation,
        ))
        first_catalog = next(
            item for item in self.persistence.catalog(self.account_id)
            if item.calendar_external_id == "calendar-1"
        )
        self.persistence.record_failure(
            self.account_id,
            first_catalog,
            "provider_unavailable",
            NOW + timedelta(seconds=5),
            self.generation,
        )
        snapshot = self.store.read_snapshot(NOW + timedelta(seconds=5))
        reopened = SQLiteStore(self.path)
        reopened.initialize()
        restarted = reopened.read_snapshot(NOW + timedelta(seconds=5))

        self.assertEqual(
            {event.id for event in snapshot.events.items},
            {first_event.id, second_event.id},
        )
        self.assertEqual(
            {state.scope: state.phase.value for state in snapshot.events.source_states},
            {self.calendar.id: "error", second_calendar.id: "ready"},
        )
        self.assertEqual(
            {event.id for event in restarted.events.items},
            {first_event.id, second_event.id},
        )
        self.assertEqual(
            {state.scope: state.phase.value for state in restarted.events.source_states},
            {self.calendar.id: "error", second_calendar.id: "ready"},
        )

if __name__ == "__main__":
    unittest.main()
