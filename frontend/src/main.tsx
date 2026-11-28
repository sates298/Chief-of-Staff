import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { createRoot } from "react-dom/client";
import { copy } from "./copy";
import {
  emptyBriefPresentation,
  parseDailyBrief,
  parseTaskDetailResponse,
  toBriefPresentation,
} from "./brief";
import type {
  Availability,
  BriefItem,
  BriefPresentation,
  DisplayTask,
  MetricView,
  IssueProvenance,
  Project,
  ReasonCode,
  TaskGroup,
  TaskDetailResponse,
} from "./brief";
import { CalendarAgenda } from "./CalendarAgenda";
import { CalendarSettings } from "./CalendarSettings";
import { sample } from "./sample";
import { IntegrationsView } from "./integrations";
import { TaskNotesSettings } from "./tasknotes";
import { allocateProjectColorSlots, projectHueForSlot } from "./project-colors";
import { TasksWorkspace } from "./TasksWorkspace";
import { tasksCopy } from "./tasksCopy";
import type { ProjectColorSlots } from "./project-colors";
import "./styles.css";

type IconName =
  | "spark"
  | "grid"
  | "calendar"
  | "target"
  | "alert"
  | "mail"
  | "clock"
  | "sun"
  | "moon";
const paths: Record<IconName, string> = {
  spark:
    "M12 3l1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7L12 3z M19 15l.7 2.3L22 18l-2.3.7L19 21l-.7-2.3L16 18l2.3-.7L19 15z",
  grid: "M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z",
  calendar: "M5 5h14a1 1 0 011 1v13H4V6a1 1 0 011-1z M8 3v4 M16 3v4 M4 9h16",
  target:
    "M12 3a9 9 0 100 18 9 9 0 000-18z M12 7a5 5 0 100 10 5 5 0 000-10z M12 11v2 M11 12h2",
  alert: "M12 3L2.5 20h19L12 3z M12 9v4 M12 17h.01",
  mail: "M3 6h18v12H3z M3 7l9 6 9-6",
  clock: "M12 3a9 9 0 100 18 9 9 0 000-18z M12 7v5l3 2",
  sun: "M12 8a4 4 0 100 8 4 4 0 000-8z M12 2v2 M12 20v2 M4.9 4.9l1.4 1.4 M17.7 17.7l1.4 1.4 M2 12h2 M20 12h2 M4.9 19.1l1.4-1.4 M17.7 6.3l1.4-1.4",
  moon: "M20 15.5A8 8 0 018.5 4 8.5 8.5 0 1020 15.5z",
};

function Icon({ name, size = 20 }: { name: IconName; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[name]} />
    </svg>
  );
}

type Health = "checking" | "ready" | "failed";
type RequestState = "loading" | "error" | "ready";
type Theme = "light" | "dark";
type SectionCopy = {
  title: string;
  description: string;
  empty: string;
  detail: string;
};

const emptyBrief = emptyBriefPresentation();
const metricIndexes: Partial<Record<MetricView["id"], number>> = {
  events: 0,
  tasks: 1,
  important_messages: 2,
  alerts: 3,
};
const availabilityLabels: Record<Availability, string> = {
  not_configured: copy.availability.not_configured,
  disabled: copy.availability.disabled,
  pending: copy.availability.pending,
  ready: copy.availability.ready,
  partial: copy.availability.partial,
  unavailable: copy.availability.unavailable,
};
const reasonLabels: Record<ReasonCode, string> = copy.reason;
const taskStatusLabels: Record<string, string> = copy.taskStatus;
const issueErrorLabels = copy.integrations.issues.errors as Record<string, string>;
const taskNotesErrorLabels = copy.integrations.tasknotes.errors as Record<string, string>;
function sourceStateErrorMessage(code: string, isIssue: boolean): string {
  return isIssue
    ? issueErrorLabels[code] ?? issueErrorLabels.integration_unavailable
    : taskNotesErrorLabels[code] ?? taskNotesErrorLabels.unknownError;
}

function taskStatusLabel(status: string | null | undefined): string {
  return status ? taskStatusLabels[status] ?? copy.taskStatus.unknown : copy.taskStatus.unknown;
}

function initialTheme(): Theme {
  try {
    return localStorage.getItem("theme") === "dark" ? "dark" : "light";
  } catch {
    return "light";
  }
}

function useProjectColorSlots(
  activeIds: string[], storageKey: string, ready: boolean,
): ProjectColorSlots {
  const [savedSlots] = useState<unknown>(() => {
    try {
      return JSON.parse(localStorage.getItem(storageKey) ?? "{}");
    } catch {
      return {};
    }
  });
  const cache = useRef(savedSlots);
  const slots = useMemo(
    () => ready ? allocateProjectColorSlots(activeIds, cache.current) : {},
    [activeIds, ready],
  );
  useEffect(() => {
    if (!ready) return;
    cache.current = slots;
    try {
      localStorage.setItem(storageKey, JSON.stringify(slots));
    } catch {
      /* Keep session assignments when browser storage is unavailable. */
    }
  }, [slots, storageKey, ready]);
  return slots;
}

