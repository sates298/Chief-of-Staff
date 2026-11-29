# Chief of Staff

A read-only Daily Brief over typed SQLite snapshots, combining independently configured TaskNotes folders, gated Google Calendar acquisition, and the GitHub.com/hosted/custom GitLab issue integration candidate. The selected Brain TaskNotes inbox has verified mappings, persisted details and read-only acquisition; multi-source implementation does not authorize additional live-source access. Calendar content access requires operator-verified storage/backup and human consent. Combined and live acceptance remain incomplete; see the verification record. Google and issue credentials stay encrypted outside SQLite; Gmail acquisition, generated briefings and source mutations remain unimplemented. The Polish UI keeps sample mode opt-in and saves its selected theme locally.

## Daily Brief layout

All seven sections remain on one manually scrolled page: AI summary, four overview metrics (events, tasks, important messages and alerts), timeline and tasks side by side, attention and messages below, then changes since morning across the full width. Narrow screens stack the cards.

The task panel keeps the three product groups `Na dziś`, `Jeśli będzie okazja`, and `Nadchodzące`. Optional and future groups start collapsed. Records without approved grouping rules stay inspectable in a separate pending-rules diagnostic; they are not assigned to a product group. A project filter scopes task groups. Task-row project names use distinct tinted highlights, retained in this browser across filtering, refresh, reload and light/dark themes. Any cached task not Done/Canceled reserves its project's color, including hidden Backlog and later deadlines; unknown statuses conservatively retain it. Projects with only terminal tasks or no tasks release their colors for reuse without recoloring the remaining active projects. Sample colors are stored separately. Priority is a line-height colored dot with a Polish label on hover or keyboard focus; an unset priority has no dot. Status, deadline, and explicit daily plans remain independent; suggestion badges appear only in the opt-in illustrative sample. There are no task completion or editing controls.

Use **Pokaż przykład** or append `?demo=1` to inspect illustrative tasks, calendar events, messages, and changes. The sample banner distinguishes these fixtures from source data. Return to the normal view with the provided control. Normal mode fetches `GET /api/daily-brief` and never falls back to sample data; sample mode is frontend-only.

Timeline entries preserve occurrence identity and provider status, show compact event and linked-block names/calendar names/times, and expose detail in a centered native dialog. All-day events display their inclusive date range without changing the canonical exclusive end. The single calendar overview tile uses `metrics.events` for main accepted/provisional commitments; context and optional events remain inspectable in the timeline rather than separate overview tiles. Incomplete or stale coverage is visibly partial, not an exact total.

## Read-only Zadania workspace

`/tasks` reads the local task cache through the protected, metadata-only `GET /api/tasks`; it does not fetch Daily Brief, start synchronization, or change source tasks. Tasks, Daily Brief and task details independently read the same SQLite database with consistent transactions per request. A synchronization between requests can make one screen temporarily newer; no shared browser snapshot or additional database is involved. Daily Brief keeps its relevance rules while Tasks exposes the broader eligible cache. TaskNotes keeps its own freshness and retention policy; GitHub/GitLab use selected eligible cached observations and remain subject to their separate provider access and acceptance requirements.

The four-week task grid highlights the current day in the configured application timezone with a `Dziś` header. Date, status, project and source each support multiple choices, select all and clear. A task must match at least one choice in each filter. A custom date range can be combined with date presets. Filters persist locally and previous single choices migrate automatically. Select all includes newly available options. An explicit subset stays restricted when an option disappears, and an empty selection displays no tasks. The filters apply to the grid, Kanban and overlap indicators. The undated In progress count scopes only to project and source. Incomplete coverage is labeled and unavailable data is shown without a numeric count. Task selection uses the existing persisted detail dialog.

The `Dziś` column shows an overdue reminder for unfinished tasks that match the filters, including deadlines outside the visible range. The original deadline stays on its actual date. When that date is outside the range, it is also shown beside the task title.

The obsolete `COS_TASKS_WORKSPACE_ISSUES_ENABLED` setting has been removed. Eligible cached issues are available without a workspace flag, including for existing local CoS day-window planning. Remove this variable from older environment/service configuration before upgrading; the backend rejects unsupported `COS_` settings. No data migration or new provider access is required. See the [approved refinements and acceptance scope](docs/plans/TASK_WORKSPACE_REFINEMENTS_PLAN.md); independent acceptance is pending.


## Run with Docker Compose

### Independent standalone installation

