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

## Integrated backend scaffold — 2026-11-07

Scope explicitly selected by the user: canonical email/task/calendar contracts, shared configuration and SQLite foundation, and a working Daily Brief API/UI. Four supervised Orca terminals ran `omp --model '@implementer'` with disjoint domain ownership and one integration owner. The coordinator inspected source boundaries, returned defects for correction, and performed the checks below after worker edits settled. This is not completion of live-provider milestones or full BRIEF-03/04/05.

| Check | Observed result |
| --- | --- |
| Backend behavior | `PYTHONPATH=backend .venv/bin/python -m unittest discover -s backend/tests -v`: 43 tests pass. Coverage includes canonical identity, strict date-only input, aware instants, DST/exclusive intervals, scope isolation, transactional rollback, typed persistence, pending/disabled/error states, and unknown metric semantics. |
| Frontend gates | `npm run typecheck` and `npm run build` pass locally; the Docker Node 22 production build also passes. Runtime JSON validation is exercised with an actual canonical-data response and rejects malformed input. |
| Compose and images | Configuration validates; both images build and both new review services become healthy. Existing `cos-scaffold` services on 18080/18000 were left untouched. |
| Source-free HTTP | Direct API on 19000 and nginx proxy on 19080 return health 200 and a real Daily Brief response with all sections, empty sources, null unknown metrics, disabled AI and no morning baseline. Unknown API paths return JSON 404. |
| Cross-domain persistence | A disposable database received constructed canonical task, calendar, event and email records through actual storage methods. A replayed task retained one stable identity; a fresh store read back typed dates, independent plans and source references. The behavioral suite additionally verified email recipient ordering through SQLite. Synthetic smoke records were not connected sources and were never inserted into the review database. |
| Canonical-data HTTP and frontend boundary | A separate real Uvicorn process read that disposable database. Its API preserved task facts/provenance, blank email subject and unknown metrics; events with differing offsets were ordered by actual UTC instants. The frontend's actual parser/presentation functions consumed the response, preserved deadline and plan badges, showed a Polish blank-subject fallback and kept tasks outside unapproved daily grouping. |
| Source isolation | Disabling the disposable task scope hid only its cached task; calendar/email data remained readable. A failed task refresh retained the cached record, partial/stale state and the original last-success timestamp. |
| Process and volume restart | Restarting the disposable API preserved task/event/email IDs and cached source state. Restarting the Docker backend preserved the same SQLite volume file/inode and schema version; the runtime user is non-root. The review database remained record-free. Container IANA timezone/DST support was also exercised. |
| Storage failure and recovery | An invalid canonical status in the disposable database produced a safe HTTP 503 while health stayed 200; repair restored reads. Separately, temporarily setting the new empty review database to an unsupported schema version produced a real proxied 503. The browser showed a product-read error while API health remained available, without sample fallback or a false unconfigured-source claim. Restoring its original schema version and using read retry recovered. |
| UI and interaction | Actual browser inspected at 1440 × 1100 and 390 × 844 in light/dark themes. All seven sections remain; no horizontal overflow was observed. Dark preference survived reload. Sample project filtering uses stable IDs, native disclosures toggle with Enter, and returning from a filtered sample resets the project and removes all sample rows/counts. |
| Architecture | AST import inspection confirms domain modules import no FastAPI, database, provider or Daily Brief layers. Actual source directories are `domain`, `persistence`, `daily_brief`, and `api`; no placeholder provider/sync directories or fixture-backed adapters were added. Polish presentation labels remain in the copy module. |
| Observability | Container and disposable API startup/request logs were inspected. Expected fault-injection requests show 503 without private payload/traceback output; normal reads/health return 200. No uncaught browser errors were observed during the completed UI scenarios. |

The first integrated gate run exposed a frontend type-guard error, a missing test import, an incorrect timezone fixture, and a source-availability defect. Those were corrected before the successful gate run; no test was weakened to accept the faulty pending/partial behavior.

Current isolated review:

```sh
FRONTEND_PORT=19080 BACKEND_PORT=19000 docker compose -p cos-backend-scaffold up -d --build --wait
```

UI: <http://127.0.0.1:19080/>. API: <http://127.0.0.1:19000/api/daily-brief>. Stop only this review instance with `docker compose -p cos-backend-scaffold down`; omit volume deletion to retain its database.

The older preview images above document earlier UI iterations, not this verification run. Current light/dark desktop/narrow screenshots were inspected during execution. Temporary canonical-data processes and artifacts are removed after verification.

Remaining scope: no TaskNotes/Gmail/Google/iCloud/Reminders/Jira adapter, OAuth/credentials, acquisition, scheduler, approved classification/grouping/conflict policies, backup/retention workflow, morning baseline or AI generation. Existing plan gates remain authoritative. The original handoff is preserved; no commit, merge, reset or push was performed.

## Warsaw timezone and calendar review fixes — 2026-11-07