function App() {
  const pathname = window.location.pathname;
  const integrationsRoute = pathname === "/integrations";
  const calendarSettingsRoute = pathname === "/calendar-settings";
  const taskSettingsRoute = pathname === "/task-settings";
  const settingsRoute = integrationsRoute || calendarSettingsRoute || taskSettingsRoute;
  const tasksRoute = pathname === "/tasks";
  const briefRoute = !settingsRoute && !tasksRoute;
  const [workspaceProjects, setWorkspaceProjects] = useState<Project[]>([]);
  const [workspaceTimezone, setWorkspaceTimezone] = useState<string | null>(null);
  const [workspaceRevision, setWorkspaceRevision] = useState(0);
  const [demo, setDemo] = useState(
    () => new URLSearchParams(window.location.search).get("demo") === "1",
  );
  const [project, setProject] = useState("all");
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [health, setHealth] = useState<Health>("checking");
  const [healthAttempt, setHealthAttempt] = useState(0);
  const [briefAttempt, setBriefAttempt] = useState(0);
  const [briefRequest, setBriefRequest] = useState<RequestState>("loading");
  const [apiBrief, setApiBrief] = useState<BriefPresentation | null>(null);
  const apiBriefRef = useRef<BriefPresentation | null>(null);
  const [activeTaskId, setActiveTaskId] = useState<string | null>(null);
  const [briefRevision, setBriefRevision] = useState(0);
  const retryHealth = useCallback(() => setHealthAttempt((value) => value + 1), []);
  const retryBrief = useCallback(() => setBriefAttempt((value) => value + 1), []);

  const toggleDemo = () => {
    const url = new URL(window.location.href);
    if (demo) url.searchParams.delete("demo");
    else url.searchParams.set("demo", "1");
    window.history.replaceState(null, "", url);
    setDemo(!demo);
    setProject("all");
    setActiveTaskId(null);
  };

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("theme", theme);
    } catch {
      /* The UI remains usable without storage. */
    }
  }, [theme]);

  useEffect(() => {
    const controller = new AbortController();
    setHealth("checking");
    const timeout = window.setTimeout(() => {
      controller.abort();
      setHealth("failed");
    }, 5000);
    fetch("/api/health", { signal: controller.signal, cache: "no-store" })
      .then(async (response) => {
        if (!response.ok) throw new Error("Health request failed");
        const data: unknown = await response.json();
        if (
          typeof data !== "object" ||
          data === null ||
          Array.isArray(data) ||
          !("status" in data) ||
          data.status !== "ok"
        ) {
          throw new Error("Unexpected health response");
        }
        setHealth("ready");
      })
      .catch(() => {
        if (!controller.signal.aborted) setHealth("failed");
      })
      .finally(() => window.clearTimeout(timeout));
    return () => {
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [healthAttempt]);

  useEffect(() => {
    if (demo || !briefRoute) return;
    let active = true;
    let inFlight = false;
    let timer: number | undefined;
    let controller: AbortController | null = null;

    const schedule = () => {
      if (active) timer = window.setTimeout(() => void refresh(), 10_000);
    };
    const refresh = async () => {
      if (!active || inFlight) return;
      if (document.visibilityState !== "visible") {
        schedule();
        return;
      }
      inFlight = true;
      controller = new AbortController();
      const currentController = controller;
      const timeout = window.setTimeout(() => currentController.abort(), 5_000);
      if (apiBriefRef.current === null) setBriefRequest("loading");
      try {
        const response = await fetch("/api/daily-brief", {
          signal: currentController.signal,
          cache: "no-store",
          headers: { "X-CoS-Request": "daily-brief" },
        });
        if (!response.ok) throw new Error("Daily Brief request failed");
        const payload: unknown = await response.json();
        const nextBrief = toBriefPresentation(parseDailyBrief(payload));
        if (!active) return;
        apiBriefRef.current = nextBrief;
        setApiBrief(nextBrief);
        setBriefRevision((revision) => revision + 1);
        setBriefRequest("ready");
      } catch {
        if (active) setBriefRequest("error");
      } finally {
        window.clearTimeout(timeout);
        inFlight = false;
        if (active) schedule();
      }
    };
    const refreshOnReturn = () => {
      if (document.visibilityState !== "visible") return;
      if (timer !== undefined) window.clearTimeout(timer);
      if (!inFlight) void refresh();
    };

    void refresh();
    document.addEventListener("visibilitychange", refreshOnReturn);
    return () => {
      active = false;
      if (timer !== undefined) window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", refreshOnReturn);
      controller?.abort();
    };
  }, [demo, briefRoute, briefAttempt]);

  useEffect(() => {
    if (demo || !briefRoute) return;
    const interval = window.setInterval(() => setBriefAttempt((value) => value + 1), 30_000);
    return () => window.clearInterval(interval);
  }, [demo, briefRoute]);

  const brief = demo ? sample : apiBrief ?? emptyBrief;
  const request = demo || apiBrief !== null ? "ready" : briefRequest;
  const requestMessage = briefRequest === "loading"
    ? copy.briefRequest.loading
    : copy.briefRequest.error;
  const demoTasks = [
    ...brief.tasks.data.today,
    ...brief.tasks.data.optional,
    ...brief.tasks.data.future,
    ...brief.tasks.data.pendingRules,
  ];
  const demoTask = demo ? demoTasks.find((task) => task.id === activeTaskId) ?? null : null;
  const tasksForProject = [
    ...brief.tasks.data.today,
    ...brief.tasks.data.optional,
    ...brief.tasks.data.future,
    ...brief.tasks.data.pendingRules,
  ];
  const selectedProjectExists = project === "all"
    || tasksForProject.some((task) =>
      project === "unassigned" ? task.projectId === null : task.projectId === project,
    );
  useEffect(() => {
    if (!selectedProjectExists) setProject("all");
  }, [selectedProjectExists]);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="/">
          <span className="brand-mark"><Icon name="spark" size={21} /></span>
          <span>
            <strong>{copy.brand}</strong>
            <small>{copy.product}</small>
          </span>
        </a>
        <div className="nav-label">{copy.navigation}</div>
        <nav aria-label={copy.navigation}>
          <a
            className={`nav-link ${briefRoute ? "current" : ""}`}
            href="/"
            aria-current={briefRoute ? "page" : undefined}
          >
            <Icon name="grid" size={18} />
            <span>{copy.title}</span>
          </a>
          <a className={`nav-link ${tasksRoute ? "current" : ""}`} href="/tasks" aria-current={tasksRoute ? "page" : undefined}>
            <Icon name="target" size={18} />
            <span>{tasksCopy.title}</span>
          </a>
          <a
            className={`nav-link ${settingsRoute ? "current" : ""}`}
            href="/integrations"
            aria-current={settingsRoute ? "page" : undefined}
          >
            <Icon name="target" size={18} />
            <span>{copy.settings.title}</span>
          </a>
        </nav>
        <div className="sidebar-bottom">
          <div className="nav-label">{copy.theme}</div>
          <div className="theme-switch" role="group" aria-label={copy.theme}>
            <button
              type="button"
              className={theme === "light" ? "selected" : ""}
              aria-label={copy.lightAria}
              aria-pressed={theme === "light"}
              onClick={() => setTheme("light")}
            >
              <Icon name="sun" size={16} />{copy.light}
            </button>
            <button
              type="button"
              className={theme === "dark" ? "selected" : ""}
              aria-label={copy.darkAria}
              aria-pressed={theme === "dark"}
              onClick={() => setTheme("dark")}
            >
              <Icon name="moon" size={16} />{copy.dark}
            </button>
          </div>
        </div>
      </aside>
      <main id="top" className="main">
        <header className="topbar">
          <span>{tasksRoute ? tasksCopy.title : settingsRoute ? copy.settings.title : `${copy.title}${brief.date ? ` · ${brief.date}` : ""}`}</span>
          <div className="topbar-actions">
            {briefRoute && (
              <button className="demo-toggle" type="button" onClick={toggleDemo}>
                {demo ? copy.demo.back : copy.demo.show}
              </button>
            )}
            <div className={`health ${health}`} role="status">
              <span className="health-dot" />
              {copy.health[health]}
              {health === "failed" && (
                <button type="button" onClick={retryHealth}>{copy.health.retry}</button>
              )}
            </div>
          </div>
        </header>
        {tasksRoute ? (
          <TasksWorkspace onOpen={setActiveTaskId} onSnapshot={(projects, timezone) => {
            setWorkspaceProjects(projects); setWorkspaceTimezone(timezone); setWorkspaceRevision((value) => value + 1);
          }} />
        ) : settingsRoute ? (
          <div className="content">
            <div className="settings-page">
              <div className="page-heading settings-heading">
                <div>
                  <div className="eyebrow">{copy.settings.eyebrow}</div>
                  <h1>{copy.settings.title}</h1>
                </div>
              </div>
              <nav className="settings-tabs" aria-label={copy.settings.navigation}>
                <a href="/integrations" aria-current={integrationsRoute ? "page" : undefined}>
                  {copy.integrations.title}
                </a>
                <a href="/calendar-settings" aria-current={calendarSettingsRoute ? "page" : undefined}>
                  {copy.settings.calendars}
                </a>
                <a href="/task-settings" aria-current={taskSettingsRoute ? "page" : undefined}>
                  {copy.settings.tasks}
                </a>
              </nav>
              {integrationsRoute ? (
                <div className="integration-page">
                  <div className="page-heading settings-section-heading">
                    <div>
                      <h2 id="integrations-title">{copy.integrations.title}</h2>
                      <p>{copy.integrations.intro}</p>
                    </div>
                  </div>
                  <IntegrationsView />
                </div>
              ) : calendarSettingsRoute ? (
                <CalendarSettings onChanged={retryBrief} />
              ) : (
                <TaskNotesSettings />
              )}
            </div>
          </div>
        ) : (
          <div className="content">
          {demo && <div className="demo-banner" role="status">{copy.demo.banner}</div>}
          {!demo && briefRequest !== "ready" && (
            <div className={`brief-request ${briefRequest}`} role="status">
              <span>{requestMessage}</span>
              {briefRequest === "error" && (
                <button type="button" onClick={retryBrief}>{copy.briefRequest.retry}</button>
              )}
            </div>
          )}
          <div className="page-heading">
            <div>
              <div className="eyebrow">{copy.eyebrow}</div>
              <h1>{copy.title}</h1>
              <p>{copy.intro}</p>
            </div>
            <div className="heading-icon"><Icon name="spark" size={26} /></div>
          </div>
          <section className="summary card" id="podsumowanie" aria-labelledby="summary-heading">
            <div className="summary-icon"><Icon name="spark" size={22} /></div>
            <div className="summary-content">
              <SectionStatus
                availability={brief.summary.availability}
                stale={brief.summary.stale}
                reasonCode={brief.summary.reasonCode}
                request={request}
              />
              <div className="eyebrow accent">{copy.summary.label}</div>
              <h2 id="summary-heading">{copy.summary.title}</h2>
              <p className="summary-empty">
                {request !== "ready"
                  ? requestMessage
                  : brief.summary.data.narrative ?? copy.summary.empty}
              </p>
              <p className="muted">
                {demo ? copy.demo.sampleDetail : copy.summary.detail}
              </p>
            </div>
          </section>
          <section id="przeglad" aria-labelledby="overview-heading" className="overview">
            <div className="section-heading">
              <div>
                <h2 id="overview-heading">{copy.overview.title}</h2>
                <p>{copy.overview.description}</p>
              </div>
            </div>
            <div className="metrics">
              {brief.metrics.map((metric) => {
                const index = metricIndexes[metric.id];
                if (index === undefined) return null;
                const [label, detail] = copy.overview.metrics[index];
                return (
                  <article className="metric card" key={metric.id}>
                    <div className={`metric-icon tone-${index}`}>
                      <Icon
                        name={(["calendar", "target", "mail", "alert"] as const)[index]}
                        size={19}
                      />
                    </div>
                    <div className="metric-label">{label}</div>
                    <div
                      className="metric-value"
                      aria-label={metric.value === null ? copy.unavailable : undefined}
                    >
                      {request !== "ready" || metric.value === null ? "—" : metric.value}
                    </div>
                    <div className="metric-detail">{detail}</div>
                    <div className="metric-state">
                      <SectionStatus
                        availability={metric.availability}
                        stale={metric.stale}
                        reasonCode={null}
                        request={request}
                      />
                    </div>
                  </article>
                );
              })}
            </div>
          </section>
          <div className="section-grid">
            <CalendarAgenda
              section={brief.timeline}
              timezone={brief.timezone}
              request={request}
              onChanged={retryBrief}
              interactive={!demo}
            />
            <TasksSection
              key={demo ? "demo" : "live"}
              activeProjectIds={brief.activeTaskProjectIds}
              colorStorageKey={`task-project-colors:${demo ? "demo" : "live"}`}
              section={brief.tasks}
              project={project}
              setProject={setProject}
              request={request}
              projects={brief.projects}
              onOpenTask={(task) => setActiveTaskId(task.id)}
            />
            <BriefSection
              id="uwaga"
              icon="alert"
              content={copy.attention}
              section={brief.attention}
              request={request}
              items={brief.attention.data}
              projects={brief.projects}
            />
            <BriefSection
              id="wiadomosci"
              icon="mail"
              content={copy.messages}
              section={brief.messages}
              request={request}
              items={brief.messages.data}
              projects={brief.projects}
            />
            <BriefSection
              id="zmiany"
              icon="clock"
              content={copy.changes}
              section={brief.changes}
              request={request}
              items={brief.changes.data}
              projects={brief.projects}
              wide
            />
          </div>
          <footer>{copy.footer}</footer>
          </div>
        )}
      </main>
      {activeTaskId !== null && (
        <TaskDetailDialog
          key={`${tasksRoute ? "tasks" : demo ? "sample" : "api"}-${activeTaskId}`}
          taskId={activeTaskId}
          demo={tasksRoute ? false : demo}
          demoTask={tasksRoute ? null : demoTask}
          revision={tasksRoute ? workspaceRevision : briefRevision}
          timezone={tasksRoute ? workspaceTimezone : brief.timezone}
          projects={tasksRoute ? workspaceProjects : brief.projects}
          onClose={() => setActiveTaskId(null)}
        />
      )}
    </div>
  );
}

