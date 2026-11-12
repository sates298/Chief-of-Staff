# Architecture

## Implemented

FastAPI composes process health, `GET /api/daily-brief`, local Google account-management endpoints, and protected Calendar settings/discovery/selection/detail/local-decision APIs. Daily Brief agenda and event details are cached SQLite snapshot reads; the in-process lifecycle scheduler handles bounded Google acquisition separately. The read model projects canonical task, calendar-event and email data; Daily Brief does not consume provider payloads. `backend/app/persistence/sqlite.py` owns versioned typed tables, source-key uniqueness, source state, Calendar selections/decisions, and consistent read transactions. Schema initialization runs on startup; storage failure remains distinct from process health and yields a safe HTTP 503.

`backend/app/config.py` accepts only explicit `COS_` settings: SQLite/timezone, credential paths/public origin, TaskNotes runtime/mounted paths and Calendar data/backup gates (full names in [README](../README.md)); unknown settings fail fast. Local-day boundaries follow IANA DST rules, while stored instants remain UTC. Compose persists SQLite on `cos_data` and encrypted refresh-token files on the separate `cos_credentials` volume; both services remain loopback-published and the backend runs non-root. `backend/app/security/` handles the encrypted credential store/key handoff/lifecycle; `backend/app/integrations/google_auth.py` owns Google-specific OAuth/OIDC; `backend/app/domain/accounts.py` contains canonical account and authorization metadata, without OAuth/storage dependencies.

The browser validates the API response independently from `/api/health`; API failure is not rendered as an empty configured account or sample fallback. Polish UI copy lives in `frontend/src/copy.ts`. The seven-section layout, themes, narrow layout, stable IDs, source labels, and opt-in `?demo=1` sample remain. Calendar uses a compact chronological agenda, named linked blocks, a centered native detail dialog, and an explicit settings view; no full calendar grid is implemented.

The Daily Brief returns `active_task_project_ids` from the full selected cached task snapshot before date/status grouping. Projects with tasks not Done/Canceled reserve highlights, including hidden Backlog, later deadlines and unknown statuses. This is display metadata, not an actionable-task count; it adds no provider reads or migrations.

Calendar availability uses the requested local day's coverage and 300-second freshness, with not-configured/disabled/pending/ready/partial/unavailable states. The agenda separates accepted/provisional commitments, context, declined optional and recoverable excluded events, with conflict/count uncertainty. `metrics.events` replaces `metrics.meetings`. Timed values stay aware instants; all-day spans keep exclusive canonical ends and inclusive display ends. Local boundaries follow IANA DST rules.

Google account authorization uses a fixed loopback callback, browser-local server session, CSRF-bound mutations, state/nonce/PKCE transaction checks, and verified Google OIDC identity. The approved scopes are `openid`, `email`, Calendar list read-only, and Calendar events read-only. Verified `sub` is the stable account identity; email is display metadata. Refresh tokens are AES-GCM encrypted in separate credential files; access tokens stay memory-only. `GoogleCalendarProvider` implements read-only discovery and bounded full-window acquisition. It normalizes provider responses into canonical occurrences; `CalendarSynchronizer` reconciles each selected calendar atomically and never runs acquisition from agenda/detail GETs.

Calendar user content remains protected by two runtime gates, `COS_CALENDAR_DATA_ENABLED` and `COS_CALENDAR_BACKUP_READY`, both false by default. SQLite/backup paths require trusted local ownership and restricted permissions; the project does not assert that Docker volumes or backup destinations are protected without operator evidence. The adapted private SQLite backup/restore utility validates schema and permissions, expires out-of-window event content on restore, and marks coverage pending/stale. Backups contain sensitive provider content and do not add permanent retention.

## Direction, not yet implemented
Calendar reads do not authorize provider mutations, automatic Busy writes, AI or a full time-grid view. iCloud/family access and Gmail acquisition remain deferred. Synchronization and briefing generation stay separate. Remote/Tailscale administration is not implemented; loopback remains a trusted OS-user boundary, not separate authentication.

## Scoped implementation status

TaskNotes acquisition, own-body details, scoped reconciliation, settings, grouping and private backup/restore are implemented and exercised for the selected Brain inbox. Optional task/archive mounts are read-only; archive lookup reads only referenced status frontmatter, never archived bodies or entities. Real iCloud failure/change timing and additional formats remain unverified.

Calendar adds canonical/provider contracts, explicit selection, a lifecycle scheduler, decisions, agenda/detail/settings API/UI and bounded retention. Content gates default off; no live Calendar access is claimed. Credential security and source-free BRIEF-01/02 are implemented; Gmail and full BRIEF-04/05 remain incomplete.

Read [shared contracts](plans/SHARED_CONTRACTS.md), [tasks](plans/TASK_PLAN.md), [calendars](plans/CALENDAR_PLAN.md), [email](plans/EMAIL_PLAN.md), [Daily Brief](plans/DAILY_BRIEF_PLAN.md) and [verification](VERIFICATION.md) for domain-specific evidence and gates.
