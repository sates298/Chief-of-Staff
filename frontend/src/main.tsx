import { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { copy } from "./copy";
import { sample } from "./sample";
import type { BriefItem, Project, Task, TaskGroup } from "./brief";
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
type Theme = "light" | "dark";
function initialTheme(): Theme {
  try {
    return localStorage.getItem("theme") === "dark" ? "dark" : "light";
  } catch {
    return "light";
  }
}
function App() {
  const [demo, setDemo] = useState(
    () => new URLSearchParams(window.location.search).get("demo") === "1",
  );
  const [project, setProject] = useState("all");
  const toggleDemo = () => {
    const url = new URL(window.location.href);
    if (demo) url.searchParams.delete("demo");
    else url.searchParams.set("demo", "1");
    window.history.replaceState(null, "", url);
    setDemo(!demo);
    setProject("all");
  };
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [health, setHealth] = useState<Health>("checking");
  const [attempt, setAttempt] = useState(0);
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
          !("status" in data) ||
          data.status !== "ok"
        )
          throw new Error("Unexpected health response");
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
  }, [attempt]);
  const retry = useCallback(() => setAttempt((value) => value + 1), []);
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#top">
          <span className="brand-mark">
            <Icon name="spark" size={21} />
          </span>
          <span>
            <strong>{copy.brand}</strong>
            <small>{copy.product}</small>
          </span>
        </a>
        <div className="nav-label">{copy.navigation}</div>
        <nav aria-label={copy.navigation}>
          <a className="nav-link current" href="#top" aria-current="page">
            <Icon name="grid" size={18} />
            <span>{copy.title}</span>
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
              <Icon name="sun" size={16} />
              {copy.light}
            </button>
            <button
              type="button"
              className={theme === "dark" ? "selected" : ""}
              aria-label={copy.darkAria}
              aria-pressed={theme === "dark"}
              onClick={() => setTheme("dark")}
            >
              <Icon name="moon" size={16} />
              {copy.dark}
            </button>
          </div>
        </div>
      </aside>
      <main id="top" className="main">
        <header className="topbar">
          <span>{copy.title}</span>
          <div className="topbar-actions">
            <button className="demo-toggle" type="button" onClick={toggleDemo}>
              {demo ? copy.demo.back : copy.demo.show}
            </button>
            <div className={"health " + health} role="status">
              <span className="health-dot" />
              {copy.health[health]}
              {health === "failed" && (
                <button onClick={retry}>{copy.health.retry}</button>
              )}
            </div>
          </div>
        </header>
        <div className="content">
          {demo && (
            <div className="demo-banner" role="status">{copy.demo.banner}</div>
          )}
          <div className="page-heading">
            <div>
              <div className="eyebrow">{copy.eyebrow}</div>
              <h1>{copy.title}</h1>
              <p>{copy.intro}</p>
            </div>
            <div className="heading-icon">
              <Icon name="spark" size={26} />
            </div>
          </div>
          <section
            className="summary card"
            id="podsumowanie"
            aria-labelledby="summary-heading"
          >
            <div className="summary-icon">
              <Icon name="spark" size={22} />
            </div>
            <div>
              <div className="eyebrow accent">{copy.summary.label}</div>
              <h2 id="summary-heading">{copy.summary.title}</h2>
              <p className="summary-empty">
                {demo ? sample.summary : copy.summary.empty}
              </p>
              <p className="muted">
                {demo ? copy.demo.sampleDetail : copy.summary.detail}
              </p>
            </div>
          </section>
          <section
            id="przeglad"
            aria-labelledby="overview-heading"
            className="overview"
          >
            <div className="section-heading">
              <div>
                <h2 id="overview-heading">{copy.overview.title}</h2>
                <p>{copy.overview.description}</p>
              </div>
            </div>
            <div className="metrics">
              {copy.overview.metrics.map(([label, detail], index) => (
                <article className="metric card" key={label}>
                  <div className={"metric-icon tone-" + index}>
                    <Icon
                      name={
                        (["calendar", "target", "mail", "alert"] as const)[
                          index
                        ]
                      }
                      size={19}
                    />
                  </div>
                  <div className="metric-label">{label}</div>
                  <div
                    className="metric-value"
                    aria-label={demo ? undefined : copy.unavailable}
                  >
                    {demo ? sample.metrics[index] : "—"}
                  </div>
                  <div className="metric-detail">
                    {demo && index === 1 ? copy.demo.suggestion : detail}
                  </div>
                </article>
              ))}
            </div>
          </section>
          <div className="section-grid">
            <BriefSection
              id="plan" icon="calendar" content={copy.timeline}
              items={demo ? sample.timeline : []}
            />
            <TasksSection
              tasks={demo ? sample.tasks : []} project={project}
              setProject={setProject} demo={demo}
            />
            <BriefSection
              id="uwaga" icon="alert" content={copy.attention}
              items={demo ? sample.attention : []}
            />
            <BriefSection
              id="wiadomosci" icon="mail" content={copy.messages}
              items={demo ? sample.messages : []}
            />
            <BriefSection
              id="zmiany" icon="clock" content={copy.changes}
              items={demo ? sample.changes : []} wide
            />
          </div>
          <footer>{copy.footer}</footer>
        </div>
      </main>
    </div>
  );
}
type SectionCopy = {
  title: string;
  description: string;
  empty: string;
  detail: string;
};

