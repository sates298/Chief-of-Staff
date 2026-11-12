from __future__ import annotations

import json
import time
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from urllib.parse import quote

import requests
from pydantic import ValidationError

from app.domain.calendars import (
    AllDaySpan,
    Calendar,
    CalendarEvent,
    EventStatus,
    ParticipationResponse,
    TimedSpan,
)
from app.domain.common import DateValue, InstantValue, SourceRef, entity_id
from app.integrations.contracts import CalendarAcquisition


_BASE_URL = "https://www.googleapis.com/calendar/v3"
_PAGE_SIZE = 2500
_CALENDAR_PAGE_SIZE = 250
_MAX_PAGES = 40
_MAX_EVENTS = 100_000
_MAX_SECONDS = 60
_MAX_BODY_BYTES = 4 * 1024 * 1024
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class CalendarProviderError(Exception):
    def __init__(self, code: str, *, retryable: bool = False):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


class _ReadableText(HTMLParser):
    _BLOCKS = {"br", "p", "div", "li", "ul", "ol", "tr", "td", "h1", "h2", "h3"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden_depth = 0

    def handle_starttag(self, tag: str, _: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "iframe", "object", "svg"}:
            self.hidden_depth += 1
        elif not self.hidden_depth and tag in self._BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "iframe", "object", "svg"} and self.hidden_depth:
            self.hidden_depth -= 1
        elif not self.hidden_depth and tag in self._BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden_depth:
            self.parts.append(data)


def _plain_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    parser = _ReadableText()
    try:
        parser.feed(value[:200_000])
        parser.close()
    except Exception:
        return None
    normalized = "\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip())
    return normalized[:100_000] or None