Use this for a new, separate Compose project; it leaves `compose.yaml` and existing project overrides untouched. The project name defaults to `chief-of-staff-standalone` and its `standalone_data` and `standalone_credentials` volumes are separate from existing installations. It does not copy or migrate an old database or credential vault. Never overwrite an existing `.env` blindly.

If this checkout has no `.env`, copy the example once; it selects standalone for plain Compose commands:

```sh
cp .env.example .env
docker compose up --build -d
```

Open <http://127.0.0.1:8080>. Both published services bind to loopback. If changing `FRONTEND_PORT`, set `COS_PUBLIC_ORIGIN` to the matching `http://127.0.0.1:<port>`. `down` preserves standalone volumes; do not add `-v` unless deliberately deleting this installation.

Compose can create the empty `secrets/standalone/issue-ca` directory and mounts it read-only. Google OAuth is optional through `compose.google.yaml`; standalone does not mount `/run/secrets` as a directory. Registering TaskNotes folders remains explicit and never creates source folders. A fresh installation starts with no provider accounts or registered sources. Mounting configuration is not provider consent; Calendar data and backup-readiness gates remain `false` and no storage/backup privacy attestation is implied. Gmail and Jira are not implemented; Apple Reminders and GitHub/GitLab issue acceptance gaps remain open.

#### Register TaskNotes folders (optional)

Start the standalone stack first, then register only an existing, explicitly selected task folder:

```sh
./scripts/tasknotes-source \
  --registry-dir .tasknotes-standalone \
  --project-name chief-of-staff-standalone \
  --compose-file compose.standalone.yaml \
  --project-directory "$PWD" \
  add "/absolute/path/to/Tasks"
```

For an archive, pass `--archive "/absolute/path/to/Archive"` after `add` and the task path. The helper writes its private registry and generated read-only per-folder binds under `.tasknotes-standalone`; it does not mount a vault or parent directory, read source Markdown, or write source folders. This registry is separate from `.tasknotes-local`.

Registration grants Docker access only; it does not create a CoS integration. Open <http://127.0.0.1:8080/task-settings> (Ustawienia → Zadania) and explicitly create a TaskNotes integration using the same absolute task-folder path.

On macOS Docker Desktop, `docker inspect` may report a bind source as `/host_mnt` followed by the exact host path. The helper accepts only that exact alias on macOS; it still requires the registered source and read-only bind.

After successful registration, update the local `.env` line to:

```dotenv
COMPOSE_FILE=compose.standalone.yaml:.tasknotes-standalone/tasknotes-source.compose.json
```

The colon is the Compose file-list separator on macOS/Linux. Keep this order; plain `docker compose up --build -d` now includes the generated mounts without repeated `-f` flags. Do not edit the generated JSON or manifest. Preserve any Google override in this list and in host-helper invocations; pass `--compose-file compose.google.yaml` when enabled. Later manual credential commands must use the same complete ordered file context.

#### Optional Google OAuth and custom issue CA

To enable Google authorization during normal startup, place the Desktop OAuth JSON at `secrets/google-oauth-client.json` and append `compose.google.yaml` to the existing `.env` file list:

```dotenv
COMPOSE_FILE=compose.standalone.yaml:compose.google.yaml
```

If TaskNotes is registered, keep its generated override too, for example `compose.standalone.yaml:.tasknotes-standalone/tasknotes-source.compose.json:compose.google.yaml`. Keep the existing project name, environment and volumes. The Google override mounts only the client file read-only at `/run/secrets/google_oauth_client`; do not also mount its parent `/run/secrets` read-only, because Docker cannot create the nested file mountpoint there.

```sh
chmod 600 secrets/google-oauth-client.json
docker compose config -q
docker compose up --build -d
docker compose exec backend stat -c '%u:%g %a %n' /run/secrets/google_oauth_client
```

The backend requires UID `1000` and mode `600`; verify the mounted file and do not broaden permissions. Set `GOOGLE_OAUTH_CLIENT_FILE` in `.env` to use a different host file. The Google override requires that file to exist before startup. Without the override, standalone starts without an OAuth file. The old `secrets/standalone/google/google_oauth_client` directory layout is no longer mounted; explicitly provision the client at the selected file path instead.

If TaskNotes was registered before Google was enabled, adopt the new file list after the Google-enabled backend is running and healthy:

```sh
./scripts/tasknotes-source \
  --registry-dir .tasknotes-standalone \
  --project-name chief-of-staff-standalone \
  --project-directory "$PWD" \
  --compose-file compose.standalone.yaml \
  --compose-file .tasknotes-standalone/tasknotes-source.compose.json \
  --compose-file compose.google.yaml \
  adopt-context
```

