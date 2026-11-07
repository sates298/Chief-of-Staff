# Architecture

## Implemented

FastAPI composes process health and `GET /api/daily-brief`; the latter reads one consistent SQLite snapshot and returns typed canonical task, calendar-event, and email projections with scoped availability. `backend/app/persistence/sqlite.py` owns versioned typed tables, source-key uniqueness, project metadata, transaction writes, and a single read transaction across domains. Schema initialization runs during app startup; storage failure stays distinct from the process health response and yields a safe HTTP 503 on the product endpoint.

`backend/app/config.py` accepts only `COS_SQLITE_PATH` and IANA `COS_TIMEZONE`, defaulting to the user-selected `Europe/Warsaw` in local development and Compose; unknown `COS_` settings fail fast. Local-day boundaries follow IANA DST rules, while stored instants remain UTC. Compose persists the database on `cos_data`, and both services remain loopback-published. No provider adapters, credentials, acquisition, scheduler, or AI runtime exist.

The browser fetches and validates the API response independently from `/api/health`; API failure is not rendered as an empty configured account or sample fallback. Polish UI copy lives in `frontend/src/copy.ts`. The seven-section layout, manual themes, narrow layout, stable IDs, source labels, and opt-in `?demo=1` sample remain. Task records without approved grouping rules are shown in a separate pending-rules diagnostic, outside the three product groups.

Calendar availability is evaluated against the requested local day's coverage, not merely the last successful source phase; the same result constrains meetings and attention/alerts. Timeline presentation retains canonical event status and renders all-day spans using an inclusive display end while preserving exclusive canonical bounds.

## Direction, not yet implemented

Keep external acquisition, synchronization, approved business rules, later AI analysis and presentation separate. Add provider integrations only after their documented evidence and decision gates. Data synchronization and briefing generation remain distinct processes. Connected personal-data operations still require the security and retention decisions in the shared plan.

## Scoped implementation status — 2026-11-07

The code implements the source-free Daily Brief contract and normal frontend API integration (BRIEF-01/02), plus only the configuration, typed SQLite migrations/storage, persistent volume, scoped source state, and consistent read snapshots from BRIEF-03. This is not full BRIEF-03: there is no acquisition, synchronization, scheduler, or provider implementation. BRIEF-04/05 remain unimplemented; AI and morning-change baseline remain explicitly unavailable.

The selected roadmap remains local single-user Docker with SQLite; TaskNotes access is undecided; Gmail / Google Workspace and Google Calendar are intended first providers; AI is deferred. Canonical Task, Calendar, CalendarEvent and EmailMessage models remain separate from provider adapters and from the Daily Brief read model. Resolve provider operations only against source evidence and the shared decision gates.

Read [shared architecture, contracts, ownership, milestone order and decision gates](plans/SHARED_CONTRACTS.md) first. The domain plans are [email](plans/EMAIL_PLAN.md), [tasks](plans/TASK_PLAN.md), [calendars](plans/CALENDAR_PLAN.md), and [Daily Brief](plans/DAILY_BRIEF_PLAN.md); their implementation status is milestone-specific.