def _safe_url(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 2048:
        return None
    from urllib.parse import urlsplit

    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return None
    return value


def _aware_instant(value: object) -> datetime:
    if not isinstance(value, str):
        raise CalendarProviderError("invalid_event_time")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise CalendarProviderError("invalid_event_time") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise CalendarProviderError("invalid_event_time")
    return parsed


def _original_start(value: object) -> DateValue | InstantValue | None:
    if not isinstance(value, dict):
        return None
    if isinstance(value.get("date"), str):
        try:
            return DateValue(value=date.fromisoformat(value["date"]))
        except ValueError:
            raise CalendarProviderError("invalid_event_time") from None
    if isinstance(value.get("dateTime"), str):
        return InstantValue(value=_aware_instant(value["dateTime"]))
    return None


def _event_external_id(payload: dict[str, object]) -> str:
    recurring_id = payload.get("recurringEventId")
    original = _original_start(payload.get("originalStartTime"))
    if isinstance(recurring_id, str) and recurring_id:
        if original is None:
            raise CalendarProviderError("invalid_event_identity")
        if original.kind == "date":
            key = f"date:{original.value.isoformat()}"
        else:
            key = f"instant:{original.value.astimezone(UTC).isoformat()}"
        return f"series:{recurring_id}:{key}"
    event_id = payload.get("id")
    if isinstance(event_id, str) and event_id:
        return event_id
    raise CalendarProviderError("invalid_event_identity")


def _stable_event_id(calendar: Calendar, external_id: str) -> tuple[SourceRef, str]:
    source = SourceRef(
        account_id=calendar.source.account_id,
        resource_kind="calendar_event",
        namespace=calendar.source.external_id,
        external_id=external_id,
    )
    return source, entity_id(source)


def _participation(payload: dict[str, object]) -> ParticipationResponse | None:
    attendees = payload.get("attendees")
    if not isinstance(attendees, list):
        return None
    self_entries = [item for item in attendees if isinstance(item, dict) and item.get("self") is True]
    if len(self_entries) != 1:
        return None
    return {
        "accepted": ParticipationResponse.ACCEPTED,
        "declined": ParticipationResponse.DECLINED,
        "tentative": ParticipationResponse.TENTATIVE,
        "needsAction": ParticipationResponse.NEEDS_ACTION,
    }.get(self_entries[0].get("responseStatus"))


def _event(calendar: Calendar, payload: dict[str, object]) -> CalendarEvent | None:
    status_value = payload.get("status")
    status = {
        "confirmed": EventStatus.CONFIRMED,
        "tentative": EventStatus.TENTATIVE,
        "cancelled": EventStatus.CANCELED,
    }.get(status_value, EventStatus.UNKNOWN)
    if status == EventStatus.CANCELED:
        return None
    start, end = payload.get("start"), payload.get("end")
    if not isinstance(start, dict) or not isinstance(end, dict):
        raise CalendarProviderError("invalid_event_time")
    if isinstance(start.get("date"), str) and isinstance(end.get("date"), str):
        try:
            span = AllDaySpan(
                start_date=date.fromisoformat(start["date"]),
                end_date_exclusive=date.fromisoformat(end["date"]),
            )
        except (ValueError, ValidationError):
            raise CalendarProviderError("invalid_event_time") from None
    elif isinstance(start.get("dateTime"), str) and isinstance(end.get("dateTime"), str):
        source_timezone = start.get("timeZone")
        if not isinstance(source_timezone, str):
            source_timezone = calendar.timezone
        try:
            span = TimedSpan(
                start_at=_aware_instant(start["dateTime"]),
                end_at=_aware_instant(end["dateTime"]),
                source_timezone=source_timezone,
            )
        except (ValueError, ValidationError):
            raise CalendarProviderError("invalid_event_time") from None
    else:
        raise CalendarProviderError("invalid_event_time")

    external_id = _event_external_id(payload)
    source, event_id = _stable_event_id(calendar, external_id)
    i_cal_uid = payload.get("iCalUID")
    original = _original_start(payload.get("originalStartTime"))
    recurring_id = payload.get("recurringEventId")
    series_id = f"google:{i_cal_uid}" if isinstance(i_cal_uid, str) and i_cal_uid else None
    if series_id is None and isinstance(recurring_id, str):
        series_id = f"google:{calendar.source.account_id}:{calendar.source.external_id}:{recurring_id}"
    equivalence_key = None
    if isinstance(i_cal_uid, str) and i_cal_uid and (
        not isinstance(recurring_id, str) or not recurring_id or original is not None
    ):
        occurrence = "single"
        if original is not None:
            occurrence = (
                f"date:{original.value.isoformat()}"
                if original.kind == "date"
                else f"instant:{original.value.astimezone(UTC).isoformat()}"
            )
        equivalence_key = f"google:{i_cal_uid}:{occurrence}"

    conference = payload.get("conferenceData")
    video_link = None
    if isinstance(conference, dict) and isinstance(conference.get("entryPoints"), list):
        video_link = next(
            (
                item.get("uri")
                for item in conference["entryPoints"]
                if isinstance(item, dict) and item.get("entryPointType") == "video"
            ),
            None,
        )
    join_url = _safe_url(payload.get("hangoutLink")) or _safe_url(video_link)
    updated = payload.get("updated")
    source_updated_at = _aware_instant(updated) if isinstance(updated, str) else None
    transparency = payload.get("transparency")
    busy = True if transparency == "opaque" else False if transparency == "transparent" else None
    return CalendarEvent(
        id=event_id,
        source=source.model_copy(update={"source_url": _safe_url(payload.get("htmlLink"))}),
        calendar_id=calendar.id,
        title=_plain_text(payload.get("summary")),
        span=span,
        status=status,
        busy=busy,
        source_updated_at=source_updated_at,
        description=_plain_text(payload.get("description")),
        location=_plain_text(payload.get("location")),
        join_url=join_url,
        participation=_participation(payload),
        series_id=series_id,
        original_start=original,
        equivalence_key=equivalence_key,
    )


class GoogleCalendarProvider:
    """Bounded Google Calendar REST adapter using the existing read-only OAuth grant."""

    def __init__(self, *, session: requests.Session | None = None):
        self.session = session or requests.Session()

    def _get(self, url: str, access_token: str, params: dict[str, object]) -> dict[str, object]:
        headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
        for attempt in range(3):
            try:
                response = self.session.get(url, params=params, headers=headers, timeout=(3, 8))
            except requests.RequestException:
                if attempt < 2:
                    time.sleep(0.2 * (attempt + 1))
                    continue
                raise CalendarProviderError("provider_unavailable", retryable=True) from None
            if response.status_code in _RETRYABLE_STATUS and attempt < 2:
                time.sleep(0.2 * (attempt + 1))
                continue
            if response.status_code == 401:
                raise CalendarProviderError("authorization_expired")
            if response.status_code == 403:
                raise CalendarProviderError("calendar_access_denied")
            if response.status_code == 404:
                raise CalendarProviderError("calendar_unavailable")
            if response.status_code >= 400:
                raise CalendarProviderError("provider_unavailable", retryable=response.status_code in _RETRYABLE_STATUS)
            if len(response.content) > _MAX_BODY_BYTES:
                raise CalendarProviderError("provider_response_too_large")
            try:
                payload = response.json()
            except (ValueError, json.JSONDecodeError):
                raise CalendarProviderError("provider_response_invalid") from None
            if not isinstance(payload, dict):
                raise CalendarProviderError("provider_response_invalid")
            return payload
        raise CalendarProviderError("provider_unavailable", retryable=True)

    def discover(self, account_id: str, access_token: str) -> tuple[tuple[Calendar, str | None], ...]:
        result: list[tuple[Calendar, str | None]] = []
        page_token: str | None = None
        for _ in range(_MAX_PAGES):
            params: dict[str, object] = {
                "maxResults": _CALENDAR_PAGE_SIZE,
                "showDeleted": "false",
            }
            if page_token:
                params["pageToken"] = page_token
            payload = self._get(f"{_BASE_URL}/users/me/calendarList", access_token, params)
            items = payload.get("items")
            if not isinstance(items, list):
                raise CalendarProviderError("provider_response_invalid")
            for item in items:
                if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                    raise CalendarProviderError("provider_response_invalid")
                if item.get("deleted") is True:
                    continue
                access_role = item.get("accessRole")
                if access_role not in {"owner", "writer", "reader"}:
                    continue
                calendar_id = item["id"]
                source = SourceRef(
                    account_id=account_id,
                    resource_kind="calendar",
                    namespace="google-calendar",
                    external_id=calendar_id,
                )
                result.append((
                    Calendar(
                        id=entity_id(source),
                        source=source,
                        name=_plain_text(item.get("summary")) or "Unnamed calendar",
                        timezone=item.get("timeZone") if isinstance(item.get("timeZone"), str) else None,
                    ),
                    access_role,
                ))
            next_token = payload.get("nextPageToken")
            if not next_token:
                return tuple(result)
            if not isinstance(next_token, str):
                raise CalendarProviderError("provider_response_invalid")
            page_token = next_token
        raise CalendarProviderError("provider_page_limit")
    def acquire(
        self,
        calendar: Calendar,
        access_token: str,
        start: datetime,
        end: datetime,
    ) -> CalendarAcquisition:
        if start.tzinfo is None or end.tzinfo is None or end <= start:
            raise ValueError("calendar acquisition requires a positive aware window")
        calendar_external_id = quote(calendar.source.external_id, safe="")
        params: dict[str, object] = {
            "singleEvents": "true",
            "showDeleted": "true",
            "maxResults": _PAGE_SIZE,
            "timeMin": start.isoformat(),
            "timeMax": end.isoformat(),
        }
        events: list[CalendarEvent] = []
        cancelled: list[str] = []
        page_token: str | None = None
        deadline = time.monotonic() + _MAX_SECONDS
        for _ in range(_MAX_PAGES):
            if time.monotonic() > deadline or len(events) + len(cancelled) > _MAX_EVENTS:
                raise CalendarProviderError("provider_page_limit")
            page_params = dict(params)
            if page_token:
                page_params["pageToken"] = page_token
            payload = self._get(
                f"{_BASE_URL}/calendars/{calendar_external_id}/events",
                access_token,
                page_params,
            )
            items = payload.get("items")
            if not isinstance(items, list):
                raise CalendarProviderError("provider_response_invalid")
            for item in items:
                if not isinstance(item, dict):
                    raise CalendarProviderError("provider_response_invalid")
                if item.get("status") == "cancelled":
                    external_id = _event_external_id(item)
                    source, event_id = _stable_event_id(calendar, external_id)
                    cancelled.append(event_id)
                    continue
                event = _event(calendar, item)
                if event is not None:
                    events.append(event)
                if len(events) + len(cancelled) > _MAX_EVENTS:
                    raise CalendarProviderError("provider_event_limit")
            next_token = payload.get("nextPageToken")
            if not next_token:
                return CalendarAcquisition(
                    events=tuple(events),
                    cancelled_occurrence_ids=tuple(cancelled),
                    complete=True,
                )
            if not isinstance(next_token, str):
                raise CalendarProviderError("provider_response_invalid")
            page_token = next_token
        raise CalendarProviderError("provider_page_limit")
