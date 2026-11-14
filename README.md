# Chief of Staff

A read-only Daily Brief over typed SQLite snapshots, combining independently configured TaskNotes folders and gated Google Calendar acquisition, explicit per-calendar selection, local rules and a compact agenda. The selected Brain TaskNotes inbox has verified mappings, persisted details and read-only acquisition; multi-source implementation is assembled for independent verification, not additional live-source approval. Calendar content access still requires operator-verified storage/backup and human consent. Google credentials stay encrypted outside SQLite; Gmail acquisition, generated briefings and all source mutations remain unimplemented. The Polish UI keeps sample mode opt-in and saves the selected theme locally.

## Daily Brief layout

All seven sections remain on one manually scrolled page: AI summary, four overview metrics (events, tasks, important messages and alerts), timeline and tasks side by side, attention and messages below, then changes since morning across the full width. Narrow screens stack the cards.

The task panel keeps the three product groups `Na dziś`, `Jeśli będzie okazja`, and `Nadchodzące`. Optional and future groups start collapsed. Records without approved grouping rules stay inspectable in a separate pending-rules diagnostic; they are not assigned to a product group. A project filter scopes task groups. Task-row project names use distinct tinted highlights, retained in this browser across filtering, refresh, reload and light/dark themes. Any cached task not Done/Canceled reserves its project's color, including hidden Backlog and later deadlines; unknown statuses conservatively retain it. Projects with only terminal tasks or no tasks release their colors for reuse without recoloring the remaining active projects. Sample colors are stored separately. Priority is a line-height colored dot with a Polish label on hover or keyboard focus; an unset priority has no dot. Status, deadline, and explicit daily plans remain independent; suggestion badges appear only in the opt-in illustrative sample. There are no task completion or editing controls.

Use **Pokaż przykład** or append `?demo=1` to inspect illustrative tasks, calendar events, messages, and changes. The sample banner distinguishes these fixtures from source data. Return to the normal view with the provided control. Normal mode fetches `GET /api/daily-brief` and never falls back to sample data; sample mode is frontend-only.

Timeline entries preserve occurrence identity and provider status, show compact event and linked-block names/calendar names/times, and expose detail in a centered native dialog. All-day events display their inclusive date range without changing the canonical exclusive end. The single calendar overview tile uses `metrics.events` for main accepted/provisional commitments; context and optional events remain inspectable in the timeline rather than separate overview tiles. Incomplete or stale coverage is visibly partial, not an exact total.

## Run with Docker Compose

```sh
docker compose up --build -d
docker compose ps
```

Open the canonical URL http://127.0.0.1:8080. The frontend and API bind to host loopback only; use this exact host for Integracje (the `localhost` alias is rejected by account-management routes). SQLite lives in the persistent `cos_data` volume at `/data/daily-brief.sqlite3` by default. Set `COS_SQLITE_PATH` only to another path under `/data` if it must persist. The user-selected application timezone is `Europe/Warsaw`, the default in Compose and local development; `COS_TIMEZONE` can override it with another valid IANA zone. An absent or empty environment value retains the default. Source-free responses still have unavailable metrics, but their date is the actual Warsaw local date. Calendar content is operational cache only; Compose volume location/protection and backups are not assumed private without operator verification.

```sh
curl http://localhost:8000/api/health
curl http://localhost:8080/api/health
curl -H 'Host: 127.0.0.1:8080' -H 'X-CoS-Request: daily-brief' http://127.0.0.1:8000/api/daily-brief
curl -H 'X-CoS-Request: daily-brief' http://127.0.0.1:8080/api/daily-brief
docker compose logs
docker compose down
```