Scope: user-confirmed Europe/Warsaw default plus the three reviewed correctness fixes: query-aware calendar coverage, visible event status, and faithful all-day span display. Two supervised Orca terminals ran `omp --model '@smol'` with disjoint backend/frontend ownership; the coordinator integrated and verified the result. The optional email-recipient query optimization was not included.

| Check | Observed result |
| --- | --- |
| Backend gate | `cd backend && ../.venv/bin/python -m unittest discover -s tests -v`: 49 tests pass. New cases cover missing/yesterday/full/partial/mixed/stale/error coverage and exact Warsaw 23/25-hour local-day boundaries, with a controlled clock. |
| Initial regression correction | The first run exposed a test-fixture isolation error: the March DST scope remained selected during the October subcase. Both dates now update the same selected scope; no readiness assertion was weakened. |
| Frontend gate | `npm run typecheck` and `npm run build` pass. The Compose Node 22 production image also builds successfully. |
| Presentation boundaries | A throwaway esbuild/Node harness exercised the actual parser and presentation code. Canceled, tentative, unknown and confirmed events retain distinct Polish labels; timed events display Warsaw time. Single-day, multi-day, leap-day, year-boundary and DST-weekend spans retain the correct inclusive display end under both Europe/Warsaw and America/Los_Angeles process timezones. |
| Actual coverage HTTP | A disposable SQLite database and real Uvicorn API returned pending/null counts for yesterday-only or missing coverage, partial/null counts for a half-day snapshot, ready/zero for complete empty coverage, and partial/stale for failed refresh with cached coverage. Calendar coverage also constrains alert availability and exact zero counts. |
| Actual UI | The built frontend consumed that disposable API through a temporary same-origin proxy, without sample mode or intercepted responses. Its six constructed canonical events showed all four statuses and single-/multi-day spans. Light/dark screenshots were inspected at 1440 × 1100 and 390 × 844; no horizontal overflow or browser console errors were observed. |
| Rebuilt review instance | Compose configuration validates. `FRONTEND_PORT=19080 BACKEND_PORT=19000 docker compose -p cos-backend-scaffold up -d --build --wait` rebuilt both services and reported them healthy. Direct and proxied Daily Brief HTTP 200 responses contain Europe/Warsaw and the actual local date, empty sources and null unknown metrics; health remains 200 and unknown API routes return JSON 404. |
| Isolation and logs | Synthetic events existed only in the disposable smoke database, never in the persistent review database. The rebuilt normal UI has seven sections and no synthetic rows. Disposable and container startup/request logs and browser console output were inspected; normal startup/reads succeeded without uncaught errors. |

The review remains at <http://127.0.0.1:19080/>. Temporary verification servers, scripts and databases were removed after inspection; the older cos-scaffold instance and persistent volumes were left intact. No provider acquisition, new dependencies, source mutations, commit or push was added.

## Credential protection and Google authorization base — 2026-11-07

Scope: reusable AES-GCM credential-file protection, explicit macOS Keychain key delivery, Google Desktop OAuth/OIDC account authorization, local Integracje UI/API, and opt-in Compose client configuration. These features do not acquire or persist Calendar/mail content, select a Calendar, create a Calendar `SourceState`, populate Daily Brief metrics, or implement Gmail, synchronization, scheduling, writes or AI.

