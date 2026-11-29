import { useEffect, useMemo, useRef, useState } from "react";
import type { Project } from "./brief";
import { tasksCopy as c } from "./tasksCopy";
import "./tasks.css";
import { readSourceSelection, sourceSelected, toggleSource, type SourceSelection } from "./sourceSelection";

type Stage = keyof typeof c.stages;
type Availability = "not_configured" | "disabled" | "pending" | "ready" | "partial" | "unavailable";
type Task = { id: string; title: string; status: Stage; deadline: { kind: "date" | "instant" | "floating"; value: string } | null; planned_for: string | null; work_window?: { start_date: string; end_date: string } | null; project_id: string | null; source_id: string };
type Source = { id: string; label: string; availability: Availability; count_incomplete: boolean };
type Snapshot = { snapshot_at: string; timezone: string | null; tasks: Task[]; projects: Project[]; sources: Source[]; availability: Availability };
type Filters = { date: string; status: string; project: string; sources: SourceSelection; from: string; to: string };
const defaults: Filters = { date: "all", status: "all", project: "all", sources: { mode: "all" }, from: "", to: "" };
const stages = Object.keys(c.stages) as Stage[];
const availabilities: Availability[] = ["not_configured", "disabled", "pending", "ready", "partial", "unavailable"];
const days = ["all", "dated", "undated", "overdue", "upcoming", "custom"] as const;

function initialFilters(): Filters {
  try {
    const value = JSON.parse(localStorage.getItem("tasks-filters") || "{}");
    return { ...defaults, ...Object.fromEntries(Object.entries(defaults).filter(([key]) => key !== "sources").map(([key, fallback]) => [key, typeof value[key] === "string" ? value[key] : fallback])), sources: readSourceSelection(value.sources, value.source) };
  } catch { return defaults; }
}
function localDay(value: string, timezone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: timezone, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date(value));
  const part = (type: string) => parts.find((item) => item.type === type)?.value;
  return `${part("year")}-${part("month")}-${part("day")}`;
}
function shift(day: string, n: number): string {
  const value = new Date(`${day}T00:00:00Z`);
  value.setUTCDate(value.getUTCDate() + n);
  return value.toISOString().slice(0, 10);
}
function startOfWeek(day: string): string {
  const weekday = new Date(`${day}T00:00:00Z`).getUTCDay();
  return shift(day, -((weekday + 6) % 7));
}
function taskDates(task: Task, timezone: string): { deadline: string | null; planned: string | null } {
  const deadline = task.deadline;
  return { deadline: deadline ? deadline.kind === "instant" ? localDay(deadline.value, timezone) : deadline.value.slice(0, 10) : null, planned: task.planned_for };
}
function taskRange(task: Task, timezone: string, today: string): { start: string; end: string; kind: "saved" | "guide" } | null {
  if (task.work_window) return { start: task.work_window.start_date, end: task.work_window.end_date, kind: "saved" };
  const deadline = taskDates(task, timezone).deadline;
  return task.status === "in_progress" && deadline && deadline >= today ? { start: today, end: deadline, kind: "guide" } : null;
}
function intersects(start: string, end: string, from: string, to: string): boolean {
  return (!to || start <= to) && (!from || end >= from);
}
function parseSnapshot(value: unknown): Snapshot {
  if (!value || typeof value !== "object") throw new Error("Invalid snapshot");
  const snapshot = value as Snapshot;
  if (!Array.isArray(snapshot.tasks) || !Array.isArray(snapshot.projects) || !Array.isArray(snapshot.sources) || typeof snapshot.snapshot_at !== "string" || Number.isNaN(Date.parse(snapshot.snapshot_at)) || !availabilities.includes(snapshot.availability)) throw new Error("Invalid snapshot");
  if (snapshot.timezone !== null) {
    if (typeof snapshot.timezone !== "string") throw new Error("Invalid timezone");
    new Intl.DateTimeFormat("pl-PL", { timeZone: snapshot.timezone }).format();
  }
  for (const project of snapshot.projects) if (typeof project.id !== "string" || typeof project.name !== "string") throw new Error("Invalid project");
  for (const task of snapshot.tasks) {
    if (typeof task.id !== "string" || typeof task.title !== "string" || !stages.includes(task.status) || typeof task.source_id !== "string" || (task.deadline !== null && (!task.deadline || !["date", "instant", "floating"].includes(task.deadline.kind) || typeof task.deadline.value !== "string"))) throw new Error("Invalid task");
  }
  for (const source of snapshot.sources) if (typeof source.id !== "string" || typeof source.label !== "string" || !availabilities.includes(source.availability) || typeof source.count_incomplete !== "boolean") throw new Error("Invalid source");
  return snapshot;
}