Health returns `{"status":"ok"}` for process reachability, independently of source availability. SQLite migrations run on startup; storage read failures return HTTP 503, not an empty success. The base stack needs no OAuth client or encryption key. Supported settings are `COS_SQLITE_PATH`, `COS_TIMEZONE`, `COS_CREDENTIAL_DIRECTORY`, `COS_KEY_HANDOFF_PATH`, `COS_PUBLIC_ORIGIN`, `COS_TASKNOTES_RUNTIME`, `COS_TASKNOTES_MOUNT_MANIFEST`, `COS_CALENDAR_DATA_ENABLED`, and `COS_CALENDAR_BACKUP_READY`; unknown `COS_` settings fail fast. Calendar flags default false; backup readiness is an operator attestation, not an audit. The host registration helper uses Python 3 standard-library modules plus Docker Compose v2.

## Local Google account authorization

Open Integracje at <http://127.0.0.1:8080/integrations>. Verified Google identity and authorization metadata may be stored in SQLite; refresh tokens are encrypted in `cos_credentials`, and access tokens stay in memory. Calendar acquisition requires both Calendar flags and explicit calendar selection after authorization. OAuth alone never establishes a ready source. Bounded scheduled reads populate SQLite; agenda/detail GETs read the cache only. TaskNotes uses its separate opt-in reader and refresh service.

The commands below configure the default source-free Compose project with the Google override. They are not safe replacements for an existing customized project invocation. For a project with TaskNotes or other overrides, preserve its project name, project directory, ordered Compose file list (including the generated TaskNotes override), env files, and exported environment values; pass that same context to host helpers instead of running a partial `docker compose up`.

The opt-in Compose override uses a Google Desktop OAuth client JSON file. It contains a client secret, not an account token; do not commit it:

```sh
mkdir -p secrets
chmod 700 secrets
cp /path/to/downloaded-desktop-oauth-client.json secrets/google-oauth-client.json
chmod 600 secrets/google-oauth-client.json
docker compose -f compose.yaml -f compose.google.yaml config -q
docker compose -f compose.yaml -f compose.google.yaml up --build -d
docker compose -f compose.yaml -f compose.google.yaml exec backend stat -c '%u:%g %a %n' /run/secrets/google_oauth_client
```

The mounted client file must be owned/readable by backend UID `1000` with mode `600`. Verify the `stat` result; the backend rejects other ownership/modes. Compose may ignore file-secret `uid`, `gid`, and `mode` attributes on a local bind mount. Do not widen permissions to `0444`/`0666` or run the backend as root. If using a different host file, set `GOOGLE_OAUTH_CLIENT_FILE` to its path before invoking the same override.

On the first setup only, create the random 256-bit encryption key in macOS Keychain, then unlock the running backend:

```sh
swift scripts/cos-security.swift init-key
swift scripts/cos-security.swift unlock
```

