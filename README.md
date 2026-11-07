# Chief of Staff

A read-only Daily Brief scaffold: a Polish React interface and FastAPI read API over typed SQLite snapshots. Normal mode fetches the real API; the database starts without source data or connected accounts. There are no live providers, acquisition, scheduler, briefing generation, or task mutations. The explicitly labeled sample remains opt-in, and the selected theme is saved in browser local storage.

## Daily Brief layout

All seven sections remain on one manually scrolled page: AI summary, four overview metrics, timeline and tasks side by side, attention and messages below, then changes since morning across the full width. Narrow screens stack the cards.

The task panel keeps the three product groups `Na dziś`, `Jeśli będzie okazja`, and `Nadchodzące`. Optional and future groups start collapsed. Records without approved grouping rules stay inspectable in a separate pending-rules diagnostic; they are not assigned to a product group. A project filter scopes task groups, and project colors remain consistent in light and dark themes. Status, deadline, and explicit daily plans remain independent; suggestion badges appear only in the opt-in illustrative sample. There are no task completion or editing controls.

Use **Pokaż przykład** or append `?demo=1` to inspect illustrative tasks, calendar events, messages, and changes. The sample banner distinguishes these fixtures from source data. Return to the normal view with the provided control. Normal mode fetches `GET /api/daily-brief` and never falls back to sample data; sample mode is frontend-only.

Timeline entries preserve source event status, including canceled, tentative, and unknown states. All-day events display their inclusive date range without changing the canonical exclusive end. Calendar readiness requires complete coverage of the requested local day; incomplete or old-window coverage cannot establish an exact zero meetings or alerts count.

## Run with Docker Compose

```sh
docker compose up --build -d
docker compose ps
```

Open http://localhost:8080. The frontend and API bind to loopback only. SQLite lives in the persistent `cos_data` volume at `/data/daily-brief.sqlite3` by default. Set `COS_SQLITE_PATH` only to another path under `/data` if it must persist. The user-selected application timezone is `Europe/Warsaw`, the default in Compose and local development; `COS_TIMEZONE` can override it with another valid IANA zone. An absent or empty environment value retains the default. Source-free responses still have unavailable metrics, but their date is the actual Warsaw local date.

```sh
curl http://localhost:8000/api/health
curl http://localhost:8080/api/health
curl http://localhost:8000/api/daily-brief
curl http://localhost:8080/api/daily-brief
docker compose logs
docker compose down
```

Health returns `{"status":"ok"}` for process reachability, independently of Daily Brief source availability. SQLite migrations run on startup; storage read failures return HTTP 503 rather than an empty successful response. The application currently has no source acquisition or scheduler, and only `COS_SQLITE_PATH` and `COS_TIMEZONE` are supported `COS_` settings.

## Local development and checks

Use Node.js 22.12+ and Python 3.11+. In separate terminals:

```sh
cd backend
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

```sh
cd frontend
npm ci
npm run dev
```

Vite serves the UI at the URL it prints and proxies `/api` to port 8000. Verify the scaffold with:

```sh
cd frontend
npm run typecheck
npm run build
```

```sh
cd backend
python3 -m unittest discover -s tests
```

```sh
docker compose config -q
```

See [architecture](docs/ARCHITECTURE.md), [decisions](docs/DECISIONS.md), [open questions](docs/OPEN_QUESTIONS.md), [the scaffold plan](docs/SCAFFOLD_PLAN.md), and [verification results and previews](docs/VERIFICATION.md). The current integrated-scaffold review runs at http://127.0.0.1:19080; the earlier instance on 18080/18000 was left untouched. [HANDOFF.md](HANDOFF.md) retains the broader product context.

## Backend implementation roadmap

See the [concise project roadmap](docs/ROADMAP.md) for the next features in implementation order; detailed contracts and acceptance criteria remain in the plans below.

The current integration implements BRIEF-01 and BRIEF-02, plus only the configuration, SQLite schema/storage, source-state, and consistent read-snapshot foundation from BRIEF-03. It does not implement acquisition, synchronization, a scheduler, or the connected BRIEF-04/05 capabilities. [Verification](docs/VERIFICATION.md#integrated-backend-scaffold--2026-11-07) records the exercised API/UI, domain/persistence tests, Docker volume restart and failure/recovery checks without claiming live-provider delivery.

Start with [shared architecture and contracts](docs/plans/SHARED_CONTRACTS.md), which defines identity, configuration, SQLite/sync behavior, ownership, dependencies and unresolved gates.

| Plan | Scope |
| --- | --- |
| [Email](docs/plans/EMAIL_PLAN.md) | Canonical messages, Gmail read-only acquisition, relevance and Daily Brief integration |
| [Tasks](docs/plans/TASK_PLAN.md) | Canonical tasks, TaskNotes access verification, daily grouping and later adapters |
| [Calendars](docs/plans/CALENDAR_PLAN.md) | Calendar/event models, Google acquisition, timeline/conflicts and later iCloud |
| [Daily Brief](docs/plans/DAILY_BRIEF_PLAN.md) | Implemented API/UI and shared storage foundation, then connected rollout and later analysis |

Selected roadmap: local single-user Docker with SQLite; TaskNotes, Gmail and Google Calendar first. TaskNotes access is undecided. AI is deferred from initial delivery; a morning change baseline requires a separate decision. Follow the shared milestone order rather than implementing four independent systems.
