# Chief of Staff

A read-only Daily Brief over typed SQLite snapshots, with a local Google account authorization manager. The Polish React UI consumes a FastAPI read API; normal mode starts without source data or connected accounts. Google OAuth credentials are encrypted outside SQLite, but Calendar acquisition, source selection, synchronization, Gmail authorization, generated briefings, and source mutations are not implemented. The explicitly labeled sample remains opt-in, and the selected theme is saved in browser local storage.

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

Open the canonical URL http://127.0.0.1:8080. The frontend and API bind to host loopback only; use this exact host for Integracje (the `localhost` alias is rejected by account-management routes). SQLite lives in the persistent `cos_data` volume at `/data/daily-brief.sqlite3` by default. Set `COS_SQLITE_PATH` only to another path under `/data` if it must persist. The user-selected application timezone is `Europe/Warsaw`, the default in Compose and local development; `COS_TIMEZONE` can override it with another valid IANA zone. An absent or empty environment value retains the default. Source-free responses still have unavailable metrics, but their date is the actual Warsaw local date.

```sh
curl http://localhost:8000/api/health
curl http://localhost:8080/api/health
curl http://localhost:8000/api/daily-brief
curl http://localhost:8080/api/daily-brief
docker compose logs
docker compose down
```

Health returns `{"status":"ok"}` for process reachability, independently of Daily Brief source availability. SQLite migrations run on startup; storage read failures return HTTP 503 rather than an empty successful response. The base Compose stack needs no OAuth client file or encryption key. Supported `COS_` settings are `COS_SQLITE_PATH`, `COS_TIMEZONE`, `COS_CREDENTIAL_DIRECTORY`, `COS_KEY_HANDOFF_PATH`, and `COS_PUBLIC_ORIGIN`; unknown `COS_` settings fail fast.

## Local Google account authorization

Open Integracje at the canonical loopback URL, for example <http://127.0.0.1:8080/integrations>. Authorization metadata and verified Google account identity may be stored in SQLite; refresh tokens are AES-GCM encrypted in the separate `cos_credentials` volume. Google access tokens remain in backend memory. OAuth consent is not a synchronized Calendar source: source selection, Calendar acquisition, event/mail ingestion, and scheduler remain unimplemented, and source availability stays `not_configured`.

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

The current implementation includes BRIEF-01 and BRIEF-02, the source-state/read-snapshot foundation from BRIEF-03, and the local Google authorization/credential-protection base. It does not implement Calendar source selection, acquisition, synchronization, a scheduler, Gmail authorization, or the connected BRIEF-04/05 capabilities. Google consent is account authorization only; it does not mark a Calendar source ready or populate metrics. [Verification](docs/VERIFICATION.md) separates observed checks from pending gates and live prerequisites.

Start with [shared architecture and contracts](docs/plans/SHARED_CONTRACTS.md), which defines identity, configuration, SQLite/sync behavior, ownership, dependencies and unresolved gates.

| Plan | Scope |
| --- | --- |
| [Email](docs/plans/EMAIL_PLAN.md) | Canonical messages, Gmail read-only acquisition, relevance and Daily Brief integration |
| [Tasks](docs/plans/TASK_PLAN.md) | Canonical tasks, TaskNotes access verification, daily grouping and later adapters |
| [Calendars](docs/plans/CALENDAR_PLAN.md) | Calendar/event models, Google acquisition, timeline/conflicts and later iCloud |
| [Daily Brief](docs/plans/DAILY_BRIEF_PLAN.md) | Implemented API/UI and shared storage foundation, then connected rollout and later analysis |

Selected roadmap: local single-user Docker with SQLite; Google account authorization is implemented only as a credential-security base, while Calendar acquisition and TaskNotes/Gmail access remain future milestones. TaskNotes access is undecided. AI is deferred from initial delivery; a morning change baseline requires a separate decision. Follow the shared milestone order rather than implementing four independent systems.
