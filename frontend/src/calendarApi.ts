import {
  parseCalendarEventDetail,
  parseCalendarSettings,
} from "./brief";
import type { CalendarEventDetail, CalendarSettingsData } from "./brief";

let csrfToken: string | null = null;

async function request(path: string, init: RequestInit = {}): Promise<unknown> {
  const headers = new Headers(init.headers);
  headers.set("X-CoS-Request", "calendar");
  const response = await fetch(path, {
    ...init,
    credentials: "same-origin",
    cache: "no-store",
    headers,
  });
  if (!response.ok) throw new Error(`calendar_api_${response.status}`);
  return response.json() as Promise<unknown>;
}

export async function fetchCalendarSettings(signal?: AbortSignal): Promise<CalendarSettingsData> {
  const settings = parseCalendarSettings(await request("/api/calendar/settings", { signal }));
  csrfToken = settings.csrf_token;
  return settings;
}

export async function fetchCalendarEventDetail(
  groupId: string,
  signal?: AbortSignal,
): Promise<CalendarEventDetail> {
  return parseCalendarEventDetail(await request(
    `/api/calendar/events/${encodeURIComponent(groupId)}`,
    { signal },
  ));
}

export async function calendarMutation(path: string, body: unknown): Promise<unknown> {
  if (csrfToken === null) await fetchCalendarSettings();
  return request(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrfToken ?? "",
    },
    body: JSON.stringify(body),
  });
}
