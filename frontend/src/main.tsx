import { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { copy } from "./copy";
import {
  emptyBriefPresentation,
  parseDailyBrief,
  toBriefPresentation,
} from "./brief";
import type {
  Availability,
  BriefItem,
  BriefPresentation,
  DisplayTask,
  MetricView,
  Project,
  ReasonCode,
  TaskGroup,
} from "./brief";
import { sample } from "./sample";
import { IntegrationsView } from "./integrations";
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
const metricIndexes: Record<MetricView["id"], number> = {
  meetings: 0,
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

function initialTheme(): Theme {
  try {
    return localStorage.getItem("theme") === "dark" ? "dark" : "light";
  } catch {
    return "light";
  }
}

function App() {
  const integrationsRoute = window.location.pathname === "/integrations";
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
  const retryHealth = useCallback(() => setHealthAttempt((value) => value + 1), []);
  const retryBrief = useCallback(() => setBriefAttempt((value) => value + 1), []);

  const toggleDemo = () => {
    const url = new URL(window.location.href);
    if (demo) url.searchParams.delete("demo");
    else url.searchParams.set("demo", "1");
    window.history.replaceState(null, "", url);
    setDemo(!demo);
    setProject("all");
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
    if (demo || integrationsRoute) return;
    const controller = new AbortController();
    setApiBrief(null);
    setBriefRequest("loading");
    const timeout = window.setTimeout(() => {
      controller.abort();
      setBriefRequest("error");
    }, 5000);
    fetch("/api/daily-brief", { signal: controller.signal, cache: "no-store" })
      .then(async (response) => {
        if (!response.ok) throw new Error("Daily Brief request failed");
        const payload: unknown = await response.json();
        setApiBrief(toBriefPresentation(parseDailyBrief(payload)));
        setBriefRequest("ready");
      })
      .catch(() => {
        if (!controller.signal.aborted) setBriefRequest("error");
      })
      .finally(() => window.clearTimeout(timeout));
    return () => {
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [demo, integrationsRoute, briefAttempt]);

  const brief = demo ? sample : apiBrief ?? emptyBrief;
  const request = demo ? "ready" : briefRequest;
  const requestMessage = request === "loading"
    ? copy.briefRequest.loading
    : copy.briefRequest.error;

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
            className={`nav-link ${integrationsRoute ? "" : "current"}`}
            href="/"
            aria-current={integrationsRoute ? undefined : "page"}
          >
            <Icon name="grid" size={18} />
            <span>{copy.title}</span>
          </a>
          <a
            className={`nav-link ${integrationsRoute ? "current" : ""}`}
            href="/integrations"
            aria-current={integrationsRoute ? "page" : undefined}
          >
            <Icon name="target" size={18} />
            <span>{copy.integrations.title}</span>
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
          <span>{integrationsRoute ? copy.integrations.title : `${copy.title}${brief.date ? ` · ${brief.date}` : ""}`}</span>
          <div className="topbar-actions">
            {!integrationsRoute && (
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
        {integrationsRoute ? (
          <div className="content"><IntegrationsView /></div>
        ) : (
          <div className="content">
          {demo && <div className="demo-banner" role="status">{copy.demo.banner}</div>}
          {!demo && request !== "ready" && (
            <div className={`brief-request ${request}`} role="status">
              <span>{requestMessage}</span>
              {request === "error" && (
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
                const [label, detail] = copy.overview.metrics[metricIndexes[metric.id]];
                return (
                  <article className="metric card" key={metric.id}>
                    <div className={`metric-icon tone-${metricIndexes[metric.id]}`}>
                      <Icon
                        name={(["calendar", "target", "mail", "alert"] as const)[metricIndexes[metric.id]]}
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
            <BriefSection
              id="plan"
              icon="calendar"
              content={copy.timeline}
              section={brief.timeline}
              request={request}
              items={brief.timeline.data}
              projects={brief.projects}
            />
            <TasksSection
              section={brief.tasks}
              project={project}
              setProject={setProject}
              request={request}
              projects={brief.projects}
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

function ProjectName({ projectId, projects }: { projectId: string; projects: Project[] }) {
  const project = projects.find((candidate) => candidate.id === projectId);
  if (!project) return null;
  return (
    <span className="project" style={project.display_color ? { color: project.display_color } : undefined}>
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
  section: BriefPresentation["timeline"];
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
}: {
  section: BriefPresentation["tasks"];
  project: string;
  setProject: (value: string) => void;
  request: RequestState;
  projects: Project[];
}) {
  const allTasks = [
    ...section.data.today,
    ...section.data.optional,
    ...section.data.future,
    ...section.data.pendingRules,
  ];
  const visible = (group: TaskGroup) => section.data[group].filter(
    (task) => project === "all" || task.projectId === project,
  );
  const pendingRules = section.data.pendingRules.filter(
    (task) => project === "all" || task.projectId === project,
  );
  const shownProjects = projects.filter((candidate) =>
    allTasks.some((task) => task.projectId === candidate.id),
  );
  const rows = (tasks: DisplayTask[]) => tasks.length ? (
    tasks.map((task) => <TaskRow key={task.id} task={task} projects={projects} />)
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
          disabled={!shownProjects.length || request !== "ready"}
          onChange={(event) => setProject(event.target.value)}
        >
          <option value="all">{copy.demo.all}</option>
          {shownProjects.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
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

function TaskRow({ task, projects }: { task: DisplayTask; projects: Project[] }) {
  return (
    <article className="task-row" key={task.id}>
      <h3>{task.title}</h3>
      <p className="item-meta">
        {task.projectId && (
          <>
            <ProjectName projectId={task.projectId} projects={projects} />
            {" · "}
          </>
        )}
        {task.sourceLabel && (
          <>
            {copy.provenance.source}: {task.sourceLabel} ·{" "}
          </>
        )}
        {task.status}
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

createRoot(document.getElementById("root")!).render(<App />);