function SectionStatus({
  availability,
  stale,
  reasonCode,
  request,
}: {
  availability: Availability | null;
  stale: boolean;
  reasonCode: ReasonCode | null;
  request: RequestState;
}) {
  const label = request === "loading"
    ? copy.briefRequest.loading
    : request === "error"
      ? copy.availability.request
      : availability === null
        ? copy.availability.request
        : availabilityLabels[availability];
  return (
    <div className="section-status">
      <span className={`availability ${availability ?? request}`}>
        {label}{stale && request === "ready" ? ` · ${copy.availability.stale}` : ""}
      </span>
      {request === "ready" && reasonCode && (
        <small className="section-reason">{reasonLabels[reasonCode]}</small>
      )}
    </div>
  );
}

function ProjectName({
  projectId,
  projects,
  taskHue,
}: {
  projectId: string;
  projects: Project[];
  taskHue?: number;
}) {
  const project = projects.find((candidate) => candidate.id === projectId);
  if (!project) return null;
  return (
    <span
      className={`project${taskHue === undefined ? "" : " task-project-chip"}`}
      style={taskHue === undefined
        ? project.display_color ? { color: project.display_color } : undefined
        : { "--task-project-hue": taskHue } as CSSProperties}
    >
      {project.name}
    </span>
  );
}

