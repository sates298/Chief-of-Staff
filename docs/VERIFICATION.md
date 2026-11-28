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

## Configurable TaskNotes integration — 2026-11-09

The user authorized a configurable reader before installed-source discovery, with source paths entered in Integracje rather than chat. Unknown or unsupported source data must fail visibly and preserve the cache. This changes the adapter-coding gate, not live Brain acceptance. The user also limited independent verification to two passes.

Implementation used supervised Orca `@implementer`; independent `@verifier` completed both passes. The first pass found body truncation, descriptor leaks, configuration-scope/cache problems, completed-task resurrection, iCloud-placeholder deletion risk, incomplete diagnostics and UI-state issues. The final pass exercised the corrected reader, persistence, security and backup behavior. No third independent review is planned.

| Exercised check | Observed result |
| --- | --- |
| Backend gate | Final independent pass: `PYTHONPATH=backend /tmp/vfy-venv/bin/python -m unittest discover -s backend/tests -v`, 103 tests passed. Earlier scanner import and fixture errors were corrected; the earlier failed run is not counted as a pass. |
| Frontend gates | Local `npm run typecheck` and `npm run build` passed after correcting an undefined status variable. The Node 22 Docker production build passed. |
| Reader regressions | Independent synthetic checks preserved exact property-mode bodies through 300 KB, showed no descriptor growth across repeated scans, and read 400 files/40 directories under a 128-descriptor limit. Completed status survives a blocked flag. Invalid YAML, duplicate names, symlinks, unsupported recurrence and unresolved external dependencies produce incomplete results. |
| Configuration and scope | Paths and explicit mappings were entered and saved through the actual Polish UI. A mismatched host path reported `mount_mismatch`, not an empty successful source. Unsaved settings survived a status refresh. Independent checks preserved stale cached tasks/checkpoints after failed same-scope remapping and prevented deletion across changed selections. |
| Docker and HTTP | All base/Google/TaskNotes/combined Compose configurations validated with required variables. The isolated stack became healthy on backend 19201/frontend 19281; both health routes returned 200. Runtime UID/GID is 1000; inspected `/source` bind metadata has `RW=false`. |
| Persisted projection | Nine synthetic non-archived tasks were cached, including Done. The normal-mode API returned Today 3, optional 3, upcoming 1 and task metric 3; +8-day and Done tasks were absent from groups. Brief JSON contained no descriptions. Details returned the exact body, project, source-relative path, encoded Obsidian URL and no-store/CSP headers. Source hashes were unchanged after acquisition. |
| Automatic visible refresh | An edit to a synthetic source task appeared in its already-open dialog within a measured upper bound of 24 seconds, preserving its ID and selection. This is not a measurement of iCloud delivery or the real Brain source. |
| Incomplete read and archival | A synthetic `.icloud` placeholder produced partial/stale state, preserved the prior success checkpoint and retained cached tasks/full details. After recovery and synthetic archival, the removed detail returned 404, its open dialog cleared the body, and the metric decreased to 2. SQLite contained 8 tasks/7 bodies after one additional task was intentionally made description-free. |
| Actual UI | Dashboard/detail screenshots were inspected at 1440×1100 and 390×844 in both themes; settings were inspected in desktop light/narrow dark. No horizontal overflow or console errors were observed. Keyboard activation/Escape and focus return worked; empty-description and removed-task states were displayed. Projectless filtering changed Today rows without changing the overview total. Sample details made no task-detail API request and did not display acquired synthetic rows. |
| Migration, security and backup | Independent checks preserved Google rows/foreign keys through v2→v3 migration; rejected hostile Host/origin/missing-CSRF requests; kept bodies out of brief JSON; created 0600 backups in 0700 directories; rejected public backup directories, unconfirmed restore and overwrites; and restored task bodies with stale/pending source state. The backup CLI was exercised. |
| Logs | Isolated backend startup completed normally. Inspected startup logs contained no task bodies, filenames or source payloads; browser console inspection was empty. |
| Final post-pass smoke | Final frontend typecheck/build and both production images passed. After the final rebuild, normal task rows displayed `Backlog`/`Do zrobienia` correctly; configuration PUT returned 200 through the final handler; a container replacement preserved acquired task IDs and a ready snapshot. These are coordinator checks, not a third independent pass. |
| Primary local upgrade | Rebuilt existing project `tasks` on backend 18001/frontend 18081, retaining its volumes. Both health routes returned 200. The database migrated from schema 2 to 3; account/grant rows matched the pre-upgrade backup, foreign keys/integrity passed, and zero synthetic tasks were present. TaskNotes remained unconfigured in Docker mode. The actual Integracje form and placeholder mapping guide appeared after refreshing cached browser assets. |

### Final-pass cutoff and remaining acceptance

- Corrections made after the second verifier pass are not independently reverified. Parent smoke/build evidence is separate from an independent pass.
- The compact-row status defect was corrected in the shared presentation path and passed the parent's final normal-mode UI smoke. The related sample-detail localization change was not independently re-reviewed.
- Final documentation and placeholder-only mapping guidance were delivered. PUT status inspection and scheduled source-access inspection were moved off the event loop; the parent exercised the final PUT and mounted-source runtime, but did not simulate indefinitely blocked filesystem calls.
- Live Brain access, installed TaskNotes settings and filename uniqueness remain unverified. No denied iCloud scan was repeated and no private vault/configuration was searched.
- Real macOS dataless-file behavior, a filesystem read blocked inside iCloud, shutdown during such a blocked read, host-side Obsidian navigation and the real-source one-minute target remain unexercised. Docker access was proved only for the synthetic task-only source.
- Recurrence parents, multiple projects, duplicate filenames, symlinks and dependencies outside the selected task scope (including archived blockers) are visible compatibility blockers, not silently supported inputs. Resolve any such actual-source cases before claiming complete Brain coverage.
- Deselected-scope bodies remain cached until that same selection is restored and completely reconciled. Backups can retain removed data until the user deletes them.

A private pre-upgrade snapshot of the primary local SQLite database was created through the stdlib backup API at `/data/backups/pre-tasknotes-20261109T203348164041Z.sqlite3`; integrity and foreign-key checks passed. It does not back up encrypted credential files or Keychain.

Delivered local UI: <http://127.0.0.1:18081/integrations>. Refresh the browser after the upgrade if it still displays cached assets. No source was auto-connected. The isolated `cos-tasknotes-review` stack, its synthetic volumes, task directory and throwaway verifier scripts/environment were removed; primary application/credential volumes and the private pre-upgrade backup were retained. No commit, merge, push, real-source write or Keychain change was performed.

## Live Brain inbox connection — 2026-11-09

The user supplied the inbox/archive locations, authorized read-only TaskNotes manifest/settings inspection, then separately authorized frontmatter-only lookup of referenced archived dependency notes. Only allowlisted settings were exposed; no credential values, project bodies or unrelated archive-note content were recorded. Host paths are stored in the Git-ignored 0600 `.env` and persisted Integracje settings, not this document.

The installed plugin is TaskNotes 4.11.1. Discovery confirmed tag recognition, filename titles, source property keys, custom workflow/completion values, explicit unset priority, four dependencies and the archive-move configuration. The archive is outside the selected inbox, so it is not an inbox exclusion. Its separate read-only mount is used only for the approved reference-metadata exception.

| Exercised check | Observed result |
| --- | --- |
| Gates and fixes | Frontend typecheck/build and production images passed. Final non-root container backend suite: 119 tests passed, no skips. The new container-path regression failed before correction and passed afterward: scheduled reads must use `/source`, not the saved Mac host path; archive lookup uses its separately validated mount. |
| Mounts and privacy | Backend UID 1000; both source and archive filesystems report read-only. A live read probe normalized the whole inbox with no diagnostics in 0.014 seconds. Instrumented archive reads reached exactly two referenced frontmatter boundaries and performed no subsequent body read. No archive indexing/entity import occurred. |
| Canonical inventory | 19 inbox tasks persisted: 14 Backlog (including two explicitly blocked), two Todo, two In progress and one Done. The configured `none` priority remained null with its raw source value retained. All persisted own descriptions matched the corresponding inbox files exactly; the archived dependency notes were not cached as tasks or bodies. |
| API and actual UI | TaskNotes readiness and task availability are `ready`, with no error code and a real success checkpoint. Daily Brief contains Today 2, optional 2, upcoming 0, pending-rules 0 and task metric 2. Brief JSON is body-free. Actual desktop light dashboard, narrow dark persisted detail and Integracje settings were inspected; settings/mappings remained saved and the source showed “Odczyt działa”. No overflow or final fresh-page console errors were observed. |
| Source integrity | Content fingerprints of all 19 inbox files matched before/after acquisition and again after restart. No source mutation, permission widening, project-body read or archive-body read was performed. |
| Restart and backup | Restart through the persisted local Compose settings returned both services healthy; the source remained ready, visible IDs/counts survived and all 19 own-body comparisons still passed. Private snapshots were created before live import and afterward with the shipped SQLite backup CLI. The post-import snapshot is `/data/backups/chief-of-staff-20261109T222248.047309Z-29466c4d.sqlite3`. |
| Deployment cache correction | A previously cached HTML entrypoint referenced a removed script and caused a blank page during rollout. HTML now returns `Cache-Control: no-cache, must-revalidate`; missing `/assets/` files return 404 rather than SPA HTML. Reloaded/fresh live pages rendered correctly. |
| Logs | The corrected scheduler completed live acquisition and a clean shutdown/startup without unexpected errors or private payload output. |

The new archive/mapping support and coordinator corrections were exercised with tests and live smoke, not an additional independent verifier pass; the user's two-pass review limit was preserved.

Remaining unverified: editing/renaming/archiving a real note and measuring its already-open-dashboard update, real iCloud eviction/permission loss or indefinitely blocked reads, actual host-side Obsidian URI launch, and additional deadline/recurrence/multi-project formats absent from the current inbox. The source was not modified to manufacture these scenarios; synthetic failure/privacy cases remain covered by tests. Current local readability is proved, not a guarantee of future iCloud hydration or cloud-delivery timing.

The local stack remains connected at <http://127.0.0.1:18081/>. Ordinary `docker compose up -d` retains the privately configured task and archive-metadata overrides. The base configuration remains source-free for fresh installs. No commit, merge, push, Keychain change or source-system mutation was performed.

## TaskNotes reconciliation and source-link safeguards — 2026-11-10

The pending fixes encode Obsidian source-link query values using percent escapes (including `%20` for spaces) and validate the selected/enabled TaskNotes scope inside the same SQLite write transaction as reconciliation. Successful, pending and failed acquisition writes use that guard, so an older scan cannot reactivate a deselected scope.

Verification before commit:

- The current checkout passed all 120 backend tests in the non-root Linux runtime, with no skips, using a read-only checkout mount. The native macOS run also completed: 120 tests run, one platform-dependent skip.
- Frontend typecheck and production build passed; the locally configured Compose stack validated.
- A disposable source -> scheduled acquisition -> SQLite -> Daily Brief/detail smoke exercised the current checkout. Source URLs preserved spaces and literal `+` characters under URI percent decoding. A scan committed after selection changed was rejected, the old scope stayed disabled, and the synthetic source content fingerprint stayed unchanged.
- The existing running app returned healthy API output and ready task data: task metric 2, no pending-rule records. These checks did not redeploy the pending code; the disposable smoke and Linux suite above exercised the exact checkout being committed. The inspected ten-minute backend log window contained no entries.

No real task, saved integration setting, credential or Keychain item was modified. Actual host-side Obsidian URI launch remains unverified; query construction and consumer-side percent decoding were exercised instead.

## Project-first task metadata — 2026-11-10

Task-row project names now use distinct tinted highlights. Priority badges are replaced by line-height dots with Polish hover/focus labels. The metadata-only API supplies active project IDs from the full selected cached task snapshot; hidden Backlog and later deadlines reserve colors, while Done/Canceled-only and empty projects release them. Unknown states conservatively reserve colors without becoming actionable.

| Exercised check | Observed result |
| --- | --- |
| Backend gates | 121 tests passed in the non-root Linux runtime with a read-only checkout mount; native macOS ran 121 with one platform-dependent skip. The first coordinator command used the wrong package root and failed imports; the corrected documented backend-directory command passed. |
| Frontend gates | Typecheck, production build and both Node color-allocation regressions passed. Regressions cover retaining active slots, reusing a released slot, and unique overflow hues across 128 allocations. |
| Deployment | Configured Compose validated. Updated backend/frontend production images built and both services became healthy on the existing local stack; volumes and source configuration were preserved. |
| Live HTTP | Direct API health and proxied health/brief returned 200. The real brief returned six unique known active project IDs despite only three projects having displayed tasks: three hidden projects retained reservations. |
| Actual UI | Chromium screenshots were inspected at 1440px desktop and 390px narrow widths in light/dark themes. Narrow viewport and document widths were both 390. Project labels wrapped without overflow. The priority dot measured 18.84375px against an 18.85px title line height. Real hover and Shift+Tab focus both displayed the priority name. |
| Browser lifecycle | A browser-only response fixture proved that releasing one hidden project reuses its slot for a new project without recoloring the other active projects. Low/high dots rendered; unset priority had no dot. A successful all-inactive response cleared all reservations. Real fetch and the original assignments were restored afterward; no fixture tasks were persisted. |
| Retention and isolation | Project filtering, theme switching and reload retained assignments. A deliberately nondefault saved slot survived a cold normal-mode load, proving initial loading does not prune saved colors. Sample mode stored three separate project assignments while preserving all six live assignments. |
| Logs and browser errors | Inspected startup/request logs showed normal service startup and successful product reads. Some requests were canceled (nginx 499) while verification tabs reloaded/closed. Final embedded-browser console and narrow Chromium error output were empty. |

