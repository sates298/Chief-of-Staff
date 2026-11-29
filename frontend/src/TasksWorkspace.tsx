import { useEffect, useMemo, useRef, useState } from "react";
import type { Project } from "./brief";
import { tasksCopy as c } from "./tasksCopy";
import "./tasks.css";
import { sourceSelected, type SourceSelection } from "./sourceSelection";
import { isOverdue, localDay, matchesScope, matchesTask, readFilters, taskDates, timelineRowVisible, toggleFilterOption, type Filters } from "./taskFilters";
import { useTimelinePlanning } from "./useTimelinePlanning";

type Stage = keyof typeof c.stages;
type Availability = "not_configured" | "disabled" | "pending" | "ready" | "partial" | "unavailable";
type Task = { id: string; title: string; status: Stage; deadline: { kind: "date" | "instant" | "floating"; value: string } | null; planned_for: string | null; work_window?: { start_date: string; end_date: string } | null; project_id: string | null; source_id: string };
type Source = { id: string; label: string; availability: Availability; count_incomplete: boolean };
type Snapshot = { snapshot_at: string; timezone: string | null; tasks: Task[]; projects: Project[]; sources: Source[]; availability: Availability };
const stages = Object.keys(c.stages) as Stage[];
const availabilities: Availability[] = ["not_configured", "disabled", "pending", "ready", "partial", "unavailable"];
const days = ["dated", "undated", "overdue", "upcoming", "custom"] as const;
const canPlan = (task: Task) => task.status !== "done" && task.status !== "canceled";

function initialFilters(): Filters {
  try { return readFilters(JSON.parse(localStorage.getItem("tasks-filters") || "{}")); }
  catch { return readFilters({}); }
}

