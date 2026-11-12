import { useEffect, useState } from "react";
import { copy } from "./copy";
import type { CalendarCatalogItem, CalendarSettingsData } from "./brief";
import { calendarMutation, fetchCalendarSettings } from "./calendarApi";

type Props = { onChanged: () => void };

function sourceState(settings: CalendarSettingsData, item: CalendarCatalogItem) {
  return settings.source_states.find((state) => state.account_id === item.account_id && state.scope === item.calendar_id);
}

function errorLabel(code: string): string {
  return copy.calendarSettings.sourceErrors[code as keyof typeof copy.calendarSettings.sourceErrors] ?? copy.calendarSettings.sourceErrors.calendar_sync_failed;
}

function sourceStatusLabel(phase: string, errorCode: string | null): string {
  if (errorCode) return errorLabel(errorCode);
  if (phase === "ready" || phase === "pending" || phase === "disabled") return copy.availability[phase];
  return copy.availability.unavailable;
}

function accessRoleLabel(role: string): string {
  return copy.calendarSettings.accessRoles[
    role as keyof typeof copy.calendarSettings.accessRoles
  ] ?? copy.calendarSettings.unknownRole;
}

export function CalendarSettings({ onChanged }: Props) {
  const [settings, setSettings] = useState<CalendarSettingsData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [markerText, setMarkerText] = useState("");
  const [ruleEnabled, setRuleEnabled] = useState(true);
  const [scope, setScope] = useState<string[]>([]);

  const refresh = async (signal?: AbortSignal) => {
    const value = await fetchCalendarSettings(signal);
    setSettings(value);
    setRuleEnabled(value.rules.busy_rule_enabled);
    setMarkerText(value.rules.busy_markers.join(", "));
    setScope(value.rules.calendar_scope);
  };

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(false);
    refresh(controller.signal)
      .catch(() => { if (!controller.signal.aborted) setError(true); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, []);

  const saveSelections = async (accountId: string) => {
    if (!settings) return;
    const selections = settings.catalogs
      .filter((item) => item.account_id === accountId)
      .map((item) => ({
        account_id: item.account_id,
        calendar_external_id: item.calendar_external_id,
        selected: item.selected,
        participating: item.selected && item.participating,
      }));
    setBusy(true);
    setMessage("");
    try {
      await calendarMutation("/api/calendar/selections", { account_id: accountId, selections });
      await refresh();
      onChanged();
      setMessage(copy.calendarSettings.saved);
    } catch {
      setMessage(copy.calendarSettings.saveFailed);
    } finally {
      setBusy(false);
    }
  };

  const discover = async (accountId: string) => {
    setBusy(true);
    setMessage("");
    try {
      await calendarMutation("/api/calendar/discover", { account_ids: [accountId] });
      await refresh();
      setMessage(copy.calendarSettings.saved);
    } catch {
      setMessage(copy.calendarSettings.discoveryFailed);
    } finally {
      setBusy(false);
    }
  };

  const saveRules = async () => {
    const markers = [...new Set(markerText.split(",").map((marker) => marker.trim()).filter(Boolean))];
    setBusy(true);
    setMessage("");
    try {
      await calendarMutation("/api/calendar/rules", {
        rules: { busy_rule_enabled: ruleEnabled, busy_markers: markers, calendar_scope: scope },
      });
      await refresh();
      onChanged();
      setMessage(copy.calendarSettings.saved);
    } catch {
      setMessage(copy.calendarSettings.saveFailed);
    } finally {
      setBusy(false);
    }
  };

  const toggleCatalog = (calendarId: string, field: "selected" | "participating", checked: boolean) => {
    setSettings((current) => current ? {
      ...current,
      catalogs: current.catalogs.map((item) => item.calendar_id !== calendarId
        ? item
        : { ...item, [field]: field === "participating" ? checked && item.selected : checked }),
    } : current);
  };

  const clearSource = async (item: CalendarCatalogItem) => {
    const phrase = window.prompt(copy.calendarSettings.clearConfirm.replace("{calendar}", item.name));
    if (phrase !== "CLEAR SOURCE DATA") return;
    setBusy(true);
    setMessage("");
    try {
      await calendarMutation(
        `/api/calendar/sources/${encodeURIComponent(item.account_id)}/${encodeURIComponent(item.calendar_id)}/clear`,
        { confirmation: phrase },
      );
      await refresh();
      onChanged();
      setMessage(copy.calendarSettings.cleared);
    } catch {
      setMessage(copy.calendarSettings.saveFailed);
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <section className="content-card card"><p role="status">{copy.calendarSettings.loading}</p></section>;
  if (error || !settings) return (
    <section className="content-card card">
      <p role="alert">{copy.calendarSettings.loadError}</p>
      <button type="button" onClick={() => {
        setLoading(true);
        setError(false);
        refresh().catch(() => setError(true)).finally(() => setLoading(false));
      }}>{copy.calendarSettings.retry}</button>
    </section>
  );

  const authorizedAccounts = settings.accounts.filter((account) =>
    account.authorization_status === "connected" && account.capabilities.includes("google_calendar_read"),
  );
  const participating = settings.catalogs.filter((item) => item.selected && item.participating);

  return (
    <section className="content-card card calendar-settings" aria-labelledby="calendar-settings-title">
      <div className="card-heading">
        <div className="card-heading-copy">
          <h2 id="calendar-settings-title">{copy.calendarSettings.title}</h2>
          <p>{copy.calendarSettings.description}</p>
        </div>
      </div>
      <p className="calendar-freshness">{copy.calendarSettings.freshness}</p>
      {settings.source_gate_errors.map((code) => (
        <p className="calendar-gate-warning" key={code}>{copy.calendarSettings.gates[code as keyof typeof copy.calendarSettings.gates] ?? errorLabel(code)}</p>
      ))}
      <section>
        <h3>{copy.calendarSettings.source}</h3>
        <p>{copy.calendarSettings.discoverHelp}</p>
        {authorizedAccounts.length === 0 && <p>{copy.calendarSettings.noAccounts}</p>}
        {authorizedAccounts.map((account) => {
          const calendars = settings.catalogs.filter((item) => item.account_id === account.id);
          return (
            <article className="calendar-account" key={account.id}>
              <div className="calendar-account-heading">
                <h4>{account.display_name}</h4>
                <button type="button" disabled={busy || settings.source_gate_errors.length > 0} onClick={() => void discover(account.id)}>{copy.calendarSettings.discover}</button>
              </div>
              {calendars.length === 0 ? <p>{copy.calendarSettings.noCalendars}</p> : (
                <>
                  {calendars.map((item) => {
                    const state = sourceState(settings, item);
                    return (
                      <article className="calendar-source-row" key={item.calendar_id}>
                        <div className="calendar-source-title">
                          <strong>{item.name}</strong>
                          <span>{item.timezone ?? ""}{item.access_role ? ` · ${copy.calendarSettings.role}: ${accessRoleLabel(item.access_role)}` : ""}</span>
                        </div>
                        <label>
                          <input type="checkbox" checked={item.selected} disabled={busy} onChange={(event) => toggleCatalog(item.calendar_id, "selected", event.target.checked)} />
                          {copy.calendarSettings.selected}
                        </label>
                        <label>
                          <input type="checkbox" checked={item.selected && item.participating} disabled={busy || !item.selected} onChange={(event) => toggleCatalog(item.calendar_id, "participating", event.target.checked)} />
                          {copy.calendarSettings.participating}
                        </label>
                        <p className="calendar-source-status">
                          {copy.calendarSettings.status}: {state ? sourceStatusLabel(state.phase, state.error_code) : copy.calendarSettings.never}
                          {state?.last_success_at && <> · {copy.calendarSettings.lastSuccess}: {new Intl.DateTimeFormat("pl-PL", { dateStyle: "short", timeStyle: "short" }).format(new Date(state.last_success_at))}</>}
                          {state?.stale && <> · {copy.calendarSettings.stale}</>}
                        </p>
                        <button type="button" disabled={busy} onClick={() => void clearSource(item)}>{copy.calendarSettings.clear}</button>
                      </article>
                    );
                  })}
                  <button type="button" disabled={busy} onClick={() => void saveSelections(account.id)}>{copy.calendarSettings.save}</button>
                </>
              )}
            </article>
          );
        })}
      </section>
      <section className="calendar-rule-settings">
        <h3>{copy.calendarSettings.rulesTitle}</h3>
        <p>{copy.calendarSettings.rulesHelp}</p>
        <label>
          <input type="checkbox" checked={ruleEnabled} disabled={busy} onChange={(event) => setRuleEnabled(event.target.checked)} />
          {copy.calendarSettings.enabled}
        </label>
        <label className="calendar-field">
          {copy.calendarSettings.markers}
          <input value={markerText} disabled={busy} placeholder={copy.calendarSettings.markersPlaceholder} onChange={(event) => setMarkerText(event.target.value)} />
        </label>
        <fieldset>
          <legend>{copy.calendarSettings.scope}</legend>
          <label>
            <input type="checkbox" checked={scope.length === 0} disabled={busy} onChange={(event) => { if (event.target.checked) setScope([]); }} />
            {copy.calendarSettings.allParticipating}
          </label>
          {participating.map((item) => (
            <label key={item.calendar_id}>
              <input type="checkbox" checked={scope.length === 0 || scope.includes(item.calendar_id)} disabled={busy} onChange={(event) => {
                const base = scope.length === 0 ? participating.map((calendar) => calendar.calendar_id) : scope;
                setScope(event.target.checked ? [...new Set([...base, item.calendar_id])] : base.filter((id) => id !== item.calendar_id));
              }} />
              {item.name}
            </label>
          ))}
        </fieldset>
        <button type="button" disabled={busy} onClick={() => void saveRules()}>{copy.calendarSettings.save}</button>
      </section>
      {message && <p role="status">{message}</p>}
    </section>
  );
}