| Check | Observed result |
| --- | --- |
| Backend suite | Final post-review run: 88 unittest tests passed under the patched dependency set. The coordinator restored two accidentally removed imports and corrected a lifecycle test fixture to use the permitted persistence transition; production validation was not weakened. |
| Frontend | Final `npm run typecheck` and `npm run build` passed after the focused UI corrections. The production Docker frontend build also passed. |
| Compose and images | Base Compose and the optional Google override configurations validated. The final patched images for isolated project `cos-security-review` built successfully and both services became healthy on ports 19100 (backend) and 19180 (frontend). Older review stacks were left untouched. |
| Dependency audit | The prior manifest had 41 advisory entries across six packages. The applied seven-pin replacement set resolves all 28 pins including Python 3.11; `pip-audit` against the actual manifest reports no known vulnerabilities, and `pip check` reports no broken requirements. The rebuilt backend installs these pins. This is not a guarantee against unknown vulnerabilities. |
| Direct and proxied HTTP | Health and source-free Daily Brief both returned HTTP 200. Integrations status returned HTTP 200 with the vault locked, no client configured, and no accounts. |
| Host/origin/CSRF and response headers | Hostile Host returned 421; cross-origin and wrong-CSRF mutations returned 403. The rebuilt management status endpoint rejects simple GET requests without `X-CoS-Request: integrations` with 403 and no session cookie; the actual frontend supplies the required header. No-store and Referrer-Policy no-referrer headers were observed. |
| macOS Keychain and handoff | The native Swift helper compiles and its usage path exits 2. A separate isolated fixture harness created, read, and deleted only its disposable Keychain item, then streamed the key through the real non-root handoff command. Runtime checks observed UID 1000, 0700 directories and consumed/unlinked 0600 handoff files. After the focused corrections, repeated same-key unlocks were idempotent and consumed both files; a different staged key made credentials unavailable without replacing the key. Health and Daily Brief remained available. The actual empty-vault guard accepted an empty directory and rejected a hidden staged file; the fixture was removed. Stop-before-reset ordering was independently reviewed, not exercised against the real CoS Keychain item. |
| Credential-volume restart | A scratch encrypted credential on the actual `cos_credentials` volume survived backend restart and was then removed. No real account token was used. |
| Optional Compose client secret | The optional file-secret mount was exercised with a disposable OAuth client JSON; the backend observed owner `1000:1000` and mode `600`. |
| OAuth transaction | A real authorization request returned a Google authorization URL with PKCE and the canonical callback. A denial callback was accepted once and its replay rejected; no account was created. The real OAuthlib stack also passed offline token-response smoke checks for normal and email-alias scopes with only HTTPS transport stubbed. |
| OIDC verification | The final suite includes local RSA signing and the real `google-auth` verifier with only Google certificate HTTPS transport stubbed: valid signature/audience is accepted; wrong signature, audience, issuer, expiration, nonce and `email_verified` are rejected. Permanent tests do not require live Google certificate requests. |
| Logs | Both service logs were inspected; callback code/state canaries were absent. |
| Browser UI | Integracje was inspected in light/dark desktop and 390px narrow layouts. Keyboard dark-theme toggle retained focus and persisted through localStorage; narrow `width` and `scrollWidth` were both 390. The rebuilt UI fetched the protected status endpoint successfully and recovered from a controlled backend restart through its keyboard-accessible retry controls. Final browser console inspection was empty. |
| Live Google lifecycle | Not verified: no user-owned OAuth Desktop client file or human consent was available. Do not treat this as live Google consent, token exchange, refresh, revocation, or a connected Calendar source. |
| Independent review | The requested Orca `@verifier` reviewed the complete specification and reproduced defects with isolated stores/provider doubles. After corrections, its targeted re-review found no remaining implementation blockers. Accepted limits include bounded single-user serialization, deliberate invalidation of unbound connection attempts on disconnect, persistent historical unconfirmed-revocation notices and manual remediation rather than unsafe project-wide auto-revocation after a failed reconnect. |
| Cleanup and remaining gates | The review stack is restored to its base/no-client configuration with no connected accounts. Disposable OAuth client, Keychain and credential fixtures were removed. Provider-content retention/deletion and SQLite backup/restore remain unresolved and block Calendar/Gmail ingestion. Key backup/recovery is separately deferred. |

Implementation and local verification are complete; live Google acceptance is not. A user-owned Desktop OAuth client file and human consent are still required to verify Google's redirect acceptance, real token exchange, refresh and revocation. No Calendar source is connected and no remote CI, live provider synchronization or production Keychain reset is claimed.

## Native OAuth form Origin correction — 2026-11-12

The first personal setup exposed `origin_rejected` on the native Google authorization form. An isolated Chromium form probe showed that `Referrer-Policy: no-referrer` produces `Origin: null`, while `same-origin` preserves the exact origin. nginx now applies `same-origin` to UI pages and explicitly retains `no-referrer` on both API locations, including the callback. Backend Origin, Host, CSRF, state and PKCE validation were not relaxed.

| Check | Observed result |
| --- | --- |
| Gates | Frontend typecheck/build passed; 89 backend tests passed in a network-disabled disposable container without production volumes or credentials. Google-enabled Compose configuration and deployed `nginx -t` passed. |
| Deployment | Only the frontend was rebuilt/recreated in `cos-security-review`. The backend remained unlocked with the user-owned Desktop client configured and zero connected accounts. |
| Actual native form | Chromium clicked the real enabled Connect button. The request sent `Origin: http://127.0.0.1:19180` and received HTTP 303 toward `accounts.google.com`, with S256 PKCE and the canonical callback. Outbound Google navigation was deliberately aborted before contacting Google. |
| Effective response policies | The UI returned `same-origin`; management status and callback responses returned only `no-referrer` policy values. An invalid-state callback redirected to a clean result URL without its code/state canaries. |
| Fail-closed behavior | Missing, `null`, and hostile origins still returned HTTP 403 `origin_rejected`; canonical Origin with invalid CSRF returned HTTP 403 `csrf_rejected`. |
| UI | Light desktop and dark 390px layouts were inspected visually. Narrow viewport and scroll widths were both 390; Connect stayed enabled and browser error inspection was empty. |
| Logs | Actual authorization POST logged HTTP 303; deliberate Origin/CSRF rejection probes logged HTTP 403. No traceback or callback code/state canaries appeared in the inspected service logs. |

This verifies authorization initiation, not Google's acceptance or the live credential lifecycle. Human consent, token exchange, refresh and revocation remain unverified; Calendar acquisition remains out of scope. Native-browser form submission must remain part of header-change verification: API tests with explicit Origin headers alone miss this failure.
