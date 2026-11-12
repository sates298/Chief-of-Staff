from __future__ import annotations

import asyncio
import logging
import re
import sqlite3
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.domain.calendar_agenda import (
    add_manual_reservations,
    group_events,
    infer_reservations,
    merge_reservation_links,
)
from app.domain.calendar_decisions import CalendarCatalogItem
from app.domain.calendars import Calendar
from app.domain.common import SourceRef
from app.integrations.contracts import CalendarProvider
from app.integrations.google_calendar.adapter import CalendarProviderError
from app.persistence.calendars import CalendarPersistence
from app.persistence.sqlite import SQLiteStore
from app.security.google_accounts import AuthorizationFailure, GoogleAccountService


logger = logging.getLogger(__name__)
_SYNC_INTERVAL_SECONDS = 120
_SAFE_CODE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")


class CalendarSynchronizer:
    def __init__(
        self,
        config: AppConfig,
        store: SQLiteStore,
        calendar_store: CalendarPersistence,
        accounts: GoogleAccountService,
        provider: CalendarProvider,
    ):
        self.config = config
        self.store = store
        self.calendar_store = calendar_store
        self.accounts = accounts
        self.provider = provider

    @staticmethod
    def window(now: datetime, timezone: str) -> tuple[datetime, datetime]:
        if now.tzinfo is None:
            raise ValueError("calendar sync clock must be timezone-aware")
        zone = ZoneInfo(timezone)
        local_day = now.astimezone(zone).date()
        start = datetime.combine(local_day - timedelta(days=7), time.min, tzinfo=zone)
        end = datetime.combine(local_day + timedelta(days=31), time.min, tzinfo=zone)
        return start, end

    def gate_errors(self) -> tuple[str, ...]:
        errors: list[str] = []
        if not self.config.calendar_data_enabled:
            errors.append("calendar_content_disabled")
        if not self.config.calendar_backup_ready:
            errors.append("calendar_backup_unverified")
        if not self.calendar_store.private_storage_ready():
            errors.append("calendar_storage_not_private")
        return tuple(errors)

    def _account_view(self, account_id: str):
        try:
            _, _, accounts = self.accounts.status()
        except AuthorizationFailure:
            raise CalendarProviderError("account_metadata_unavailable") from None
        account = next((item for item in accounts if item.id == account_id), None)
        if account is None or account.authorization_status != "connected":
            raise CalendarProviderError("reconnect_required")
        if "google_calendar_read" not in account.capabilities:
            raise CalendarProviderError("calendar_scope_missing")
        if account.credential_status != "available":
            raise CalendarProviderError("credential_verification_required")
        return account

    def discover(self, account_id: str, now: datetime | None = None):
        blockers = self.gate_errors()
        if blockers:
            raise CalendarProviderError(blockers[0])
        self._account_view(account_id)
        try:
            token = self.accounts.refresh_access_token(account_id)
            entries = self.provider.discover(account_id, token)
            return self.calendar_store.save_discovery(
                account_id, entries, now or datetime.now(UTC)
            )
        except AuthorizationFailure as error:
            code = error.code if _SAFE_CODE.fullmatch(error.code) else "authorization_unavailable"
            raise CalendarProviderError(code) from None

    def sync_once(self, now: datetime | None = None) -> None:
        captured = now or datetime.now(UTC)
        if self.config.timezone is None:
            return
        start, end = self.window(captured, self.config.timezone)
        try:
            self.calendar_store.expire_content(
                start,
                end,
                default_timezone=self.config.timezone,
                now=captured,
            )
        except (sqlite3.Error, OSError):
            logger.warning("Calendar retention cleanup failed")
            return
        calendars = [item for item in self.calendar_store.catalog() if item.selected]
        if not calendars:
            return
        complete = True
        gate_errors = self.gate_errors()
        for item in calendars:
            generation = self.calendar_store.generation(item.account_id, item.calendar_id)
            try:
                if gate_errors:
                    raise CalendarProviderError(gate_errors[0])
                self._account_view(item.account_id)
                calendar = Calendar(
                    id=item.calendar_id,
                    source=SourceRef(
                        account_id=item.account_id,
                        resource_kind="calendar",
                        namespace="google-calendar",
                        external_id=item.calendar_external_id,
                    ),
                    name=item.name,
                    timezone=item.timezone,
                )
                token = self.accounts.refresh_access_token(item.account_id)
                result = self.provider.acquire(calendar, token, start, end)
                if not result.complete:
                    raise CalendarProviderError("incomplete_coverage")
                committed = self.calendar_store.reconcile(
                    calendar,
                    result.events,
                    result.cancelled_occurrence_ids,
                    start,
                    end,
                    datetime.now(UTC),
                    generation,
                )
                complete = complete and committed
            except CalendarProviderError as error:
                complete = False
                self._record_failure(item, error.code, generation)
            except AuthorizationFailure as error:
                complete = False
                code = error.code if _SAFE_CODE.fullmatch(error.code) else "authorization_unavailable"
                self._record_failure(item, code, generation)
            except (sqlite3.Error, OSError):
                complete = False
                self._record_failure(item, "calendar_storage_unavailable", generation)
            except Exception:
                complete = False
                self._record_failure(item, "calendar_sync_failed", generation)
        if complete:
            self._observe_relationships(captured)

    def _observe_relationships(self, observed_at: datetime) -> None:
        try:
            snapshot = self.store.read_snapshot(observed_at)
            groups = group_events(snapshot.events.items, snapshot.calendar_relationships)
            participating = {
                item.calendar_id
                for item in self.calendar_store.catalog()
                if item.selected and item.participating
            }
            selections = tuple((calendar_id, True) for calendar_id in participating)
            inferred, _ = infer_reservations(
                groups,
                snapshot.calendars.items,
                snapshot.calendar_rules,
                selections,
                self.config.timezone or "Europe/Warsaw",
                snapshot.calendar_relationships,
            )
            links = merge_reservation_links(
                inferred, add_manual_reservations(groups, snapshot.calendar_relationships)
            )
            by_id = {group.id: group for group in groups}
            active_scope = participating & (
                set(snapshot.calendar_rules.calendar_scope)
                or participating
            )
            pairs = []
            for link in links:
                allowed_calendars = active_scope if link.origin == "rule" else None
                block = next(
                    (
                        event for event in sorted(by_id[link.block_group_id].events, key=lambda item: item.id)
                        if allowed_calendars is None or event.calendar_id in allowed_calendars
                    ),
                    None,
                )
                target = next(
                    (
                        event for event in sorted(by_id[link.event_group_id].events, key=lambda item: item.id)
                        if allowed_calendars is None or event.calendar_id in allowed_calendars
                    ),
                    None,
                )
                if block is not None and target is not None:
                    pairs.append((block, target))
            self.calendar_store.observe_relationships(pairs, observed_at)
        except (sqlite3.Error, OSError, ValueError):
            logger.warning("Calendar relationship observation update failed")

    def _record_failure(self, item: CalendarCatalogItem, code: str, generation: int) -> None:
        safe_code = code if _SAFE_CODE.fullmatch(code) else "calendar_sync_failed"
        try:
            self.calendar_store.record_failure(
                item.account_id,
                item,
                safe_code,
                datetime.now(UTC),
                generation,
            )
        except (sqlite3.Error, OSError, ValueError):
            logger.warning("Calendar source state update failed")

    async def run(self) -> None:
        while True:
            try:
                await asyncio.to_thread(self.sync_once)
            except Exception as error:
                logger.warning("Calendar scheduler pass failed (%s)", type(error).__name__)
            await asyncio.sleep(_SYNC_INTERVAL_SECONDS)