function statusEmpty(content: SectionCopy, request: RequestState, availability: Availability | null): string {
  if (request === "loading") return copy.briefRequest.loading;
  if (request === "error") return copy.availability.request;
  if (availability === null) return copy.availability.request;
  if (availability === "ready") return content.empty;
  return availabilityLabels[availability];
}

function BriefSection({
  id,
  icon,
  content,
  section,
  request,
  items,
  projects,
  wide = false,
}: {
  id: string;
  icon: IconName;
  content: SectionCopy;
  section: Pick<BriefPresentation["timeline"], "availability" | "stale" | "reasonCode">;
  request: RequestState;
  items: BriefItem[];
  projects: Project[];
  wide?: boolean;
}) {
  return (
    <section
      className={`content-card card${wide ? " wide" : ""}`}
      id={id}
      aria-labelledby={`${id}-heading`}
    >
      <div className="card-heading">
        <div className="section-icon"><Icon name={icon} size={18} /></div>
        <div className="card-heading-copy">
          <h2 id={`${id}-heading`}>{content.title}</h2>
          <p>{content.description}</p>
        </div>
        <SectionStatus
          availability={section.availability}
          stale={section.stale}
          reasonCode={section.reasonCode}
          request={request}
        />
      </div>
      {request === "ready" && items.length > 0 ? (
        <div className="brief-list">
          {items.map((item) => (
            <article className="brief-item" key={item.id}>
              {item.time && <time>{item.time}</time>}
              <div>
                {item.label && <span className="badge">{item.label}</span>}
                {item.badges.map((badge, index) => (
                  <span className={`badge ${badge.kind}`} key={`${item.id}-${badge.kind}-${index}`}>
                    {badge.label}
                  </span>
                ))}
                <h3>{item.title}</h3>
                {(item.projectId || item.detail || item.sourceLabel) && (
                  <p className="item-meta">
                    {item.projectId && (
                      <>
                        <ProjectName projectId={item.projectId} projects={projects} />
                        {(item.sourceLabel || item.detail) ? " · " : ""}
                      </>
                    )}
                    {item.sourceLabel && (
                      <>
                        {copy.provenance.source}: {item.sourceLabel}
                        {item.detail ? " · " : ""}
                      </>
                    )}
                    {item.detail}
                  </p>
                )}
              </div>
            </article>
          ))}
        </div>
      ) : (
        <Empty
          icon={icon}
          content={content}
          message={statusEmpty(content, request, section.availability)}
          detail={request === "ready" ? content.detail : ""}
        />
      )}
    </section>
  );
}