Supervised smaller-model workers implemented the read model, regression, parser and allocator changes. The frontend worker stalled in an edit preview; its exact coordinator-created terminal was closed with `ptyKilled: true` before the coordinator completed UI integration. No independent review pass is claimed.

Browser tooling encountered detached-session errors during later Chromium emulation/lifecycle attempts. Fresh fixed-width tabs supplied the visual checks; the embedded browser supplied the completed lifecycle checks. No real task, source file, integration setting, credential or Keychain item was modified. The running application remains at <http://127.0.0.1:18081/>.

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

### Merge integration with develop

The existing `develop` entrypoint location independently set `no-referrer`; integration changed that override to `same-origin` while retaining `Cache-Control: no-cache, must-revalidate`. Both branches' additive verification histories were preserved.

Merged-code checks passed: 121 backend tests in a network-disabled container with read-only code/test mounts and no production volumes, frontend typecheck/build, both existing project-color regressions, Docker frontend build and configured Compose validation. An isolated nginx container returned `same-origin` plus the existing cache policy for `/index.html` and `/integrations`, and `no-referrer` for API health. A native browser form in the real served entrypoint emitted the exact local Origin; its POST was aborted before the backend. Startup/request logs showed successful startup and HTTP 200 reads. Existing user stacks, source settings, credentials and Keychain were not changed by these merge checks.

## Calendar MVP implementation — pending independent verification

The read-only Google Calendar vertical slice was implemented in the Calendar worktree: canonical/provider contracts, Google discovery/acquisition, per-calendar settings and atomic synchronization, local rules/decisions, Daily Brief agenda/detail/settings API and UI, retention, and adapted private SQLite backup/restore. Focused behavioral regression tests were authored. This section is an implementation handoff only: no tests, build, lint, typecheck, Compose validation, runtime/API/UI checks, or live provider exercise were run during implementation; the independent verifier owns those checks.

Live acquisition remains intentionally disabled by default (`COS_CALENDAR_DATA_ENABLED=false`, `COS_CALENDAR_BACKUP_READY=false`). Before any provider-content read/persistence, an operator must verify private local SQLite/volume storage and a private backup/restore destination; the second setting is only an operator attestation. A user-owned OAuth client and human consent are required, and Workspace calendars need employer/admin permission. No accounts, real calendars, source freshness, event content, backups or connected briefings are claimed.

## Calendar correction pass — implementation handoff; independent verification pending

The authorized correction pass repairs the JSX nesting and source-free Daily Brief import, adds the shared occurrence/series relationship resolver, permits independent multiple-Busy-block inference, requires relationship scope in mutation requests, and adds behavioral API, agenda, persistence, restore, and adapter regressions. Calendar policy documentation now records occurrence-before-series-before-rule precedence, same-scope vetoes, original-occurrence matching, manual-link deduplication, and multiple-block behavior.

No tests, typecheck, build, lint, Compose validation, runtime/API/UI checks, or smoke harness were run in this pass. The previous independent failure report remains unchanged; all checks for this correction pass are pending the independent Terra verifier. Before named backend/typecheck/build gates, prepare a disposable compatible Python virtual environment and frontend `node_modules`; the corrected synthetic smoke harness is `/var/folders/9_/pms30qn55kj4j1q4k5m2218h0000gn/T/cos-calendar-corrections-76djths0/calendar-smoke.py` and uses `AgendaData.event_count`. No live data, credentials, or source-system mutations are authorized or claimed.

## Four authorized blocker corrections — implementation handoff; independent verification pending

This follow-up narrows the attendance helper to the shared participation field, reads the SQLite integrity result through its scalar value, validates source-account UUID4/UUID5 separately from strict canonical UUID5 IDs, and refreshes both captured calendar generations after changing selections. The healthy backup/restore regression and stale-generation rejection guard remain unchanged; a behavioral restore regression rejects a private SQLite backup with an incompatible schema before creating its target.

The previous independent FAIL report remains historical evidence until the separate Terra verification. No tests, build, typecheck, lint, Compose validation, runtime/API/UI checks, or smoke harness were run for this correction pass; verification is pending, and these notes do not claim passing checks.

## Independent four-blocker verification — 2026-11-12

**PASS for the four approved repairs and the exercised local gates. Live-provider acceptance remains gated.** Terra 6.1 Codex performed one dependency-prepared, read-only verification pass after the implementer froze changes. No repair loop followed.

| Check | Observed result |
| --- | --- |
| Backend suite | Prepared disposable virtual environment; `python -m unittest discover -s tests -v`: 132 tests, zero failures and zero errors. |
| Frontend gates | `npm run typecheck` and `npm run build` pass. The production Docker Node 22 frontend build also passes. |
| Compose | Configuration validates; isolated project `cos-four-30272` builds and both services become healthy. Its services and disposable volumes were removed afterward; unrelated instances were not changed. |
| Source-free HTTP | Actual nginx-proxied health and Daily Brief return HTTP 200. Sources/projects remain empty, the timeline is unconfigured, and `metrics.events` is null/unconfigured rather than a fabricated count. Startup/request logs showed no exceptions. |
| Attendance typing | The minimal participation-field helper accepts both agenda display items and raw detail items. Accepted attendance renders in the actual synthetic agenda and detail dialog; no cast or fake display conversion is needed. |
| Backup/restore | Real private backup and restore of a seeded disposable SQLite database pass with the actual `sqlite3.Row` destination. Restored file mode is 0600; expired content is absent, current events and the relationship remain, and coverage is pending/stale with `restore_refresh_required`. The incompatible-schema rejection regression also passes without creating a destination. |
| UUID4 account workflow | The actual settings parser accepts a synthetic UUID4 account in account/catalog/selection fields. Malformed account IDs reject; canonical entity IDs remain UUID5-strict. Actual browser series-reservation save returns HTTP 200, SQLite stores series scope, and reload/reopen preserves the manual link. No UUID5 account was substituted for this proof. |
| Generation and agenda regressions | Source-isolation/restart and stale-generation clear/disable/re-enable tests pass. The synthetic service harness passes one lecture/two reservations, occurrence veto/reset, and full block-span checks; the suite also passes one block/two overlapping meetings with their genuine conflict retained. |
| Retention and local API security | Disposable persistence removes expired content while retaining an ongoing event and negative decision. Real HTTP checks reject hostile Host/Origin, invalid CSRF/session, and missing/invalid scope or target without changing the saved decision. |
| Browser | Actual desktop-light and narrow light/dark surfaces were inspected. The synthetic modal renders safe literal description text, linked calendar/block details, and no horizontal dialog overflow at 390px. Escape closes it and restores focus to the event button. |

Evidence is from local source-free operation and explicitly synthetic disposable fixtures, not connected Google or iCloud data. The verifier changed no repository code, tests, documentation, manifests, locks, configuration or expected outputs. Dependency/build caches were ignored artifacts; verifier-created services and browser tabs were cleaned up. The coordinator appended this evidence summary only.

Not claimed: live Google authorization/acquisition, actual iCloud family access, employer permission, production volume or backup-destination protection, off-host backup protection, remote CI, desktop-dark visual inspection, a complete keyboard tab cycle, or independent incomplete-pagination/checkpoint integration proof beyond the exercised suite cases. Live content and backup gates remain disabled by default and require the existing operator/human prerequisites.

## Calendar worktree rebase onto develop — 2026-11-12

The branch advanced to local `develop` (`8620fa6`); the uncommitted Calendar implementation was restored and reconciled with TaskNotes. Both feature paths remain, including task priorities/project-color reservations, Calendar agenda/settings, both schedulers and private backup/restore. Develop migrations 1–3 remain the upgrade baseline; Calendar schema changes are appended in migration 4. The original pre-rebase tracked/untracked work is retained in stash `d4462ab0ca30261804e2f041281e250fccfbb3bc`.

- Backend: all 164 tests passed in the non-root Linux image with networking disabled. Native Python 3.13 ran 164 with one platform-dependent skip. The initial merge exposed tuple-versus-`sqlite3.Row` integrity comparison and a missing Daily Brief request header in the TaskNotes privacy test; both were corrected before the passing runs.
- Frontend: typecheck, production build and both project-color regressions passed. Both production images built; explicit base Compose configuration validated, and the isolated stack became healthy.
- Migration/backup smoke: a disposable database created with the actual `develop` SQLite store upgraded from v3 to v4 without losing its task body or Google account. A real synthetic TaskNotes directory read and Calendar persistence shared the upgraded database; private backup/restore retained both domains.
- HTTP: production direct/proxied health and source-free Daily Brief returned 200 with no fabricated sources or counts. The separate synthetic runtime returned task priority/project reservations, cached Calendar agenda/reservation links and both private detail endpoints. Missing request headers returned 403 and a hostile backend Host returned 421. Default-off Calendar acquisition reported partial/stale Calendar data while the active TaskNotes source remained ready.
- Browser: actual source-free production and combined synthetic surfaces rendered. Sample mode was inspected at desktop/narrow widths in light/dark themes; combined persisted task/event dialogs, Calendar settings and TaskNotes integration status were exercised. Narrow document/viewport widths matched at 390px, Escape closed both dialogs, and final combined browser error output was empty.
- Startup/request logs showed normal startup and expected responses, without exceptions or source bodies. Earlier throwaway-smoke assumptions about default-off gates, a stale migration-only fixture source and Vite Host filtering were corrected in the disposable harness, not application behavior.

These are coordinator integration checks, not another independent provider-acceptance pass. No live Google/iCloud data, real TaskNotes source, saved production settings, credentials or Keychain items were accessed or changed; remote CI and live Calendar acceptance are not claimed.

## TaskNotes multi-source independent verification — 2026-11-13

**Failed; not approved for deployment.** The full backend gate ran 168 tests in 15.479 seconds: four failures and five errors, including unimportable CLI tests and missing `AuthorizationFailure` in Google error handlers. Frontend typecheck and the production Compose build failed at `frontend/src/tasknotes.tsx:197` (TS2322); both project-color tests passed. Base, generated-override, and Google-plus-generated-override Compose configurations validated.

An isolated synthetic Docker project exercised two read-only task mounts and an optional archive as UID 1000, minimal source setup, two-source dashboard/detail, revision conflicts, mapping reset, a private backup/restore and subsequent resynchronization. An already-open development-server dashboard showed a new synthetic B task within 14 seconds while malformed A retained stale cached data. This is not evidence of real iCloud behavior or a passing production build.

The actual registration helper's unchanged add/apply replaced its mounted manifest and skipped recreation, after which source reads failed; restore incorrectly claimed success without restoring access. A separate real multiprocessing pipe probe showed that a partial payload blocks the event loop beyond its configured timeout. Legacy Compose-file migration, partial mapping updates, legacy integration IDs and qualified project reference disambiguation have additional defects. The isolated stack and synthetic fixtures were retained for the single corrective pass; no personal source, credential, Keychain or production-like stack was accessed.

The detailed prioritized findings, reproduction, gate outputs, preserved context and unverified acceptance cases are in the local report `/tmp/cos-tasknotes-vision-report.md`. Archive-boundary, actual blocked-filesystem cancellation/reaping, complete legacy data parity, full keyboard/theme/layout coverage and additional deployment recovery cases remain unverified; neither process health nor configuration validation proves source readiness.

## TaskNotes multi-source correction pass — 2026-11-13

**Owner correction evidence only; the initial @vision FAIL above is historical and unchanged.** One corrective pass fixed the ten reported findings and a further health-gate gap found while validating LKG recovery. No second independent verification was run, and this section is not production approval.

### Final gates

- Isolated backend suite: `docker run --rm --network none --read-only --tmpfs /tmp:rw,nosuid,size=256m -e PYTHONDONTWRITEBYTECODE=1 --mount "type=bind,src=$PWD/backend,dst=/app,readonly" --mount "type=bind,src=$PWD/scripts,dst=/scripts,readonly" -w /app cos-vision-verify-backend python -m unittest discover -s tests` — **185 passed**, runner 4.856s, wall 5.43s. Focused `test_tasknotes_source_cli.py` — **10 passed**, runner 0.004s, wall 0.27s. The full run emitted non-failing SQLite `ResourceWarning`s in `backend/tests/test_calendar_persistence.py:211`.
- From `frontend/`: `npm run typecheck` passed (0.91s); `npm run build` passed (1.31s); `node --test src/project-colors.test.mjs` passed **2/2** (0.18s). Production frontend image build passed (3.50s); synthetic frontend recreation took 0.42s and served `index-CtvsjJRt.js` without a Vite client.
- `docker compose config -q` passed for base, base+Google, base+generated TaskNotes override, and base+Google+generated TaskNotes override (0.17s, 0.05s, 0.06s, 0.06s). Google variants were configuration-only; no Google deployment or credentials were used.
- `swift scripts/cos-security.swift validate-compose-context` passed for the selected context (0.40s); invalid synthetic configuration failed closed before service or Keychain action. No separate lint/formatter result is claimed.

### Focused synthetic runtime evidence