export function TasksWorkspace({ onOpen, onSnapshot }: { onOpen: (id: string) => void; onSnapshot: (projects: Project[], timezone: string | null) => void }) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [filters, setFilters] = useState<Filters>(initialFilters);
  const [windowStart, setWindowStart] = useState<string | null>(null);
  const [planning, setPlanning] = useState<Task | null>(null);
  const [draft, setDraft] = useState({ start: "", end: "" });
  const [planError, setPlanError] = useState("");
  const [planStatus, setPlanStatus] = useState("");
  const [saving, setSaving] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const planningTrigger = useRef<HTMLButtonElement | null>(null);
  const mutationEpoch = useRef(0);
  useEffect(() => { if (planning && dialog.current && !dialog.current.open) dialog.current.showModal(); }, [planning]);
  const board = useRef<HTMLElement>(null);
  const snapshotCallback = useRef(onSnapshot);
  snapshotCallback.current = onSnapshot;
  useEffect(() => { try { localStorage.setItem("tasks-filters", JSON.stringify(filters)); } catch { /* storage is optional */ } }, [filters]);
  useEffect(() => {
    let active = true, inFlight = false, timer: number | undefined;
    let controller: AbortController | null = null;
    const refresh = async () => {
      if (!active || inFlight) return;
      if (document.visibilityState !== "visible") { timer = window.setTimeout(refresh, 10000); return; }
      inFlight = true;
      controller = new AbortController();
      const timeout = window.setTimeout(() => controller?.abort(), 5000);
      const epoch = mutationEpoch.current;
      try {
        const response = await fetch("/api/tasks", { cache: "no-store", signal: controller.signal, headers: { "X-CoS-Request": "tasks" } });
        if (!response.ok) throw new Error("Task request failed");
        const next = parseSnapshot(await response.json());
        if (!active) return;
        setFilters((old) => ({
          ...old,
          project: old.project === "all" || old.project === "none" || next.projects.some((project) => project.id === old.project) ? old.project : "all",
        }));
        setSnapshot((old) => epoch === mutationEpoch.current || !old ? next : { ...next, tasks: next.tasks.map((task) => { const previous = old.tasks.find((item) => item.id === task.id); return previous ? { ...task, work_window: previous.work_window } : task; }) }); setFailed(false); snapshotCallback.current(next.projects, next.timezone);
        if (next.timezone) setWindowStart((old) => old ?? startOfWeek(localDay(new Date().toISOString(), next.timezone!)));
      } catch { if (active) setFailed(true); }
      finally { window.clearTimeout(timeout); inFlight = false; if (active) timer = window.setTimeout(refresh, 10000); }
    };
    const onVisible = () => { if (document.visibilityState === "visible" && !inFlight) { window.clearTimeout(timer); void refresh(); } };
    void refresh(); document.addEventListener("visibilitychange", onVisible);
    return () => { active = false; window.clearTimeout(timer); controller?.abort(); document.removeEventListener("visibilitychange", onVisible); };
  }, [attempt]);
  const timezone = snapshot?.timezone;
  const [clock, setClock] = useState(() => Date.now());
  useEffect(() => {
    if (!timezone) return;
    let timer: number;
    const schedule = () => {
      const now = Date.now(); setClock(now);
      const current = localDay(new Date(now).toISOString(), timezone);
      let low = now, high = now + 48 * 60 * 60 * 1000;
      while (high - low > 1000) {
        const mid = Math.floor((low + high) / 2);
        if (localDay(new Date(mid).toISOString(), timezone) === current) low = mid; else high = mid;
      }
      timer = window.setTimeout(schedule, high - now + 50);
    };
    const onVisible = () => { if (document.visibilityState === "visible") { window.clearTimeout(timer); schedule(); } };
    schedule(); document.addEventListener("visibilitychange", onVisible);
    return () => { window.clearTimeout(timer); document.removeEventListener("visibilitychange", onVisible); };
  }, [timezone]);
  const today = timezone ? localDay(new Date(clock).toISOString(), timezone) : null;
  const scoped = useMemo(() => (snapshot?.tasks || []).filter((task) =>
    (filters.project === "all" || (filters.project === "none" ? task.project_id === null : task.project_id === filters.project)) &&
    sourceSelected(filters.sources, task.source_id)), [snapshot, filters.project, filters.sources]);
  const filtered = scoped.filter((task) => {
    if (filters.status !== "all" && task.status !== filters.status) return false;
    if (!timezone || !today) return filters.date === "all";
    const dates = taskDates(task, timezone), values = [dates.deadline, dates.planned].filter((date): date is string => date !== null);
    const window = task.work_window;
    switch (filters.date) {
      case "dated": return values.length > 0 || !!window;
      case "undated": return values.length === 0 && !window;
      case "overdue": return dates.deadline !== null && dates.deadline < today && ["backlog", "todo", "in_progress"].includes(task.status);
      case "upcoming": return values.some((date) => date > today) || !!window && window.end_date > today;
      case "custom": return values.some((date) => (!filters.from || date >= filters.from) && (!filters.to || date <= filters.to)) || !!window && intersects(window.start_date, window.end_date, filters.from, filters.to);
      default: return true;
    }
  });
  const selectedSources = (snapshot?.sources || []).filter((source) => sourceSelected(filters.sources, source.id) && (filters.sources.mode !== "all" || source.availability !== "disabled"));
  const canCount = filters.sources.mode === "subset" && filters.sources.ids.length === 0 || selectedSources.some((source) => source.availability === "ready" || source.availability === "partial");
  const missingSelected = filters.sources.mode === "subset" && filters.sources.ids.some((id) => !snapshot?.sources.some((source) => source.id === id));
  const countIncomplete = failed || missingSelected || selectedSources.some((source) => source.availability !== "ready" || source.count_incomplete);
  const count = timezone ? scoped.filter((task) => task.status === "in_progress" && !task.deadline && !task.planned_for && !task.work_window).length : 0;
  const projectName = (id: string | null) => snapshot?.projects.find((item) => item.id === id)?.name || c.noProject;
  const sourceName = (id: string) => snapshot?.sources.find((item) => item.id === id)?.label || id;
  const update = (key: Exclude<keyof Filters, "sources">, value: string) => setFilters((old) => ({ ...old, [key]: value }));
  const openPlanning = (task: Task, trigger: HTMLButtonElement) => {
    planningTrigger.current = trigger;
    setDraft({ start: task.work_window?.start_date || "", end: task.work_window?.end_date || "" });
    setPlanStatus("");
    setPlanError("");
    setPlanning(task);
  };
  const closePlanning = () => {
    dialog.current?.close();
    setPlanning(null);
    window.requestAnimationFrame(() => {
      if (planningTrigger.current?.isConnected) planningTrigger.current.focus();
      else board.current?.focus();
    });
  };
  const savePlanning = async (remove: boolean) => {
    if (!planning || saving) return;
    if (!remove && (!draft.start || !draft.end || draft.start > draft.end)) { setPlanError(c.invalidWindow); return; }
    setSaving(true); setPlanError("");
    try {
      const session = await fetch("/api/tasks/planning-session", { cache: "no-store", headers: { "X-CoS-Request": "tasks" } });
      if (!session.ok) throw new Error("session");
      const { csrf_token } = await session.json();
      const response = await fetch(`/api/tasks/${encodeURIComponent(planning.id)}/work-window`, {
        method: remove ? "DELETE" : "PUT", cache: "no-store",
        headers: { "X-CoS-Request": "tasks", "X-CSRF-Token": csrf_token, ...(remove ? {} : { "Content-Type": "application/json" }) },
        ...(remove ? {} : { body: JSON.stringify({ start_date: draft.start, end_date: draft.end }) }),
      });
      if (!response.ok) throw new Error("save");
      const result = await response.json();
      mutationEpoch.current++;
      setPlanStatus(remove ? c.planRemoved : c.planSaved);
      setSnapshot((old) => old && ({ ...old, tasks: old.tasks.map((task) => task.id === planning.id ? { ...task, work_window: result.work_window } : task) }));
      closePlanning();
    } catch { setPlanError(c.planFailed); }
    finally { setSaving(false); }
  };
  const visibleDays = windowStart ? Array.from({ length: 28 }, (_, i) => shift(windowStart, i)) : [];
  const overlaps = new Set(visibleDays.filter((day) => filtered.filter((task) => task.work_window && !["done", "canceled"].includes(task.status) && intersects(task.work_window.start_date, task.work_window.end_date, day, day)).length >= 2));
  const rows = timezone && today && visibleDays.length ? filtered.filter((task) => { const dates = taskDates(task, timezone); const range = taskRange(task, timezone, today); return visibleDays.some((day) => day === dates.deadline || day === dates.planned) || !!range && intersects(range.start, range.end, visibleDays[0], visibleDays[visibleDays.length - 1]); }) : [];
  return <div className="content tasks-workspace">
    <div className="page-heading"><div><h1>{c.title}</h1><p>{c.intro}</p></div><button type="button" className="integration-button" onClick={() => setAttempt((n) => n + 1)}>{c.refresh}</button></div>
    {planStatus && <p role="status">{planStatus}</p>}
    {failed && <p className="integration-alert error" role="alert">{snapshot ? c.error : c.initialError}</p>}
    {!snapshot ? <p role="status">{failed ? c.unavailable : c.loading}</p> : <>
      {failed ? (
        <p className="integration-alert warning" role="status">
          {c.lastAvailable} · {c.snapshotTime}:{" "}
          <time dateTime={snapshot.snapshot_at}>{new Intl.DateTimeFormat("pl-PL", {
            dateStyle: "short", timeStyle: "medium", timeZone: snapshot.timezone || "UTC",
          }).format(new Date(snapshot.snapshot_at))} ({snapshot.timezone || "UTC"})</time>
        </p>
      ) : <p className="integration-alert" role="status">{c[snapshot.availability]}</p>}
      {!timezone && <p className="integration-alert warning">{c.timezoneMissing}</p>}
      {snapshot.sources.length > 0 && <details><summary>{failed ? c.historicalSources : c.source}</summary><ul>{snapshot.sources.map((source) => <li key={source.id}>{source.label}: {failed ? `${c.historicalStatus} ${c.historicalAvailability[source.availability]}` : c[source.availability]}{source.count_incomplete ? ` (${c.incomplete})` : ""}</li>)}</ul></details>}
      <div className="tasks-filters">
        <label>{c.date}<select value={filters.date} onChange={(e) => update("date", e.target.value)}>{days.map((day) => <option key={day} value={day}>{c[day]}</option>)}</select></label>
        {filters.date === "custom" && <><label>{c.from}<input type="date" value={filters.from} onChange={(e) => update("from", e.target.value)} /></label><label>{c.to}<input type="date" value={filters.to} onChange={(e) => update("to", e.target.value)} /></label></>}
        <label>{c.status}<select value={filters.status} onChange={(e) => update("status", e.target.value)}><option value="all">{c.all}</option>{stages.map((stage) => <option value={stage} key={stage}>{c.stages[stage]}</option>)}</select></label>
        <label>{c.project}<select value={filters.project} onChange={(e) => update("project", e.target.value)}><option value="all">{c.all}</option><option value="none">{c.noProject}</option>{snapshot.projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}</select></label>
        <details className="tasks-source-filter"><summary>{c.source}: {filters.sources.mode === "all" ? c.all : filters.sources.ids.length === 0 ? c.none : `${filters.sources.ids.length} ${c.selected}`}</summary><div className="tasks-source-options"><div><button type="button" onClick={() => setFilters((old) => ({ ...old, sources: { mode: "all" } }))}>{c.selectAll}</button> <button type="button" onClick={() => setFilters((old) => ({ ...old, sources: { mode: "subset", ids: [] } }))}>{c.clear}</button></div>{[...snapshot.sources, ...(filters.sources.mode === "subset" ? filters.sources.ids.filter((id) => !snapshot.sources.some((source) => source.id === id)).map((id) => ({ id, label: `${id} (${c.unavailable})`, availability: "unavailable" as const, count_incomplete: true })) : [])].map((source) => <label key={source.id}><input type="checkbox" checked={sourceSelected(filters.sources, source.id)} onChange={(event) => setFilters((old) => ({ ...old, sources: toggleSource(old.sources, source.id, snapshot.sources.map((item) => item.id), event.target.checked) }))} /><span>{source.label} ({failed && snapshot.sources.some((item) => item.id === source.id) ? `${c.historicalStatus} ${c.historicalAvailability[source.availability]}` : c[source.availability]}{source.count_incomplete ? `, ${c.incomplete}` : ""})</span></label>)}</div></details>
      </div>
      <section className="tasks-section" aria-labelledby="tasks-timeline-title"><div className="tasks-section-heading"><h2 id="tasks-timeline-title">{c.timeline}</h2><div className="tasks-controls"><button type="button" onClick={() => windowStart && setWindowStart(shift(windowStart, -28))}>{c.previous}</button><button type="button" onClick={() => today && setWindowStart(startOfWeek(today))}>{c.today}</button><button type="button" onClick={() => windowStart && setWindowStart(shift(windowStart, 28))}>{c.next}</button></div></div>
        <p>{c.deadline}: ● · {c.overdueDeadline}: ! · {c.planned}: ◆ · {c.savedWindow}: ▰ · {c.guide}: ┄ · {c.overlap}: ▧</p>
        <div className="tasks-grid-scroll" tabIndex={0}><table className="tasks-grid"><thead><tr><th>{c.title}</th>{visibleDays.map((day) => <th key={day} scope="col" className={[overlaps.has(day) ? "tasks-overlap" : "", day === today ? "tasks-today" : ""].join(" ")} title={overlaps.has(day) ? c.overlap : undefined} aria-current={day === today ? "date" : undefined}><time dateTime={day}>{day === today && <span>{c.today}<br /></span>}{day.slice(5)}</time></th>)}</tr></thead><tbody>{rows.map((task) => { const dates = taskDates(task, timezone!); const range = taskRange(task, timezone!, today!); return <tr key={task.id}><th scope="row"><button type="button" onClick={() => onOpen(task.id)}>{task.title}</button></th>{visibleDays.map((day) => { const inside = range && intersects(range.start, range.end, day, day); const overdue = dates.deadline === day && day < today!; return <td key={day} className={[overlaps.has(day) ? "tasks-overlap" : "", day === today ? "tasks-today" : ""].join(" ")}>{inside && <span className={`tasks-bar tasks-bar-${range.kind}`} title={range.kind === "saved" ? c.savedWindow : c.guide} aria-label={range.kind === "saved" ? c.savedWindow : c.guide} />}{dates.deadline === day && <span className="tasks-marker" title={overdue ? c.overdueDeadline : c.deadline} aria-label={overdue ? c.overdueDeadline : c.deadline}>{overdue ? "!" : "●"}</span>}{dates.planned === day && <span className="tasks-marker" title={c.planned} aria-label={c.planned}>◆</span>}</td>; })}</tr>; })}</tbody></table></div>
        {rows.length === 0 && <p>{c.noDated}</p>}
        <button className="integration-button" type="button" onClick={() => { setFilters((old) => ({ ...old, date: "undated", status: "in_progress" })); board.current?.scrollIntoView(); board.current?.focus(); }}>{c.count}: {canCount && timezone ? count : "—"}{countIncomplete && canCount ? ` (${c.incomplete})` : ""}</button>
      </section>
      <section className="tasks-section" ref={board} tabIndex={-1} aria-labelledby="tasks-board-title"><h2 id="tasks-board-title">{c.board}</h2>{filtered.length === 0 && <p>{c.empty}</p>}<div className="tasks-board">{stages.map((stage) => <div className="tasks-column" key={stage}><h3>{c.stages[stage]}</h3>{filtered.filter((task) => task.status === stage).map((task) => <article className="tasks-card" key={task.id}><button type="button" className="tasks-card-detail" onClick={() => onOpen(task.id)}><strong>{task.title}</strong><span>{projectName(task.project_id)}</span><span>{sourceName(task.source_id)}</span></button>{(!["done", "canceled"].includes(task.status) || task.work_window) && <button type="button" onClick={(event) => openPlanning(task, event.currentTarget)}>{task.work_window ? c.changePlan : c.plan}</button>}</article>)}</div>)}</div></section>
      <dialog ref={dialog} onCancel={(event) => { event.preventDefault(); if (!saving) closePlanning(); }} aria-labelledby="planning-title">
        {planning && <form onSubmit={(event) => { event.preventDefault(); void savePlanning(false); }}><h2 id="planning-title">{c.plan}: {planning.title}</h2>
          <label>{c.from}<input type="date" value={draft.start} required disabled={saving || ["done", "canceled"].includes(planning.status)} onChange={(event) => setDraft({ ...draft, start: event.target.value })} /></label>
          <label>{c.to}<input type="date" value={draft.end} required disabled={saving || ["done", "canceled"].includes(planning.status)} onChange={(event) => setDraft({ ...draft, end: event.target.value })} /></label>
          {timezone && planning.deadline && draft.end && draft.end > (taskDates(planning, timezone).deadline || draft.end) && <p role="status">{c.deadlineWarning}</p>}
          {planError && <p role="alert">{planError}</p>}
          {!["done", "canceled"].includes(planning.status) && <button type="submit" disabled={saving}>{c.save}</button>}
          {planning.work_window && <button type="button" disabled={saving} onClick={() => void savePlanning(true)}>{c.removePlan}</button>}
          <button type="button" disabled={saving} onClick={closePlanning}>{c.cancel}</button>
        </form>}
      </dialog>
    </>}
  </div>;
}