function Empty({
  icon,
  content,
  message,
  detail,
}: {
  icon: IconName;
  content: SectionCopy;
  message: string;
  detail: string;
}) {
  return (
    <div className="empty">
      <div className="empty-icon"><Icon name={icon} size={21} /></div>
      <strong>{message || content.empty}</strong>
      {detail && <p>{detail}</p>}
    </div>
  );
}

function TasksSection({
  section,
  project,
  setProject,
  request,
  projects,
  activeProjectIds,
  colorStorageKey,
  onOpenTask,
}: {
  section: BriefPresentation["tasks"];
  project: string;
  setProject: (value: string) => void;
  request: RequestState;
  projects: Project[];
  activeProjectIds: string[];
  colorStorageKey: string;
  onOpenTask: (task: DisplayTask) => void;
}) {
  const colorSlots = useProjectColorSlots(
    activeProjectIds, colorStorageKey, request === "ready" && section.availability !== null,
  );
  const allTasks = [
    ...section.data.today,
    ...section.data.optional,
    ...section.data.future,
    ...section.data.pendingRules,
  ];
  const visible = (group: TaskGroup) => section.data[group].filter(
    (task) => project === "all"
      || (project === "unassigned" ? task.projectId === null : task.projectId === project),
  );
  const pendingRules = section.data.pendingRules.filter(
    (task) => project === "all"
      || (project === "unassigned" ? task.projectId === null : task.projectId === project),
  );
  const shownProjects = projects.filter((candidate) =>
    allTasks.some((task) => task.projectId === candidate.id),
  );
  const hasUnassigned = allTasks.some((task) => task.projectId === null);
  const rows = (tasks: DisplayTask[]) => tasks.length ? (
    tasks.map((task) => (
      <TaskRow
        key={task.id}
        task={task}
        projects={projects}
        projectHue={task.projectId !== null && colorSlots[task.projectId] !== undefined
          ? projectHueForSlot(colorSlots[task.projectId]) : undefined}
        onOpenTask={onOpenTask}
      />
    ))
  ) : (
    <p className="group-empty">
      {request === "ready"
        ? pendingRules.length > 0
          ? copy.priorities.pendingDetail
          : copy.priorities.empty
        : statusEmpty(copy.priorities, request, section.availability)}
    </p>
  );

  return (
    <section className="content-card card" id="priorytety" aria-labelledby="priorytety-heading">
      <div className="card-heading">
        <div className="section-icon"><Icon name="target" size={18} /></div>
        <div className="card-heading-copy">
          <h2 id="priorytety-heading">{copy.priorities.title}</h2>
          <p>{copy.priorities.description}</p>
        </div>
        <SectionStatus
          availability={section.availability}
          stale={section.stale}
          reasonCode={section.reasonCode}
          request={request}
        />
      </div>
      <div className="project-filter">
        <label htmlFor="project-filter">{copy.demo.project}</label>
        <select
          id="project-filter"
          value={project}
          disabled={(!shownProjects.length && !hasUnassigned) || request !== "ready"}
          onChange={(event) => setProject(event.target.value)}
        >
          <option value="all">{copy.demo.all}</option>
          {shownProjects.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          {hasUnassigned && <option value="unassigned">{copy.demo.unassigned}</option>}
        </select>
      </div>
      <div className="task-group">
        <div className="group-heading">
          <h3>{copy.demo.today}</h3>
          {request === "ready" && section.availability === "ready" && <span>{visible("today").length}</span>}
        </div>
        {rows(visible("today"))}
      </div>
      {(["optional", "future"] as const).map((name) => (
        <details className="task-disclosure" key={name}>
          <summary>
            <span>{copy.demo[name]} {request === "ready" && section.availability === "ready" && <small>· {visible(name).length}</small>}</span>
          </summary>
          {rows(visible(name))}
        </details>
      ))}
      {request === "ready" && pendingRules.length > 0 && (
        <div className="task-diagnostic">
          <h3>{copy.priorities.pendingTitle}</h3>
          <p>{copy.priorities.pendingDetail}</p>
          {rows(pendingRules)}
        </div>
      )}
    </section>
  );
}

function TaskRow({
  task,
  projects,
  projectHue,
  onOpenTask,
}: {
  task: DisplayTask;
  projects: Project[];
  projectHue?: number;
  onOpenTask: (task: DisplayTask) => void;
}) {
  return (
    <article className="task-row" key={task.id}>
      <h3 className="task-heading">
        {task.priority && (
          <span
            className={`priority-indicator priority-${task.priority}`}
            tabIndex={0}
            role="img"
            aria-label={`${copy.taskDetails.priority}: ${copy.taskPriority[task.priority]}`}
          >
            <span className="priority-tooltip" aria-hidden="true">
              {copy.taskDetails.priority}: {copy.taskPriority[task.priority]}
            </span>
          </span>
        )}
        <button
          className="task-title-button"
          type="button"
          aria-haspopup="dialog"
          aria-label={`${copy.taskDetails.title}: ${task.title}`}
          onClick={() => onOpenTask(task)}
        >
          {task.title}
        </button>
      </h3>
      <p className="item-meta">
        {task.projectId
          ? <ProjectName projectId={task.projectId} projects={projects} taskHue={projectHue} />
          : copy.demo.unassigned}
        {task.sourceLabel && <> · {copy.provenance.source}: {task.sourceLabel}</>}
        {" · "}{task.status}
      </p>
      {task.badges.length > 0 && (
        <div className="task-detail">
          {task.badges.map((badge, index) => (
            <span className={`badge ${badge.kind}`} key={`${task.id}-${badge.kind}-${index}`}>
              {badge.label}
            </span>
          ))}
        </div>
      )}
    </article>
  );
}

type DetailState =
  | { kind: "loading"; previous: TaskDetailResponse | null }
  | { kind: "ready"; value: TaskDetailResponse }
  | { kind: "error"; previous: TaskDetailResponse | null }
  | { kind: "removed" };

function safeObsidianUrl(value: string | null): string | null {
  if (value === null) return null;
  try {
    const url = new URL(value);
    const keys = [...url.searchParams.keys()];
    if (
      url.protocol !== "obsidian:"
      || url.hostname !== "open"
      || url.pathname !== ""
      || url.hash !== ""
      || url.username !== ""
      || url.password !== ""
      || keys.length !== 2
      || !keys.includes("vault")
      || !keys.includes("file")
      || url.searchParams.getAll("vault").length !== 1
      || url.searchParams.getAll("file").length !== 1
      || !url.searchParams.get("vault")
      || !url.searchParams.get("file")
    ) return null;
    return value;
  } catch {
    return null;
  }
}


function safeIssueUrl(value: string | null, issue: IssueProvenance): string | null {
  if (value === null) return null;
  try {
    const url = new URL(value);
    const root = new URL(issue.instance_web_root);
    const decodedPath = decodeURIComponent(url.pathname);
    const rootPath = decodeURIComponent(root.pathname).replace(/\/$/, "");
    const repositoryPath = decodeURIComponent(issue.repository_web_path).replace(/^\/+|\/+$/g, "");
    const parts = repositoryPath.split("/");
    if (
      url.protocol !== "https:"
      || url.origin !== root.origin
      || url.username !== ""
      || url.password !== ""
      || url.search !== ""
      || url.hash !== ""
      || !repositoryPath
      || parts.some((part) => !part || part === "." || part === "..")
    ) return null;
    const repositoryPrefix = repositoryPath === rootPath.replace(/^\/+/, "")
      || repositoryPath.startsWith(`${rootPath.replace(/^\/+/, "")}/`)
      ? `/${repositoryPath}`
      : `${rootPath}/${repositoryPath}`.replace(/\/+/g, "/");
    const suffix = issue.provider === "github"
      ? `/issues/${issue.number}`
      : `/-/issues/${issue.number}`;
    return decodedPath === `${repositoryPrefix.replace(/\/$/, "")}${suffix}` ? value : null;
  } catch {
    return null;
  }
}

function TaskDetailDialog({
  taskId,
  demo,
  demoTask,
  revision,
  timezone,
  projects,
  onClose,
}: {
  taskId: string;
  demo: boolean;
  demoTask: DisplayTask | null;
  revision: number;
  timezone: string | null;
  projects: Project[];
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const previousDetail = useRef<TaskDetailResponse | null>(null);
  const [state, setState] = useState<DetailState>({ kind: "loading", previous: null });

  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);

  useEffect(() => {
    if (demo) return;
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 5_000);
    let active = true;
    setState({ kind: "loading", previous: previousDetail.current });
    fetch(`/api/tasks/${encodeURIComponent(taskId)}`, {
      signal: controller.signal,
      cache: "no-store",
    }).then(async (response) => {
      if (response.status === 404) {
        if (active) {
          previousDetail.current = null;
          setState({ kind: "removed" });
        }
        return;
      }
      if (!response.ok) throw new Error("Task detail request failed");
      const payload: unknown = await response.json();
      const detail = parseTaskDetailResponse(payload);
      if (detail.task.id !== taskId) throw new Error("Task detail identity mismatch");
      if (active) {
        previousDetail.current = detail;
        setState({ kind: "ready", value: detail });
      }
    }).catch(() => {
      if (active) setState({ kind: "error", previous: previousDetail.current });
    }).finally(() => {
      window.clearTimeout(timeout);
    });
    return () => {
      active = false;
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [demo, revision, taskId]);

  const detail = state.kind === "ready"
    ? state.value
    : state.kind === "loading" || state.kind === "error"
      ? state.previous
      : null;
  const sourceUrl = detail
    ? detail.issue
      ? safeIssueUrl(detail.task.source.source_url, detail.issue)
      : safeObsidianUrl(detail.task.source.source_url)
    : null;
  const close = () => dialogRef.current?.close();

  return (
    <dialog
      className="task-dialog"
      ref={dialogRef}
      aria-labelledby="task-dialog-title"
      onClose={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget) close();
      }}
    >
      <div className="task-dialog-header">
        <h2 id="task-dialog-title">{copy.taskDetails.title}</h2>
        <button
          className="integration-button"
          type="button"
          autoFocus
          onClick={close}
        >
          {copy.taskDetails.close}
        </button>
      </div>
      {demo ? (
        <div className="task-dialog-content">
          <p className="integration-alert">{copy.taskDetails.sample}</p>
          <dl className="task-detail-grid">
            <dt>{copy.taskDetails.status}</dt>
            <dd>{demoTask?.status ?? copy.taskDetails.removed}</dd>
            <dt>{copy.taskDetails.project}</dt>
            <dd>{demoTask?.projectId
              ? projects.find((project) => project.id === demoTask.projectId)?.name ?? copy.taskDetails.noProject
              : copy.taskDetails.noProject}</dd>
            <dt>{copy.taskDetails.priority}</dt>
            <dd>{demoTask?.priority ? copy.taskPriority[demoTask.priority] : "—"}</dd>
            <dt>{copy.taskDetails.blocked}</dt>
            <dd>{demoTask?.blocked ? copy.taskDetails.yes : copy.taskDetails.no}</dd>
          </dl>
          <p className="task-dialog-empty">{copy.taskDetails.missing}</p>
        </div>
      ) : (
        <div className="task-dialog-content">
          {state.kind === "loading" && !detail && (
            <p role="status">{copy.taskDetails.loading}</p>
          )}
          {state.kind === "error" && (
            <p className="integration-alert error" role="alert">{copy.taskDetails.retryError}</p>
          )}
          {state.kind === "removed" && (
            <p className="integration-alert warning" role="status">{copy.taskDetails.removed}</p>
          )}
          {detail && (
            <>
              {detail.stale && (
                <p className="integration-alert warning" role="status">{copy.taskDetails.stale}</p>
              )}
              <dl className="task-detail-grid">
                <dt>{copy.taskDetails.status}</dt>
                <dd>{taskStatusLabel(detail.task.status)}</dd>
                {detail.task.source_status && (
                  <>
                    <dt>{copy.taskDetails.sourceStatus}</dt>
                    <dd>{detail.task.source_status}</dd>
                  </>
                )}
                <dt>{copy.taskDetails.priority}</dt>
                <dd>{detail.task.priority ? copy.taskPriority[detail.task.priority] : "—"}</dd>
                <dt>{copy.taskDetails.blocked}</dt>
                <dd>{detail.task.blocked ? copy.taskDetails.yes : copy.taskDetails.no}</dd>
                <dt>{copy.taskDetails.project}</dt>
                <dd>{detail.project?.name ?? copy.taskDetails.noProject}</dd>
                {detail.task.source.account_id !== null && (
                  <>
                    <dt>{copy.taskDetails.sourceIntegration}</dt>
                    <dd>{detail.task.source.account_id}</dd>
                  </>
                )}
                {detail.task.source.namespace === "apple_reminders" && (
                  <>
                    <dt>{copy.reminders.source}</dt>
                    <dd>{copy.reminders.title}</dd>
                    <dt>{copy.reminders.list}</dt>
                    <dd>{detail.reminders_list_name ?? "—"}</dd>
                  </>
                )}
                {detail.issue && (
                  <>
                    <dt>{copy.taskDetails.provider}</dt>
                    <dd>{copy.provider[detail.issue.provider]}</dd>
                    <dt>{copy.taskDetails.host}</dt>
                    <dd>{detail.issue.instance_web_root}</dd>
                    <dt>{copy.taskDetails.repository}</dt>
                    <dd>{detail.issue.repository_path}</dd>
                    <dt>{copy.taskDetails.issueNumber}</dt>
                    <dd>#{detail.issue.number}</dd>
                    <dt>{copy.taskDetails.assignees}</dt>
                    <dd>{detail.issue.assignees_known
                      ? detail.issue.assignees.length > 0
                        ? detail.issue.assignees.map(
                          (assignee) => assignee.login ?? assignee.display_name ?? assignee.external_id,
                        ).join(", ")
                        : copy.taskDetails.unassigned
                      : copy.taskDetails.assignmentUnknown}</dd>
                  </>
                )}
                <dt>{copy.taskDetails.sourceStates}</dt>
                <dd>{detail.source_states.map((sourceState) =>
                  `${sourceState.connection_id}: ${copy.taskDetails.sourcePhase[sourceState.phase]}`
                  + (sourceState.stale ? ` (${copy.taskDetails.sourceStale})` : "")
                  + (sourceState.error_code
                    ? ` (${sourceStateErrorMessage(sourceState.error_code, detail.issue !== null)})`
                    : ""),
                ).join(" · ")}</dd>
                {detail.task.deadline && (
                  <>
                    <dt>{copy.taskDetails.deadline}</dt>
                    <dd>{formatTaskTemporal(detail.task.deadline, timezone)}</dd>
                  </>
                )}
                {detail.task.planned_for && (
                  <>
                    <dt>{copy.taskDetails.plannedFor}</dt>
                    <dd>{formatTaskDate(detail.task.planned_for, timezone)}</dd>
                  </>
                )}
                {detail.task.opportunity_for && (
                  <>
                    <dt>{copy.taskDetails.opportunityFor}</dt>
                    <dd>{formatTaskDate(detail.task.opportunity_for, timezone)}</dd>
                  </>
                )}
                {detail.task.tags.length > 0 && (
                  <>
                    <dt>{copy.taskDetails.tags}</dt>
                    <dd>{detail.task.tags.join(", ")}</dd>
                  </>
                )}
                {detail.task.source_created_at && (
                  <>
                    <dt>{copy.taskDetails.created}</dt>
                    <dd>{formatTaskInstant(detail.task.source_created_at, timezone)}</dd>
                  </>
                )}
                {detail.task.source_updated_at && (
                  <>
                    <dt>{copy.taskDetails.updated}</dt>
                    <dd>{formatTaskInstant(detail.task.source_updated_at, timezone)}</dd>
                  </>
                )}
                {detail.task.source_location && (
                  <>
                    <dt>{copy.taskDetails.sourcePath}</dt>
                    <dd className="task-source-path">{detail.task.source_location}</dd>
                  </>
                )}
              </dl>
              {sourceUrl && (
                <a className="integration-button task-source-link" href={sourceUrl}>
                  {copy.taskDetails.openSource}
                </a>
              )}
              <section className="task-description">
                <h3>{copy.taskDetails.descriptionTitle}</h3>
                {detail.description
                  ? <pre>{detail.description}</pre>
                  : <p className="task-dialog-empty">{copy.taskDetails.missing}</p>}
              </section>
            </>
          )}
        </div>
      )}
    </dialog>
  );
}

function formatTaskDate(value: string, timezone: string | null): string {
  if (timezone === null) return value;
  return new Intl.DateTimeFormat("pl-PL", { dateStyle: "medium", timeZone: timezone })
    .format(new Date(`${value}T00:00:00.000Z`));
}

function formatTaskInstant(value: string, timezone: string | null): string {
  if (timezone === null) return value;
  return new Intl.DateTimeFormat("pl-PL", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: timezone,
  }).format(new Date(value));
}

function formatTaskTemporal(
  value: { kind: "date" | "instant" | "floating"; value: string },
  timezone: string | null,
): string {
  return value.kind === "date"
    ? formatTaskDate(value.value, timezone)
    : value.kind === "floating"
      ? `${formatTaskDate(value.value.slice(0, 10), timezone)}, ${value.value.slice(11, 16)}`
      : formatTaskInstant(value.value, timezone);
}

createRoot(document.getElementById("root")!).render(<App />);