Only project `cos-vision-verify` was used: base `compose.yaml`, generated `/tmp/cos-vision-synthetic/Registry/tasknotes-source.compose.json`, ports 21800/21880, selected DB `COS_SQLITE_PATH=/data/vision-restored.sqlite3`. Roots were `/private/tmp/cos-vision-synthetic/Tasks A` (intentional invalid UTF-8), `Tasks B`, `Tasks Ω`, and optional `Archive`; registry and recovery backups remain under `/tmp/cos-vision-synthetic/Registry`. No personal `tasks-*` stack, database, source, credential, Keychain, Calendar, or Google account was accessed.

- Actual helper add/list accepted paths with spaces and Unicode. Healthy unchanged `apply` returned “TaskNotes mounts and active manifest are unchanged; backend is healthy; recreation skipped” in 0.59s and preserved the backend container ID. Explicit `restore` against a matching LKG forced backend recreation (7.64s); after deliberate synthetic manifest corruption, restore again recreated the backend (7.71s), `cmp` verified byte-identical restoration, Docker health was `healthy`, and inspect showed the expected read-only manifest/folder mounts.
- Direct and proxied health returned HTTP 200. Collection/defaults/per-ID GETs returned 200; sources were A enabled/partial (`invalid_task_encoding`), B enabled/ready, and Ω enabled/ready; defaults reported `tasknotes-v1` and `date_or_datetime`. A live partial mapping PATCH with `deadline_property:null` preserved other fields (200), stale revision returned 409, reset returned 200 with mappings equal to defaults, duplicate root returned 409, and Daily Brief returned 200 without task body content.
- Real partial-frame IPC probe printed `timeout honored` in 0.49s. After final recovery, SQLite reported `schema=6`, `integrity=ok`, `fk_errors=0`, three TaskNotes sources, and zero Google authorizations. Backend startup logs were clean; frontend logged successful health/API calls. One 499 was a verification-tab-canceled status request; later checks succeeded.
- The production static UI at `http://127.0.0.1:21880/integrations` was exercised: path-only Unicode source creation, Advanced reset, dirty label retained through status polling, A disable/re-enable without changing B/Ω readiness, source-specific read-only detail, filter retention, Escape close and focus return. Light/dark at 1440px and 390px were checked; narrow document width remained 390px. Persisted reset was verified via API.
- Browser caveats: an earlier wait for the transient Polish save-success banner timed out, although API GET confirmed the label and reset mappings persisted. A later extra tab detached before interaction and made no state change. The banner wait is not counted as passing proof. The mounted synthetic runtime could not exercise the UI’s host-mount-required state.

The corrected behaviors include content-aware manifest activation and actual LKG recovery; nonblocking framed IPC and bounded child lifecycle; legacy Compose filtering/import; validated TypeScript mappings; safe Google error handling; scoped qualified-vs-relative project identity and optional archive lookup; top-level partial mapping semantics; exact legacy migration identity and populated-data preservation; executable CLI test loading and behavioral assertions; and safe Compose/security instructions. An additional bug was found and fixed: healthy no-op now waits for backend health, and explicit restore always recreates the backend before verifying mounted manifest/folder access. New helper tests cover unhealthy no-op refusal and forced restore with matching mounts.

TN-MULTI-01 through TN-MULTI-05 implementation behavior and exercised coverage, exact changed-file inventory, retained synthetic context, and limitations are recorded in `/tmp/cos-tasknotes-smol-correction-report.md`. Live Google override recreation/credential unlock, real iCloud or Calendar access, new real vaults, and mount-required UI state remain intentionally untested. The synthetic `cos-vision-verify` stack, volumes, registry, and recovery backups remain available; only the temporary invalid Compose fixture was removed.

### Focused supervisor confirmation

After the corrective handoff, the supervisor used the rebuilt production UI on the same synthetic stack to create a fourth source with only an unregistered synthetic folder path. The source stayed unavailable (`mount_mismatch`, rather than ready), displayed the host-access explanation and the exact quoted `scripts/tasknotes-source add` command, and exposed no restart action. The rendered dark-theme guidance was visually inspected. The supervisor then disabled only this smoke source; its card changed to `Odczyt wyłączony`, while the registered sources were left unchanged. This closes the previously unexercised registration-guidance surface; it is a focused corrective confirmation, not another independent review. No host registration command or personal-source access was performed.

## GitHub/GitLab issue evidence and ISSUE-01 stage — 2026-11-10

ISSUE-00 public documentation review verified API contracts only. GitHub REST `node_id` is the GraphQL global `id`; issue responses expose open/closed state, the assignees array, raw body and a `pull_request` discriminator. GitHub ProjectV2 REST/GraphQL reads are documented for both user and organization owners with ID-based fields/options and pagination. Fine-grained PAT documentation excludes user-owned Projects; the Projects guide documents `read:project` reads via classic PAT or GitHub App installation tokens, but this does not prove a suitably narrow grant can cover user Projects and selected private issues together.

GitLab REST distinguishes instance-wide IDs from project-local IIDs, returns all assignees, and documents private-project `404` as a possible access-denial response. Board lists may be label-backed and scoped; they are not automatically exclusive workflow status. Native status is documented for Premium/Ultimate, introduced in 18.2 and generally available in 18.4. OAuth `read_api` is read-only but broad across API-visible groups/projects; GitLab also documents `read_api` for personal access tokens, whose reach includes all groups/projects available to that user and package/container registry access. Group/project tokens have narrower resource reach but may not establish the connected human identity. `read_user` is a documented read-only profile scope including `/user`; `read_repository` is not issue API access, and `api` is read/write. Provider quotas depend on authentication, instance, identity sharing and current limits; this repository has no selected-source size or rate budget measurement.

Public documentation cannot establish the intended hosts, installed GitLab version/tier, human principals, repository/workflow compatibility, employer/client permission to cache content, actual grants or five-minute feasibility. No credentials, account access, private repository discovery or actual issue content was inspected. Approved design only: GitLab `read_api` with strict CoS selection, and GitHub `read:project`-only if needed for user-owned Projects; never classic `repo`, GitLab `api`, admin, impersonation or write scopes. These approvals do not prove host-specific queries, token identity, cross-grant private issue access or actual authorization.

ISSUE-01 corrections remain assembled for final independent verification; this is not provider integration acceptance. Schema version 6 appended `issue_connection_repositories.attempt_generation`; schema version 7 appends `issue_repositories.commit_generation`, without rewriting v1-v6 DDL. Existing selection `generation` remains separate from attempt ordering and preserved observation/state coverage; repository commit generation is only an accepted-write race barrier, not eligibility coverage or a successful-source checkpoint. The v5 migration's nullable `issue_repository_states.connection_generation` stays `NULL` for pre-v5 rows, which remain stale/incomplete until an actual reconciliation writes the observed generation. Fresh databases apply v1-v7; v3 databases apply v4-v7; v4 databases apply v5-v7; v5 databases apply v6-v7; v6 databases apply v7. Existing migration/rollback fixtures retain Google/TaskNotes IDs, grants, foreign keys, bodies and source-derived issue identities.

The assembled reader code defines issue visibility through explicit selected observation coverage, projects status only from the repository's single mapped workflow, applies 300-second issue/workflow freshness while preserving TaskNotes' 60-second policy, and returns all detail states under `source_states` with safe repository/issue/assignment provenance. Issue Todo/Backlog remains cached but outside every Daily Brief group; unknown workflow/assignment coverage cannot produce an exact metric. ISSUE-01 added no provider acquisition or authorization flow, live account connection or source integration; that is its stage boundary, not a claim that documented auth-flow implementation requires live grants/probes. These issue paths remain unverified until the verifier retry; no Tasks view/list API, calendar/email acquisition, AI path or source mutation was added.

The instance IDs/endpoints and account identities in fixtures are synthetic. `verified_at` remains a local persistence precondition, not live host/account verification. GitHub user-owned Projects may use `read:project`-only if needed, while private issue reads remain separately restricted until cross-grant human identity and status mapping are proven; an organization GitHub App is still a candidate pending API/owner/SSO proof. GitLab `read_api` breadth is approved with strict repository allowlisting: CoS must acquire/persist issue content only from explicitly selected repositories, even though the credential can read other API resources. Guided OAuth setup or documented personal-token entry is acceptable where policy permits; OAuth-app registration is not mandatory and no extra scope is assumed. No actual grant, host/query compatibility, employer/client permission, source coverage or quota was verified; these approvals are design only.

The prior @vision integrated gate failed: backend unittest discovery reported 40 errors; the missing `connection_generation` column broke issue fixtures/selection and source-free HTTP returned health 200 but Daily Brief 503; frontend typecheck/build reported TS7053 at `frontend/src/main.tsx:1022`; `test_backup.py` failed before migration/rollback assertions because its v3 fixture inserted v4-only `instance_id` columns. @vision independently verified only synthetic v3-to-v4 preservation of Google/TaskNotes identities, grant and bodies plus rollback; issue reconciliation remained UNVERIFIED because fixture setup failed. This correction worker did not rerun tests, builds, lint, formatters, Compose or runtime.
The final @vision pass should use the pinned Python 3.11 backend command (`python3 -m unittest discover -s tests -v` from `backend/`) and frontend commands (`npm run typecheck && npm run build` from `frontend/`), then the isolated base Compose/API/UI path below. Cover v3-to-v7 rollback/success and populated v4-to-v7 stale-then-reconcile; unknown assignee hiding with retained last-known provenance/body, indeterminate metrics and same-ID known recovery; active/Todo last-good visibility immediately after cursor capture and after an empty permission-denied batch, preserving issue/workflow success checkpoints while marking stale/partial; distinct attempt, selection and repository commit generations; old same- and cross-connection result rejection after newer accepted commits; stale cursors after selection/remapping/disconnect without losing a healthy alternative; terminal-A-plus-failed-B, multi-observer/all-assignee eligibility, unknown metrics, and independent workflow 59/60/299/300-second boundaries. Preserve source-free HTTP health/brief/detail/purge-404 and prior light/dark/narrow dialog, keyboard/focus, sample-isolation and privacy coverage; actual grants, hosts, private cross-grant, content permission and quotas remain deferred.

The latest @vision retry used pinned Python 3.11 and reported 135 backend tests, 2 errors and 1 skip; frontend typecheck/build passed, and the explicit isolated production Compose HTTP smoke passed health, brief, detail and purged-detail 404. Browser verification was interrupted, so light/dark detail dialogs, keyboard behavior and sample isolation remain unverified. The remaining findings were the backup query selecting task_bodies.id instead of its task_id primary key; a hard-coded noncanonical ID in the populated v4 fixture; existing repository configuration updates accepting a missing expected revision; and read_snapshot hydrating all cached issue metadata before filtering. This correction pass updates those root causes; it did not rerun tests, builds, lint, formatters or runtime.
The latest @vision retry used Python 3.11 and reported 138 backend tests with 1 unknown-assignment failure and 1 skip; frontend typecheck/build passed. Source-free production Compose/API/detail/purge-404 and persisted light-desktop detail dialog/Escape focus return, dark narrow layout, sample isolation, console and log privacy checks passed. Captured mapping/identity/disconnect generations, terminal-A-plus-failed-B, all-assignee/unknown metrics and workflow 59/60/299/300-second boundaries remain unverified; this correction pass did not rerun tests, builds, lint, formatters or runtime.


The assembled reader leaves `_read_tasks` as the complete canonical task reader and uses SQL-bounded `_read_brief_issue_tasks` for selected open, current-mapped In Progress issues with known eligible assignment; it does not join `task_bodies` or hydrate excluded Todo/Backlog rows. `get_issue_reconciliation_cursor` advances only the new `attempt_generation`; `issue_connection_repositories.generation` remains selection policy, and `issue_repositories.commit_generation` advances only when an accepted reconciliation transaction commits. The reconciler compares attempt, commit and all policy generations before writes; cursor capture and failed/partial batches do not advance source-success checkpoints or invalidate last-good observation coverage. An empty failed/incomplete read retains last-good observations while coverage/detail becomes stale or partial. Explicit unknown assignees set `issue_facts.assignees_known=0`, retain last-known assignee rows and body with provenance marked unknown, exclude the task from the brief and make eligibility coverage indeterminate; a known eligible observation restores the same canonical task identity. `configure_issue_repository` still requires a matching revision for updates inside `BEGIN IMMEDIATE`; any future repository-configuration API must map conflicts to HTTP 409 and remains unimplemented.


Compose may otherwise load private local overrides. Do not read `.env` or run implicit Compose; use only `compose.yaml`, `--env-file /dev/null`, a unique disposable project, confirmed nonconflicting `BACKEND_PORT`/`FRONTEND_PORT` and matching `COS_PUBLIC_ORIGIN`, with new project volumes only and no host DB, credential, task or archive mounts. Replace the sample ports below with two ports confirmed unused before runtime:

```sh
export VERIFY_PROJECT="cos-issue-01-verify-$(date +%s)-$$"
export BACKEND_PORT=18081 FRONTEND_PORT=18082
export COS_PUBLIC_ORIGIN="http://127.0.0.1:${FRONTEND_PORT}"
docker compose --env-file /dev/null -f compose.yaml -p "$VERIFY_PROJECT" config -q
docker compose --env-file /dev/null -f compose.yaml -p "$VERIFY_PROJECT" up --build -d
```
 
## GitHub/GitLab implementation status — 2026-11-11
 