function SectionHeader({ id, icon, content }: {
  id: string;
  icon: IconName;
  content: SectionCopy;
}) {
  return (
    <div className="card-heading">
      <div className="section-icon"><Icon name={icon} size={18} /></div>
      <div>
        <h2 id={id + "-heading"}>{content.title}</h2>
        <p>{content.description}</p>
      </div>
    </div>
  );
}

function Empty({ icon, content }: { icon: IconName; content: SectionCopy }) {
  return (
    <div className="empty">
      <div className="empty-icon"><Icon name={icon} size={21} /></div>
      <strong>{content.empty}</strong>
      <p>{content.detail}</p>
    </div>
  );
}

function ProjectName({ project }: { project: Project }) {
  return (
    <span className={"project project-" + project.toLowerCase()}>{project}</span>
  );
}

function BriefSection({ id, icon, content, items, wide = false }: {
  id: string;
  icon: IconName;
  content: SectionCopy;
  items: BriefItem[];
  wide?: boolean;
}) {
  return (
    <section
      className={"content-card card" + (wide ? " wide" : "")}
      id={id}
      aria-labelledby={id + "-heading"}
    >
      <SectionHeader id={id} icon={icon} content={content} />
      {items.length ? (
        <div className="brief-list">
          {items.map((item) => (
            <article className="brief-item" key={item.title}>
              {item.time && <time>{item.time}</time>}
              <div>
                {item.label && (
                  <span className={"badge " + (item.kind || "")}>{item.label}</span>
                )}
                <h3>{item.title}</h3>
                <p className="item-meta">
                  {item.project && <><ProjectName project={item.project} /> · </>}
                  {item.detail}
                </p>
              </div>
            </article>
          ))}
        </div>
      ) : (
        <Empty icon={icon} content={content} />
      )}
    </section>
  );
}

function TasksSection({ tasks, project, setProject, demo }: {
  tasks: Task[];
  project: string;
  setProject: (value: string) => void;
  demo: boolean;
}) {
  const visible = tasks.filter((task) => project === "all" || task.project === project);
  const projects = [...new Set(tasks.map((task) => task.project))];
  const group = (name: TaskGroup) => visible.filter((task) => task.group === name);
  const rows = (items: Task[]) => items.length ? (
    items.map((task) => (
      <article className="task-row" key={task.title}>
        <h3>{task.title}</h3>
        <p className="item-meta">
          <ProjectName project={task.project} /> · {task.status} · {task.source}
        </p>
        <div className="task-detail">
          <span className={"badge " + task.kind}>{task.timing}</span>
          {task.reason && <span>{task.reason}</span>}
        </div>
      </article>
    ))
  ) : (
    <p className="group-empty">{demo ? copy.demo.emptyFiltered : copy.priorities.empty}</p>
  );

  return (
    <section className="content-card card" id="priorytety" aria-labelledby="priorytety-heading">
      <SectionHeader id="priorytety" icon="target" content={copy.priorities} />
      <div className="project-filter">
        <label htmlFor="project-filter">{copy.demo.project}</label>
        <select
          id="project-filter"
          value={project}
          disabled={!projects.length}
          onChange={(event) => setProject(event.target.value)}
        >
          <option value="all">{copy.demo.all}</option>
          {projects.map((name) => <option key={name} value={name}>{name}</option>)}
        </select>
      </div>
      <div className="task-group">
        <div className="group-heading">
          <h3>{copy.demo.today}</h3>
          {demo && <span>{group("today").length}</span>}
        </div>
        {rows(group("today"))}
      </div>
      {(["optional", "future"] as const).map((name) => (
        <details className="task-disclosure" key={name}>
          <summary>
            <span>{copy.demo[name]} {demo && <small>· {group(name).length}</small>}</span>
          </summary>
          {rows(group(name))}
        </details>
      ))}
    </section>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
