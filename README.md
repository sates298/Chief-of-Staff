# Chief of Staff

A read-only Daily Brief over typed SQLite snapshots, combining the opt-in TaskNotes reader and gated Google Calendar acquisition, explicit per-calendar selection, local rules and a compact agenda. The selected Brain TaskNotes inbox has verified mappings, persisted details and read-only acquisition. Calendar content access still requires operator-verified storage/backup and human consent. Google credentials stay encrypted outside SQLite; Gmail acquisition, generated briefings and all source mutations remain unimplemented. The Polish UI keeps sample mode opt-in and saves the selected theme locally.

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

Health returns `{"status":"ok"}` for process reachability, independently of source availability. SQLite migrations run on startup; storage read failures return HTTP 503, not an empty success. The base stack needs no OAuth client or encryption key. Supported settings are `COS_SQLITE_PATH`, `COS_TIMEZONE`, `COS_CREDENTIAL_DIRECTORY`, `COS_KEY_HANDOFF_PATH`, `COS_PUBLIC_ORIGIN`, `COS_TASKNOTES_RUNTIME`, `COS_TASKNOTES_MOUNTED_HOST_PATH`, `COS_TASKNOTES_MOUNTED_ARCHIVE_HOST_PATH`, `COS_CALENDAR_DATA_ENABLED`, and `COS_CALENDAR_BACKUP_READY`; unknown `COS_` settings fail fast. Calendar flags default false; backup readiness is an operator attestation, not an audit.

## Local Google account authorization

Open Integracje at <http://127.0.0.1:8080/integrations>. Verified Google identity and authorization metadata may be stored in SQLite; refresh tokens are encrypted in `cos_credentials`, and access tokens stay in memory. Calendar acquisition requires both Calendar flags and explicit calendar selection after authorization. OAuth alone never establishes a ready source. Bounded scheduled reads populate SQLite; agenda/detail GETs read the cache only. TaskNotes uses its separate opt-in reader and refresh service.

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

`init-key` never replaces an existing Keychain item; when the item is absent, it creates one only after a fixed non-root Compose command confirms that the running backend's private credential directory is empty. Any credential or staged file, or an inspection failure, refuses initialization and requires the confirmed reset flow. `unlock` reads only the named item and streams it over stdin to a 0600 handoff file in the backend's 0700 tmpfs. Every published handoff is consumed and unlinked: re-delivering the same cached key is idempotent, while a different key makes the backend unavailable until process restart. The backend caches the key only in memory until restart. After every backend/container restart, explicitly run `swift scripts/cos-security.swift unlock` again. The tmpfs and in-memory copy are cleared by restart. Starting the base stack without the Google override or key continues to serve health and source-free Daily Brief.

Use <http://127.0.0.1:8080/integrations>, not `localhost`, so browser origin, API host checks, and the fixed callback `http://127.0.0.1:8080/api/integrations/google/callback` agree. The desktop OAuth request asks only for `openid`, `email`, `https://www.googleapis.com/auth/calendar.calendarlist.readonly`, and `https://www.googleapis.com/auth/calendar.events.readonly`; no Gmail, profile, or write scopes. Human consent and a user-owned client configuration are required for live validation. A failure after consent may leave a Google permission; CoS warns and does not automatically revoke it because revocation is account-wide for the project and can interrupt other working CoS access. Disconnect removes local credentials even when the vault is locked or the credential is unreadable, and attempts bounded Google revocation only when the token is readable. Unconfirmed revocation leaves a persistent notice and the official Google access-management link.

UI pages use `Referrer-Policy: same-origin`; API responses, including the OAuth callback, keep `no-referrer`. A global `no-referrer` policy on UI pages makes native authorization forms send `Origin: null`, which the backend correctly rejects. Do not relax Origin or CSRF checks to work around that browser behavior.

Browser smoke check: open the canonical Integracje URL and click **Połącz konto Google**; the native form must receive HTTP 303 toward `accounts.google.com`, not `origin_rejected`. Synthetic API requests with a manually supplied Origin do not cover this behavior. Do not copy the full authorization URL into logs or reports.

Stopping Compose with `docker compose down` preserves `cos_data` and `cos_credentials` by default; do not add `-v` unless deliberately deleting them. Key recovery/backup is deferred. The explicit confirmed reset command is `swift scripts/cos-security.swift reset-key`; it must stop the backend successfully before changing Keychain and then starts the backend locked. If the backend cannot be stopped, the Keychain item remains unchanged. Reset does not revoke old Google grants; every affected account must reconnect, and old grants must be manually revoked at <https://myaccount.google.com/permissions>. The confirmation phrase is `RESET COS CREDENTIAL VAULT AND RECONNECT`.

For host-helper smoke checks, use a disposable Compose project/credential volume and a separate Keychain fixture item; never test `init-key` or `reset-key` against the production CoS item. Exercise empty and non-empty/staged vault inspection, unavailable-backend refusal, stop failure with the fixture key unchanged, and a successful isolated reset that starts locked. Backend unit tests use temporary directories only and do not mutate Keychain.

## TaskNotes read-only source

TaskNotes configuration and read-only task details are implemented. The local Brain inbox is connected and live-verified with TaskNotes 4.11.1: 19 tasks, tag-based recognition, filename titles, explicit status/priority mappings, and referenced archive status frontmatter only. This verifies the current downloaded source, not all future formats or iCloud failure modes. The base Compose stack has no source mounts; fresh setups must explicitly select and authorize their directories:

```sh
export TASKNOTES_HOST_PATH="/absolute/path/to/the/selected-task-directory"
docker compose -f compose.yaml -f compose.tasknotes.yaml config -q
docker compose -f compose.yaml -f compose.tasknotes.yaml up --build -d
```

In <http://127.0.0.1:8080/integrations>, set `Task root` to the same absolute host path, choose a stable `Source key`, and enter the installed version, archive/excluded relative paths, vault name and source-relative prefix. The UI mapping example uses the supplied verified TaskNotes 4.11.1 property/status/priority facts; `due`/`scheduled` remain unmapped until their date representation is configured explicitly. Leave the source disabled until the selected directory, mappings and non-root read access are verified. Compose bind-mounts only this selected directory read-only at `/source`, with `create_host_path: false`; it does not mount the whole vault or Obsidian configuration.

An optional, separately approved dependency-metadata exception can resolve specific references to archived blockers. Set `dependency_archive_root` to the absolute host directory and `dependency_archive_prefix` to its vault-relative prefix together in Integracje. Host runtime reads only the configured directory; Docker additionally requires a matching `TASKNOTES_ARCHIVE_HOST_PATH` and the dedicated override:

```sh
export TASKNOTES_ARCHIVE_HOST_PATH="/absolute/path/to/the/authorized-archive-directory"
docker compose -f compose.yaml -f compose.tasknotes.yaml -f compose.tasknotes-archive.yaml config -q
docker compose -f compose.yaml -f compose.tasknotes.yaml -f compose.tasknotes-archive.yaml up --build -d
```

The override binds only that directory read-only at `/archive`, with `create_host_path: false`; `COS_TASKNOTES_MOUNTED_ARCHIVE_HOST_PATH` carries the selected host path into the backend for exact-match validation. The base and task-only stacks do not mount the archive. Resolution reads bounded frontmatter only from a referenced file under the configured prefix, or the exact basename of an unresolved unqualified wikilink; the configured TaskNotes tag/property task marker must also be present in that frontmatter before status is trusted. If recognition requires reading a body, the scan fails incomplete instead. It never indexes the archive, reads archived bodies, imports archived tasks/projects, or follows symlinks/traversal outside the root. Missing, ambiguous, unknown, unreadable or changing targets make the scan incomplete and preserve the selected inbox cache/checkpoint. Archive-path configuration changes do not change the selected inbox scope or authorize removal.

The reader retains the complete task body separately from metadata and returns it only from `GET /api/tasks/{task_id}`. `GET /api/daily-brief` remains body-free. Complete same-scope scans reconcile archived/deleted files; failed or incomplete scans preserve cached tasks and bodies. A changed root/selection hides the previous scope without deleting it; reselecting that scope restores its cached view. Mapping/version/source-link/archive metadata edits keep the selection scope. Backups can retain removed bodies until the user deletes those backups.

Recurrence, duplicate task filenames, multiple project references, unsupported or out-of-scope dependencies, symlinks, unreadable/changing files, and undownloaded iCloud placeholders make a scan incomplete rather than authorizing removal; a configured archive dependency is resolved only by the bounded frontmatter-only rule above. Unknown or unsupported mappings do not establish a complete snapshot. Non-root read-only access, current source mappings, persistence, restart and actual UI are verified for the selected Brain inbox. Real eviction, blocked iCloud reads, changed-file visibility timing and additional deadline/recurrence formats remain unverified.

Manual SQLite backup and restore use the stdlib backup API and private files. Create the backup directory once as the backend user, then back up the database:

```sh
docker compose -f compose.yaml -f compose.tasknotes.yaml exec -T backend mkdir -m 700 /data/backups
docker compose -f compose.yaml -f compose.tasknotes.yaml exec -T backend python -m app.persistence.backup backup --database /data/daily-brief.sqlite3 --directory /data/backups
```

Restore only with the backend stopped, into a new file (existing databases are never overwritten), and then point `COS_SQLITE_PATH` at that restored file before starting the stack:

```sh
docker compose -f compose.yaml -f compose.tasknotes.yaml stop backend
docker compose -f compose.yaml -f compose.tasknotes.yaml run --rm --no-deps backend python -m app.persistence.backup restore --backup /data/backups/CHOOSE-A-BACKUP-FILE.sqlite3 --database /data/daily-brief-restored.sqlite3 --confirm --backend-stopped
export COS_SQLITE_PATH=/data/daily-brief-restored.sqlite3
docker compose -f compose.yaml -f compose.tasknotes.yaml up -d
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
| [Calendars](docs/plans/CALENDAR_PLAN.md) | Calendar/event models, Google acquisition, timeline/conflicts and later iCloud |
| [Daily Brief](docs/plans/DAILY_BRIEF_PLAN.md) | Implemented API/UI and shared storage foundation, then connected rollout and later analysis |

Selected roadmap: local single-user Docker with SQLite. TaskNotes is the first connected provider; its current Brain inbox, reference-only archive dependency metadata, cache, details and Daily Brief projection have been exercised. A gated read-only Google Calendar slice is also implemented, without live Calendar access. Real iCloud failure/change timing and additional TaskNotes formats remain open. Gmail, AI and the morning baseline remain deferred.