This is a documentation/source-inspection addendum, not a verification result. The current worktree contains ISSUE-00–06 setup, encrypted credential lifecycle, provider readers, repository/workflow/project configuration, synchronization, persistence, detail, and issue-only Daily Brief code as ASSEMBLED / UNVERIFIED. The current SQLite source declares schema version 10 via `SCHEMA_VERSION = len(_MIGRATIONS)`; earlier v1–v7 history above remains an accurate prior checkpoint, not the current schema. No migration, test, build, lint, formatter, Compose, runtime, provider, or browser check was run during this documentation pass.
 
No GitHub/GitLab credential, account, host, repository, private issue, employer/client content, or actual quota was inspected. No live authorization, source coverage, or provider compatibility is claimed. Existing accepted requirements R01–R14 remain unchanged; their code-level and stage-level status is in the [issue plan](plans/ISSUE_INTEGRATIONS_PLAN.md#current-worktree-implementation-status--2026-11-11).
 
Known still-unverified provider facts:
 
- A prior GitLab board-membership implementation called an undocumented list-issues endpoint. The current source has changed to derive membership from the selected-project issue rows plus board/list predicates; that correction is assembled but not independently verified. The intended GitLab instance's board scope/filter semantics are still unknown.
- GitLab native status uses the WorkItem status GraphQL path, but the intended installation version, tier, schema, and read permission are unknown. Public docs describe native status as Premium/Ultimate, introduced in 18.2 and generally available in 18.4; this does not establish the user's host.
- GitHub's separate `read:project` credential is checked for the same human identity, but private issue/Project cross-grant applicability, user-owned Project reach, owner/SSO/app approval, and status mapping are not proven.
- The bounded issue provider budget/error behavior and boundary regressions remain in the final review scope; no budget, quota, size, or five-minute end-to-end timing is measured. The code's 240-second poll and 300-second issue/workflow freshness threshold do not change TaskNotes' 60-second target.
 
The user revised execution policy to remove intermediate verifier acceptance/fix loops. Exactly one final independent `@vision` pass will report failures without automatic repairs. All earlier failed reports above remain intact; corrective source changes are not considered verified by their presence. The coordinator will append the actual final `@vision` results later. This entry does not fabricate that result.
 
The current issue plan contains one strictly isolated source-free synthetic startup/API recipe using `docker compose --env-file /dev/null -f compose.yaml -p <unique-disposable-project>`, newly created project volumes, confirmed unused loopback ports, matching `COS_PUBLIC_ORIGIN`, and no source/secret/host-database mounts. Do not use it to start or replace a real configured installation.

## Final issue integration verification

All implementation authors handed off before the single final independent `@vision` pass, task `task_50a023a09366`, dispatch `ctx_aca6473cf39b`. This record supersedes earlier pending/assembled status, not historical evidence. The verifier changed no source, tests, or repository documentation. The coordinator appended this report after the pass; no product repair or verification rerun followed.

**Verdict: FAILED. The issue integrations are not delivered or safe to accept.** Both provider readers fail on nonempty issue results, the production frontend cannot build, and the backend suite is red. No real account, credential, Keychain, private source, provider probe, or source mutation was accessed.

### Failed checks and user-visible consequences

1. **Both provider readers crash.** `backend/app/integrations/issues/github.py:154-197` and `backend/app/integrations/issues/gitlab.py:200-244` call `dataclasses.replace` on `IssueFact`, which is a Pydantic `StrictModel` (`backend/app/domain/issues.py:294`), not a dataclass. Synthetic external-transport tests observe `TypeError: replace() should be called on dataclass instances` on normal nonempty issue/workflow results and partial/missing-workflow paths. `IssueIntegrationService._sync_target` (`service.py:730-747`) catches this as `provider_unavailable`: issues do not reach cache/brief. Complete provider-client-to-UI acceptance is blocked; no fake provider was substituted.
2. **Production frontend fails to compile.** Optional `unknown` values used as JSX conditions at `frontend/src/integrations.tsx:1669-1670` cause TS2322 (`unknown` is not assignable to `ReactNode`). Local typecheck, local production build, and Docker production build exit 1. The delivered candidate cannot build/start the production stack.
3. **22 issue persistence tests error in setup.** `backend/tests/test_issues.py:78` uses `Project` without importing it. The resulting `NameError` prevents their identity, assignment, terminal, generation, failure, and freshness assertions from running; those tests do not prove acceptance.
4. **GitLab board discovery test/contract discrepancy.** `backend/tests/test_gitlab_provider_contract.py:265` expects workflow key `('project:42', 'project:7')`, absent from the result, causing `KeyError`. The correct public selector/consumer contract is unresolved; a failed test alone does not establish that its expected selector is correct.

### Stage outcome

| Stage | Final status | Evidence / limit |
| --- | --- | --- |
| ISSUE-00 | BLOCKED | Public API evidence and approved scope design only; real hosts, grants, content permission, SSO, compatibility, and scale absent. |
| ISSUE-01 | FAILED / PARTIALLY VERIFIED | Limited independent storage/unknown-assignment/failed-read smoke passes; 22 issue tests error before assertions and the full migration/race matrix is unproved. |
| ISSUE-02 | UNVERIFIED | Empty status and limited management guards pass; synthetic secure token connection, credential lifecycle, revision409, network/redirect/cleanup, and reconnect are not exercised end to end. |
| ISSUE-03 | FAILED | Nonempty GitLab reader results crash; board selector discrepancy; native tier/schema and real-host compatibility separately blocked. |
| ISSUE-04 | FAILED | Nonempty GitHub REST/Project and missing/failed-workflow paths crash; private issue/Project cross-grant and owner/SSO evidence separately blocked. |
| ISSUE-05 | FAILED / UNVERIFIED | Provider acquisition fails; full mixed-account race, scheduler/quota/failure, and measured end-to-end timing unproved. |
| ISSUE-06 | FAILED / PARTIALLY VERIFIED | Production build fails; narrow isolated backup/restore passes, not complete operational or existing-source acceptance. |

### R01–R14 outcome

| Requirement | Final status | Evidence / missing criterion |
| --- | --- | --- |
| R01 | FAILED / BLOCKED | Two synthetic GitLab accounts share an instance; provider acquisition fails; intended live hosts and grants unverified. |
| R02 | UNVERIFIED | Explicit storage selection exists; discovery/selection/provider content filtering not exercised end to end. |
| R03 | FAILED / UNVERIFIED | Nonempty issue reads fail; complete assignee and selected-scope acquisition unproved. |
| R04 | PARTIALLY VERIFIED | Two observers of one normalized fact yield one task/body and two states; cross-host equality/concurrency/real credentials unproved. |
| R05 | PARTIALLY VERIFIED | Unknown/failed-read projection smoke passes; mapped provider acquisition fails and full TaskNotes coexistence is not runtime-proved. |
| R06 | FAILED | Missing-workflow provider paths crash rather than preserve issue-only facts. |
| R07 | UNVERIFIED | Terminal/reopen/failed-observer test cases blocked in setup. |
| R08 | PARTIALLY VERIFIED | Synthetic body persists once and remains detail-only in limited storage smoke; complete client/API/UI/privacy path unproved. |
| R09 | PARTIALLY VERIFIED | Unknown assignee hides actionable issue with retained detail; failed read preserves stale/partial active cache; full deletion/reassignment/history matrix unproved. |
| R10 | PARTIALLY VERIFIED | One observer deselected preserves detail; final deselection removes body/detail; credential cleanup/crash/shared-project behavior unproved. |
| R11 | UNVERIFIED | Synthetic explicit project mapping persists; API concurrency/revision409 and UI mapping flow unproved. |
| R12 | BLOCKED | Provider reads fail; no real source sizes, quotas, or measured five-minute source-to-open-browser timing. |
| R13 | UNVERIFIED / SECURITY GATE | Manual setup form renders in development; actual scope/identity, secure intake, expiration, reconnect, and SSO unproved. |
| R14 | PARTIALLY VERIFIED | Source-free output contains no fabricated data; no Tasks/AI/source-write feature observed; reusable end-to-end provider flow fails. |

### Executed evidence

- Environment: macOS arm64, Python 3.11.17, Node v26.11.0, npm 11.20.0, Docker 28.3.3, Compose v2.39.2-desktop.1. Disposable Python venv with pinned `backend/requirements.txt` and `npm ci --ignore-scripts` succeeded.
- Backend: `/tmp/cos-final-venv/bin/python -m unittest discover -s tests` from `backend/` exited 1: **179 tests, 39 errors, 1 skip**. Errors: 16 provider `replace` errors, one board selector `KeyError`, 22 setup `NameError`s. Other suite cases reported no failures; this does not replace blocked assertions or runtime proof.
- Frontend: `npm run typecheck` and `npm run build` each exited 1 with the TS2322 errors above.
- Isolated Compose: with `BACKEND_PORT=18110`, `FRONTEND_PORT=18111`, matching `COS_PUBLIC_ORIGIN`, `docker compose --env-file /dev/null -f compose.yaml -p cos-final-aca647 config -q` exited 0. Resolved mounts contained fresh project volumes/tmpfs only, no private source/host DB/secret binds. `up --build -d --wait` exited 1 on frontend compilation in Docker's Node 22 build. Production health/proxy/UI/log acceptance is BLOCKED.
- Development fallback only: isolated Uvicorn/fresh temporary SQLite and Vite proxy returned direct health 200, source-free brief 200 with null metrics and no sample fallback, unknown API JSON404, and empty issue status 200 with no-store/CSP. Hostile Host returned 421; hostile Origin, missing request header, and mutation without CSRF returned 403. These limited guards do not establish complete security or a working connection lifecycle.
- Actual development browser only: Polish GitHub/GitLab setup controls rendered in light desktop and dark narrow 390×844 views; client width and scrollWidth were 375. Explicit sample mode was labeled fictitious. Console had Vite/React informational entries only; inspected local logs had startup/path/status entries, no body/secrets. Current persisted issue dialog, Escape/focus, actual setup/acquisition, and production UI were NOT exercised.
- Independent storage smoke used actual GitLab `_issue_fact` normalization of a synthetic row and real storage account/repository/reconcile/snapshot/detail APIs, NOT a successful `GitLabClient.read_repository`. Two observers produced one task/body/two states. A permission-denied partial observer preserved detail/one visible task. Deselecting one observer preserved shared coverage; final deselect removed body/detail.
- Narrow private backup/restore smoke produced a 0600 backup, `integrity_check=ok`, empty `foreign_key_check`, disabled restored connections with `reconnect_required`, no restored credentials, and unavailable restored task detail. This is not complete production recovery acceptance.
- Independent previous-defect smoke: cursor capture retained active count 1; an empty permission-denied batch retained count 1 with partial/stale state. Explicit unknown assignees yielded count 0, `exact_eligibility=False`, and retained last-known detail/body. Direct freshness calculation returned TaskNotes stale `False/True` at 59/60 seconds and issue stale `False/True` at 299/300 seconds; independent workflow/healthy-alternate timing is unproved.
- NOT independently completed: cross-host identity, all assignment/identity combinations, terminal A plus failed B, stale mapping/identity/disconnect/newer-write races, complete client pagination/GraphQL partial/429-to-SQLite flow, actual scheduler/refresh, or final populated v3/v4/v5→v10 migration/rollback scripts. Non-failing migration tests and earlier v3→v4 smoke do not prove the complete current matrix. Earlier UI/build passes remain historical, not proof for this final build.

### Unverified credential and live gates

Frontend reconnect sends `project_token: null` when no Project token is entered (`frontend/src/integrations.tsx:921`); the service sets `workflow_credential_ref=None` (`service.py:244-262`). There is no preserve-existing option. Omission may lose workflow readiness and require re-entry; actual cleanup/reconnect behavior was not exercised. Status omits API/web roots (`service.py:624-635`), so custom reconnects require manual re-entry.

GitHub issue-token acceptance with empty OAuth scope headers does not establish selected-repository restrictions or absence of write permission. GitLab `read_api` is not independently attested by the current identity path. Read-only application methods and setup advice are not proof of least-privilege grants.

Approved GitLab `read_api` plus strict CoS selection, and GitHub `read:project` only if necessary with restricted issue access, remain DESIGN choices, not live authorization. Actual hosts, human principals/grants, employer/client content permission, SSO/owner approval, GitLab tier/schema/board semantics, GitHub private issue/Project cross-grants, full provider negative evidence, real quota/load and measured ≤300-second visibility remain blocked/unverified. No write/broad-scope fallback is authorized.

Only disposable verifier services, named project resources, browser tab, dependencies and synthetic files were cleaned up. No user stack or volume was stopped. **No automatic repairs, repeated pass, real connection, deployment, commit, or push follows this report.**

## Approved P1 fixes verification

The user subsequently explicitly approved three scoped fixes and one bounded verification pass. This is a new authorized check, not an automatic repair/retry of the historical full-pass record above. Implementer task `task_68721e6ddf41` / dispatch `ctx_ab8b1d229579` edited only both provider clients, `frontend/src/integrations.tsx`, and `backend/tests/test_issues.py`. Independent `@vision` task `task_81fb5011d27f` / dispatch `ctx_ef5b06c2b144` ran after that handoff; source/tests/docs were read-only during verification.

**Result: all three P1 fixes passed their exercised checks; overall backend acceptance remains FAILED on one known board-selector error.** This is not acceptance of the full integration or live compatibility.

| Approved fix | Observed result |
| --- | --- |
| Replace seven invalid dataclass updates with validated Pydantic reconstruction | Former 16 TypeErrors are gone. Real GitLab native-status and GitHub ProjectV2 clients processed nonempty synthetic raw HTTP responses, preserved source fields and bodies, and handled partial workflow failure. |
| Narrow diagnostics before JSX rendering | Frontend typecheck, production build and Docker Node 22 build pass. Both issue and workflow errors render in the actual production UI from persisted status API state. |
| Restore the missing Project fixture import | Former 22 setup NameErrors are gone. All 22 issue persistence tests report `ok`, including identity/assignment, terminal/reopen, selection/mapping/stale-generation, and freshness cases. |

### Commands and remaining failure

- Backend: `cd backend && /tmp/cos-p1-vision-venv/bin/python -m unittest discover -s tests -v` exited 1: **179 tests, 1 error, 1 skip**, versus 39 errors in the earlier pass. The only error is `GitLabProviderContractTests.test_workflow_discovery_keeps_project_and_group_board_scopes_and_label_values`, `KeyError: ('project:42', 'project:7')`, `backend/tests/test_gitlab_provider_contract.py:265`. Whether the expected selector or discovery/consumer contract is wrong remains unresolved; the test was not changed or re-pinned. The filesystem alias test skipped because the host aliases NFC/NFD filenames.
- Frontend, using an exact temporary source/package/lockfile copy: `npm run typecheck` and `npm run build` each exited 0, once; Node v26.11.0. Pinned backend dependencies installed under Python 3.11.17.
- Isolated production project `cos-p1-81fb5011`, unused ports 18371/18372, matching public origin and scrubbed environment: explicit `docker compose --env-file /dev/null -f compose.yaml -p cos-p1-81fb5011 config -q` and `up --build -d --wait` exited 0. Only fresh named data/credential volumes and key tmpfs were mounted; no `.env`, private source, host DB or credential binds. Both containers became healthy; Docker Node 22 frontend compilation succeeded.
- Direct/proxy health and source-free brief returned 200 JSON; unknown proxy API route returned JSON404. Source-free groups were empty with null unconfigured metrics. Inspected startup/request logs showed normal statuses without observed content dumps or errors.
- Initial temporary copy/npm project-selection and synthetic harness setup errors were corrected outside the repository. The harness initially omitted `verified_at`; correcting that disposable fixture was not a product repair. The observed failing backend gate was not repeated.

### Independent behavior and actual UI proof

- A throwaway harness mocked only external HTTP, not normalization or persistence, and called both actual `read_repository` clients on nonempty raw responses. Each mapped active result went through public SQLite reconciliation, snapshot and the real Daily Brief composition service into Today; the exact full body stayed detail-only. Failed workflow results preserved nonempty eligible facts and cached details while excluding them from Today. Missing-workflow GitLab and missing-Project-credential GitHub contract cases also passed in discovery; this does not prove every branch or live API compatibility.
- Mapped-active Today/detail success was exercised through the real in-process storage/composition APIs, not independently through HTTP. After the harness's failed-workflow state was loaded into only the disposable project's stopped volume, proxied detail returned 200 with unknown workflow and the exact synthetic body; brief returned empty Today, partial/stale null task metric and no body. This distinction is intentional.
- Actual production Integracje/status API displayed persisted `permission_denied` in both issue/workflow diagnostic elements and `workflow_unmapped` for GitHub workflow. The synthetic input `provider_partial` was persisted as `workflow_unmapped`; the UI was not claimed to display the former.
- Pinned production browser: normal mode was empty/partial stale without sample content; explicit sample mode showed its fictitious-data banner/content. Light desktop and dark 390×844 Integracje were inspected; client/scroll widths matched at 1265/1265 and 375/375. Diagnostic text had actual layout boxes; console had no entries. Screenshots verify reachable layout, not every card pixel.

### Scope and cleanup

The remaining board-selector discrepancy was reported, not repaired or retried. No renewed full R01–R14, populated migration, scheduler/quota, security/credential lifecycle or live-provider audit was performed. Existing reconnect limitations, actual grants/hosts/tier/schema/private Project cross-grants, employer/client content permission and measured five-minute visibility remain unresolved or unverified.

No real provider host/account/credential, Keychain, private source or user stack/volume was accessed. No source writes, deployment to the user's installation, commit or push occurred. Temporary browser, venv, copied frontend, harness, DB and screenshots were removed; explicit isolated `down --volumes --rmi local --remove-orphans` exited 0 and removed only that project. Sanitized original report: `/tmp/cos-p1-approved-fixes-verification.md`. The coordinator appended this durable evidence afterward; no product repair or repeat gate followed.

## Running isolated GitHub/GitLab trial instance

The user requested a running CoS after the scoped P1 fixes. The coordinator started this worktree as the new persistent Compose project `cos-gitlab-trial`, separate from existing installations: frontend <http://127.0.0.1:18480/>, Integracje <http://127.0.0.1:18480/integrations>, backend port 18410. The project had no previous containers/volumes and both loopback ports were unused.

Startup from this worktree, using a scrubbed environment and explicit base-only configuration:

```sh
env -i PATH="$PATH" HOME="$HOME" BACKEND_PORT=18410 FRONTEND_PORT=18480 COS_PUBLIC_ORIGIN=http://127.0.0.1:18480 docker compose --env-file /dev/null -f compose.yaml -p cos-gitlab-trial up --build -d --wait --wait-timeout 120
```

Resolved configuration contains only this project's new named data/credential volumes and key tmpfs, not private `.env`, source/archive, credential-file or host-DB mounts. Build/start succeeded and both containers became healthy. Direct and proxied health/brief returned 200; the source-free brief has empty sources/projects/groups and null unconfigured metrics. Unknown proxy API returned JSON404. Inspected startup/request logs were normal.

Actual Integracje light desktop and dark narrow screenshots were inspected; narrow client/scroll widths matched at 375/375. GitHub selection populated its expected public roots without submitting a connection; token fields remained empty. Browser console had no entries. **The credential vault is locked; no Keychain/key setup, account connection, provider probe or existing installation migration was performed.** Secure vault setup/unlock is required before any account test.

This is a startup/API/UI smoke, not a new full integration acceptance pass. The known board-selector test discrepancy and all unverified live/security/timing gates remain. The trial containers and volumes are deliberately left running for the user; do not clean them up as verifier fixtures or delete volumes without permission.

## Rebase onto develop verification

The user requested rebasing `feat/gitlab` onto local `develop`. The branch had no unique commits; all issue work was uncommitted. The coordinator saved tracked and untracked work in safety stash `9226c5554590673fdefdf90109fd75087e733817`, rebased HEAD from `00b0d58` onto `429d4280b42d668d5f10057650a0e356d554065c`, reapplied the stash, resolved 14 conflicting files, and restored the original empty index. All work remains uncommitted: 27 tracked modifications and eight untracked entries. The `.gitignore` addition is already included upstream. No stash was dropped, commit created, push performed or running installation redeployed.

Backend/frontend owners preserved both Calendar/security/project-color and issue behavior. The combined migration sequence retains upstream versions 1–4 and appends issue versions 5–11 (`SCHEMA_VERSION=11`). Required issue coverage precedes defaulted Calendar snapshot fields; both routes/lifecycles and restore policies remain, and duplicate TaskNotes startup was removed. Both decision/verification histories were preserved. No compatibility with the old experimental issue-only schema-10 trial is implied; that database was not opened or upgraded.

Independent `@vision` task `task_8852748b632a`, dispatch `ctx_f5a0dd4223be`, ran one bounded check after all source authors stopped. **Rebase/index resolution is complete; combined implementation acceptance is NOT established.** No source/test repairs or repeated failing gates followed.

### Executed gates and remaining failures

- Backend: disposable Python 3.11 environment with pinned requirements, then `python -m unittest discover -s tests` from `backend/`; exit 1, **224 tests, one failure, one error, one skip**. Known error: `GitLabProviderContractTests.test_workflow_discovery_keeps_project_and_group_board_scopes_and_label_values`, `KeyError: ('project:42', 'project:7')`. Additional failure: `CalendarPersistenceBehaviorTests.test_reset_relationship_removes_only_the_selected_saved_decision`, expected left/right identities reversed versus returned canonical `separate` relationship. This was newly observed, but its root cause and whether it is a rebase regression or ordering-sensitive fixture are not established.
- Frontend: `npm ci && npm run typecheck && npm run build` exited 0. Existing `node --test src/project-colors.test.mjs` passed both tests. The package has no project-color npm script.
- Fresh combined initialization and an authentic upstream-v4 fixture upgraded to v11. SQL readback retained synthetic Google authorization, Calendar discovery/selection/event/rule rows, TaskNotes ID/body, project mapping and state; `integrity_check=ok`, `foreign_key_check=[]`. A fresh snapshot exposed Calendar defaults and empty issue coverage.
- The migrated DB accepted a synthetic selected GitLab account/repository with active and Todo facts through public interfaces. Actual snapshot/composition/detail retained issue and TaskNotes hidden-project reservations, placed only the mapped active issue in Today, excluded issue Todo/TaskNotes Backlog, kept descriptions out of brief, and returned instance-owned detail with a source state. `events`, `context_events`, `optional_events` were present; `meetings` was absent.
- Important migration/smoke limits: the Calendar fixture lacked a ready source state, so the actual snapshot exposed no event. Event-filled agenda coexistence, both Calendar-default constructor paths, later-dated TaskNotes, issue Backlog, freshness boundaries and post-upgrade Google grant public readback were not independently exercised. SQL row preservation is not complete end-to-end migration acceptance.
- Explicit isolated project `cos-rebase-verify-18972`, frontend 18972/backend 18973, matching public origin and scrubbed environment: `docker compose --env-file /dev/null -f compose.yaml -p cos-rebase-verify-18972 config` and `up --build -d --wait` exited 0. Only fresh named volumes/tmpfs, loopback ports, no host binds, both Calendar flags false. Both services became healthy.
- Direct/proxy health and protected proxied Daily Brief returned 200; unknown API JSON404, missing request marker 403, invalid Host 421. Issue connection mutations with hostile Origin/no session and same-origin/no session/CSRF returned 403. A GET with hostile Origin and required marker returned 200; this does not prove mutation behavior. The full OAuth/session/CSRF matrix was not exercised.
- Actual production browser: normal source-free brief and explicit sample separation rendered, Calendar default-off/backup warnings and Busy controls appeared, and TaskNotes/Google/issue setup coexisted. Light desktop/dark 390px brief screenshots were inspected; narrow document/scroll widths matched at 390 across brief/settings/Integracje, with no console errors in that session. A full-page screenshot attempt closed its target; a fresh tab supplied narrow checks. Persisted mixed-data detail, event-filled agenda, issue form interaction, mixed-data colors/priority, light narrow and dark desktop remain unverified.
- Inspected isolated startup/request logs contained normal statuses without observed content/credential dumps. This is limited privacy evidence, not a comprehensive audit.

### Boundary and cleanup

The verifier ran `npm ci` in the repository frontend without first establishing ownership of any ignored `node_modules`; it may have replaced an existing local install. This was an execution-boundary mistake. Ignored dependencies/build output were not deleted because prior ownership is unknown; it is not evidence of source/user-data changes.

Only the verifier's fresh Compose project, network, volumes/images and browser tab were removed; no real provider/account, private `.env`, user database, Keychain, existing trial or source content was accessed. The safety stash and original index state remain intact. Sanitized report: `/tmp/cos-rebase-develop-verification.md`. The known board discrepancy, additional Calendar assertion and explicit coverage gaps are reported without an automatic fix/retest loop. Live permissions/compatibility, real quotas/timing and existing experimental trial upgrade remain unverified.

## Issue connection form simplification — 2026-11-14

Implemented only the [first settings plan](plans/ISSUE_CONNECTION_FORM_PLAN.md). The combined GitHub/GitLab card and provider selector remain; the [card split](plans/ISSUE_PROVIDER_CARDS_PLAN.md) is still planned. Backend, schema, provider adapters and repository/workflow actions were not changed by this work.

The supervised `@smol` worker (`openai-codex/gpt-6-luna`, task `task_300157d59534`, dispatch `ctx_2c9df2eb4c47`) edited only `frontend/src/integrations.tsx`, `frontend/src/copy.ts` and `frontend/src/styles.css`. The coordinator exercised the implementation against the plan and updated documentation after smoke proof.

### Exercised gates and runtime

- `npm run typecheck && npm run build` from the existing `frontend` installation exited 0. No dependency installation or formatter ran. Docker's Node 22 production frontend build also passed.
- Explicit base-only Compose configuration validated. Fresh project `cos-connection-form-verify`, backend/frontend loopback ports 21801/21881, used a matching public origin with SQLite/timezone/Calendar interpolation overrides cleared and `--env-file /dev/null -f compose.yaml`. Inspecting the backend showed only this project's fresh named data/credential volumes; no host data/credential binds. Both containers became healthy.
- Direct health, direct issue status with canonical Host/request marker, proxied health and source-free Daily Brief returned 200. Issue status had no instances/connections/repositories and reported the vault locked. Actual settings retained TaskNotes and Google alongside the issue card.
- Actual production-browser connection POSTs were intercepted before network transmission with synthetic credentials. GitLab.com, a custom public hostname, an installation subpath with surrounding spaces/single trailing slash, and a custom port produced the expected explicit base/API/web roots. Submitted requests retained CSRF, `X-CoS-Request: integrations`, same-origin credentials and no-store caching. Default network permission was false, CA null and Projects token null.
- Seventeen invalid address cases produced a visible Polish configuration error with no additional connection request: HTTP, embedded credentials, query, fragment, literal/encoded dot segments, encoded slash/backslash, encoded control character, malformed percent escape, explicit 443, malformed/oversized/empty port, literal backslash, repeated trailing slash and empty address. A separate throwaway probe of the actual backend model checked ten accepted/rejected canonical-endpoint cases; no provider HTTP was involved.
- Native advanced disclosure opened with keyboard Enter, retained a CA draft through collapse/reopen, and preserved explicitly enabled private-network/CA values when submitted collapsed. Derived roots were read-only. A held synthetic success response plus two synchronous submit events produced exactly one request and disabled the form until completion.
- GitHub displayed only its issue-token input by default, fixed GitHub.com identity and visible guidance to optional advanced Projects setup. Requests with and without the separate Projects token used fixed endpoints and never included GitLab network/CA settings. Synthetic success/failure responses cleared submitted secret fields; permission failure rendered its existing actionable message.
- Switching provider reset secret/network drafts. Navigating away with a synthetic secret draft and returning produced empty secret fields and the default GitLab form. Browser storage inspection found no synthetic credential values.
- Inspected screenshots: GitLab light desktop/default and error states, GitLab dark 390px advanced/error state, GitHub dark desktop advanced state and GitHub light 390px advanced state. Narrow client/scroll widths matched at 390; desktop widths also matched. Disclosure retained keyboard focus, error copy was visible, and browser console inspection returned no entries.
- Inspected startup/request logs showed normal startup and successful source-free GETs, without observed credential/content dumps or connection POSTs reaching the server. The first custom browser harness asserted before React's final secret-clearing commit; waiting for that commit corrected the harness, with no product repair.

### Limits

Connection success/failure above refers to intercepted browser responses, not real grants, vault persistence or provider compatibility. No provider account/host/content, real credential, Keychain, existing installation database or private `.env` was accessed. Existing connected repository/workflow operations were preserved by scope inspection, not newly accepted against live sources. No full backend suite was rerun: its previously recorded GitLab board-selector error and Calendar relationship assertion remain unresolved, as do the broader integration gates. No commit, push or redeployment of the user's installation occurred.

Cleanup: closed the dedicated browser tab and removed all five temporary screenshots. Explicit `docker compose --env-file /dev/null -f compose.yaml -p cos-connection-form-verify down --volumes --rmi local --remove-orphans` exited 0 and removed only the fresh verification project's containers, volumes, images and network. Existing ignored frontend dependencies/build output were retained.

## Separate issue provider cards — 2026-11-14

Implemented the [second settings plan](plans/ISSUE_PROVIDER_CARDS_PLAN.md): GitHub then GitLab cards reuse `IssueConnectionForm` inside one issue-management owner. The provider selector is removed; account/repository grouping, reconnect help, empty states, action progress/errors and heading/error IDs are provider-specific. Backend, schema, adapters, grants and synchronization policy were not changed.

The supervised `@smol` worker (`openai-codex/gpt-6-luna`, task `task_6b058fcff11f`, dispatch `ctx_035a91b480b1`) edited only `frontend/src/integrations.tsx`, `frontend/src/copy.ts` and `frontend/src/styles.css`. The coordinator verified the specification and requested two narrow corrections through follow-ups `ctx_adedcf2a5c2f` and `ctx_c0589dcfc8fd` before documenting completion.

### Gates and real source-free runtime

- `npm run typecheck && npm run build` from the existing frontend installation passed on the initial implementation, after local-validation cleanup correction, and on the final focus-corrected code. Corresponding Docker Node 22 production builds passed. No dependency installation or formatter ran.
- Explicit base-only Compose configuration validated. Fresh project `cos-provider-cards-verify`, loopback backend/frontend 21802/21882 and matching public origin used a scrubbed `env -i PATH="$PATH" HOME="$HOME"` environment, `--env-file /dev/null` and `-f compose.yaml`. Both services became healthy. Backend mount inspection showed only this project's fresh named data/credential volumes, not host/private source binds.
- Direct/proxied health, protected issue status and source-free Daily Brief returned 200. The actual source-free status had empty instances/connections/repositories and a locked vault. Settings retained Google and TaskNotes; two issue cards appeared in the required order with separate empty states and no provider selector.
- Forwarded, non-intercepted source-free status requests showed two scheduled reads separated by 30,000 ms, with stable form nodes and both synthetic drafts retained. A synchronous visibility-change dispatch generated one additional status request, not one per card. Host-driven visibility events were distinguished from periodic reads. The long timing evaluation exceeded the CLI response timeout while page observation continued; its collected results were recovered from page state.
- Inspected startup/request logs showed normal startup and source-free GETs without observed secret/content dumps. Browser-only protected management responses below never reached the server.

### Synthetic browser coverage

Only issue status and protected management responses were intercepted in the real production browser. Other source-free API reads remained real. Fixture credentials and account/repository/project values were synthetic; no provider probe or local credential persistence occurred.

- GitHub-only, GitLab-only, empty and mixed states produced account counts `[1,0]`, `[0,3]`, `[0,0]` and `[1,3]` respectively. Form node identities and secret/address drafts survived these refreshes.
- The mixed fixture interleaved GitHub and GitLab accounts, used the same repository path and external ID across providers/two GitLab instances, and gave two accounts coverage of one GitLab repository. GitHub had one summary/coverage row; GitLab had two repository summaries with coverage counts two and one. Exactly one policy editor appeared per GitLab instance.
- Two synchronous cross-form submit events with a held response produced one management request. Both forms disabled while it ran; only the initiating provider displayed progress. The rejected second submit preserved its unsent token. Accepted success/failure attempts cleared submitted secrets without clearing the other form.
- Permission failures were displayed only in the initiating provider card. A shared status failure produced one global alert, retained drafts, and recovered. A held older status response released after a newer response did not overwrite the new account data.
- Both providers selected the same CoS project. GitHub ProjectV2 and GitLab board workflow saves preserved connection ID, repository external ID, project ID and explicit status mapping. A synthetic configuration 409 advanced the stored revision; reload and retry submitted revision 2 rather than the stale revision 1.
- Repository discovery stayed scoped to the initiating account. Native deselection/disconnect confirmations were dismissed with no request, then accepted against the intended IDs. Deselect/reselect of `gla-two` targeted `repo-gla` without changing `gla-one`; disconnect of `glb-one` removed only that account/instance's displayed coverage.
- GitLab network-policy save targeted instance `gla`, kept its expected generation and explicit CA/private-network settings, and left `glb` unchanged. GitHub's existing Projects credential request targeted its original connection and cleared the submitted token on failure. A refresh action used the intended GitLab connection path.
- A workflow response released after Escape did not reopen the editor. Only one repository editor remained open while switching between provider cards. On final code, Escape returned focus to the GitLab opener after opening GitHub then GitLab.
- The final forms preserved collapsed optional GitHub Projects submission and fixed GitHub endpoints. Provider-specific reconnect text mentioned only its own provider. Locally invalid GitLab submission sent zero requests, showed its provider-qualified error and cleared its token.
- Navigating away with drafts in both forms and returning cleared both secret inputs, restored the default GitLab address and returned to actual empty source-free state. Browser storage inspection found no synthetic credential values.

### Corrections, UI proof and limits

Verification caught two behavior gaps despite successful builds: locally invalid submission initially retained its token after the new lock-acceptance check, and conditional React ref detachment prevented reliable cross-card editor focus return. The worker separated local-validation cleanup from lock rejection, then made the click handler the sole opener-ref assignment and captured the connected opener before closing. Both failing-before scenarios passed in the final production UI. These were scoped UI corrections, not repairs to recorded backend/provider failures.

Inspected light/dark desktop screenshots showed separate stacked cards; dark GitHub and light GitLab advanced/error surfaces were inspected at 390 px. Client/scroll widths matched at 390 and desktop checks also showed no overflow. Keyboard disclosure worked, IDs were unique, and browser console inspection returned no entries. An initial screenshot taken during smooth scrolling was replaced with a settled capture; browser harness waits were adjusted to observe React's committed controls, not assumed frame timing.

No full backend suite was rerun. The previously recorded GitLab board-selector error, Calendar relationship assertion and all real grant/host/content/quota/timing gates remain unresolved or unverified. Synthetic connection/action success is not evidence of live provider compatibility or credential lifecycle acceptance. No real account, credential, Keychain, private `.env`, source content or existing installation database was accessed; no user installation was redeployed, commit created or push performed.

Cleanup completed: the dedicated browser tab and four inspected screenshots were removed. Explicit source-free `down --volumes --rmi local --remove-orphans` for `cos-provider-cards-verify` exited 0, removing only that project's containers, volumes, images and network. Existing ignored frontend dependencies/build output were retained.

## GitLab native-status GraphQL routing repair — 2026-11-14

**Implementation complete; independent acceptance not run.** Scope: correct native-status requests from `<instance-base>/api/v4/graphql` to GitLab's documented [`<instance-base>/api/graphql`](https://docs.gitlab.com/api/graphql/), including installation subpaths and custom ports. Acceptance for this repair: native workflow discovery succeeds at the correct endpoint; REST/pagination path restrictions, GitHub routing and genuine access-denial behavior remain intact. No provider compatibility, grant, schema or workflow-policy redesign was approved.

- `backend/app/integrations/issues/http.py`: only GitLab POSTs for the exact `graphql` operation use the endpoint derived from validated `ProviderInstance.base_url`. Both `GitLabClient.discover_workflows` and native acquisition use this shared transport. Other requests still use the existing URL validator; pinned HTTPS/DNS, CA, proxy, redirect, query-only and budget controls remain unchanged.
- `backend/tests/test_gitlab_provider_contract.py`: new regression exercises real discovery/transport with only the external HTTP request replaced. Before the fix, GitLab.com, installation-subpath and custom-port/nested-path cases all produced `permission_denied`; after the fix they discover the native status without diagnostics.
- `backend/tests/test_issues.py`: extended the existing security regression to reject GraphQL and sibling paths as REST GET/pagination targets, including encoded traversal. `README.md` documents routing, restart/retry and permission-warning semantics.
- Decision: retain general 403/404-to-`permission_denied` handling because a private-resource 404 does not establish whether a resource is missing or inaccessible. No UI/API error contract changed.

### Basic self-check evidence

Used the existing `cos-gitlab-test-20261114-backend` image only as an isolated dependency runtime: disposable `docker run --rm --network none`, read-only current backend mounted at `/workspace`, no user data/credentials/volumes, `PYTHONDONTWRITEBYTECODE=1`, and `PYTHONPATH=/workspace:/workspace/tests`. The image probe reported requests 2.33.0 and Pydantic 2.14.2. Host Python lacked requests; no dependency installation was performed.

The following targeted selection passed **48 tests** in 1.267 seconds:

```sh
docker run --rm --network none \
  --mount "type=bind,source=$PWD/backend,target=/workspace,readonly" \
  --workdir /workspace --env PYTHONDONTWRITEBYTECODE=1 \
  --env PYTHONPATH=/workspace:/workspace/tests --entrypoint python \
  cos-gitlab-test-20261114-backend -m unittest \
  test_gitlab_provider_contract.GitLabProviderContractTests.test_native_workflow_discovery_uses_graphql_outside_the_rest_api_root \
  test_gitlab_provider_contract.GitLabProviderContractTests.test_native_status_discovery_includes_every_graphql_page \
  test_gitlab_provider_contract.GitLabProviderContractTests.test_native_status_discovery_rejects_unverifiable_page_completion \
  test_gitlab_provider_contract.GitLabProviderContractTests.test_native_status_discovery_rejects_repeated_cursors \
  test_gitlab_provider_contract.GitLabProviderContractTests.test_native_status_absence_and_conflict_are_not_reported_complete \
  test_issues test_github_provider_contract
```

A separate disposable library smoke exercised native discovery and issue acquisition through the real GitLab client/transport, with synthetic responses only at the external HTTP request boundary. Output showed `native_workflow_values=["In progress"]`, `issues_complete=true`, `workflow_complete=true` and the observed native status ID. Captured outbound requests retained the custom port/nested installation path, used `/api/graphql` for both native entry points and `/api/v4` for REST. Synthetic genuine 403 and 404 responses both remained `permission_denied`. The first harness run used the wrong field name (`external_id` instead of `external_value`); correcting that harness assertion required no product repair. The smoke script was removed afterward.

### Independent verification handoff and limits

This is the initial implementation of the user-requested routing repair; no independent correction round has begun and no additional findings were selected. Prior GitLab board-selector and Calendar relationship failures remain untouched and were not rerun. No full backend suite, frontend build/UI/Compose acceptance, real provider request, credential, Keychain, private configuration or existing database was accessed. The running user stack was not rebuilt or restarted.

For independent acceptance, use current backend code and installed pinned dependencies, exercise discovery and native acquisition for root/subpath/custom-port instances, and check REST pagination isolation and GitHub behavior beyond this targeted selection. Real account verification still requires the existing source/content/host approval gates and a personal token with `read_api`; never broaden scopes or disable TLS to work around failure. After an operator rebuilds/restarts the intended backend using its existing Compose project/overrides, retry status discovery in Integracje. A remaining warning needs sanitized failing endpoint/status evidence; this repair does not prove live GitLab version/tier/schema compatibility.

### Operator-requested restart and unlock — 2026-11-14

After the user explicitly requested deployment, rebuilt/recreated only the backend of `cos-gitlab-test-20261114` and restarted its existing frontend proxy at `http://127.0.0.1:18580`. Compose labels established the exact worktree, project, base-only file list and `/dev/null` environment file. Resolved configuration matched the running settings before deployment; afterward the backend environment and named data/credential mounts were unchanged, the backend image changed, and the frontend image was retained. Calendar flags remained false. Other stacks were not changed.

The existing Keychain helper ran `unlock` with `COMPOSE_PROJECT_NAME`, `COMPOSE_FILE` and environment-file controls explicitly targeting this project. It delivered the existing key through stdin without printing it; no key creation/reset occurred. Cached integration status then reported `key_status=unlocked`, with both existing connection IDs and the selected-repository row preserved. Direct backend and proxied health both returned HTTP 200 with `status=ok`; both containers were healthy. Sanitized logs since restart showed normal backend startup and no backend/frontend error lines. No manual provider discovery/import or independent acceptance run was performed; configured background readers may resume after unlock.

## GitLab issue acquisition HTTP 400 diagnosis — 2026-11-14

The user reported issue/workflow read errors with no successful acquisition and requested stopping the stack before repair. Both containers of `cos-gitlab-test-20261114` were stopped; data and encrypted-credential volumes were retained. A disposable, network-disabled container mounted only the data volume read-only and queried acquisition-state metadata: both error codes were `provider_unavailable`, both success timestamps were null, and the selected workflow was `gitlab_native`. Shutdown logs showed normal shutdown, without an exception traceback. No issue bodies or credential files were inspected.

Root cause: `GitLabClient.read_repository` requests project issues with `order_by=iid`; the documented [project Issues API](https://docs.gitlab.com/api/issues/#list-all-project-issues) accepts `created_at`, `updated_at`, `priority`, `due_date`, `relative_position`, `label_priority`, `milestone_due`, `popularity`, and `weight`, not `iid`. The HTTP transport previously classified any unhandled non-2xx response, including HTTP 400, as `provider_unavailable`; an issue-read failure propagates to the dependent workflow read. This explains the duplicate misleading outage messages without requiring a GitLab outage.

Credential-free network diagnostics were limited to metadata: GitLab.com's version endpoint returned HTTP 401, proving an HTTP response over verified TLS without authentication. HEAD requests to the public `gitlab-org/gitlab` project-issues endpoint, with identical filters, returned HTTP 400 for `order_by=iid` and HTTP 200 for `order_by=created_at`. HEAD read no issue bodies. No authenticated or selected-repository provider request was made during diagnosis.

Two new regressions ran against the previously deployed image with only current tests mounted read-only and networking disabled. The issue-acquisition regression failed its completeness assertion; the HTTP-400 regression received `provider_unavailable` instead of `provider_request_invalid`. The incidental assertion copying all query parameters, including the invalid ordering, was removed rather than re-pinned.

Separate pre-existing security finding, outside this repair: installed Requests 2.33.0 dispatches `HTTPAdapter.send` through `get_connection_with_tls_context`, while `_PinnedHTTPSAdapter` overrides only legacy `get_connection`. Consequently the current DNS-pinning/private-address checks are not established on the actual request path by the existing direct-`get_connection` test. No compatibility/security repair is claimed here; address this in a separately scoped transport correction before claiming those controls or full integration acceptance.

### Scoped correction and basic self-checks

Implementation: `backend/app/integrations/issues/gitlab.py` now orders project issues by documented `created_at`; scope, state, issue-type filters and pagination remain unchanged. `backend/app/integrations/issues/http.py` distinguishes HTTP 400 as `provider_request_invalid`, retaining HTTP 403/404 access-denial and HTTP 503 outage semantics. `frontend/src/copy.ts` gives that code a Polish invalid-request/API-compatibility message. Existing API/domain/UI validators accept string error codes, so no schema migration or serializer change was required. The previous GraphQL endpoint correction remains in place.

The assigned smaller-model implementation worker did not complete its editing turn. Its assignment was explicitly abandoned after guarded stop reported unknown for an externally attached terminal; the exact coordinator-created terminal was then closed with `ptyKilled=true` before local ownership resumed. Fresh reads confirmed none of its proposed edits had applied. The coordinator applied only the three scoped production changes; there were no overlapping writers or replacement workers.

- **51 targeted backend tests passed** in 1.997 seconds, using the existing image as a network-disabled dependency runtime with current backend code mounted read-only. Selection: both new regressions, selected-project pagination/identity/content regression, all five previously selected native workflow regressions, all of `test_issues` and all of `test_github_provider_contract`. The known GitLab board-selector and Calendar relationship failures were not rerun or modified.
- **Frontend `npm run typecheck && npm run build` passed**, using existing dependencies without installation. The isolated Docker Node 22 production frontend build also passed.
- A separate disposable client/transport smoke enforced the documented ordering at the external HTTP boundary. Output showed `issues_complete=true`, `workflow_complete=true` and the observed native status ID; captured requests used REST `order_by=created_at` and the corrected `/api/graphql` endpoint. Synthetic HTTP 400 produced `provider_request_invalid` for both dependent reads; synthetic HTTP 503 remained `provider_unavailable`. No local/private provider account was used.
- Explicit base-only Compose project `cos-gitlab400-smoke-20261114`, backend/frontend loopback ports 21911/21981 and matching public origin, validated and built successfully; both containers became healthy. Scrubbed environment, `/dev/null` env file and mount inspection established fresh project-specific named data/credential volumes only, no host/private-source binds, and default-off Calendar flags. Direct/proxy health and source-free issue status returned HTTP 200; actual status remained locked with empty connections/instances/repositories.
- In the actual production UI, only browser GET issue-status responses were replaced with a wholly synthetic selected-repository fixture containing both `provider_request_invalid` errors. Management writes were blocked in that fixture. Both diagnostics rendered the new Polish request-rejection message; the temporary-outage message was absent. Inspected light 1280px desktop and dark 390px screenshots showed the diagnostics in the repository card; narrow client/scroll widths matched at 390. Browser console was empty. Other source-free API reads were real.
- Sanitized startup/request logs from both isolated containers contained no observed error lines. The dedicated browser tab, smoke containers/network/volumes/images, two screenshots and both temporary harness files were removed; existing dependencies/build output were retained.

### Handoff and remaining boundaries

This is follow-on repair 1 after the user's live report following the endpoint fix. The invalid-sort and HTTP-400-classification findings are corrected and ready for independent verification; no independent verifier or full integration acceptance pass ran. The separate Requests adapter-hook finding above, the prior board-selector/Calendar failures and live workflow/grant/compatibility gates remain open. No retries, telemetry, dependencies, source writes, account changes or new acquisition scope were added.

Reproduce the focused regression checks from `backend/` with pinned requirements installed:

```sh
PYTHONPATH=.:tests python -m unittest \
  test_gitlab_provider_contract.GitLabProviderContractTests.test_issue_acquisition_succeeds_with_provider_supported_ordering \
  test_gitlab_provider_contract.GitLabProviderContractTests.test_selected_project_pages_preserve_issue_identity_content_dates_and_assignees \
  test_issues.ProviderHTTPRateLimitTests.test_invalid_provider_request_is_distinct_from_outage_and_access_denial
```

Independent verification should cover the corrected request against provider validation, complete native/board acquisition and failure/cache transitions, UI request rejection versus outage behavior, and the separately unresolved real adapter path rather than only these checks. Both user-stack containers remain stopped; this correction was not deployed or unlocked there. Data, credentials, selected sources and stored historical error timestamps were preserved. Restart only the intended project with its existing settings/volumes and rebuild both images; real selected-source verification still requires the existing approval and least-privilege gates.

### Operator-requested deployment, unlock and selected-source read

On the user's subsequent restart/unlock request, rebuilt and recreated both images/containers in the existing `cos-gitlab-test-20261114` project at `http://127.0.0.1:18580`. Before startup, resolved base-only Compose configuration matched the stopped backend's environment, loopback ports, named data/credential volumes and false Calendar flags. After startup, both image IDs changed, both services were healthy, and backend environment and container mounts were unchanged. No volumes were deleted or source settings expanded.

The existing Keychain helper delivered the existing key through stdin to this explicitly targeted Compose project. API status reported `key_status=unlocked`; the handoff file was consumed. Direct and proxied health returned HTTP 200 with `status=ok`. The startup scheduler had attempted acquisition before unlock, leaving cached `credential_store_locked` errors.

After unlock, invoked the existing protected refresh route once for the already-selected GitLab connection, using the local browser session, canonical Origin, request marker and CSRF token. It returned HTTP 200 with `repositories_attempted=1`. Subsequent persisted status reported **issue_phase=ready**, **workflow_phase=ready**, both error codes null and both complete-success timestamps present. This is one real selected-source acquisition after the query correction, not a claim that every provider/workflow variant is accepted. No issue bodies, titles or credentials were printed in verification output; no provider mutations or source-selection changes were made. Sanitized logs since restart showed no backend/frontend error lines after the refresh.

The stack is now running and unlocked at the user's request. The separate Requests/DNS-pinning finding and broader independent acceptance gaps remain unresolved; this operational check does not close them.

## Rebase onto TaskNotes multi-source develop — 2026-11-14

`feat/gitlab` advanced from `429d428` to local `develop` at `5e13762`; no branch-only commits existed. All uncommitted tracked/untracked work was saved in stash `d94aadf3bdb7d071ba1a04d3cfbdac06d018bc08` before rebasing. Restore conflicts were combined rather than choosing an entire side: upstream TaskNotes multi-source/layout changes and the issue integration remain. The safety stash is retained.

- Migration smoke compared the actual `develop` migration tuple against the merged prefix: all six upstream migrations were unchanged. A populated genuine upstream database upgraded from schema 6 to 13, preserving task identity/body/project color with valid integrity and foreign keys. Issue migrations follow the upstream prefix.
- Frontend typecheck, production build and both project-color checks passed. Both production images built; a fresh, source-free Compose project became healthy. Base and issue-CA Compose configurations validated; the latter used a configuration-only placeholder path.
- Direct health and proxied Daily Brief returned HTTP 200. Protected TaskNotes collection and issue status reads returned HTTP 200 with no configured sources, no invented accounts and a locked credential store. An incorrect management request marker returned 403 as designed. Startup/request logs showed normal startup; browser-canceled requests produced 499s.
- Production UI was visually inspected at desktop/light and 390px/dark: four overview tiles, multi-source TaskNotes setup and separate GitHub/GitLab cards remained present. Narrow document width matched the viewport; the completed browser run reported no JavaScript errors. Earlier browser tabs detached/timed out; only the subsequent successful captures count as proof.
- The first targeted backend run exercised 99 tests: backup fixtures produced one failure and five errors because they assumed the older migration ordering or relabeled a current issue-bearing database as a legacy TaskNotes schema. The other selected paths passed. Separately, 147 remaining tests passed, excluding the two documented unrelated GitLab board-selector and Calendar relationship failures rather than rerunning them to reconfirm known failures.

No existing installation, personal source, provider account, credential or Keychain item was accessed or upgraded. These checks are rebase compatibility evidence, not full integration/live-provider acceptance.

### Final backup compatibility confirmation

Backup validation now gates required issue tables by their introduction versions (7, 12 and 13), so genuine upstream backups remain restorable. Legacy fixtures construct and commit actual migration prefixes instead of downgrading a current database's version marker. The rollback assertion follows the preserved upstream-v6 boundary.

All six backup tests passed after the correction, including a missing fixture transaction commit found on the first focused retry. The actual genuine upstream-v6 restore and populated v6-to-v13 migration smoke also passed, preserving the synthetic task body and valid foreign keys. Together with the earlier passing paths, **246 backend tests passed across the scoped runs**; the two documented unrelated failures were excluded and not repaired. Remote CI was not run.

The disposable production stack and its synthetic volumes were removed; existing installations were untouched. Prerebase issue-bearing schema-10/schema-11 databases have a different migration history and are not approved for automatic upgrade by these checks.

## Universal standalone Compose — 2026-11-15

Branch: `feat/universal-compose`. Packaging adds `compose.standalone.yaml` and `.env.example`; the existing base and opt-in overrides remain unchanged. After one-time local configuration, plain `docker compose up --build -d` selects the independent stack. Its data and encrypted-credential volumes are project-scoped and distinct from base-installation volumes. Calendar content and backup-readiness gates remain false by default.

### Exercised packaging and runtime

- Frontend typecheck, production build and both existing project-color tests passed.
- The existing TaskNotes host-helper suite initially reported two failures with macOS's non-canonical `/var` temporary-fixture paths. With canonical `TMPDIR=/private/tmp`, all 10 existing tests passed; no product path validation was relaxed for those fixtures.
- Docker Compose 2.39.2 validated the standalone configuration and built both production images. Plain `docker compose up --build -d --wait` from a disposable deployment sandbox with its own `.env` created exactly two healthy services and separate `standalone_data` / `standalone_credentials` volumes. Verification used project `cos-universal-verify-20261115`, ports 22800/22880, synthetic resources only and no existing installation.
- Direct and frontend-proxied health, Daily Brief, Google status, TaskNotes status and issue status returned HTTP 200. The fresh installation had no provider accounts or selected sources, a locked vault and no fabricated briefing content; an incorrect management request marker returned 403.
- Startup succeeded without OAuth or CA files. Adding a synthetic Desktop OAuth client to the dedicated read-only Google directory made `client_configured=true` without restart. After Docker Desktop observed file mode 644, status correctly reported false; the first immediate post-`chmod` assertion preceded permission propagation. Mode 600 was restored. Backend UID 1000, read-only configuration binds and project-specific volume names were inspected. A synthetic marker verified the optional CA directory mount without a provider/TLS request.
- Two local synthetic source selections persisted across backend restart and reported `mount_required` / `task_root_mount_required` before registration. A random disposable key delivered through the existing stdin handoff unlocked only the smoke vault; backend restart returned it to locked. No macOS Keychain item or real provider credential was accessed.
- The actual production UI rendered Daily Brief and separate TaskNotes/Google/GitHub/GitLab setup controls. Desktop light/dark and 390px dark screenshots were inspected; narrow document client/scroll widths both measured 390. The browser console was empty. No UI product changes were made.
- The shipped Swift helper's `validate-compose-context` command accepted the explicit standalone project/file/environment context without accessing Keychain or changing a service.

### Runtime compatibility finding

The real TaskNotes registration command initially refused activation because current Docker Desktop reports host bind sources as `/host_mnt/<absolute-host-path>`, while Compose configuration contains the original absolute host path. This was reproduced for both a private temporary directory and a normal `/Users/Shared` deployment sandbox. Exact source-string checks in the existing host helper rejected the dedicated standalone configuration mounts before any deployment change.

The helper now accepts the exact host source or its exact `/host_mnt` alias on macOS only, in both deployment-context validation and active source/manifest verification. Other platforms retain exact identity; wrong folders, writable source binds and unregistered/legacy source mounts remain rejected. Regressions cover these boundaries. The two existing affected macOS test fixtures now canonicalize their temporary roots rather than weakening validation; the final host-helper run passed all **11 tests** with the default environment.

Post-correction real CLI/API/UI proof:

- Registered two synthetic folders, including a path containing Unicode, spaces and a literal dollar sign, plus an explicitly selected archive. The helper reported healthy, accessible read-only mounts. Both configured sources reached `ready`, and the real Daily Brief API counted two tasks.
- Removed the selected archive through `add ... --no-archive` and inspected the actual backend: the archive mount disappeared while both task-folder binds remained. A nonexistent source folder was refused and was not created.
- Added the generated source fragment to the sandbox's local `COMPOSE_FILE` once, stopped/removed only that project's containers with plain `docker compose down`, then ran plain `docker compose up --build -d --wait`. Both services became healthy with the same project-scoped volumes, source identities and task count. All configuration/source binds remained read-only; no extra stack was required.
- The real production UI displayed both imported task titles and count 2. Opening the first task showed its persisted synthetic body and ready source state. The final browser console was empty, the credential vault was locked after recreation, and inspected startup/request logs contained no error lines.

### Scope limits

These checks do not enable Calendar content, authorize another real TaskNotes folder, exercise live GitHub/GitLab or Google APIs, or close the previously documented provider/Calendar acceptance gaps. The known unrelated backend failures were not rerun; remote CI was not run. Credential startup remains explicitly manual after backend recreation.

The supervised smaller-model worker implemented packaging, documentation and the bounded helper correction; coordinator review/runtime verification and one canonical test-fixture correction followed. No merge, push or commit was performed. The dedicated browser tab, smoke containers/network/volumes/image tags, fixture directories and screenshots were removed after verification; existing installations and local configuration were untouched.

## Standalone Google secret mount collision — 2026-11-17

The reported OCI startup error identified a collision between standalone's read-only `/run/secrets` directory bind and `compose.google.yaml`'s nested `/run/secrets/google_oauth_client` file secret. Compose configuration validation alone had not detected runtime mountpoint creation failure. Removed the standalone Google directory bind; the existing Google override now supplies the single file mount, selected through `.env` before normal Compose startup. The earlier dedicated-directory setup above is historical and superseded by the README instructions.

Docker Compose 2.39.2 validated the corrected combination. Disposable project `cos-oauth-mount-47df710e` used the existing backend image, isolated data/credential volumes, a synthetic mode-600 Desktop OAuth file and an empty synthetic CA directory. Actual Google-enabled backend startup reached healthy; HTTP health returned `{"status":"ok"}` and protected integration status returned `client_configured=true` with no accounts. Inspection confirmed the secret was UID/GID `1000:1000`, mode `600`, read-only, with no parent directory mount. Recreating only that disposable backend without the Google override also reached healthy and reported `client_configured=false`. Both startup logs showed normal application startup with no errors.

The first smoke harness invocation failed before deployment because its project directory did not contain the file referenced by Compose `extends`; the corrected harness preserved the repository project directory and isolated the CA mount explicitly. Disposable containers, network, volumes and fixtures were removed. No existing application container, volume, local environment file, real OAuth file, Keychain item or provider account was changed. No Google consent or live provider request was performed. No application code/UI changed; full suites, image rebuilds, browser verification and remote CI were not run for this packaging-only fix.

## TaskNotes helper with declared Compose file secrets — 2026-11-17

The helper's deployment-context validator previously accounted for volumes and tmpfs but not Compose secrets, so the legitimate Google OAuth file bind was rejected as an unexpected backend mount. It now resolves backend secret declarations against top-level file-secret definitions and requires exactly one matching read-only bind at each canonical container target. Exact canonical host sources and the existing macOS-only `/host_mnt` alias are supported. Unknown/non-file/external secrets, missing/duplicate/writable/mismatched mounts and colliding/noncanonical targets remain rejected; secret contents are not read by the helper.

Real CLI verification used disposable project `cos-tasknotes-secret-b999424e`, the existing backend image, new isolated data/credential volumes, synthetic task/archive folders, an empty CA directory and a synthetic mode-600 Desktop OAuth client. The complete explicit Compose/environment context included standalone, Google and an isolated image/CA override:

- `add ... --archive ...` recreated only the disposable backend, reached healthy and saved its source registration and last-known-good state. Docker inspection confirmed read-only task/archive/manifest and Google-secret mounts. Protected HTTP integration status still returned `client_configured=true` and no accounts.
- Unchanged `apply` succeeded without changing the backend container identity.
- Changing only the declared OAuth source file caused `apply` to fail before recreation; container identity, registry and last-known-good files were unchanged.
- Restoring the original declaration and running `restore` force-recreated the disposable backend successfully, with Google still configured. Startup logs contained normal application startup and no errors.

Disposable containers, network, volumes, registry and fixtures were removed. No real Brain/iCloud folder, provider credential, Keychain item, existing application container or volume was changed. No provider authorization, content acquisition or UI change was performed. The two supervised smaller-model workers owned helper implementation and regressions separately; the coordinator owned live verification and documentation.

The first host-helper suite run reported five errors across new positive subcases because their temporary fixture paths used macOS's noncanonical `/var` alias instead of resolved `/private/var`; all 11 existing tests passed. These were test-fixture failures, not a reason to relax source identity or canonical task-root validation.

After canonicalizing the new fixtures and replacing bare acceptance checks with persisted deployment outcomes, `python3 -m unittest discover -s backend/tests -p test_tasknotes_source_cli.py -v` passed all **14 tests**. New coverage includes six successful deployment subcases (default/relative/absolute secret targets with Linux exact sources and macOS exact `/host_mnt` aliases), Linux alias refusal and twelve unsafe/undeclared-secret cases. The known unrelated backend failures were not rerun; full application suites, browser checks, image rebuilds and remote CI were not run for this host-helper-only change.

## Explicit TaskNotes Compose context adoption — 2026-11-17

MR-001 identified that enabling the Google override after TaskNotes registration left the helper's pinned Compose file list behind the active deployment. The review's isolated check demonstrated both refusals: an explicit revised context differed from the private registry, while the saved context rejected the newly declared Google mount.

The host helper now exposes `adopt-context`. It requires an existing registry, a complete explicit context and the saved project's running backend. Only backend file-secret differences in rendered Compose configuration are allowed; project identity, project directory, interpolation env-file list and all non-secret configuration remain fixed. Candidate mount validation, registered source mounts, active manifest/folder access and backend health are checked before saving the revised registry and last-known-good context. Normal add/apply/restore retain their strict context checks.

Coordinator verification:

- `python3 -m unittest discover -s backend/tests -p test_tasknotes_source_cli.py -v` passed all **18 tests**. Four adoption regressions cover persisted contexts and source identities, subsequent apply/restore, no-op health validation, installation/configuration changes, unsupported secrets, missing/invalid context or registry, absent/wrong-project backends, mount/manifest drift and health failures. Tests replace only the Docker command boundary.
- Frontend typecheck, production build and both project-color tests passed. The first attempt found no installed `tsc`; `npm ci` installed the locked dependencies before the successful checks.
- Standalone source-free Compose configuration validated. Real CLI verification used Docker Compose 2.39.2 and disposable project `cos-context-701d291a`, the existing backend image, isolated data/credential volumes, empty synthetic task/archive folders, a synthetic mode-600 Google Desktop client and an empty CA directory.
- Registered TaskNotes before enabling Google, then started the same backend with its generated mounts and Google override. Adoption succeeded without changing the backend container identity, source tokens, manifest or generated override bytes. Both registry and last-known-good context recorded the revised file list.
- Subsequent `apply` used the saved context without repeated deployment flags and skipped recreation. `restore` force-recreated the backend while preserving source identities, the original named volumes and the read-only Google secret.
- Proposed project/security-gate changes and a mismatched secret source were rejected without modifying registry, last-known-good, manifest or generated override bytes or recreating the backend. With the backend stopped, adoption was also refused with saved files unchanged.
- After restore, HTTP health returned 200 with `{"status":"ok"}`; protected integration status returned 200 with `client_configured=true`, no accounts and a locked credential vault. Startup logs showed normal application startup without errors.

The supervised smaller-model worker owned helper implementation and regression coverage; the coordinator inspected the specification, ran checks, exercised the real CLI and updated deployment documentation. Disposable containers, network, volumes and synthetic fixtures were removed. No existing installation, real source folder, credential, Keychain item or provider account was changed. No provider authorization or content acquisition occurred. No application UI changed, so browser/layout checks were not repeated. Known unrelated backend failures were not rerun; full application suites, image rebuilds and remote CI remain outside this scoped verification.

## Apple Reminders — synthetic acceptance, 2026-11-28

Terra 6.1 Codex implemented the read-only provider; the coordinator verified the shipped API and UI independently with synthetic data. No existing installation or provider account was used.

- **55 backend tests passed** across Reminders, Daily Brief, task models, SQLite, backup and integrations API. Coverage includes populated-schema migration, restore purge, list isolation, stale and complete-empty results, and rejection of superseded uploads.
- Frontend typecheck, production image build and both project-color tests passed. Base and standalone Compose configurations validated. The disposable base stack reached healthy and returned source-free status before pairing. The macOS helper compiled with `xcrun swiftc`; `bash -n` passed for the setup script.
- The browser paired a synthetic helper and selected one of two lists. HTTP rejected an unselected upload and accepted a selected snapshot above the default nginx body limit. The Brief showed only the due-today and day +7 fixtures in their respective groups; the Today count was 1. The real task dialog showed list provenance and rendered the own notes as literal text; the Brief response omitted notes.
- An incomplete acquisition left the task and its notes visible as stale. Deselecting the list removed the Brief row, cleared the notes from an already-open dialog on refresh, and rejected the late upload. Disconnect revoked the helper token. The Polish card rendered in both themes at 390 px without horizontal overflow. Browser console and service logs had no unexpected runtime errors; no synthetic token, notes, list names or titles appeared in inspected logs.

Non-blocking UI finding: the detail dialog accurately marks the data stale, but the shared read-error detail refers to a file or directory even for an Apple Reminders read failure.

No Apple Reminders permission prompt, EventKit data access or LaunchAgent registration was performed. The live gates for macOS consent and LaunchAgent execution, source identity and date/recurrence behavior, and the end-to-end five-minute target remain open. Full backend suites and remote CI were not run; unrelated provider acceptance gaps are unchanged.

### Rebase onto Tasks workspace

The rebase preserves the `develop` work-window migration as schema 14 and appends Reminders as schema 15. All 24 focused Reminders, workspace and backup tests passed, including upgrade and restore of a populated schema-14 database with saved work windows and existing account data.

Both Compose configurations validated and the disposable base stack built and reached healthy. Three synthetic reminders appeared in Zadania by default; only the due-today reminder entered Daily Brief. The workspace retained the floating date and omitted notes from the list response; opening task details showed the notes. The workspace rendered in both themes at 390 px without page overflow. No live Apple access or timing was tested.

## GitHub classic PAT compatibility — 2026-11-25

- All 18 GitHub provider contract tests passed. A synthetic classic PAT with `repo` and `project` read a private-repository issue and its mapped Project status through REST reads and a GraphQL query. Missing `repo` and scoped OAuth-app substitutes were rejected; the existing fine-grained and `read:project`-only paths passed.
- An isolated running API with a synthetic GitHub boundary rejected a scoped OAuth-app credential (400), accepted the same classic PAT in both fields (201), and discovered a private repository (200). Status omitted token values; startup and API request logs contained no errors or credentials.
- Frontend typecheck, production build, and source-free Compose config passed. Orca showed the Polish scope guidance and advanced Projects field without horizontal overflow at desktop light and 390-pixel dark widths; the browser console had no entries.

No real credential, provider data, or existing CoS instance was accessed. Live organization policy, SSO and private Project access are not verified.