type FilterOption = { id: string; label: string };
function FilterPicker({ title, selection, options, onChange, allIds, customDate = false }: { title: string; selection: SourceSelection; options: FilterOption[]; onChange: (selection: SourceSelection) => void; allIds?: string[]; customDate?: boolean }) {
  const availableIds = allIds ?? options.map((option) => option.id);
  return <details className="tasks-source-filter"><summary><span className="tasks-filter-title">{title}</span><span className="tasks-filter-value">{selection.mode === "all" ? c.all : selection.ids.length === 0 ? c.none : `${selection.ids.length} ${c.selected}`}</span></summary><div className="tasks-source-options"><div><button type="button" onClick={() => onChange({ mode: "all" })}>{c.selectAll}</button> <button type="button" onClick={() => onChange({ mode: "subset", ids: [] })}>{c.clear}</button></div>{options.map((option) => <label key={option.id}><input type="checkbox" checked={selection.mode === "all" ? availableIds.includes(option.id) : selection.ids.includes(option.id)} onChange={(event) => onChange(toggleFilterOption(selection, option.id, availableIds, event.target.checked, customDate))} /><span>{option.label}</span></label>)}</div></details>;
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
  const [timelineError, setTimelineError] = useState("");
  const [planStatus, setPlanStatus] = useState("");
  const [saving, setSaving] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const planningTrigger = useRef<HTMLButtonElement | null>(null);
  const mutationEpoch = useRef(0);
  const mutationInFlight = useRef(false);
  const planTriggerPointer = useRef<string | null>(null);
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
  const scoped = useMemo(() => (snapshot?.tasks || []).filter((task) => matchesScope(task, filters)), [snapshot, filters.projects, filters.sources]);
  const filtered = scoped.filter((task) => matchesTask(task, filters, timezone, today));
  const selectedSources = (snapshot?.sources || []).filter((source) => sourceSelected(filters.sources, source.id) && (filters.sources.mode !== "all" || source.availability !== "disabled"));
  const canCount = filters.sources.mode === "subset" && filters.sources.ids.length === 0 || selectedSources.some((source) => source.availability === "ready" || source.availability === "partial");
  const missingSelected = filters.sources.mode === "subset" && filters.sources.ids.some((id) => !snapshot?.sources.some((source) => source.id === id));
  const countIncomplete = failed || missingSelected || selectedSources.some((source) => source.availability !== "ready" || source.count_incomplete);
  const count = timezone ? scoped.filter((task) => task.status === "in_progress" && !task.deadline && !task.planned_for && !task.work_window).length : 0;
  const projectName = (id: string | null) => snapshot?.projects.find((item) => item.id === id)?.name || c.noProject;
  const sourceName = (id: string) => snapshot?.sources.find((item) => item.id === id)?.label || id;
  const setSelection = (key: "dates" | "statuses" | "projects" | "sources", selection: SourceSelection) => setFilters((old) => ({ ...old, [key]: selection }));
  const openPlanning = (task: Task, trigger: HTMLButtonElement) => {
    if (mutationInFlight.current) return;
    timeline.cancel();
    setTimelineError("");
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
  const saveWindow = async (id: string, range: { start: string; end: string } | null, onSuccess: () => void, onError: () => void) => {
    if (mutationInFlight.current) return;
    mutationInFlight.current = true;
    setSaving(true);
    setPlanStatus("");
    try {
      const session = await fetch("/api/tasks/planning-session", { cache: "no-store", headers: { "X-CoS-Request": "tasks" } });
      if (!session.ok) throw new Error("session");
      const { csrf_token } = await session.json();
      const response = await fetch(`/api/tasks/${encodeURIComponent(id)}/work-window`, {
        method: range ? "PUT" : "DELETE", cache: "no-store",
        headers: { "X-CoS-Request": "tasks", "X-CSRF-Token": csrf_token, ...(range ? { "Content-Type": "application/json" } : {}) },
        ...(range ? { body: JSON.stringify({ start_date: range.start, end_date: range.end }) } : {}),
      });
      if (!response.ok) throw new Error("save");
      const result = await response.json();
      mutationEpoch.current++;
      setPlanStatus(range ? c.planSaved : c.planRemoved);
      setSnapshot((old) => old && ({ ...old, tasks: old.tasks.map((task) => task.id === id ? { ...task, work_window: result.work_window } : task) }));
      onSuccess();
    } catch { onError(); }
    finally { mutationInFlight.current = false; setSaving(false); }
  };
  const savePlanning = (remove: boolean) => {
    if (!planning || mutationInFlight.current) return;
    if (!remove && (!draft.start || !draft.end || draft.start > draft.end)) { setPlanError(c.invalidWindow); return; }
    setPlanError("");
    void saveWindow(planning.id, remove ? null : draft, closePlanning, () => setPlanError(c.planFailed));
  };
  const visibleDays = windowStart ? Array.from({ length: 28 }, (_, i) => shift(windowStart, i)) : [];
  const overlaps = new Set(visibleDays.filter((day) => filtered.filter((task) => task.work_window && !["done", "canceled"].includes(task.status) && intersects(task.work_window.start_date, task.work_window.end_date, day, day)).length >= 2));
  const rows = timezone && today ? filtered.filter((task) => timelineRowVisible(task, timezone, today, visibleDays, taskRange(task, timezone, today))) : [];
  const editableIds = new Set(rows.filter(canPlan).map((task) => task.id));
  const timeline = useTimelinePlanning(!planning, editableIds, (id, range) => {
    if (!editableIds.has(id) || mutationInFlight.current) return;
    setTimelineError("");
    void saveWindow(id, range, timeline.cancel, () => setTimelineError(c.planFailed));
  });
  const navigateTimeline = (start: string | null) => {
    timeline.cancel();
    setTimelineError("");
    if (start) setWindowStart(start);
  };
  const openTask = (id: string) => {
    timeline.cancel();
    setTimelineError("");
    onOpen(id);
  };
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
      {snapshot.sources.length > 0 && <details className="tasks-source-status"><summary>{failed ? c.historicalSources : c.source}</summary><ul>{snapshot.sources.map((source) => <li key={source.id}>{source.label}: {failed ? `${c.historicalStatus} ${c.historicalAvailability[source.availability]}` : c[source.availability]}{source.count_incomplete ? ` (${c.incomplete})` : ""}</li>)}</ul></details>}
      <div className="tasks-filters">
        <FilterPicker title={c.date} selection={filters.dates} options={days.map((day) => ({ id: day, label: c[day] }))} allIds={days.filter((day) => day !== "custom")} customDate onChange={(selection) => setSelection("dates", selection)} />
        {filters.dates.mode === "subset" && filters.dates.ids.includes("custom") && <><label>{c.from}<input type="date" value={filters.from} onChange={(e) => setFilters((old) => ({ ...old, from: e.target.value }))} /></label><label>{c.to}<input type="date" value={filters.to} onChange={(e) => setFilters((old) => ({ ...old, to: e.target.value }))} /></label></>}
        <FilterPicker title={c.status} selection={filters.statuses} options={stages.map((stage) => ({ id: stage, label: c.stages[stage] }))} onChange={(selection) => setSelection("statuses", selection)} />
        <FilterPicker title={c.project} selection={filters.projects} options={[{ id: "none", label: c.noProject }, ...snapshot.projects.map((project) => ({ id: project.id, label: project.name })), ...(filters.projects.mode === "subset" ? filters.projects.ids.filter((id) => id !== "none" && !snapshot.projects.some((project) => project.id === id)).map((id) => ({ id, label: `${id} (${c.missingProject})` })) : [])]} onChange={(selection) => setSelection("projects", selection)} />
        <FilterPicker title={c.source} selection={filters.sources} options={[...snapshot.sources.map((source) => ({ id: source.id, label: `${source.label} (${failed ? `${c.historicalStatus} ${c.historicalAvailability[source.availability]}` : c[source.availability]}${source.count_incomplete ? `, ${c.incomplete}` : ""})` })), ...(filters.sources.mode === "subset" ? filters.sources.ids.filter((id) => !snapshot.sources.some((source) => source.id === id)).map((id) => ({ id, label: `${id} (${c.unavailable}, ${c.incomplete})` })) : [])]} onChange={(selection) => setSelection("sources", selection)} />
      </div>
      <section className="tasks-section" aria-labelledby="tasks-timeline-title"><div className="tasks-section-heading"><h2 id="tasks-timeline-title">{c.timeline}</h2><div className="tasks-controls"><button type="button" onClick={() => navigateTimeline(windowStart && shift(windowStart, -28))}>{c.previous}</button><button type="button" onClick={() => navigateTimeline(today && startOfWeek(today))}>{c.today}</button><button type="button" onClick={() => navigateTimeline(windowStart && shift(windowStart, 28))}>{c.next}</button></div></div>
        <p className="tasks-legend">{c.deadline}: ● · {c.overdueDeadline}: ! · {c.overdueReminder}: ⚠ · {c.planned}: ◆ · {c.savedWindow}: ▰ · {c.guide}: ┄ · {c.overlap}: ▧</p>
        {timeline.armedId && <div className="tasks-timeline-controls">
          <p role="status">{saving ? c.savingPlan : c.timelineInstruction}</p>
          <button type="button" disabled={saving} onClick={() => { timeline.cancel(); setTimelineError(""); }}>{c.cancel}</button>
        </div>}
        {timelineError && <p className="integration-alert error" role="alert">{timelineError}</p>}
        <div className="tasks-grid-scroll" tabIndex={0}>
          <table className="tasks-grid">
            <thead><tr>
              <th>{c.title}</th>
              {visibleDays.map((day) => <th key={day} scope="col" className={[overlaps.has(day) ? "tasks-overlap" : "", day === today ? "tasks-today" : ""].join(" ")} title={overlaps.has(day) ? c.overlap : undefined} aria-current={day === today ? "date" : undefined}>
                <time dateTime={day} aria-label={new Intl.DateTimeFormat("pl-PL", { dateStyle: "full", timeZone: "UTC" }).format(new Date(`${day}T00:00:00Z`))}>
                  {day === today && <span className="tasks-today-label">{c.today}</span>}{`${day.slice(8, 10)}.${day.slice(5, 7)}`}
                </time>
              </th>)}
            </tr></thead>
            <tbody>{rows.map((task) => {
              const dates = taskDates(task, timezone!);
              const range = taskRange(task, timezone!, today!);
              const reminder = isOverdue(task.status, dates.deadline, today!) && visibleDays.includes(today!);
              const deadlineLabel = dates.deadline ? `${dates.deadline.slice(8, 10)}.${dates.deadline.slice(5, 7)}.${dates.deadline.slice(0, 4)}` : "";
              const reminderLabel = `${c.overdueReminder} · ${c.originalDeadline}: ${deadlineLabel}`;
              const armed = timeline.armedId === task.id;
              return <tr key={task.id} className={armed && !saving ? "tasks-planning-row" : undefined}
                {...(armed && !saving ? timeline.rowEvents(task.id) : {})}>
                <th scope="row">
                  <div className="tasks-row-heading">
                    <button type="button" onClick={() => openTask(task.id)}>{task.title}</button>
                    {canPlan(task) && <button type="button" className="tasks-timeline-plan" disabled={saving}
                      aria-label={`${c.plan}: ${task.title}`} aria-pressed={armed}
                      onPointerDown={(event) => { planTriggerPointer.current = event.pointerType; }}
                      onPointerCancel={() => { planTriggerPointer.current = null; }}
                      onClick={(event) => {
                        const pointerType = planTriggerPointer.current;
                        planTriggerPointer.current = null;
                        if (event.detail > 0 && pointerType === "mouse") {
                          if (mutationInFlight.current) return;
                          setTimelineError("");
                          setPlanStatus("");
                          timeline.arm(task.id);
                        } else {
                          openPlanning(task, event.currentTarget);
                        }
                      }}>{c.plan}</button>}
                  </div>
                  {reminder && dates.deadline && !visibleDays.includes(dates.deadline) && <span className="tasks-original-deadline">{c.originalDeadline}: <time dateTime={dates.deadline}>{deadlineLabel}</time></span>}
                </th>
                {visibleDays.map((day) => {
                  const inside = range && intersects(range.start, range.end, day, day);
                  const overdue = dates.deadline === day && day < today!;
                  const preview = armed && timeline.preview && intersects(timeline.preview.start, timeline.preview.end, day, day);
                  return <td key={day} data-day={day} className={[overlaps.has(day) ? "tasks-overlap" : "", day === today ? "tasks-today" : ""].join(" ")}>
                    {preview && <span className="tasks-range-preview" aria-hidden="true" />}
                    {inside && <span className={`tasks-bar tasks-bar-${range.kind}`} title={range.kind === "saved" ? c.savedWindow : c.guide} aria-label={range.kind === "saved" ? c.savedWindow : c.guide} />}
                    {dates.deadline === day && <span className="tasks-marker" title={overdue ? c.overdueDeadline : c.deadline} aria-label={overdue ? c.overdueDeadline : c.deadline}>{overdue ? "!" : "●"}</span>}
                    {reminder && day === today && <span className="tasks-overdue-reminder" role="img" title={reminderLabel} aria-label={reminderLabel}>⚠</span>}
                    {dates.planned === day && <span className="tasks-marker" title={c.planned} aria-label={c.planned}>◆</span>}
                  </td>;
                })}
              </tr>;
            })}</tbody>
          </table>
        </div>
        {rows.length === 0 && <p>{c.noDated}</p>}
        <button className="integration-button" type="button" onClick={() => { setFilters((old) => ({ ...old, dates: { mode: "subset", ids: ["undated"] }, statuses: { mode: "subset", ids: ["in_progress"] } })); board.current?.scrollIntoView(); board.current?.focus(); }}>{c.count}: {canCount && timezone ? count : "—"}{countIncomplete && canCount ? ` (${c.incomplete})` : ""}</button>
      </section>
      <section className="tasks-section" ref={board} tabIndex={-1} aria-labelledby="tasks-board-title"><h2 id="tasks-board-title">{c.board}</h2>{filtered.length === 0 && <p>{c.empty}</p>}<div className="tasks-board">{stages.map((stage) => <div className={`tasks-column tasks-column-${stage}`} key={stage}><h3><span className="tasks-column-title"><span className="tasks-status-dot" aria-hidden="true" />{c.stages[stage]}</span><span className="tasks-column-count">{filtered.filter((task) => task.status === stage).length}</span></h3>{filtered.filter((task) => task.status === stage).map((task) => <article className="tasks-card" key={task.id}><button type="button" className="tasks-card-detail" onClick={() => openTask(task.id)}><strong>{task.title}</strong><span>{projectName(task.project_id)}</span><span className="tasks-card-source" title={sourceName(task.source_id)}>{sourceName(task.source_id)}</span></button>{(canPlan(task) || task.work_window) && <button type="button" className="tasks-card-plan" disabled={saving} onClick={(event) => openPlanning(task, event.currentTarget)}>{task.work_window ? c.changePlan : c.plan}</button>}</article>)}</div>)}</div></section>
      <dialog ref={dialog} onCancel={(event) => { event.preventDefault(); if (!saving) closePlanning(); }} aria-labelledby="planning-title">
        {planning && <form onSubmit={(event) => { event.preventDefault(); void savePlanning(false); }}><h2 id="planning-title">{c.plan}: {planning.title}</h2>
          <label>{c.from}<input type="date" value={draft.start} required disabled={saving || !canPlan(planning)} onChange={(event) => setDraft({ ...draft, start: event.target.value })} /></label>
          <label>{c.to}<input type="date" value={draft.end} required disabled={saving || !canPlan(planning)} onChange={(event) => setDraft({ ...draft, end: event.target.value })} /></label>
          {timezone && planning.deadline && draft.end && draft.end > (taskDates(planning, timezone).deadline || draft.end) && <p role="status">{c.deadlineWarning}</p>}
          {planError && <p role="alert">{planError}</p>}
          {canPlan(planning) && <button type="submit" disabled={saving}>{c.save}</button>}
          {planning.work_window && <button type="button" disabled={saving} onClick={() => void savePlanning(true)}>{c.removePlan}</button>}
          <button type="button" disabled={saving} onClick={closePlanning}>{c.cancel}</button>
        </form>}
      </dialog>
    </>}
  </div>;
}