For a customized installation, supply its actual complete ordered file list and the same explicit `--env-file` options used at registration. `adopt-context` accepts only backend file-secret configuration changes; the project, project directory, interpolation env-file list and all non-secret Compose settings must remain unchanged. It verifies the running backend, registered folder mounts, active manifest and health before updating the registry and last-known-good context. It does not recreate containers, change source identities or unlock credentials. Normal `add`, `apply` and `restore` never adopt `.env` changes implicitly. On refusal, correct the deployment context rather than editing or deleting the private registry.

For a custom GitLab CA, place the approved bundle directly under `secrets/standalone/issue-ca` and select its safe filename in Integracje. Keep TLS verification enabled. No CA file is required just to start Compose, and credentials or CA material are not copied from another installation.

#### Standalone credential key

The macOS Keychain key is global; an existing item is reused, never reset for this project. Run `init-key` only if no item exists, with the standalone backend running and its credential volume empty; the guarded command refuses a nonempty or uninspectable vault. Never use `reset-key` for standalone setup. With TaskNotes registered, use the exact standalone project and ordered file context:

```sh
swift scripts/cos-security.swift init-key --project-name chief-of-staff-standalone --project-directory "$PWD" --compose-file compose.standalone.yaml --compose-file .tasknotes-standalone/tasknotes-source.compose.json
swift scripts/cos-security.swift unlock --project-name chief-of-staff-standalone --project-directory "$PWD" --compose-file compose.standalone.yaml --compose-file .tasknotes-standalone/tasknotes-source.compose.json
```

Without a registered TaskNotes folder, omit the second `--compose-file .tasknotes-standalone/tasknotes-source.compose.json` option. When Google is enabled, append `--compose-file compose.google.yaml` to both commands, matching the complete ordered `.env` file list. The key is not mounted: unlock is manual after each backend/container restart, with no promise of unattended credential availability.

