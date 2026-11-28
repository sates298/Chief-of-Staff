from __future__ import annotations

import asyncio
import logging
import sqlite3
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI

from app.api.calendar import router as calendar_router
from app.api.issues import router as issues_router
from app.api.daily_brief import router as daily_brief_router
from app.api.integrations import router as integrations_router
from app.api.health import router as health_router
from app.api.tasks import router as tasks_router
from app.api.reminders import router as reminders_router
from app.config import AppConfig, load_config
from app.integrations.google_auth import GoogleOAuthClient
from app.integrations.google_calendar.adapter import GoogleCalendarProvider
from app.persistence.calendars import CalendarPersistence
from app.persistence.sqlite import SQLiteStore
from app.security.credential_store import CredentialStore
from app.integrations.issues.service import IssueIntegrationService
from app.security.google_accounts import GoogleAccountService
from app.security.key_handoff import KeyHandoff
from app.integrations.tasknotes.service import TaskNotesSync
from app.sync.calendar_sync import CalendarSynchronizer

logger = logging.getLogger(__name__)


def create_app(config: AppConfig | None = None) -> FastAPI:
    settings = config or load_config()
    store = SQLiteStore(settings.sqlite_path)
    key_handoff = KeyHandoff(settings.key_handoff_path)
    credential_store = CredentialStore(
        settings.credential_directory,
        key_handoff.get_key,
        associated_context="google.refresh",
    )
    google_accounts = GoogleAccountService(
        store,
        key_handoff,
        credential_store,
        GoogleOAuthClient(settings.oauth_client_path, settings.google_callback_uri),
    )
    tasknotes_sync = TaskNotesSync(store, settings)
    calendar_persistence = CalendarPersistence(store)
    calendar_synchronizer = CalendarSynchronizer(
        settings,
        store,
        calendar_persistence,
        google_accounts,
        GoogleCalendarProvider(),
    )
    issue_service = IssueIntegrationService(store, key_handoff, settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            store.initialize()
        except (OSError, sqlite3.Error) as exc:
            logger.error("SQLite initialization failed (%s)", type(exc).__name__)
        calendar_scheduler: asyncio.Task[None] | None = None
        try:
            await issue_service.start()
            await tasknotes_sync.start()
            calendar_scheduler = asyncio.create_task(calendar_synchronizer.run())
            yield
        finally:
            try:
                if calendar_scheduler is not None:
                    calendar_scheduler.cancel()
                    try:
                        await calendar_scheduler
                    except asyncio.CancelledError:
                        pass
            finally:
                try:
                    await issue_service.stop()
                finally:
                    await tasknotes_sync.stop()

    application = FastAPI(title="Chief of Staff API", lifespan=lifespan)
    application.state.config = settings
    application.state.store = store
    application.state.key_handoff = key_handoff
    application.state.credential_store = credential_store
    application.state.google_accounts = google_accounts
    application.state.issue_service = issue_service
    application.state.tasknotes_sync = tasknotes_sync
    application.state.calendar_persistence = calendar_persistence
    application.state.calendar_synchronizer = calendar_synchronizer
    application.include_router(health_router)
    application.include_router(calendar_router)
    application.include_router(daily_brief_router)
    application.include_router(tasks_router)
    application.include_router(integrations_router)
    application.include_router(issues_router)
    application.include_router(reminders_router)
    return application


app = create_app()
