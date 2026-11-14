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