**Combined integration is not release-accepted:** historical post-rebase frontend/type/production builds, isolated startup and limited migration/API/UI checks passed, but the backend suite had one error and one failure with explicit coverage gaps. See [historical post-rebase evidence](docs/VERIFICATION.md#rebase-onto-develop-verification); it does not establish acceptance of the latest TaskNotes multi-source combination. Commands below are not approval to upgrade a configured installation or enable real issue sources. Do not point this code at a prerebase issue-bearing database (the experimental issue-only schema 10 or earlier combined schema 11) without a separately verified migration plan; those issue migration histories differ from the current upstream-first sequence.

The latest rebase includes TaskNotes multi-source changes from `develop` at `5e13762`, with schema 13 preserving upstream migrations 1–6 before issue migrations 7–13. See [current rebase compatibility checks](docs/VERIFICATION.md#rebase-onto-tasknotes-multi-source-develop--2026-11-14); earlier acceptance gaps remain open.
 
### Fresh source-free installation
 
This starts the base stack in a new persistent Compose project. Choose a project name not already used by an installation and keep it for later starts; this example creates its own `cos_data` and `cos_credentials` volumes. It does not mount TaskNotes, issue sources, credentials, or a host database.
 
```sh
export APP_PROJECT=chief-of-staff-fresh
export BACKEND_PORT=8000
export FRONTEND_PORT=8080
export COS_PUBLIC_ORIGIN=http://127.0.0.1:8080
docker compose --env-file /dev/null -f compose.yaml -p "$APP_PROJECT" up --build -d
docker compose --env-file /dev/null -f compose.yaml -p "$APP_PROJECT" ps
```

Open <http://127.0.0.1:8080>. Services bind to loopback only; use this exact host for Integracje because account-management routes reject `localhost`. If a port is occupied, choose unused loopback ports and keep `COS_PUBLIC_ORIGIN` equal to `http://127.0.0.1:${FRONTEND_PORT}`. SQLite defaults to `/data/daily-brief.sqlite3` in this project's `cos_data` volume; another `COS_SQLITE_PATH` must remain under `/data` to persist. Europe/Warsaw is the default; a valid `COS_TIMEZONE` overrides it, while an absent/empty setting retains the default. Calendar content is operational cache, not evidence that host storage or backups are private.

```sh
curl "http://127.0.0.1:${BACKEND_PORT}/api/health"
curl "http://127.0.0.1:${FRONTEND_PORT}/api/health"
curl -H "Host: 127.0.0.1:${FRONTEND_PORT}" -H 'X-CoS-Request: daily-brief' "http://127.0.0.1:${BACKEND_PORT}/api/daily-brief"
curl -H 'X-CoS-Request: daily-brief' "http://127.0.0.1:${FRONTEND_PORT}/api/daily-brief"
docker compose --env-file /dev/null -f compose.yaml -p "$APP_PROJECT" logs
docker compose --env-file /dev/null -f compose.yaml -p "$APP_PROJECT" down
```

Health returns `{"status":"ok"}` for process reachability, independently of source readiness. SQLite migrations run on startup; storage failures return HTTP 503, not empty success. The base stack needs no OAuth client or encryption key.

### Existing configured installation

Keep its existing Compose project, persistent volumes, environment, Calendar flags, and exact override list. Do not replace it with the fresh project above or omit its Google, registered TaskNotes or issue-CA configuration. `down` preserves named volumes by default; never add `-v` unless deliberately deleting that installation's data.

Supported backend settings are `COS_SQLITE_PATH`, `COS_TIMEZONE`, `COS_CREDENTIAL_DIRECTORY`, `COS_KEY_HANDOFF_PATH`, `COS_PUBLIC_ORIGIN`, `COS_TASKNOTES_RUNTIME`, `COS_TASKNOTES_MOUNT_MANIFEST`, `COS_CALENDAR_DATA_ENABLED`, `COS_CALENDAR_BACKUP_READY`, and `COS_ISSUE_CA_BUNDLE_DIRECTORY`. Unknown `COS_` settings fail fast. Calendar flags default false; backup readiness is an operator attestation, not an audit. The host registration helper uses Python 3 standard-library modules plus Docker Compose v2. `ISSUE_CA_BUNDLE_HOST_PATH` is Compose interpolation for `compose.issue-ca.yaml`, not a backend setting.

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

## Apple Reminders (read-only, implementation under verification)

The local macOS helper reads only explicitly selected reminder lists. The base Docker stack has no Apple database mounts, additional listener or Docker socket. Notes are stored in the existing private SQLite database and are included in backups; the Daily Brief excludes notes and shows only overdue/today and the next seven days. Restoring to a new database clears the Reminders pairing, list selections and cached Reminders tasks and notes. Old backups can still contain notes.

The Zadania workspace shows all imported unfinished reminders by default, including undated and far-future items. Its work windows are local CoS records; they never modify Apple Reminders.

After independently verifying private storage and backup handling, open Integracje on the canonical `http://127.0.0.1:8080` origin, pair Apple Reminders and copy the one-time token. On macOS 14 or later, run `./scripts/cos-reminders-setup install http://127.0.0.1:8080` in the logged-in user's terminal and paste the token at the hidden prompt. The command compiles and signs a local app bundle, requests full Reminders access interactively, and installs a per-user LaunchAgent with a 60-second interval. Select lists in Integracje after the helper publishes the catalog. Do not authorize lists or install the helper without the separate live-access approval required by this checkout's verification boundary.
EventKit does not offer a read-only Reminders grant: macOS asks for full Reminders access. The helper itself uses only read APIs and never requests calendar access or writes reminders.

To stop the LaunchAgent, run `./scripts/cos-reminders-setup remove`; review and delete the private directory printed by the command, then disconnect in Integracje to revoke the local token and purge live cached tasks and notes. Removing the helper does not revoke macOS privacy permission; manage that in System Settings. Deleting the live cache does not delete old backups or guarantee forensic erasure from SQLite files.

EventKit authorization, list and item identifier stability, date/recurrence formats, LaunchAgent/TCC operation and end-to-end five-minute visibility have **not** been validated against live Apple data. A full source synchronization may change local identifiers and require explicit list reselection. A failure or incomplete read retains the last complete list snapshot; selected lists without a successful read remain pending or unavailable. No source writes, generated occurrences, links or attachments are imported.

## TaskNotes read-only sources

TaskNotes supports up to eight independently configured, read-only folder integrations. The selected Brain inbox remains live-verified with TaskNotes 4.11.1: 19 tasks, tag-based recognition, filename titles, explicit status/priority mappings, and referenced archive status frontmatter only. This evidence describes that source only; no additional real source directory was read for this implementation. The named `tasknotes-v1` defaults are CoS defaults based on the repository's verified custom mapping, not universal TaskNotes plugin defaults. The base Compose stack stays source-free.

Docker folder access is a separate host operation from adding a source in Ustawienia → Zadania at <http://127.0.0.1:8080/task-settings>. The command registers only selected task/archive folders, creates read-only per-folder binds and a private manifest, validates the active Compose project, and recreates only the backend when mounts change:

```sh
./scripts/tasknotes-source add "/absolute/path/to/Tasks"
./scripts/tasknotes-source add "/absolute/path/to/Tasks" --archive "/absolute/path/to/Archive"
./scripts/tasknotes-source list
./scripts/tasknotes-source apply
./scripts/tasknotes-source restore
```

Use the first `add` form without an archive when none is needed. Registration does not create a CoS integration; configure the same absolute path separately in Ustawienia → Zadania at <http://127.0.0.1:8080/task-settings>. Repeating an existing task path is idempotent; `--archive` adds/replaces that folder's archive and `--no-archive` removes it. The helper reads no source Markdown, writes no source folder, mounts no common parent or Obsidian configuration, uses `create_host_path: false`, and does not expose a Docker socket to the app. It discovers one running Compose backend from Docker labels; if the project is ambiguous or uses an additional interpolation env file, pass the actual context before the subcommand with `--project-name`, repeated ordered `--compose-file`, optional repeated `--env-file`, and `--project-directory`. It filters recognized obsolete TaskNotes overrides before validating files, validates staged/final Compose configuration, and compares active manifest content plus selected read-only mounts. An unchanged `apply` checks backend health before skipping recreation; a changed configuration waits for health and verifies the active manifest and folder access. Explicit `restore` always force-recreates only the backend from last-known-good configuration, then verifies health and actual manifest/folder access; this host check does not claim per-source TaskNotes readiness. The helper never runs `compose down` or removes volumes.

Declared file-backed Compose secrets (including the Google OAuth client) are preserved during registration, apply and restore. The helper checks each secret's exact source and container target and requires a read-only bind; macOS Docker Desktop's exact `/host_mnt` source alias is supported. Unknown, missing, duplicate, writable or mismatched secret mounts are refused. External and environment-backed secrets are unsupported. Keep the active Google override in the same Compose context; the helper never reads secret contents.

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

 
## GitHub.com and GitLab issue setup
 
**Status: THREE P1 FIXES VERIFIED; INTEGRATION ACCEPTANCE STILL INCOMPLETE.** Both provider clients pass nonempty synthetic read-to-SQLite/brief cases; frontend typecheck, local and Docker production builds, isolated startup and actual diagnostic rendering pass. All 22 formerly blocked persistence tests now pass. The full backend suite remains red: 179 tests, one known GitLab board-selector error and one platform skip. No live grant, host/workflow compatibility, company/client permission, quota or measured five-minute target is accepted. See the [issue plan](docs/plans/ISSUE_INTEGRATIONS_PLAN.md) and [latest scoped evidence](docs/VERIFICATION.md#approved-p1-fixes-verification). Remaining failures were not automatically repaired.
 
### Before connecting
 
Use the canonical local origin, <http://127.0.0.1:8080/integrations> (or the configured loopback frontend origin), and obtain permission to read and locally cache selected repository metadata and complete issue descriptions. Integracje management uses canonical Host/Origin validation and the `X-CoS-Request` CSRF marker; keep these local-management routes loopback-only. After every backend restart, unlock the existing credential vault with the shipped helper:
 
```sh
swift scripts/cos-security.swift unlock
```
 
Google, GitHub issue, GitHub Project, and GitLab tokens use distinct credential contexts/files protected by the same Keychain-backed encryption key and stored outside SQLite. There is no GitHub/GitLab OAuth registration or browser-consent flow in the current UI; it accepts manually entered personal access tokens. Connecting verifies a human provider identity, but does not prove that every repository or workflow is readable.
 
### Credentials and scopes
 
- **GitLab.com or custom GitLab:** enter a personal access token with only `read_api`. This scope can read more than the repositories CoS imports; CoS must acquire issue content only from repositories explicitly selected in Integracje. Do not use `api`, admin, impersonation, or write scopes. The current GitLab client verifies the `/user` identity but does not independently attest the token's exact scope; confirm it in the provider when creating it. OAuth-app registration is not required or implemented.
- **GitHub.com issue reads:** prefer a fine-grained PAT limited to the intended repositories with `Issues: Read-only` and `Metadata: Read-only`. CoS also accepts a classic PAT (`ghp_`) with `repo`, which can grant writes and reach repositories beyond those selected in CoS. CoS still makes read-only GitHub calls and imports only explicitly selected repositories. A successful connection verifies identity, not repository access. GitHub Enterprise Server is not supported.
- **Optional GitHub Projects status reads:** in **Ustawienia zaawansowane**, supply a PAT with exactly `read:project`, or enter the same classic PAT again if it has `repo` and either `read:project` or `project`. Both inputs must resolve to the same human GitHub identity. GitHub must still allow the selected Project and private issue data to be read; a matching identity alone does not establish that access.
 
GitHub organization token restrictions, approval and SSO still apply. Before importing company or client data, obtain permission to cache it locally. See the [issue plan](docs/plans/ISSUE_INTEGRATIONS_PLAN.md#3-provider-evidence-and-limits) for provider limitations.
 
### Configure the selected sources
 
1. In Integracje, use the separate **GitHub** or **GitLab** card and enter a supported token. GitLab needs only the instance address (default `https://gitlab.com`); API and web roots are derived automatically, including installation subpaths. Surrounding spaces and a single trailing slash are accepted; use HTTPS without credentials, query/fragment, unsafe path segments or explicit port `443`. GitHub endpoints are fixed to `github.com` / `api.github.com`. Open **Ustawienia zaawansowane** for GitLab private-network/CA settings or the optional GitHub Projects token. When reconnecting, use the same provider and instance and resupply the Projects field to preserve that access. Connecting alone does not select repositories or establish source readiness.
2. Discover repositories, then choose an owner or group and a repository. Discovery and browsing read selectable metadata without enabling issue imports; save the repository configuration to enable it. The overview groups repositories disabled for every connection in a collapsed section.
3. For every repository, choose an existing CoS project or create a new one. Project mapping is explicit; equal names do not merge projects. Connections observing one repository share its repository configuration.
4. Discover and select one authoritative workflow for the repository, then map each provider value by ID to a CoS task status. GitHub uses a GitHub Project V2 single-select field. GitLab offers board lists or the native work-item status path. If no workflow is configured, eligible issues may be cached but none is Daily-Brief-ready; unmapped or ambiguous values never become In progress.
5. Issue content is acquired only after repository selection. The intended cache includes every accessible unfinished issue in selected repositories that is unassigned or assigned to at least one explicitly connected human identity on that same provider instance. Assignment to that identity plus colleagues qualifies. GitHub pull requests and GitLab merge requests/incidents/other work-item types are excluded.
 
Only issues with an authoritative mapping to **In progress** enter the existing Daily Brief **Today** group. Issue Todo/Backlog, even when dated or overdue, stays out of all brief groups and the TaskNotes grouping rules are unchanged. The task metric counts distinct Today task IDs before project filtering and must stay partial/unknown when assignment or workflow coverage is indeterminate. The separate read-only Tasks workspace includes eligible cached issues; personal planning, task mutation, and AI behavior are not included.
 
Issue descriptions are intended to be stored as the current read-only cache without version history; comments, attachments, linked bodies/assets, source writes, and AI access are excluded. The brief remains metadata-only. Open a task detail from the UI to view the persisted description and validated HTTPS source navigation; `GET /api/tasks/{task_id}` reads SQLite and does not call the provider. `GET /api/daily-brief` likewise does not initiate synchronization.
 
### Readiness, freshness, and errors
 
`GET /api/integrations/issues` returns local connection, credential, repository-selection, workflow, and acquisition state; it does not perform provider discovery. Integracje separates connection/credential status from each selected repository's issue and workflow phases, last attempt/success times, stale state, retry-after, and safe error codes. A connected identity alone is not a ready task source.
 
The scheduler code polls issue repositories on a 240-second interval and the persisted issue/workflow freshness threshold is 300 seconds. This is not proof of the required source-change-to-open-browser visibility target: provider duration, actual quota headroom, and end-to-end timing remain unmeasured. Keep TaskNotes' separate 60-second freshness/visibility target; do not substitute one threshold for the other.
 
GitLab board membership now derives from the selected-project issue response and board/list predicates; an earlier implementation used an undocumented list-issues endpoint. The current correction is not independently verified and does not establish that board filters are authoritative or compatible across GitLab instances. Native status uses a work-item GraphQL query, but the intended host's GitLab version, tier, and read capability are unknown; public docs place native status on Premium/Ultimate from 18.2, generally available in 18.4. GitHub `read:project` cross-grant limitations and bounded provider-budget/error regressions also remain unverified. Do not describe either GitLab workflow mode or GitHub private Project access as live-supported without that evidence.

GitLab native-status queries use `<instance-base>/api/graphql`, preserving any installation subpath and custom port; REST reads and pagination remain under `<instance-base>/api/v4`. Rebuild/restart the backend after applying the routing fix, then retry workflow discovery. The Polish permission warning represents provider HTTP 403 or 404, not proof of an SSO problem: GitLab can conceal inaccessible private resources behind 404. Keep the token read-only (`read_api`); granting write access is not a remedy for a wrong endpoint.

GitLab issue acquisition uses the documented `created_at` ordering; `iid` is not an accepted project-issues sort field. Provider HTTP 400 now reports an invalid read request/API-compatibility error rather than a temporary outage. Existing cached errors and success timestamps are not rewritten: after rebuilding both backend and frontend, restarting and unlocking the intended installation, a successful read must establish fresh state. See the [scoped repair and subsequent restart evidence](docs/VERIFICATION.md#gitlab-issue-acquisition-http-400-diagnosis--2026-11-14) and remaining acceptance limits.
 
### Custom GitLab network and CA policy
 
Custom endpoints must use HTTPS, canonical same-authority base/API/web roots, and API v4 for REST. The configured network policy defaults to public addresses and exposes an explicit per-instance private-network setting; it is intended never to allow loopback, link-local, multicast, unspecified or reserved addresses. The transport disables inherited proxies, rejects redirects and different authorities, and retains certificate verification. However, its legacy DNS-pinning adapter hook is bypassed by the installed Requests 2.33.0 request path, so private-address/DNS-pinning enforcement is not established. This separate compatibility finding remains unresolved; do not claim custom-network policy acceptance until the transport correction and real-path checks are complete.
 
For a private/custom CA, install the approved CA bundle in an operator-controlled directory and add `compose.issue-ca.yaml` to the **existing installation's** Compose file list while retaining its project name, volume set, and all other source overrides. Set Compose's `ISSUE_CA_BUNDLE_HOST_PATH` to that directory. The override mounts it read-only at `/run/issue-ca` and sets `COS_ISSUE_CA_BUNDLE_DIRECTORY=/run/issue-ca`. In Integracje, enter the CA bundle's safe filename only; the file must be a direct regular file in that mounted directory. Never disable TLS verification or mount an unrelated host directory. Do not use the CA override command as a synthetic review recipe.
 
### Deselect, disconnect, backups, and key loss
 
Deselect/disconnect cleanup code is intended to be idempotent: deselecting a repository removes its local observation coverage, and only current-cache content no longer covered by another selected connection is intended to be purged. Disconnect disables the local connection and removes its encrypted local token through resumable/idempotent cleanup. Shared content remains covered; a cleanup failure remains visible rather than being reported as a successful disconnect. GitHub/GitLab tokens are not remotely revoked by CoS; revoke them at the provider if required. These paths are ASSEMBLED / UNVERIFIED.
 
Issue descriptions and issue configuration are stored in SQLite and therefore included in a private SQLite backup. Provider tokens live separately in the encrypted `cos_credentials` volume; the SQLite backup does not include them or the macOS Keychain key. After restoring a database to a new path with the backend stopped, restored issue sources must be reconnected/reselected and synchronized before being treated as current. Use the existing [manual backup/restore commands above](#tasknotes-read-only-sources); never overwrite a database. Cache purge does not delete old backups or guarantee forensic erasure of SQLite/WAL storage. Delete retained backups separately under the operator's retention policy. Run the backup/restore module in the backend service using that installation's existing Compose project and exact file list, including any generated TaskNotes override.
 
Key backup/recovery is not implemented. Losing the Keychain key does not make SQLite backups able to restore encrypted provider tokens. The existing confirmed `reset-key` flow is destructive to credentials protected by that key, requires all affected connections to be set up again, and does not revoke GitHub/GitLab PATs upstream; do not use it as a routine recovery command. See the [credential decision](docs/DECISIONS.md#2026-11-07-credential-storage-and-google-account-scope-accepted-implemented-coordinator-verification-pending) and issue [credential lifecycle contract](docs/plans/ISSUE_INTEGRATIONS_PLAN.md#6-credentials-network-boundaries-and-local-management).
 

## Task workspace day windows

The Tasks workspace supports an inclusive, date-only personal work window stored locally in CoS. It never changes source deadlines, source plans, task status, Calendar or Daily Brief. The table shows saved windows as solid bars and an unsaved today-to-deadline guide for in-progress tasks as dashed; overlaps are informational. Terminal retained TaskNotes tasks may clear an old window only. Cached stale tasks remain editable while visible; issue tasks must satisfy the shared source eligibility checks.

In **Daty zadań**, click **Zaplanuj** on an editable row and drag across its dates. The highlighted range includes both endpoints. Click a single date for a one-day plan. Releasing on a date saves the range and replaces any previous work window once the save succeeds. Press Escape to cancel before saving. Tap **Zaplanuj** or activate it with Enter or Space to open the date dialog, which also supports ranges outside the displayed four weeks. The board still offers the date dialog and plan removal.

Windows survive restart, incomplete sync and private backup/restore with retained task records. Physical cache deletion cascades to the window; restore does not bypass source reselect/reconnect gates. The planning session is `GET /api/tasks/planning-session`; `PUT` and `DELETE /api/tasks/{task_id}/work-window` require the task request marker, canonical Host and Origin, browser session cookie and CSRF token. Implementation is not independently accepted.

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
node --experimental-strip-types --test src/*.test.mjs
```

```sh
cd backend
python3 -m unittest discover -s tests
```

For isolated Compose validation or startup, use the unique disposable, source-free recipe in the [issue integration plan](docs/plans/ISSUE_INTEGRATIONS_PLAN.md#11-required-behavioral-and-runtime-matrix); do not use it for an existing configured installation.

See [architecture](docs/ARCHITECTURE.md), [decisions](docs/DECISIONS.md), [open questions](docs/OPEN_QUESTIONS.md), [the scaffold plan](docs/SCAFFOLD_PLAN.md), and [verification results and previews](docs/VERIFICATION.md). The current local `tasks` stack runs at http://127.0.0.1:18081; configure TaskNotes in [Ustawienia → Zadania](http://127.0.0.1:18081/task-settings). Refresh previously opened pages after the upgrade. Older review URLs in the verification history are historical; the temporary TaskNotes smoke stack has been removed. [HANDOFF.md](HANDOFF.md) retains the broader product context.

## Backend implementation roadmap

See the [concise project roadmap](docs/ROADMAP.md) for the next features in implementation order; detailed contracts and acceptance criteria remain in the plans below.

The implementation includes BRIEF-01/02, typed SQLite snapshots, local Google authorization, configurable read-only TaskNotes, and gated Google Calendar acquisition, selection/scheduler, local decisions and cached agenda/detail/settings API/UI. The uncommitted issue integration adds instance identity/coverage, separate encrypted credential contexts, explicit repository/project/workflow configuration, bounded provider reads, persisted details and issue-only brief projection. Private backup/restore must preserve both domains. Calendar gates default off pending operator storage/backup evidence and consent; issue live-source acceptance remains open. Gmail, generated briefings and full cross-domain BRIEF-04/05 remain incomplete. [Verification](docs/VERIFICATION.md) preserves historical evidence separately from post-rebase checks.

Start with [shared architecture and contracts](docs/plans/SHARED_CONTRACTS.md), which defines identity, configuration, SQLite/sync behavior, ownership, dependencies and unresolved gates.

| Plan | Scope |
| --- | --- |
| [Email](docs/plans/EMAIL_PLAN.md) | Canonical messages, Gmail read-only acquisition, relevance and Daily Brief integration |
| [Tasks](docs/plans/TASK_PLAN.md) | Approved TaskNotes MVP, source discovery, unified task extensions, read-only acquisition, task details, daily groups and verification |
| [TaskNotes defaults and multiple sources](docs/plans/TASKNOTES_MULTI_SOURCE_PLAN.md) | Assembled path-first setup, editable defaults, isolated integrations and host-side Docker folder registration; integrated verification pending |
| [Calendars](docs/plans/CALENDAR_PLAN.md) | Calendar/event models, Google acquisition, timeline/conflicts and later iCloud |
| [Daily Brief](docs/plans/DAILY_BRIEF_PLAN.md) | Implemented API/UI and shared storage foundation, then connected rollout and later analysis |
| [GitHub/GitLab issues](docs/plans/ISSUE_INTEGRATIONS_PLAN.md) | R01–R14 accepted requirements; three P1 fixes and scoped synthetic/build/runtime checks pass; one backend board-selector error and broader acceptance gates remain; [latest evidence](docs/VERIFICATION.md#approved-p1-fixes-verification) |

Selected roadmap: local single-user Docker with SQLite. TaskNotes is the first connected provider; its selected inbox, reference-only archive metadata, cache/details and brief projection have recorded evidence, with real iCloud/change timing and additional formats still open. The gated read-only Google Calendar slice is implemented without claimed live Calendar access. GitHub/GitLab's approved P1 fixes passed scoped checks before rebase; the board-selector discrepancy, actual grants/hosts/workflows, employer/client content permission and five-minute timing remain unaccepted. Only mapped In progress issues belong in Today; the read-only Tasks workspace includes eligible cached issue stages separately. Gmail, AI and the morning baseline remain deferred.
