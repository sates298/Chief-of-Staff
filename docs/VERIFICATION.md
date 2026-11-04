# Scaffold verification — 2026-11-03

Worktree: `develop`, branch `develop`. Workflow: parent inspection and written plan → GPT-6.1 Terra implementation → parent source, container, API, and browser verification. No integrations, task actions, generated briefings, or application data were added. The original handoff is unchanged (SHA-256 `532ad4c4d95d753b81983cc07ec5835c4731d79fb0e5ff70ae27629a55ea5c80`).

| Acceptance check | Result |
| --- | --- |
| TypeScript and production build | `npm run typecheck` and `npm run build` pass locally and production build passes in the Node 22 Docker build. |
| Dependency install | `npm ci` succeeds in a clean Docker layer; its audit reports zero vulnerabilities. Python direct and transitive dependencies are pinned and install successfully. |
| Compose | Configuration validates; both images build and services become healthy. Published ports bind to loopback. |
| API wiring | Direct and proxied `/api/health` return HTTP 200 and `{"status":"ok"}`. Both `/api/unknown` requests return HTTP 404 JSON, not the SPA document. |
| Product structure | All seven named sections and four unavailable metrics render in Polish; no mock tasks, appointments, messages, briefings, or timestamps. No task input controls. |
| Layout | Desktop 1440 × 1100 and narrow 390 × 844 checked visually in both themes. Four desktop metric columns; two narrow metric columns; content cards become one column. No horizontal page overflow. |
| Themes | Light is the default; dark selection survives reload and both themes render legibly. Final light muted text was darkened for readability. |
| Interaction | The selected Daily Brief sidebar destination returns to the top. Daily Brief sections use manual scrolling; there are no section-jump controls. |
| Failure and recovery | Stopping only the scaffold backend and reloading produces “Brak połączenia” plus retry; restarting it and clicking retry restores “Połączenie dostępne.” The request also has a five-second timeout. |
| Logs | Startup and successful browser use show no unexpected application/browser errors. The simulated outage produces an expected proxy connection error. |

## Running review instance

Another local process occupies port 8000. It and unrelated Docker resources were left untouched. This review instance uses an isolated Compose project:

```sh
FRONTEND_PORT=18080 BACKEND_PORT=18000 docker compose -p cos-scaffold up -d --build --wait
```

UI: <http://127.0.0.1:18080/>. API: <http://127.0.0.1:18000/api/health>.

To stop this instance:

```sh
docker compose -p cos-scaffold down
```

## Review artifacts and limits

See [light preview](previews/scaffold-light.jpg) and [dark preview](previews/scaffold-dark.jpg). These capture the empty shell, not a functioning Daily Brief product. Connection status is checked on page load or retry; it is not a live synchronization indicator. Authentication, source connections, scheduling, persistence, briefing generation, and PWA behavior remain unimplemented as planned.

Navigation refinement was reverified after approval on 2026-11-03: GPT-6.1 Terra implemented the change; local typecheck/build and the Docker production build passed; both review services became healthy. Browser checks covered all seven selections, existing hashes, history, keyboard operation, the active sidebar destination, both themes, and desktop/narrow layouts. No browser warnings or errors were observed. The previews were refreshed.

The subsequent manual-scrolling preference supersedes the selector above. GPT-6.1 Terra removed the control and unused section-navigation state, copy, and CSS. Typecheck/build and the rebuilt frontend health check passed. Browser inspection confirmed zero selectors, all seven sections retained, and only Daily Brief in sidebar navigation. Desktop and narrow layouts fit in both themes with no browser warnings/errors. The light/dark previews now show this final version.

## Task layout — 2026-11-05

The user approved the full-page preview with day-based task groups and colored project-name text. Work remained in the `develop` worktree; pre-existing dirty/untracked scaffold files were preserved. The parent wrote `TASK_LAYOUT_PLAN.md`, GPT-6.1 Terra implemented the frontend, and the parent reviewed the source and exercised the rebuilt application. No commit or merge was made.

| Check | Result |
| --- | --- |
| Build gates | Local typecheck/build passed after implementation and the formatting pass. The Docker Node 22 production build passed. Formatting left the generated CSS/JS asset hashes unchanged. Compose configuration validates. |
| Review instance | Rebuilt `cos-scaffold` on ports 18080/18000; both services are healthy. |
| API | Direct and proxied health responses are HTTP 200 with `{"status":"ok"}`; unknown proxied API paths retain HTTP 404 JSON. API reachability remains separate from sample data. |
| Full page | All seven sections render in the original grid order in both modes. Attention and messages remain below calendar/tasks; changes span the full width. |
| Default mode | No sample tasks, appointments, messages, summary, or counts. Metrics remain unavailable, project filter is disabled, and optional/future groups are available as empty disclosures. |
| Sample mode | `Pokaż przykład` enables `?demo=1` and a clear sample-data banner. All seven sections contain illustrative content. Returning to normal mode removes the fixture content and resets the filter. |
| Task interactions | All-project and project-specific views work. Boreal has one daily suggestion, no optional tasks, and one future task; Osobiste has one daily task, two optional tasks, and one future task. Counts and empty states update across all task groups. |
| Project colors | Atlas blue, Boreal purple, and Osobiste green remain consistent in both themes. Browser style inspection confirms task row text/background stay neutral; only project-name text receives the project color. |
| Themes and layout | Desktop 1440 × 1100 checked visually in light/dark; 390 × 844 checked in both themes, including expanded optional tasks. At 320 × 760 the single-column layout also fits without horizontal overflow. Dark selection survives reload. Temporary browser viewport override was reset. |
| Keyboard | The native project select receives focus; native disclosure summaries toggle with Enter and retain visible keyboard focus. |
| Logs | No browser warnings/errors observed. Container startup and request logs show successful asset/health requests without unexpected application errors. |
| Scope | No provider connections, AI calls, new dependencies, task mutations, or persistence added. Original `HANDOFF.md` checksum remains unchanged. |

Live review: <http://127.0.0.1:18080/?demo=1>. The older image files above document the earlier empty scaffold; use the live review to inspect the updated populated layout. The source classification of dates/intention and project matching across future integrations remain open questions.
