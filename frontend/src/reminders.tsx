import { useCallback, useEffect, useState } from "react";
import { copy } from "./copy";

type Scope = { id: string; name: string; selected: boolean; state: { phase: string; stale: boolean; last_success_at: string | null } | null };
type Status = { csrf_token: string; paired: boolean; lists: Scope[] };

export function RemindersCard() {
  const [status, setStatus] = useState<Status | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    try {
      const response = await fetch("/api/integrations/reminders", { headers: { "X-CoS-Request": "integrations" }, cache: "no-store" });
      if (!response.ok) throw new Error();
      const value: Status = await response.json();
      if (typeof value.csrf_token !== "string" || typeof value.paired !== "boolean" || !Array.isArray(value.lists)) throw new Error();
      setStatus(value);
      setError(false);
    } catch { setError(true); }
  }, []);
  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 30000);
    return () => window.clearInterval(timer);
  }, [load]);
  async function mutate(path: string, method: string, body?: unknown) {
    if (!status) return;
    setBusy(true);
    try {
      const response = await fetch(`/api/integrations/reminders${path}`, {
        method, cache: "no-store", headers: { "X-CoS-Request": "integrations", "X-CSRF-Token": status.csrf_token, "Content-Type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      if (!response.ok) throw new Error();
      const value = await response.json();
      if (typeof value.token === "string") setToken(value.token);
      await load();
    } catch { setError(true); }
    finally { setBusy(false); }
  }
  return <section className="integration-card card" aria-labelledby="reminders-heading">
    <h2 id="reminders-heading">{copy.reminders.title}</h2>
    <p>{copy.reminders.description}</p>
    {error && <p role="alert">{copy.reminders.error}</p>}
    {status && !status.paired && <button className="integration-button" type="button" disabled={busy} onClick={() => void mutate("/pair", "POST")}>{copy.reminders.pair}</button>}
    {token && <label>{copy.reminders.token}<textarea readOnly value={token} rows={3} /></label>}
    {status?.paired && <>
      {status.lists.length === 0 && <p>{copy.reminders.waiting}</p>}
      <ul>{status.lists.map((list) => <li key={list.id}>
        <label><input type="checkbox" checked={list.selected} disabled={busy} onChange={(event) => void mutate(`/lists/${encodeURIComponent(list.id)}`, "PUT", { selected: event.target.checked })} /> {list.name}</label>
        {list.selected && <span> — {list.state?.stale ? copy.reminders.stale : list.state?.phase === "ready" ? copy.reminders.ready : list.state?.phase === "error" ? copy.reminders.unavailable : copy.reminders.pending}</span>}
      </li>)}</ul>
      <button className="integration-button danger" type="button" disabled={busy} onClick={() => { if (window.confirm(copy.reminders.confirm)) { setToken(null); void mutate("/disconnect", "POST"); } }}>{copy.reminders.disconnect}</button>
    </>}
  </section>;
}
