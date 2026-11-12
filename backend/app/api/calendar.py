from __future__ import annotations

import logging
import sqlite3
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import Field, field_validator
from starlette.concurrency import run_in_threadpool

from app.api.local_security import (
    account_service,
    csrf_valid,
    host_is_canonical,
    issue_browser_session,
    origin_is_canonical,
    safe_headers,
    set_session_cookie,
    wrong_host_response,
)
from app.daily_brief.models import CalendarAccountSummary, CalendarEventDetail, CalendarSettingsView
from app.daily_brief.service import build_agenda
from app.domain.calendar_agenda import group_events
from app.domain.calendar_decisions import (
    CalendarRelationshipDecision,
    CalendarRuleSettings,
    CalendarSourceSelection,
    DecisionScope,
    RelevanceChoice,
    RelationshipKind,
)
from app.domain.common import StrictModel
from app.persistence.calendars import CalendarPersistence
from app.security.google_accounts import AuthorizationFailure
from app.sync.calendar_sync import CalendarSynchronizer

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/calendar", tags=["calendar"])




class DiscoveryBody(StrictModel):
    account_ids: list[str] = Field(max_length=100)

    @field_validator("account_ids")
    @classmethod
    def unique_account_ids(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("account identifiers must be unique")
        return value


class SelectionBody(StrictModel):
    account_id: str
    selections: list[CalendarSourceSelection] = Field(max_length=1000)


class RulesBody(StrictModel):
    rules: CalendarRuleSettings


class RelevanceBody(StrictModel):
    group_id: str
    scope: DecisionScope = DecisionScope.OCCURRENCE
    choice: RelevanceChoice | None


class RelationshipBody(StrictModel):
    left_group_id: str
    right_group_id: str
    kind: RelationshipKind
    scope: DecisionScope
    accepted: bool = True


class RelationshipResetBody(StrictModel):
    left_id: str
    right_id: str
    kind: RelationshipKind
    scope: DecisionScope = DecisionScope.OCCURRENCE


class VariantSeparationBody(StrictModel):
    left_event_id: str
    right_event_id: str

class ClearSourceBody(StrictModel):
    confirmation: str



def _error(code: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status, headers=safe_headers())


def _guard_read(request: Request) -> JSONResponse | None:
    if not host_is_canonical(request):
        return wrong_host_response(request)
    if request.headers.get("x-cos-request") != "calendar":
        return _error("calendar_request_header_required", 403)
    return None


def _guard_mutation(request: Request, csrf_token: str) -> JSONResponse | None:
    read_error = _guard_read(request)
    if read_error is not None:
        return read_error
    if not origin_is_canonical(request):
        return _error("origin_rejected", 403)
    if not csrf_valid(request, csrf_token):
        return _error("csrf_rejected", 403)
    return None


def _persistence(request: Request) -> CalendarPersistence:
    return request.app.state.calendar_persistence


def _synchronizer(request: Request) -> CalendarSynchronizer:
    return request.app.state.calendar_synchronizer


def _settings_view(request: Request, csrf_token: str) -> CalendarSettingsView:
    snapshot = request.app.state.store.read_snapshot(datetime.now(UTC))
    _, _, accounts = account_service(request).status()
    account_views = [
        CalendarAccountSummary(
            id=account.id,
            display_name=account.display_name,
            authorization_status=account.authorization_status,
            credential_status=account.credential_status,
            capabilities=list(account.capabilities),
            last_error_code=account.last_error_code,
        )
        for account in accounts
    ]
    return CalendarSettingsView(
        csrf_token=csrf_token,
        source_gate_errors=list(_synchronizer(request).gate_errors()),
        accounts=account_views,
        catalogs=list(_persistence(request).catalog()),
        source_states=list(snapshot.events.source_states),
        selections=list(snapshot.calendar_selections),
        rules=snapshot.calendar_rules,
    )


def _with_cookie(response: JSONResponse, request: Request, session_id: str) -> JSONResponse:
    set_session_cookie(response, request, session_id)
    return response


@router.get("/settings", response_model=CalendarSettingsView)
def calendar_settings(request: Request):
    error = _guard_read(request)
    if error is not None:
        return error
    try:
        session_id, csrf_token, _ = issue_browser_session(request)
        data = _settings_view(request, csrf_token)
    except AuthorizationFailure as failure:
        return _error(failure.code, 503)
    except (sqlite3.Error, OSError, ValueError):
        logger.warning("Calendar settings could not be read")
        return _error("calendar_settings_unavailable", 503)
    return _with_cookie(JSONResponse(data.model_dump(mode="json"), headers=safe_headers()), request, session_id)


@router.get("/events/{group_id}", response_model=CalendarEventDetail)
def calendar_event_detail(group_id: str, request: Request):
    error = _guard_read(request)
    if error is not None:
        return error
    try:
        snapshot = request.app.state.store.read_snapshot(datetime.now(UTC))
        groups = group_events(snapshot.events.items, snapshot.calendar_relationships)
        target = next((group for group in groups if group.id == group_id), None)
        if target is None:
            return _error("calendar_event_not_found", 404)
        if request.app.state.config.timezone is None:
            return _error("calendar_timezone_required", 503)
        agenda = build_agenda(
            snapshot,
            request.app.state.config.timezone,
            include_conflicts=False,
            include_linked_blocks=True,
        )
        items = [*agenda.main, *agenda.context, *agenda.optional, *agenda.excluded]
        item = next((candidate for candidate in items if candidate.id == group_id), None)
        if item is None:
            return _error("calendar_event_not_found", 404)
        event_ids = {event.id for event in target.events}
        calendar_ids = {event.calendar_id for event in target.events}
        series_ids = {event.series_id for event in target.events if event.series_id}
        decisions = [
            decision
            for decision in snapshot.calendar_relationships
            if (
                decision.scope == DecisionScope.OCCURRENCE
                and (decision.left_id in event_ids or decision.right_id in event_ids)
            )
            or (
                decision.scope == DecisionScope.SERIES
                and (decision.left_id in series_ids or decision.right_id in series_ids)
            )
        ]
        detail = CalendarEventDetail(
            item=item,
            source_variants=item.variants,
            relationship_candidates=[candidate for candidate in items if candidate.id != group_id][:250],
            relationship_decisions=decisions,
            source_states=[
                state for state in snapshot.events.source_states
                if state.scope in calendar_ids
            ],
            series_available=all(event.series_id is not None for event in target.events),
        )
        return JSONResponse(detail.model_dump(mode="json"), headers=safe_headers())
    except (sqlite3.Error, OSError, ValueError):
        logger.warning("Calendar event detail could not be read")
        return _error("calendar_detail_unavailable", 503)


@router.post("/discover")
async def discover_calendars(body: DiscoveryBody, request: Request):
    error = _guard_mutation(request, request.headers.get("x-csrf-token", ""))
    if error is not None:
        return error
    try:
        _, _, accounts = await run_in_threadpool(account_service(request).status)
        connected = {
            account.id for account in accounts
            if account.authorization_status == "connected" and "google_calendar_read" in account.capabilities
        }
        if not body.account_ids or any(account_id not in connected for account_id in body.account_ids):
            return _error("calendar_account_not_authorized", 403)
        discovered = []
        for account_id in body.account_ids:
            calendars = await run_in_threadpool(_synchronizer(request).discover, account_id)
            discovered.extend(calendars)
        return JSONResponse(
            {"catalogs": [item.model_dump(mode="json") for item in discovered]},
            headers=safe_headers(),
        )
    except AuthorizationFailure as failure:
        return _error(failure.code, 503)
    except Exception:
        logger.warning("Calendar discovery failed")
        return _error("calendar_discovery_unavailable", 503)


@router.post("/selections")
async def update_calendar_selections(body: SelectionBody, request: Request):
    error = _guard_mutation(request, request.headers.get("x-csrf-token", ""))
    if error is not None:
        return error
    if any(item.account_id != body.account_id for item in body.selections):
        return _error("calendar_selection_account_mismatch", 422)
    try:
        result = await run_in_threadpool(
            _persistence(request).set_selections,
            body.account_id,
            body.selections,
            datetime.now(UTC),
        )
        return JSONResponse({"catalogs": [item.model_dump(mode="json") for item in result]}, headers=safe_headers())
    except ValueError:
        return _error("calendar_selection_invalid", 422)
    except (sqlite3.Error, OSError):
        return _error("calendar_selection_unavailable", 503)


@router.post("/rules")
async def update_calendar_rules(body: RulesBody, request: Request):
    error = _guard_mutation(request, request.headers.get("x-csrf-token", ""))
    if error is not None:
        return error
    try:
        rules = await run_in_threadpool(_persistence(request).set_rules, body.rules)
        return JSONResponse({"rules": rules.model_dump(mode="json")}, headers=safe_headers())
    except ValueError:
        return _error("calendar_rule_settings_invalid", 422)
    except (sqlite3.Error, OSError):
        return _error("calendar_rule_settings_unavailable", 503)


def _group_context(request: Request, group_id: str):
    snapshot = request.app.state.store.read_snapshot(datetime.now(UTC))
    groups = group_events(snapshot.events.items, snapshot.calendar_relationships)
    group = next((item for item in groups if item.id == group_id), None)
    return snapshot, groups, group



@router.post("/decisions/relevance")
async def update_relevance(body: RelevanceBody, request: Request):
    error = _guard_mutation(request, request.headers.get("x-csrf-token", ""))
    if error is not None:
        return error
    try:
        _, _, group = await run_in_threadpool(_group_context, request, body.group_id)
        if group is None:
            return _error("calendar_event_not_found", 404)
        if body.scope == DecisionScope.OCCURRENCE:
            identities = [(
                group.id,
                [(event.source.account_id, event.calendar_id) for event in group.events],
            )]
        else:
            series = sorted({event.series_id for event in group.events if event.series_id})
            if not series or len(series) != len({event.series_id for event in group.events}):
                return _error("calendar_series_scope_unavailable", 422)
            identities = [
                (
                    series_id,
                    [(event.source.account_id, event.calendar_id) for event in group.events if event.series_id == series_id],
                )
                for series_id in series
            ]
        persistence = _persistence(request)
        for identity, scopes in identities:
            await run_in_threadpool(
                persistence.save_preference,
                identity,
                body.scope,
                body.choice.value if body.choice else None,
                scopes,
            )
        return JSONResponse({"saved": True}, headers=safe_headers())
    except (sqlite3.Error, OSError):
        return _error("calendar_decision_unavailable", 503)


def _relationship_pairs(left, right, scope: DecisionScope):
    if scope == DecisionScope.OCCURRENCE:
        return [(a.id, b.id, a, b) for a in left.events for b in right.events]
    if not left.events or not right.events or any(
        event.series_id is None for event in (*left.events, *right.events)
    ):
        return []
    left_series = {event.series_id for event in left.events}
    right_series = {event.series_id for event in right.events}
    return [(a, b, None, None) for a in sorted(left_series) for b in sorted(right_series)]

@router.post("/decisions/relationships")
async def save_relationship(body: RelationshipBody, request: Request):
    error = _guard_mutation(request, request.headers.get("x-csrf-token", ""))
    if error is not None:
        return error
    try:
        _, _, left = await run_in_threadpool(_group_context, request, body.left_group_id)
        _, _, right = await run_in_threadpool(_group_context, request, body.right_group_id)
        if left is None or right is None or left.id == right.id:
            return _error("calendar_relationship_target_invalid", 422)
        if body.kind != RelationshipKind.RESERVES and body.accepted is not True:
            return _error("calendar_relationship_invalid", 422)
        pairs = _relationship_pairs(left, right, body.scope)
        if not pairs:
            return _error("calendar_series_scope_unavailable", 422)
        persistence = _persistence(request)
        for left_id, right_id, left_event, right_event in pairs:
            left_scope_events = [left_event] if left_event is not None else [
                event for event in left.events if event.series_id == left_id
            ]
            right_scope_events = [right_event] if right_event is not None else [
                event for event in right.events if event.series_id == right_id
            ]
            scopes: list[tuple[str, str, str]] = [
                (left_id, event.source.account_id, event.calendar_id)
                for event in left_scope_events
            ]
            scopes.extend(
                (right_id, event.source.account_id, event.calendar_id)
                for event in right_scope_events
            )
            decision = CalendarRelationshipDecision(
                left_id=left_id,
                right_id=right_id,
                kind=body.kind,
                scope=body.scope,
                accepted=body.accepted,
            )
            await run_in_threadpool(persistence.save_relationship, decision, scopes)
        return JSONResponse({"saved": True}, headers=safe_headers())
    except (sqlite3.Error, OSError, ValueError):
        return _error("calendar_relationship_unavailable", 503)


@router.post("/decisions/separate-variants")
async def separate_source_variants(body: VariantSeparationBody, request: Request):
    error = _guard_mutation(request, request.headers.get("x-csrf-token", ""))
    if error is not None:
        return error
    try:
        snapshot = await run_in_threadpool(
            request.app.state.store.read_snapshot,
            datetime.now(UTC),
        )
        by_event = {event.id: event for event in snapshot.events.items}
        left, right = by_event.get(body.left_event_id), by_event.get(body.right_event_id)
        if left is None or right is None or left.id == right.id:
            return _error("calendar_event_not_found", 404)
        groups = group_events(snapshot.events.items, snapshot.calendar_relationships)
        group_by_event = {
            event.id: group.id for group in groups for event in group.events
        }
        if group_by_event.get(left.id) != group_by_event.get(right.id):
            return _error("calendar_variant_separation_invalid", 422)
        decision = CalendarRelationshipDecision(
            left_id=left.id,
            right_id=right.id,
            kind=RelationshipKind.SEPARATE,
            scope=DecisionScope.OCCURRENCE,
        )
        source_scopes = (
            (left.id, left.source.account_id, left.calendar_id),
            (right.id, right.source.account_id, right.calendar_id),
        )
        await run_in_threadpool(
            _persistence(request).save_relationship,
            decision,
            source_scopes,
        )
        return JSONResponse({"saved": True}, headers=safe_headers())
    except (sqlite3.Error, OSError, ValueError):
        return _error("calendar_variant_separation_unavailable", 503)



@router.post("/decisions/relationships/reset")
async def reset_relationship(body: RelationshipResetBody, request: Request):
    error = _guard_mutation(request, request.headers.get("x-csrf-token", ""))
    if error is not None:
        return error
    try:
        snapshot = await run_in_threadpool(
            request.app.state.store.read_snapshot,
            datetime.now(UTC),
        )
        if body.kind == RelationshipKind.RESERVES:
            matches = [
                decision for decision in snapshot.calendar_relationships
                if decision.left_id == body.left_id
                and decision.right_id == body.right_id
                and decision.kind == body.kind
                and decision.scope == body.scope
            ]
        else:
            pair = {body.left_id, body.right_id}
            matches = [
                decision for decision in snapshot.calendar_relationships
                if {decision.left_id, decision.right_id} == pair
                and decision.kind == body.kind
                and decision.scope == body.scope
            ]
        if not matches:
            return _error("calendar_relationship_not_found", 404)
        await run_in_threadpool(
            _persistence(request).reset_relationship,
            body.left_id,
            body.right_id,
            body.scope,
            body.kind,
        )
        return JSONResponse({"reset": True}, headers=safe_headers())
    except (sqlite3.Error, OSError):
        return _error("calendar_relationship_reset_unavailable", 503)


@router.post("/sources/{account_id}/{calendar_id}/clear")
async def clear_source_data(account_id: str, calendar_id: str, body: ClearSourceBody, request: Request):
    error = _guard_mutation(request, request.headers.get("x-csrf-token", ""))
    if error is not None:
        return error
    if body.confirmation != "CLEAR SOURCE DATA":
        return _error("calendar_source_clear_confirmation_required", 422)
    try:
        if str(uuid.UUID(account_id)) != account_id:
            return _error("calendar_source_not_found", 404)
    except ValueError:
        return _error("calendar_source_not_found", 404)
    try:
        cleared = await run_in_threadpool(
            _persistence(request).clear_source_data,
            account_id,
            calendar_id,
            datetime.now(UTC),
        )
        if not cleared:
            return _error("calendar_source_not_found", 404)
        return JSONResponse({"cleared": True}, headers=safe_headers())
    except (sqlite3.Error, OSError):
        return _error("calendar_source_clear_unavailable", 503)