`init-key` never replaces an existing Keychain item; when absent, it creates one only after a fixed non-root Compose command confirms that the running backend's private credential directory is empty. Any credential or staged file, or an inspection failure, refuses initialization and requires the confirmed reset flow. `unlock` reads only the named item and streams it over stdin to a 0600 handoff file in the backend's 0700 tmpfs. Every published handoff is consumed and unlinked; the backend caches the key only in memory until restart. After every backend/container restart, explicitly run `swift scripts/cos-security.swift unlock` again. For a customized project, append its exact `--project-name`, `--project-directory`, ordered repeated `--compose-file` (including TaskNotes' generated override), and repeated `--env-file` arguments, and retain the same exported environment values. `validate-compose-context` runs only `docker compose config -q`; it does not start or change services and does not access Keychain.

Use <http://127.0.0.1:8080/integrations>, not `localhost`, so browser origin, API host checks, and the fixed callback `http://127.0.0.1:8080/api/integrations/google/callback` agree. The desktop OAuth request asks only for `openid`, `email`, `https://www.googleapis.com/auth/calendar.calendarlist.readonly`, and `https://www.googleapis.com/auth/calendar.events.readonly`; no Gmail, profile, or write scopes. Human consent and a user-owned client configuration are required for live validation. A failure after consent may leave a Google permission; CoS warns and does not automatically revoke it because revocation is account-wide for the project and can interrupt other working CoS access. Disconnect removes local credentials even when the vault is locked or the credential is unreadable, and attempts bounded Google revocation only when the token is readable. Unconfirmed revocation leaves a persistent notice and the official Google access-management link.

UI pages use `Referrer-Policy: same-origin`; API responses, including the OAuth callback, keep `no-referrer`. A global `no-referrer` policy on UI pages makes native authorization forms send `Origin: null`, which the backend correctly rejects. Do not relax Origin or CSRF checks to work around that browser behavior.

Browser smoke check: open the canonical Integracje URL and click **Połącz konto Google**; the native form must receive HTTP 303 toward `accounts.google.com`, not `origin_rejected`. Synthetic API requests with a manually supplied Origin do not cover this behavior. Do not copy the full authorization URL into logs or reports.

Stopping Compose with `docker compose down` preserves `cos_data` and `cos_credentials` by default; do not add `-v` unless deliberately deleting them. Key recovery/backup is deferred. The explicit confirmed reset command is `swift scripts/cos-security.swift reset-key`; it must stop the backend successfully before changing Keychain and then starts the backend locked. If the backend cannot be stopped, the Keychain item remains unchanged. Reset does not revoke old Google grants; every affected account must reconnect, and old grants must be manually revoked at <https://myaccount.google.com/permissions>. The confirmation phrase is `RESET COS CREDENTIAL VAULT AND RECONNECT`.

For host-helper smoke checks, use a disposable Compose project/credential volume and a separate Keychain fixture item; never test `init-key` or `reset-key` against the production CoS item. Exercise empty and non-empty/staged vault inspection, unavailable-backend refusal, stop failure with the fixture key unchanged, and a successful isolated reset that starts locked. Backend unit tests use temporary directories only and do not mutate Keychain.

## TaskNotes read-only sources

TaskNotes supports up to eight independently configured, read-only folder integrations. The selected Brain inbox remains live-verified with TaskNotes 4.11.1: 19 tasks, tag-based recognition, filename titles, explicit status/priority mappings, and referenced archive status frontmatter only. This evidence describes that source only; no additional real source directory was read for this implementation. The named `tasknotes-v1` defaults are CoS defaults based on the repository's verified custom mapping, not universal TaskNotes plugin defaults. The base Compose stack stays source-free.

Docker folder access is a separate host operation from adding a source in Integracje. The command registers only selected task/archive folders, creates read-only per-folder binds and a private manifest, validates the active Compose project, and recreates only the backend when mounts change:

```sh
./scripts/tasknotes-source add "/absolute/path/to/Tasks"
./scripts/tasknotes-source add "/absolute/path/to/Tasks" --archive "/absolute/path/to/Archive"
./scripts/tasknotes-source list
./scripts/tasknotes-source apply
./scripts/tasknotes-source restore
```

Use the first `add` form without an archive when none is needed. Registration does not create a CoS integration; configure the same absolute path separately in Integracje. Repeating an existing task path is idempotent; `--archive` adds/replaces that folder's archive and `--no-archive` removes it. The helper reads no source Markdown, writes no source folder, mounts no common parent or Obsidian configuration, uses `create_host_path: false`, and does not expose a Docker socket to the app. It discovers one running Compose backend from Docker labels; if the project is ambiguous or uses an additional interpolation env file, pass the actual context before the subcommand with `--project-name`, repeated ordered `--compose-file`, optional repeated `--env-file`, and `--project-directory`. It filters recognized obsolete TaskNotes overrides before validating files, validates staged/final Compose configuration, and compares active manifest content plus selected read-only mounts. An unchanged `apply` checks backend health before skipping recreation; a changed configuration waits for health and verifies the active manifest and folder access. Explicit `restore` always force-recreates only the backend from last-known-good configuration, then verifies health and actual manifest/folder access; this host check does not claim per-source TaskNotes readiness. The helper never runs `compose down` or removes volumes.

Backend recreation clears the in-memory Google credential key. If Google access is locked afterward, unlock manually; the helper never reads Keychain or unlocks automatically. The bare command applies only to the default source-free project:

```sh
swift scripts/cos-security.swift unlock
```

For a customized project, append the exact `--project-name`, `--project-directory`, each ordered `--compose-file`, and each `--env-file` used for that deployment; keep the same exported environment overrides. Include the generated TaskNotes override and Google override when active. Run `swift scripts/cos-security.swift validate-compose-context` with those same arguments first if needed; it only validates Compose, does not start or change services, and does not access Keychain.

The UI creates integrations from a task-folder path and can save a source before Docker access is registered. Missing mounts remain independently visible as access-required; the UI never runs the host command or restarts a service. Host runtime reads selected folders directly. Advanced settings expose effective mappings/reset, optional archive metadata, display labels and navigation context. Navigation links are emitted only when vault and source-relative prefix are explicitly known; no link or vault boundary is fabricated. A blank-but-known vault-root prefix remains distinct from unknown navigation. The default maps `due` as date-or-datetime in the configured application timezone; `scheduled` is not treated as a plan. An archive root may omit its prefix, in which case only safe unqualified basename dependency lookup is allowed. Qualified archive references need an explicit prefix.

Collection/status reads do not start scans and do not return task bodies. Each source keeps its own identity, revision, freshness and failure state; overlapping task roots are rejected. Complete same-scope scans reconcile archived/deleted tasks; failures preserve cached bodies/checkpoints and show stale coverage. A source-root/selection change hides the old scope without deleting it; reselecting restores its cache. `GET /api/daily-brief` remains body-free; complete task details are returned only from `GET /api/tasks/{task_id}` and identify their source integration.

The existing private SQLite backup/restore commands remain valid; restore accepts and migrates a previous singleton TaskNotes schema. The examples use the source-free base Compose project. If another override or env-file set is active, include the same project name, ordered Compose files and environment options in every command; do not omit an active Google override when stopping or restarting the stack.

Create the backup directory once as the backend user, then back up the database:

```sh
docker compose -f compose.yaml exec -T backend mkdir -m 700 /data/backups
docker compose -f compose.yaml exec -T backend python -m app.persistence.backup backup --database /data/daily-brief.sqlite3 --directory /data/backups
```

Restore only with the backend stopped, into a new file (existing databases are never overwritten), and then point `COS_SQLITE_PATH` at that restored file before starting the same Compose project:

```sh
docker compose -f compose.yaml stop backend
docker compose -f compose.yaml run --rm --no-deps backend python -m app.persistence.backup restore --backup /data/backups/CHOOSE-A-BACKUP-FILE.sqlite3 --database /data/daily-brief-restored.sqlite3 --confirm --backend-stopped
export COS_SQLITE_PATH=/data/daily-brief-restored.sqlite3
docker compose -f compose.yaml up -d
```

Restored source states become stale/pending until the next successful read. SQLite backups do not include the separate encrypted Google credential volume or macOS Keychain; absent credentials require reconnecting. The example backup directory is inside persistent `cos_data`; copy backup files to separate user-managed private storage to protect them from volume deletion, and delete snapshots deliberately when their retained task bodies are no longer needed.

## Calendar cache and backup

Calendar content is a bounded operational cache, not a permanent archive. Do not set `COS_CALENDAR_DATA_ENABLED=true` or `COS_CALENDAR_BACKUP_READY=true` until the operator has verified permissions and protection for the actual SQLite volume and a private backup destination; both defaults are false. The backup utility is an adapted private SQLite snapshot/restore path:

```sh
python -m app.persistence.backup backup --database /data/daily-brief.sqlite3 --directory /path/to/private-backup-directory
python -m app.persistence.backup restore --backup /path/to/private-backup.sqlite3 --database /data/restored.sqlite3 --timezone Europe/Warsaw --confirm --backend-stopped
```

Run it in the backend environment with access to those paths. Backup directories must already have a private parent; database/backup files are owner-only. Stop the backend before restore and use a new nonexistent target path. Restore checks schema/integrity/permissions, removes expired Calendar content, and marks enabled source coverage pending/stale. The utility does not rotate backups, provide off-host protection, or prove that Docker volumes/backups are on encrypted/private storage. Backups include sensitive provider content; treat export, retention and deletion accordingly.


## Local development and checks

Use Node.js 22.12+ and Python 3.11+. In separate terminals:

```sh
cd backend
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
COS_PUBLIC_ORIGIN=http://127.0.0.1:5173 uvicorn app.main:app --reload
```

```sh
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Use `http://127.0.0.1:5173`; Vite preserves the browser `Host` while proxying `/api` to port 8000. This local-development path keeps health, Daily Brief, and locked/missing-configuration Integracje status available, but does not mount the Compose OAuth client or deliver an encryption key; use Compose for account authorization.

```sh
cd frontend
npm run typecheck
npm run build
node --experimental-strip-types --test src/project-colors.test.mjs
```

```sh
cd backend
python3 -m unittest discover -s tests
```

```sh
docker compose config -q
```

See [architecture](docs/ARCHITECTURE.md), [decisions](docs/DECISIONS.md), [open questions](docs/OPEN_QUESTIONS.md), [the scaffold plan](docs/SCAFFOLD_PLAN.md), and [verification results and previews](docs/VERIFICATION.md). The current local `tasks` stack runs at http://127.0.0.1:18081; configure TaskNotes in [Integracje](http://127.0.0.1:18081/integrations). Refresh previously opened pages after the upgrade. Older review URLs in the verification history are historical; the temporary TaskNotes smoke stack has been removed. [HANDOFF.md](HANDOFF.md) retains the broader product context.

## Backend implementation roadmap

See the [concise project roadmap](docs/ROADMAP.md) for the next features in implementation order; detailed contracts and acceptance criteria remain in the plans below.

The implementation includes BRIEF-01/02, shared configuration/SQLite snapshots, local Google authorization, configurable read-only TaskNotes acquisition/details, and the gated Google Calendar adapter, selection/scheduler, local decisions and agenda/detail/settings API/UI. Private SQLite backup/restore supports both domains. Calendar acquisition defaults off pending operator storage/backup evidence and human consent. Gmail, generated briefings and full cross-domain BRIEF-04/05 remain incomplete. [Verification](docs/VERIFICATION.md) separates observed checks, historical passes and remaining live prerequisites.

Start with [shared architecture and contracts](docs/plans/SHARED_CONTRACTS.md), which defines identity, configuration, SQLite/sync behavior, ownership, dependencies and unresolved gates.

| Plan | Scope |
| --- | --- |
| [Email](docs/plans/EMAIL_PLAN.md) | Canonical messages, Gmail read-only acquisition, relevance and Daily Brief integration |
| [Tasks](docs/plans/TASK_PLAN.md) | Approved TaskNotes MVP, source discovery, unified task extensions, read-only acquisition, task details, daily groups and verification |
| [TaskNotes defaults and multiple sources](docs/plans/TASKNOTES_MULTI_SOURCE_PLAN.md) | Assembled path-first setup, editable defaults, isolated integrations and host-side Docker folder registration; integrated verification pending |
| [Calendars](docs/plans/CALENDAR_PLAN.md) | Calendar/event models, Google acquisition, timeline/conflicts and later iCloud |
| [Daily Brief](docs/plans/DAILY_BRIEF_PLAN.md) | Implemented API/UI and shared storage foundation, then connected rollout and later analysis |

Selected roadmap: local single-user Docker with SQLite. TaskNotes is the first connected provider; its current Brain inbox, reference-only archive dependency metadata, cache, details and Daily Brief projection have been exercised. A gated read-only Google Calendar slice is also implemented, without live Calendar access. Real iCloud failure/change timing and additional TaskNotes formats remain open. Gmail, AI and the morning baseline remain deferred.
