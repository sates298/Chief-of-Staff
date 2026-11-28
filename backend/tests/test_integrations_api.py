from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit
import uuid

from app.config import AppConfig
from app.domain.accounts import GoogleAuthorization, SourceAccount
from app.domain.common import SourcePhase, SourceRef, SourceState, entity_id
from app.domain.tasknotes import TaskNotesConfiguration, tasknotes_v1_mappings
from app.domain.tasks import Task, TaskStatus
from app.domain.calendar_decisions import (
    CalendarSourceSelection,
    DecisionScope,
    RelationshipKind,
)
from app.domain.calendars import (
    Calendar,
    CalendarEvent,
    EventStatus,
    ParticipationResponse,
    TimedSpan,
)
from app.domain.common import InstantValue
from app.integrations.google_auth import GOOGLE_SCOPES
from app.main import create_app
from app.persistence.calendars import CalendarPersistence
from app.security.google_accounts import MAX_BROWSER_SESSIONS
from app.security.key_handoff import receive_key


async def asgi_request(
    app,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes = b"",
):
    messages: list[dict[str, object]] = []
    request_headers = []
    supplied_headers = headers or {}
    if not any(name.lower() == "host" for name in supplied_headers):
        request_headers.append((b"host", b"127.0.0.1:8080"))
    request_headers.extend(
        (name.lower().encode("ascii"), value.encode("latin-1"))
        for name, value in supplied_headers.items()
    )
    path_only, _, query = path.partition("?")
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": unquote(path_only),
        "raw_path": path_only.encode("ascii"),
        "query_string": query.encode("ascii"),
        "root_path": "",
        "headers": request_headers,
        "client": ("127.0.0.1", 45678),
        "server": ("127.0.0.1", 8080),
        "app": app,
    }
    sent_body = False

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.sleep(0)
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    await app(scope, receive, send)
    response_start = next(message for message in messages if message["type"] == "http.response.start")
    response_body = b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.response.body"
    )
    response_headers = {
        name.decode("latin-1").lower(): value.decode("latin-1")
        for name, value in response_start["headers"]
    }
    return response_start["status"], response_headers, response_body


class SessionGoogleStub:
    def configured(self) -> bool:
        return True

    def authorization_url(self, *, state: str, nonce: str, code_verifier: str) -> str:
        return f"https://accounts.google.com/o/oauth2/v2/auth?state={state}"


class IntegrationAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.config = AppConfig(
            sqlite_path=root / "brief.sqlite3",
            credential_directory=root / "credentials",
            key_handoff_path=root / "handoff" / "unlock.key",
            oauth_client_path=root / "missing-google-client.json",
            public_origin="http://127.0.0.1:8080",
        )
        self.app = create_app(self.config)
        self.app.state.store.initialize()

    def request(self, method: str, path: str, **kwargs):
        return asyncio.run(asgi_request(self.app, method, path, **kwargs))

    def session(self) -> tuple[str, str]:
        status, headers, body = self.request(
            "GET",
            "/api/integrations",
            headers={"X-CoS-Request": "integrations"},
        )
        self.assertEqual(status, 200)
        data = json.loads(body)
        set_cookie = headers["set-cookie"].lower()
        self.assertIn("httponly", set_cookie)
        self.assertIn("samesite=lax", set_cookie)
        cookie = headers["set-cookie"].split(";", 1)[0]
        return cookie, data["csrf_token"]

    def test_task_planning_session_guards_and_strict_dates(self):
        path = f"/api/tasks/{uuid.uuid4()}/work-window"
        self.assertEqual(self.request("GET", "/api/tasks/planning-session", headers={"host": "evil", "x-cos-request": "tasks"})[0], 421)
        self.assertEqual(self.request("GET", "/api/tasks/planning-session")[0], 403)
        status, headers, body = self.request("GET", "/api/tasks/planning-session", headers={"x-cos-request": "tasks"})
        self.assertEqual(status, 200)
        cookie = headers["set-cookie"].split(";", 1)[0]
        token = json.loads(body)["csrf_token"]
        good = {"x-cos-request": "tasks", "origin": "http://127.0.0.1:8080", "cookie": cookie, "x-csrf-token": token}
        self.assertEqual(self.request("PUT", path, headers={**good, "origin": "http://evil"}, body=b"{}")[0], 403)
        self.assertEqual(self.request("PUT", path, headers={**good, "x-csrf-token": "wrong"}, body=b"{}")[0], 403)
        self.assertEqual(self.request("PUT", path, headers={**good, "cookie": ""}, body=b"{}")[0], 403)
        for start, end in [(1, "2026-01-01"), ("2026-01-01T00:00:00Z", "2026-01-01"), ("2026-02-30", "2026-03-01"), ("2026-03-01", "2026-02-28")]:
            body = json.dumps({"start_date": start, "end_date": end}).encode()
            self.assertEqual(self.request("PUT", path, headers=good, body=body)[0], 400)
        self.assertEqual(self.request("PUT", path, headers=good, body=b"x" * 1025)[0], 400)
        self.assertEqual(self.request("PUT", path, headers=good, body=b'{"start_date":"2026-01-01","end_date":"2026-01-01"}')[0], 404)

    def seed_calendar(self):
        now = datetime(2026, 11, 7, 9, tzinfo=UTC)
        account_id = str(uuid.uuid4())
        account = SourceAccount(
            id=account_id,
            provider="google",
            external_identity=f"google-subject-{account_id}",
            display_name="Synthetic calendar account",
            created_at=now,
        )
        authorization = GoogleAuthorization(
            id=str(uuid.uuid4()),
            account_id=account_id,
            credential_ref=str(uuid.uuid4()),
            status="connected",
            granted_scopes=tuple(GOOGLE_SCOPES),
        )
        self.app.state.store.save_google_authorization(account, authorization)
        source = SourceRef(
            account_id=account_id,
            resource_kind="calendar",
            namespace="google-calendar",
            external_id="calendar-1",
        )
        calendar = Calendar(
            id=entity_id(source),
            source=source,
            name="Synthetic calendar",
            timezone="Europe/Warsaw",
        )
        persistence = CalendarPersistence(self.app.state.store)
        persistence.save_discovery(account_id, ((calendar, "owner"),), now)
        persistence.set_selections(
            account_id,
            (CalendarSourceSelection(
                account_id=account_id,
                calendar_external_id="calendar-1",
                selected=True,
                participating=True,
            ),),
            now,
        )
        original = InstantValue(value=datetime(2026, 11, 7, 9, tzinfo=UTC))

        def make_event(
            external_id: str,
            title: str,
            start: datetime,
            end: datetime,
            *,
            series_id: str | None = None,
            participation: ParticipationResponse | None = None,
        ) -> CalendarEvent:
            event_source = SourceRef(
                account_id=account_id,
                resource_kind="calendar_event",
                namespace=source.external_id,
                external_id=external_id,
            )
            return CalendarEvent(
                id=entity_id(event_source),
                source=event_source,
                calendar_id=calendar.id,
                title=title,
                span=TimedSpan(start_at=start, end_at=end),
                status=EventStatus.CONFIRMED,
                participation=participation,
                series_id=series_id,
                original_start=original if series_id else None,
            )

        busy = make_event(
            "busy", "Busy block",
            datetime(2026, 11, 7, 8, tzinfo=UTC),
            datetime(2026, 11, 7, 12, tzinfo=UTC),
            series_id="busy-series",
        )
        target = make_event(
            "target", "Meeting",
            datetime(2026, 11, 7, 9, tzinfo=UTC),
            datetime(2026, 11, 7, 10, tzinfo=UTC),
            series_id="meeting-series",
            participation=ParticipationResponse.ACCEPTED,
        )
        one_off = make_event(
            "one-off", "One-off",
            datetime(2026, 11, 7, 13, tzinfo=UTC),
            datetime(2026, 11, 7, 14, tzinfo=UTC),
        )
        self.assertTrue(persistence.reconcile(
            calendar,
            (busy, target, one_off),
            (),
            datetime(2026, 10, 31, tzinfo=UTC),
            datetime(2026, 12, 8, tzinfo=UTC),
            now,
            persistence.generation(account_id, calendar.id),
        ))
        return account_id, calendar, busy, target, one_off

    def calendar_session(self) -> tuple[str, str]:
        status, headers, body = self.request(
            "GET",
            "/api/calendar/settings",
            headers={"X-CoS-Request": "calendar"},
        )
        self.assertEqual(status, 200)
        cookie = headers["set-cookie"].split(";", 1)[0]
        return cookie, json.loads(body)["csrf_token"]

    def calendar_mutation_headers(self, cookie: str, token: str) -> dict[str, str]:
        return {
            "Host": "127.0.0.1:8080",
            "Origin": self.config.public_origin,
            "Cookie": cookie,
            "X-CoS-Request": "calendar",
            "X-CSRF-Token": token,
            "Content-Type": "application/json",
        }

    def test_issue_status_has_origin_guards_and_no_store_response(self) -> None:
        missing_header, _, missing_body = self.request("GET", "/api/integrations/issues")
        self.assertEqual(missing_header, 403)
        self.assertEqual(json.loads(missing_body)["error"], "integration_request_header_required")

        status, headers, body = self.request(
            "GET",
            "/api/integrations/issues",
            headers={"X-CoS-Request": "integrations"},
        )
        self.assertEqual(status, 200)
        self.assertIn("no-store", headers["cache-control"])
        payload = json.loads(body)
        self.assertEqual(payload["connections"], [])
        self.assertEqual(payload["repositories"], [])

        stale_origin, _, stale_body = self.request(
            "GET",
            "/api/integrations/issues",
            headers={
                "X-CoS-Request": "integrations",
                "Origin": "https://attacker.example",
            },
        )
        self.assertEqual(stale_origin, 403)
        self.assertEqual(json.loads(stale_body)["error"], "origin_rejected")

    def test_missing_key_and_client_leave_health_and_source_free_brief_usable(self) -> None:
        health, _, health_body = self.request("GET", "/api/health")
        brief, brief_headers, brief_body = self.request(
            "GET",
            "/api/daily-brief",
            headers={
                "Host": "127.0.0.1:8080",
                "X-CoS-Request": "daily-brief",
            },
        )
        integrations, _, integrations_body = self.request(
            "GET",
            "/api/integrations",
            headers={"X-CoS-Request": "integrations"},
        )

        self.assertEqual(health, 200)
        self.assertEqual(json.loads(health_body), {"status": "ok"})
        self.assertEqual(brief, 200)
        self.assertEqual(brief_headers["cache-control"], "no-store, private")
        self.assertEqual(brief_headers["pragma"], "no-cache")
        self.assertEqual(brief_headers["referrer-policy"], "no-referrer")
        self.assertEqual(brief_headers["x-content-type-options"], "nosniff")
        self.assertIn("cos_browser_session=", brief_headers["set-cookie"])
        brief_data = json.loads(brief_body)
        self.assertEqual(brief_data["timeline"]["availability"], "not_configured")
        self.assertEqual(brief_data["metrics"]["events"], {
            "value": None,
            "availability": "not_configured",
            "stale": False,
        })
        self.assertEqual(brief_data["tasks"]["availability"], "not_configured")
        self.assertEqual(integrations, 200)
        integration_data = json.loads(integrations_body)
        self.assertEqual(integration_data["vault_status"], "locked")
        self.assertFalse(integration_data["client_configured"])
        self.assertEqual(integration_data["accounts"], [])

    def test_calendar_relationship_mutation_requires_session_csrf_ids_and_scope(self) -> None:
        _, _, busy, target, one_off = self.seed_calendar()
        cookie, token = self.calendar_session()
        url = "/api/calendar/decisions/relationships"
        body = {
            "left_group_id": busy.id,
            "right_group_id": target.id,
            "kind": "reserves",
            "scope": "occurrence",
            "accepted": True,
        }

        invalid_session, _, _ = self.request(
            "POST", url,
            headers=self.calendar_mutation_headers("cos_browser_session=invalid", token),
            body=json.dumps(body).encode(),
        )
        invalid_csrf, _, _ = self.request(
            "POST", url,
            headers=self.calendar_mutation_headers(cookie, "not-the-session-token"),
            body=json.dumps(body).encode(),
        )
        missing_scope, _, _ = self.request(
            "POST", url,
            headers=self.calendar_mutation_headers(cookie, token),
            body=json.dumps({key: value for key, value in body.items() if key != "scope"}).encode(),
        )
        invalid_scope, _, _ = self.request(
            "POST", url,
            headers=self.calendar_mutation_headers(cookie, token),
            body=json.dumps({**body, "scope": "whole-calendar"}).encode(),
        )
        missing_target, _, missing_target_body = self.request(
            "POST", url,
            headers=self.calendar_mutation_headers(cookie, token),
            body=json.dumps({**body, "left_group_id": "unknown-event"}).encode(),
        )
        unavailable_series, _, unavailable_body = self.request(
            "POST", url,
            headers=self.calendar_mutation_headers(cookie, token),
            body=json.dumps({
                **body,
                "right_group_id": one_off.id,
                "scope": "series",
            }).encode(),
        )

        self.assertEqual(invalid_session, 403)
        self.assertEqual(invalid_csrf, 403)
        self.assertEqual(missing_scope, 422)
        self.assertEqual(invalid_scope, 422)
        self.assertEqual(missing_target, 422)
        self.assertEqual(
            json.loads(missing_target_body)["error"],
            "calendar_relationship_target_invalid",
        )
        self.assertEqual(unavailable_series, 422)
        self.assertEqual(
            json.loads(unavailable_body)["error"],
            "calendar_series_scope_unavailable",
        )


    def test_series_relationship_scope_persists_and_is_returned_after_detail_reload(self) -> None:
        _, _, busy, target, _ = self.seed_calendar()
        cookie, token = self.calendar_session()
        headers = self.calendar_mutation_headers(cookie, token)
        detail_headers = {"Host": "127.0.0.1:8080", "X-CoS-Request": "calendar"}

        before, _, before_body = self.request(
            "GET", f"/api/calendar/events/{target.id}", headers=detail_headers,
        )
        saved, _, _ = self.request(
            "POST",
            "/api/calendar/decisions/relationships",
            headers=headers,
            body=json.dumps({
                "left_group_id": busy.id,
                "right_group_id": target.id,
                "kind": "reserves",
                "scope": "series",
                "accepted": True,
            }).encode(),
        )
        snapshot = self.app.state.store.read_snapshot(datetime.now(UTC))
        after, _, after_body = self.request(
            "GET", f"/api/calendar/events/{target.id}", headers=detail_headers,
        )

        self.assertEqual(before, 200)
        self.assertTrue(json.loads(before_body)["series_available"])
        self.assertEqual(saved, 200)
        self.assertTrue(any(
            decision.left_id == "busy-series"
            and decision.right_id == "meeting-series"
            and decision.scope == DecisionScope.SERIES
            and decision.kind == RelationshipKind.RESERVES
            for decision in snapshot.calendar_relationships
        ))
        self.assertEqual(after, 200)
        self.assertTrue(any(
            decision["scope"] == "series"
            and decision["kind"] == "reserves"
            and decision["left_id"] == "busy-series"
            and decision["right_id"] == "meeting-series"
            for decision in json.loads(after_body)["relationship_decisions"]
        ))

    def test_calendar_selection_rejects_unknown_source_id(self) -> None:
        account_id, calendar, _, _, _ = self.seed_calendar()
        cookie, token = self.calendar_session()
        headers = self.calendar_mutation_headers(cookie, token)
        unknown, _, unknown_body = self.request(
            "POST",
            "/api/calendar/selections",
            headers=headers,
            body=json.dumps({
                "account_id": account_id,
                "selections": [{
                    "account_id": account_id,
                    "calendar_external_id": "not-discovered",
                    "selected": True,
                    "participating": True,
                }],
            }).encode(),
        )
        valid, _, _ = self.request(
            "POST",
            "/api/calendar/selections",
            headers=headers,
            body=json.dumps({
                "account_id": account_id,
                "selections": [{
                    "account_id": account_id,
                    "calendar_external_id": calendar.source.external_id,
                    "selected": True,
                    "participating": True,
                }],
            }).encode(),
        )

        self.assertEqual(unknown, 422)
        self.assertEqual(json.loads(unknown_body)["error"], "calendar_selection_invalid")
        self.assertEqual(valid, 200)

    def test_simple_cross_site_get_cannot_allocate_or_evict_pending_sessions(self) -> None:
        handoff_directory = self.config.key_handoff_path.parent
        handoff_directory.mkdir(mode=0o700)
        handoff_directory.chmod(0o700)
        receive_key(self.config.key_handoff_path, io.BytesIO(os.urandom(32)))
        service = self.app.state.google_accounts
        service.google = SessionGoogleStub()

        first_session: str | None = None
        first_state: str | None = None
        for index in range(MAX_BROWSER_SESSIONS):
            session_id, _, _ = service.browser_session(None)
            url = service.begin_authorization(session_id, None)
            if index == 0:
                first_session = session_id
                first_state = parse_qs(urlsplit(url).query)["state"][0]
        assert first_session is not None
        assert first_state is not None

        missing_header, headers, body = self.request(
            "GET",
            "/api/integrations",
            headers={"Origin": "https://attacker.example"},
        )
        self.assertEqual(missing_header, 403)
        self.assertEqual(json.loads(body)["error"], "integration_request_header_required")
        self.assertNotIn("set-cookie", headers)

        wrong_header, _, _ = self.request(
            "GET",
            "/api/integrations",
            headers={"X-CoS-Request": "wrong"},
        )
        self.assertEqual(wrong_header, 403)

        at_capacity, headers, body = self.request(
            "GET",
            "/api/integrations",
            headers={"X-CoS-Request": "integrations"},
        )
        self.assertEqual(at_capacity, 429)
        self.assertEqual(json.loads(body)["error"], "browser_session_capacity")
        self.assertNotIn("set-cookie", headers)

        callback_status, headers, _ = self.request(
            "GET",
            f"/api/integrations/google/callback?state={first_state}&error=access_denied",
            headers={"Cookie": f"cos_browser_session={first_session}"},
        )
        self.assertEqual(callback_status, 303)
        self.assertEqual(
            headers["location"],
            f"{self.config.public_origin}/integrations?result=authorization_denied",
        )


    def test_status_and_successful_authorize_renew_browser_cookie(self) -> None:
        handoff_directory = self.config.key_handoff_path.parent
        handoff_directory.mkdir(mode=0o700)
        handoff_directory.chmod(0o700)
        receive_key(self.config.key_handoff_path, io.BytesIO(os.urandom(32)))
        self.app.state.google_accounts.google = SessionGoogleStub()
        cookie, csrf_token = self.session()

        status, headers, _ = self.request(
            "GET",
            "/api/integrations",
            headers={
                "X-CoS-Request": "integrations",
                "Cookie": cookie,
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers["set-cookie"].split(";", 1)[0], cookie)
        self.assertIn("max-age=1800", headers["set-cookie"].lower())

        authorized, headers, _ = self.request(
            "POST",
            "/api/integrations/google/authorize",
            headers={
                "Origin": self.config.public_origin,
                "Cookie": cookie,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            body=urlencode({"csrf_token": csrf_token}).encode("ascii"),
        )
        self.assertEqual(authorized, 303)
        location = urlsplit(headers["location"])
        self.assertEqual(
            (location.scheme, location.netloc, location.path),
            ("https", "accounts.google.com", "/o/oauth2/v2/auth"),
        )
        self.assertEqual(headers["set-cookie"].split(";", 1)[0], cookie)

    def test_exact_host_origin_and_session_csrf_are_required(self) -> None:
        host_status, host_headers, host_body = self.request(
            "GET",
            "/api/integrations",
            headers={
                "Host": "attacker.example",
                "X-Forwarded-Host": "127.0.0.1:8080",
            },
        )
        self.assertEqual(host_status, 421)
        self.assertEqual(json.loads(host_body)["canonical_origin"], self.config.public_origin)
        self.assertEqual(host_headers["cache-control"], "no-store, private")

        cookie, csrf_token = self.session()
        form = urlencode({"csrf_token": csrf_token}).encode("ascii")
        wrong_origin, _, _ = self.request(
            "POST",
            "/api/integrations/google/authorize",
            headers={
                "Host": "127.0.0.1:8080",
                "Origin": "http://localhost:8080",
                "Cookie": cookie,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            body=form,
        )
        self.assertEqual(wrong_origin, 403)

        wrong_csrf, _, _ = self.request(
            "POST",
            "/api/integrations/google/authorize",
            headers={
                "Host": "127.0.0.1:8080",
                "Origin": self.config.public_origin,
                "Cookie": cookie,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            body=urlencode({"csrf_token": "not-the-session-token"}).encode("ascii"),
        )
        self.assertEqual(wrong_csrf, 403)

        missing_client, headers, _ = self.request(
            "POST",
            "/api/integrations/google/authorize",
            headers={
                "Host": "127.0.0.1:8080",
                "Origin": self.config.public_origin,
                "Cookie": cookie,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            body=form,
        )
        self.assertEqual(missing_client, 303)
        self.assertEqual(headers["location"], "http://127.0.0.1:8080/integrations?result=client_config_missing")

    def test_callback_discards_sensitive_query_and_mutations_require_csrf(self) -> None:
        callback_status, callback_headers, callback_body = self.request(
            "GET",
            "/api/integrations/google/callback?state=one-time-state&code=secret-auth-code",
        )
        self.assertEqual(callback_status, 303)
        self.assertEqual(
            callback_headers["location"],
            "http://127.0.0.1:8080/integrations?result=browser_session_missing",
        )
        self.assertEqual(callback_headers["cache-control"], "no-store, private")
        self.assertEqual(callback_headers["referrer-policy"], "no-referrer")
        self.assertNotIn(b"secret-auth-code", callback_body)

        cookie, _ = self.session()
        account_id = str(uuid.uuid4())
        deletion_status, _, _ = self.request(
            "DELETE",
            f"/api/integrations/accounts/{account_id}",
            headers={
                "Host": "127.0.0.1:8080",
                "Origin": self.config.public_origin,
                "Cookie": cookie,
            },
        )
        self.assertEqual(deletion_status, 403)

    def test_status_dto_excludes_stored_refresh_token_and_has_no_cors_grant(self) -> None:
        handoff_directory = self.config.key_handoff_path.parent
        handoff_directory.mkdir(mode=0o700)
        handoff_directory.chmod(0o700)
        key = os.urandom(32)
        receive_key(self.config.key_handoff_path, io.BytesIO(key))
        service = self.app.state.google_accounts
        self.assertEqual(service.key_handoff.get_key(), key)

        account_id = str(uuid.uuid4())
        authorization_id = str(uuid.uuid4())
        credential_ref = str(uuid.uuid4())
        account = SourceAccount(
            id=account_id,
            provider="google",
            external_identity="google-subject",
            display_name="person@example.test",
            created_at=datetime.now(UTC),
        )
        authorization = GoogleAuthorization(
            id=authorization_id,
            account_id=account_id,
            credential_ref=credential_ref,
            status="connected",
            granted_scopes=tuple(GOOGLE_SCOPES),
        )
        self.app.state.store.save_google_authorization(account, authorization)
        self.app.state.credential_store.write(credential_ref, "refresh-token-not-in-sql-or-dto")

        status, headers, body = self.request(
            "GET",
            "/api/integrations",
            headers={"X-CoS-Request": "integrations"},
        )
        dto = json.loads(body)
        self.assertEqual(status, 200)
        self.assertNotIn("access-control-allow-origin", headers)
        self.assertNotIn(b"refresh-token-not-in-sql-or-dto", body)
        self.assertNotIn(b"credential_ref", body)
        self.assertEqual(dto["accounts"][0]["display_name"], "person@example.test")
        self.assertEqual(dto["accounts"][0]["capabilities"], ["google_calendar_read"])
        self.assertEqual(self.app.state.store.read_snapshot(datetime.now(UTC)).calendars.availability.value, "not_configured")

    def test_authorize_waiting_on_service_lock_does_not_block_other_routes(self) -> None:
        cookie, csrf_token = self.session()
        service = self.app.state.google_accounts
        lock_held = threading.Event()
        release = threading.Event()
        lock_released = threading.Event()

        def hold_lock() -> None:
            # Stands in for a callback holding the lock during Google network I/O.
            with service._lock:
                lock_held.set()
                release.wait(timeout=5)
            lock_released.set()

        holder = threading.Thread(target=hold_lock, daemon=True)
        holder.start()
        self.assertTrue(lock_held.wait(timeout=5))

        async def scenario() -> tuple[int, bool, int]:
            authorize = asyncio.create_task(
                asgi_request(
                    self.app,
                    "POST",
                    "/api/integrations/google/authorize",
                    headers={
                        "Origin": "http://127.0.0.1:8080",
                        "Cookie": cookie,
                        "Content-Type": "application/x-www-form-urlencoded",
                    },
                    body=urlencode({"csrf_token": csrf_token}).encode("ascii"),
                )
            )
            await asyncio.sleep(0.1)
            health_status, _, _ = await asgi_request(self.app, "GET", "/api/health")
            served_while_locked = not lock_released.is_set()
            release.set()
            authorize_status, _, _ = await authorize
            return health_status, served_while_locked, authorize_status

        try:
            health_status, served_while_locked, authorize_status = asyncio.run(scenario())
        finally:
            release.set()
            holder.join(timeout=5)
        self.assertEqual(health_status, 200)
        self.assertTrue(served_while_locked)
        self.assertEqual(authorize_status, 303)

    def test_task_details_are_private_persisted_and_excluded_from_daily_brief(self) -> None:
        source = SourceRef(
            account_id="fixture-source",
            resource_kind="task",
            namespace="tasknotes",
            external_id="task.md",
            source_url="https://untrusted.example/task.md",
        )
        task = Task(
            id=entity_id(source),
            source=source,
            title="Synthetic task",
            description="Synthetic private description.",
            status=TaskStatus.TODO,
            source_priority="none",
            source_collection_ref="fixture-scope",
        )
        now = datetime.now(UTC)
        state = SourceState(
            connection_id="tasknotes:fixture-source",
            account_id="fixture-source",
            capability="tasks",
            scope="fixture-scope",
            phase=SourcePhase.READY,
            last_attempt_at=now,
            last_success_at=now,
        )
        self.app.state.store.write_tasks([task], [state])

        detail_status, detail_headers, detail_body = self.request("GET", f"/api/tasks/{task.id}")
        self.assertEqual(detail_status, 200)
        self.assertEqual(detail_headers["cache-control"], "no-store, private")
        self.assertEqual(detail_headers["referrer-policy"], "no-referrer")
        detail = json.loads(detail_body)
        self.assertEqual(detail["description"], "Synthetic private description.")
        self.assertIsNone(detail["task"]["priority"])
        self.assertEqual(detail["task"]["source_priority"], "none")
        self.assertIsNone(detail["task"]["source"]["source_url"])
        self.assertEqual(len(detail["source_states"]), 1)
        self.assertNotIn("source_state", detail)

        brief_status, _, brief_body = self.request(
            "GET",
            "/api/daily-brief",
            headers={"X-CoS-Request": "daily-brief"},
        )
        self.assertEqual(brief_status, 200)
        self.assertNotIn(b"Synthetic private description.", brief_body)

        hostile_host, _, _ = self.request(
            "GET",
            f"/api/tasks/{task.id}",
            headers={"Host": "attacker.example"},
        )
        hostile_origin, _, _ = self.request(
            "GET",
            f"/api/tasks/{task.id}",
            headers={"Origin": "https://attacker.example"},
        )
        invalid_id, _, _ = self.request("GET", "/api/tasks/not-a-uuid")
        self.assertEqual(hostile_host, 421)
        self.assertEqual(hostile_origin, 403)
        self.assertEqual(invalid_id, 404)

        disabled = state.model_copy(update={"phase": SourcePhase.DISABLED, "last_success_at": None})
        self.app.state.store.write_tasks([], [disabled])
        hidden_status, _, _ = self.request("GET", f"/api/tasks/{task.id}")
        self.assertEqual(hidden_status, 404)

    def test_tasknotes_sources_use_defaults_and_revision_guarded_isolated_updates(self) -> None:
        headers = {"X-CoS-Request": "integrations"}
        status, response_headers, body = self.request(
            "GET", "/api/integrations/tasknotes", headers=headers
        )
        self.assertEqual(status, 200)
        self.assertEqual(response_headers["cache-control"], "no-store, private")
        cookie = response_headers["set-cookie"].split(";", 1)[0]
        csrf_token = json.loads(body)["csrf_token"]
        defaults_status, _, defaults_body = self.request(
            "GET", "/api/integrations/tasknotes/defaults", headers=headers
        )
        self.assertEqual(defaults_status, 200)
        defaults = json.loads(defaults_body)
        self.assertEqual(defaults["preset_version"], "tasknotes-v1")
        self.assertIn("status_values", defaults["mappings"])

        write_headers = {
            **headers,
            "Origin": self.config.public_origin,
            "Cookie": cookie,
            "Content-Type": "application/json",
            "X-CSRF-Token": csrf_token,
        }

        def create(task_root: str):
            return self.request(
                "POST",
                "/api/integrations/tasknotes",
                headers=write_headers,
                body=json.dumps({"task_root": task_root}).encode("ascii"),
            )

        first_root = str(Path(self.temporary.name) / "first")
        created, created_headers, created_body = create(first_root)
        self.assertEqual(created, 200)
        self.assertEqual(created_headers["cache-control"], "no-store, private")
        first = json.loads(created_body)
        first_id = first["integration_id"]
        self.assertTrue(first_id.startswith("tasknotes-"))
        self.assertEqual(first["preset_version"], "tasknotes-v1")
        self.assertEqual(first["configuration"]["mappings"], defaults["mappings"])
        self.assertEqual(first["configuration"]["task_root"], first_root)

        overlap_status, _, _ = create(str(Path(first_root) / "nested"))
        self.assertEqual(overlap_status, 409)
        second_status, _, second_body = create(
            str(Path(self.temporary.name) / "second")
        )
        self.assertEqual(second_status, 200)
        second = json.loads(second_body)
        second_id = second["integration_id"]
        self.assertNotEqual(first_id, second_id)

        fetched, _, fetched_body = self.request(
            "GET", f"/api/integrations/tasknotes/{first_id}", headers=headers
        )
        self.assertEqual(fetched, 200)
        self.assertEqual(json.loads(fetched_body)["integration_id"], first_id)
        collection = json.loads(
            self.request("GET", "/api/integrations/tasknotes", headers=headers)[2]
        )
        self.assertEqual(
            {source["integration_id"] for source in collection["sources"]},
            {first_id, second_id},
        )

        custom_mappings = dict(first["configuration"]["mappings"])
        custom_priority_values = dict(custom_mappings["priority_values"])
        custom_priority_values["none"] = None
        custom_mappings["priority_values"] = custom_priority_values
        custom_mappings["source_created_property"] = None
        patched, _, patched_body = self.request(
            "PATCH",
            f"/api/integrations/tasknotes/{first_id}",
            headers=write_headers,
            body=json.dumps(
                {
                    "revision": first["revision"],
                    "display_name": "Personal task folder",
                    "mappings": custom_mappings,
                }
            ).encode("ascii"),
        )
        self.assertEqual(patched, 200)
        updated = json.loads(patched_body)
        self.assertEqual(updated["revision"], first["revision"] + 1)
        self.assertEqual(updated["configuration"]["display_name"], "Personal task folder")
        self.assertIsNone(updated["configuration"]["mappings"]["priority_values"]["none"])
        self.assertEqual(updated["preset_version"], "custom")

        stale, _, stale_body = self.request(
            "PATCH",
            f"/api/integrations/tasknotes/{first_id}",
            headers=write_headers,
            body=json.dumps({"revision": first["revision"], "enabled": False}).encode(
                "ascii"
            ),
        )
        self.assertEqual(stale, 409)
        self.assertEqual(json.loads(stale_body)["error"], "tasknotes_revision_conflict")

        reset, _, reset_body = self.request(
            "PATCH",
            f"/api/integrations/tasknotes/{first_id}",
            headers=write_headers,
            body=json.dumps(
                {"revision": updated["revision"], "reset_mappings": True}
            ).encode("ascii"),
        )
        self.assertEqual(reset, 200)
        reset_source = json.loads(reset_body)
        self.assertEqual(reset_source["preset_version"], "tasknotes-v1")
        self.assertEqual(reset_source["configuration"]["mappings"], defaults["mappings"])

        disabled, _, disabled_body = self.request(
            "PATCH",
            f"/api/integrations/tasknotes/{first_id}",
            headers=write_headers,
            body=json.dumps(
                {"revision": reset_source["revision"], "enabled": False}
            ).encode("ascii"),
        )
        self.assertEqual(disabled, 200)
        self.assertEqual(json.loads(disabled_body)["readiness"], "disabled")
        remaining, _, remaining_body = self.request(
            "GET", f"/api/integrations/tasknotes/{second_id}", headers=headers
        )
        self.assertEqual(remaining, 200)
        self.assertTrue(json.loads(remaining_body)["configuration"]["enabled"])

        denied, _, denied_body = self.request(
            "POST",
            "/api/integrations/tasknotes",
            headers={**write_headers, "Origin": "https://attacker.example"},
            body=json.dumps({"task_root": str(Path(self.temporary.name) / "third")}).encode(
                "ascii"
            ),
        )
        self.assertEqual(denied, 403)
        self.assertEqual(json.loads(denied_body)["error"], "origin_rejected")

        missing, _, _ = self.request(
            "GET",
            "/api/integrations/tasknotes/tasknotes-missing",
            headers=headers,
        )
        self.assertEqual(missing, 404)

        special_id = "legacy/source#1"
        special_config = TaskNotesConfiguration(
            enabled=True,
            source_key=special_id,
            task_root=str(Path(self.temporary.name) / "special"),
            mappings=tasknotes_v1_mappings("Europe/Warsaw"),
        )
        special = self.app.state.store.create_tasknotes_configuration(
            special_id, special_config, preset_version="legacy"
        )
        encoded_id = quote(special_id, safe="")
        special_get, _, special_get_body = self.request(
            "GET", f"/api/integrations/tasknotes/{encoded_id}", headers=headers
        )
        self.assertEqual(special_get, 200)
        self.assertEqual(json.loads(special_get_body)["integration_id"], special_id)
        special_patch, _, special_patch_body = self.request(
            "PATCH",
            f"/api/integrations/tasknotes/{encoded_id}",
            headers=write_headers,
            body=json.dumps(
                {
                    "revision": special.revision,
                    "mappings": {
                        "deadline_property": None,
                        "priority_values": {"custom": "high"},
                    },
                }
            ).encode("ascii"),
        )
        self.assertEqual(special_patch, 200)
        special_updated = json.loads(special_patch_body)
        self.assertEqual(special_updated["integration_id"], special_id)
        mappings = special_updated["configuration"]["mappings"]
        self.assertEqual(mappings["status_property"], "status")
        self.assertIsNone(mappings["deadline_property"])
        self.assertEqual(mappings["priority_values"], {"custom": "high"})


if __name__ == "__main__":
    unittest.main()
