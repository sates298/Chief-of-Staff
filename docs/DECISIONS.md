# Decisions

## 2026-11-03: Read-only Daily Brief (accepted)

The product presents information without changing tasks, events, or messages. Write actions require a separate approved design. The broader requirements are in `HANDOFF.md`. Amended on 2026-11-07: read-only applies to initial delivery; see the product direction entry below.

## 2026-11-03: React, TypeScript, Vite and FastAPI scaffold (accepted for this iteration)

These fit the preferred web/Python direction and provide a small typed UI and API. A static nginx server serves the production frontend and proxies API requests, avoiding cross-origin setup. This does not settle future deployment or integration architecture. Alternatives include other frontend build tools and Python frameworks; the scaffold has no existing application stack to preserve.

## 2026-11-03: Manual theme selection (accepted)

Light is the default; a local browser preference persists an explicit dark or light choice. No account or server storage is needed.

## 2026-11-03: Separate product navigation from section jumps (superseded)

The sidebar contains product destinations, beginning with Daily Brief. A compact in-page selector links to its seven sections. This keeps the sidebar available for future capabilities without presenting unimplemented destinations; native hash links keep sections directly addressable.

## 2026-11-03: Manual scrolling within Daily Brief (accepted)

The sidebar retains the Daily Brief destination. Its sections are reached by scrolling, without a separate jump control. Section IDs remain available for ordinary browser links.

## 2026-11-05: Daily task groups and colored project names (accepted)

Retain all seven Daily Brief sections and their existing grid order. Rename the priorities panel to `Zadania`. Present daily work under `Na dziś`, with collapsed `Jeśli będzie okazja` and `Nadchodzące` groups. A local project filter applies to all task groups. Project identity is shown by the name and a consistent text color, without coloring entire task rows or their backgrounds.

Workflow status is independent of daily intention. Preserve the distinction between a deadline, the user's explicit plan, and a CoS suggestion. Neither `todo` nor `in progress` creates a planned date. Amended on 2026-11-09: In progress explicitly qualifies for Daily Brief Today as display policy; the approved TaskNotes grouping is in the [task plan](plans/TASK_PLAN.md#6-daily-brief-and-detail-behavior).

## 2026-11-05: Explicit sample view for reviewing the layout (accepted for this iteration)

The approved visual preview contains illustrative data, while the scaffold has no connected sources. Keep the normal view empty/unavailable and provide an opt-in, clearly labeled sample view at `?demo=1`. Fixtures demonstrate all seven sections and the task interactions without claiming real accounts, generated briefings, or synchronization. The health indicator continues to report actual API reachability independently. This does not authorize provider integration, AI calls, or task mutations.

## 2026-11-06: Canonical domains and separate provider adapters (accepted direction; not implemented)

Use minimal, extensible provider-independent Task, Calendar, CalendarEvent and EmailMessage models. Keep source account/collection identity separate from optional CoS Project identity; do not force all categories into one generic Container or treat daily intention as workflow status. Daily Brief projects canonical data rather than defining provider schemas.

Rationale: replaceable integrations and reusable data outside the first dashboard. Consequence: adapters normalize source semantics, while unknown fields remain explicit; the sample frontend types are not canonical contracts. See [shared contracts](plans/SHARED_CONTRACTS.md) for proposed technical details and gates.

## 2026-11-06: Domain roadmap scope and first connected delivery (accepted planning choices; not implemented)

Create scaffold-first plans with a roadmap through connected operation and later MVP capabilities. Target local single-user Docker with SQLite. Start tasks with TaskNotes, email with Gmail / Google Workspace, and calendars with Google before iCloud. TaskNotes access was undecided at this checkpoint; superseded by the 2026-11-09 TaskNotes MVP decision below.

Defer AI from initial delivery. Narrative generation and AI suggestions must remain unavailable, not fabricated; a non-AI morning baseline is a separate unresolved decision. This is not a claim that the full AI-powered product is delivered. Provider data access/acquisition, provider schemas, content retention/deletion, date/grouping/relevance rules and subsequent providers require their documented decisions/evidence; credential protection for local Google account authorization is a separate accepted implementation.

Rationale: deliver one coherent read-only system incrementally without choosing unknown access methods or AI technology. Consequence: four compatible plans share one architecture and dependency graph; a selected first-provider blocker prevents declaring the connected milestone complete. See [Daily Brief rollout](plans/DAILY_BRIEF_PLAN.md#9-dependencies-decision-gates-and-rollout).

## 2026-11-07: Integrated source-free Daily Brief implementation record (historical)

At the earlier scaffold gate, the code provided the source-free `GET /api/daily-brief` read model, normal-mode UI consumption, and configuration/SQLite/read-snapshot portion of BRIEF-03. SQLite stored typed domain records and scoped source state; provider adapters, acquisition, scheduler, credentials, classification policy, generated summary, and morning baseline were not part of that checkpoint. Task rows without approved mapping rules remained visible in a pending-rules diagnostic outside the three product groups.

Coordinator verification of that scoped scaffold passed: backend behavior, frontend typecheck/build, actual HTTP/UI, Compose, SQLite process restart and Docker volume persistence. Exact evidence and remaining limits are in [verification](VERIFICATION.md#integrated-backend-scaffold--2026-11-07); no live-provider access or acquisition was tested.

## 2026-11-07: Warsaw timezone and faithful calendar presentation (accepted)

Use Europe/Warsaw as the default application timezone in local development and Compose, with a valid IANA override through COS_TIMEZONE. Empty or absent environment values retain the default. Compute real local-day boundaries rather than a fixed UTC offset; persist instants in UTC and keep all-day values date-only.

Calendar readiness and exact empty counts require complete coverage of the requested day. Preserve canceled, tentative, confirmed and unknown source statuses visibly without deciding an event-exclusion policy. Render all-day spans as single dates or inclusive display ranges while leaving the canonical exclusive end unchanged. Refresh windows, source selection, meeting/conflict rules and other existing gates remain unresolved.

## 2026-11-07: Credential storage and Google account scope (accepted; implemented, coordinator verification pending)

Store Google refresh tokens encrypted (AES-GCM) in opaque per-credential files on a dedicated volume separate from SQLite, never in SQLite, environment values, logs, images or git. Associated data binds the Google credential identity and format version. The random 256-bit encryption key lives in the host macOS Keychain and is delivered via stdin to a restricted temporary file in backend tmpfs; the app consumes and unlinks it on the next credential operation and caches the key only in memory until restart. Key creation is explicit and never replaces an existing item. The backend runs non-root with 0700 directories and 0600 key/client/credential files. The Google Desktop client JSON is an optional gitignored Compose file secret; the base app remains usable without it or the key.

Use Google Desktop OAuth authorization code flow with PKCE S256, fixed explicit loopback callback, short-lived single-use state/nonce bound to a browser-local session, and maintained Google OIDC verification. The only requested scopes are `openid`, `email`, `https://www.googleapis.com/auth/calendar.calendarlist.readonly`, and `https://www.googleapis.com/auth/calendar.events.readonly`; no profile, Gmail, or write scope. `sub` is the verified stable account identity; email is display metadata. Access tokens remain memory-only; refresh is on demand. Google authorization metadata is separate from a future Calendar/Gmail `Connection` or `SourceState` and does not mean a source is selected or synchronized.

Support multiple Google accounts. Initial live validation on a personal account is sufficient. Company/Workspace authorization requires employer permission and compliance with Workspace admin policy. A prior Google OAuth Testing-mode refresh-token duration caveat must be rechecked against current Google policy before selecting an app publishing mode. Gmail scopes, content access and all provider data acquisition require separate milestone approval.

Disconnect is account-wide: stop local use, remove local credentials, then attempt bounded Google revocation; if remote revocation is unconfirmed, show a persistent notice and the official access-management link. Revocation may affect other clients in the same Google project. Permanent key loss is not automatically recovered: an explicit confirmed reset requires affected accounts to reconnect and old Google grants to be manually revoked. Key backup/recovery remains deferred.

Key creation is fail-closed: `init-key` may create a missing Keychain item only after the running backend's fixed non-root Compose check proves the private credential directory is empty; any existing entry, including staged ciphertext, or an inspection failure refuses initialization. A confirmed `reset-key` stops the backend before changing Keychain and starts it locked; a stop failure leaves the Keychain item unchanged. Re-delivery of the same cached key is idempotent and consumes the handoff; a different staged key is consumed, drops the cached key reference, and leaves the backend unavailable until restart.

Reconnect may reuse an omitted refresh token only when the previous authorization was `connected`, its encrypted token is readable, and one bounded Google refresh returns an unexpired access token. `invalid_grant` transitions to `reconnect_required`; transient validation failure does not report reconnect success. `reconnect_required`, `policy_blocked`, and `staging` require a fresh refresh token. Granted scopes and credential usability are separate states; Integracje avoids a positive usable status when credentials are locked or unavailable, and Google authorization still does not mean Calendar synchronization.

A reconnect that returns a new refresh token replaces the stored one without revoking the previous token, because Google revocation is grant-wide and would also invalidate the new token. The superseded token is unreachable after the atomic file replace and ages out under Google's limit of 100 refresh tokens per account per OAuth client.

OAuth failures after consent may leave a Google permission. CoS does not automatically revoke discarded grants because Google revocation is project-wide and can interrupt other working CoS accounts; Integracje links to Google's access-management page. Disconnect invalidates pending flows for the target account and unbound Add Account flows while preserving other accounts' bound flows. It removes local credentials even when locked or unreadable, attempts remote revocation only when a readable token is available, and preserves the unconfirmed-revocation notice across reconnect.

The local management status GET requires the exact `X-CoS-Request: integrations` header before allocating a browser session; no CORS is enabled, and the bounded session limit returns capacity failure instead of evicting valid sessions. Status and successful authorization-start responses renew the cookie. The existing global lock serializes low-volume single-user callback, refresh, and disconnect operations as an accepted tradeoff; no concurrency framework is introduced.

Still open: independent credential verification; a user-owned OAuth client and human consent; employer/admin permission for Workspace; actual Calendar SQLite/volume and private backup-destination safeguards. Calendar fields and bounded retention are approved, but no live events were accessed. TaskNotes cache/body/deletion and manual backup policy were approved separately; its exercised privacy/access evidence is recorded in verification. Gmail content/retention and credential-key recovery remain separate gates.

## 2026-11-07: Product direction beyond the read-only Daily Brief (accepted direction; not implemented)

Deliver the connected, read-only, non-AI Daily Brief first. Afterwards, the product may grow into a cross-provider task workspace, a personal daily plan stored in CoS, selected manual task actions, Busy-block calendar automation and AI assistance, in the order given in the [roadmap](ROADMAP.md). The source systems stay authoritative; CoS is not a replacement task manager or mail client.

Each write capability needs its own approved design before implementation: provider write interface, minimal permissions, allowed operations, concurrency/failure handling, readback verification and privacy limits. Read access approved so far does not imply write access. AI may only propose; mutations run through a separate validated execution path that AI cannot reach. How write credentials are separated from the read-only grants is an open decision.

## 2026-11-09: TaskNotes-first read-only MVP (accepted requirements; not implemented)

TaskNotes precedes Calendar acquisition as the first connected provider slice. Read all non-archived tasks from a locally configured read-only task directory, including subfolders, without requiring Obsidian to run. Exclude the user's configured auto-archive folder, not completed tasks by assumption. Filename is the source ID: renaming is explicitly accepted as a new task. Actual source settings, uniqueness, task recognition and Docker/iCloud read access still require discovery; macOS denied the attempted directory inspection.

Approve provider-neutral task attributes and projects as specified in [the task implementation plan](plans/TASK_PLAN.md#3-unified-task-and-project-contracts): single optional Project, optional deadline/priority, Backlog/Todo/In progress/Done/Canceled, preserved original values and a separate blocked flag. Explicit TaskNotes blocked maps to Backlog + blocked; dependency blocking preserves workflow stage. Distinct TaskNotes project references automatically map to separate CoS Projects; no cross-provider name-based merge.

Approve the [Daily Brief rules and task metric](plans/TASK_PLAN.md#6-daily-brief-and-detail-behavior), full own-body task details with source navigation, one-minute visible refresh and independent Integracje source status. No linked/embedded/project note bodies or blocker/dependent lists. No source mutations, AI, task workspace or additional providers are included.

Current non-archived task metadata/bodies may be cached without version history. Verified archival/deletion removes the live cache; failures preserve stale data, not fake deletions. Manual local SQLite backup/restore is sufficient for MVP; snapshots retain removed content until user deletion. Read-only access, local privacy safeguards and actual backup/restore remain pre-import evidence gates; this decision does not authorize Calendar/Gmail content or credential-key recovery.

Rationale: deliver useful real task data on the existing dashboard while preserving source ownership and reusable task contracts. Consequences: file rename loses identity by design, full bodies require safe detail-only presentation, and both acquisition and frontend refresh must satisfy freshness. The [task plan](plans/TASK_PLAN.md) distinguishes approved requirements, proposed implementation choices and remaining technical evidence.

## 2026-11-07: Read-only Google Calendar MVP scope and rules (accepted; implementation verification pending)

Deliver a real read-only Google Calendar vertical slice, provider-independent canonical calendar/event contracts and identical future iCloud consumer contracts. Permit local CoS settings and correction metadata, but never write provider events. Defer iCloud/family access, full calendar time-grid, AI, and automatic Busy-block create/update/delete. Do not fabricate connected sources.

Select calendars explicitly per authorized Google account; account authorization is not selection. Acquire a complete bounded window from local day -7 through +30 days, every 120 seconds, and treat data stale after 300 seconds. Retain only operational cache intersecting the rolling window plus bounded identifiers/observations required for local decisions and cancellation/reschedule warnings. Successful complete reconciliation commits independently per calendar; partial failure cannot delete unseen content or advance coverage. Explicit cancellation evidence remains distinct from no-longer-in-window, and a source generation guard prevents clear-data races.

Occurrence identity uses stable provider source scope and original recurrence identity. Verified equivalence copies (Google iCalUID plus original instance identity) group; title/time matches never do. Event equivalence and directed many-to-many reservation links remain separate relations. Busy marker default is the case-insensitive literal `busy`; automatic reservation requires full containment across selected participating calendars. Manual occurrence/series decisions, including negative decisions, override inference until reset.

`metrics.events` is the headline count for distinct main accepted/provisional commitments; context, declined optional and excluded events have separate views/counts. Attendance and busy/free are independent; unknown remains unknown, and tentative/unanswered can cause possible conflicts only. Conflicts deduplicate source copies and suppress only a linked block's direct redundant comparison while preserving its full interval for unrelated conflicts. Count certainty and source freshness remain separately visible.

Calendar content acquisition requires `COS_CALENDAR_DATA_ENABLED=true` and explicit operator attestation `COS_CALENDAR_BACKUP_READY=true`; both default false. These switches do not prove that the host volume or backup destination is private. Before enabling them, verify local storage permissions and a private backup/restore location. No OAuth consent, live content access, or employer approval is performed by this implementation task.

## 2026-11-10: Multi-account GitHub/GitLab issues before the Tasks workspace (accepted requirements and auth breadth design; implementation proposed)

Advance GitHub.com, GitLab.com and custom-domain GitLab issue integrations as the next read-only delivery after TaskNotes, before Calendar/Gmail acquisition. Select repositories explicitly per connection; guided authorization setup is acceptable. Provider API/permissions, employer/client content approval and quota feasibility remain evidence gates, not implied access authorization.

Authorization breadth decisions (approved 2026-11-10; design only): GitLab `read_api` is accepted with strict CoS repository allowlisting; CoS may acquire and persist issue content only for explicitly selected repositories, despite the credential's wider API reach. Guided OAuth setup or entry of a documented read-only personal access token is acceptable where instance policy permits; OAuth registration is not mandatory and no extra scope is assumed. GitHub user-owned Project reads may use `read:project`-only if necessary, accepting read access across Projects the user can access; classic `repo` and Project-write scopes remain prohibited. Keep private issue access separately restricted, and prove cross-grant identity and Project-status-to-issue mapping before claiming compatibility; organization GitHub Apps remain a candidate after API and owner/SSO proof. These approvals decide scope breadth only; they do not establish actual grants, host/query compatibility, employer/client permission, source coverage or quota feasibility.

Import all accessible unfinished issues assigned to any explicitly connected personal identity on the same instance or unassigned; assignment to the user plus colleagues qualifies. One source issue produces one task across credentials; distinct hosts/providers never merge by names/emails. Select one authoritative workflow per repository and explicitly map statuses. Only In progress issues enter Daily Brief; Todo/Backlog remains cached even when dated, without changing TaskNotes' grouping. Missing/unmapped workflows permit import but not brief inclusion and require visible diagnostics.

Cache metadata and complete own descriptions locally, without comments, attachments, linked-content acquisition, AI access or source mutations. Source closure OR mapped Done/Canceled means finished. Verified completion, reassignment outside eligibility or source deletion removes the cached task/body; acquisition/permission failures preserve stale cache. Deselect/disconnect purges only content no longer covered by another selected connection, and disconnect removes its local credential. Shared CoS projects, unrelated tasks and existing backups survive.

Explicitly map repositories to existing/new CoS projects. Target automatic healthy source-change visibility within five minutes, including the open dashboard. Prepare canonical data/read boundaries for the later all-source Tasks view; do not add that screen, personal planning or actions now.

The [implementation plan](plans/ISSUE_INTEGRATIONS_PLAN.md) separates accepted requirements from proposed instance-owned identity/storage, credential/network lifecycle, provider slices and integrated verification. It records the approved GitLab `read_api` and GitHub `read:project` breadth design while preserving existing Google/TaskNotes IDs; actual grants and host/query coverage remain open. The prior independent ISSUE-01 gate failed on schema, frontend phase-label and migration-fixture defects; corrective changes are assembled for verifier retry. No live account discovery, provider connection or source/runtime acceptance is claimed.

## Issue integration implementation status and final verification policy — 2026-11-11
 
The 2026-11-10 accepted GitHub.com/GitLab product and authorization-breadth decisions above remain unchanged. ISSUE-00–06 code is present in the current worktree as ASSEMBLED / UNVERIFIED; this is not evidence of provider authorization, source compatibility, content permission, working Project/board status, or live acquisition. GitLab `read_api` plus strict CoS repository selection, GitHub's optional `read:project` credential, manual PAT entry, employer/client content permission, and cross-grant limitations remain as recorded in the [issue plan](plans/ISSUE_INTEGRATIONS_PLAN.md).
 
The revised execution policy is no intermediate verifier acceptance/fix loops. Exactly one final independent `@vision` pass will report failures without automatic repairs. Earlier failed and incomplete findings remain history and are not reclassified as passes. The coordinator will append the actual final result; this entry does not anticipate it.

## 2026-11-25: Opt-in classic GitHub PATs (accepted)

The user approved entry of a classic GitHub PAT with `repo` even though it may grant writes and access to more repositories than CoS imports. This supersedes the classic-scope prohibition in the November 10 decision for GitHub only. A repository-limited, read-only fine-grained PAT remains recommended. The same classic PAT can be supplied in the optional Projects field if it also grants `read:project` or `project`; the existing `read:project`-only alternative and same-human check remain.

This is credential compatibility, not permission to mutate GitHub or access live work data. CoS still imports issue content only for selected repositories, uses read-only provider operations, and encrypts credentials outside SQLite. GitHub organization token policy and SSO, and permission to cache employer/client data, still apply.

## 2026-11-29: Task workspace filters and shared SQLite reads (accepted design; implemented, initial independent verification failed)

Approve the [workspace refinements](plans/TASK_WORKSPACE_REFINEMENTS_PLAN.md): a timezone-aware today column, source multiselect, consistent task facts in existing persisted readers, and removal of the workspace-specific issue flag, including its restriction on existing local work-window planning. Source selection and provider access/eligibility remain authoritative; no external write or additional live access is approved.

SQLite is the shared source of truth. Task workspace, Daily Brief, and details retain independent requests and per-request transactions. Small timing differences between reads are accepted. Exact same-revision display across views/tabs is unnecessary; do not introduce a paired-response endpoint, shared browser snapshot, or navigation rewrite. Daily Brief keeps its relevance rules and optimized subset reads; the workspace can inspect the broader eligible cache. GPT-6.1 Terra completed implementation and reported passing basic self-checks; independent acceptance remains a separate explicitly selected phase. Task details preserve their existing observation/freshness visibility rules while sharing effective workflow status with the other readers.

The user selected GPT-6.2 Sol for initial independent verification. It returned FAIL with TW-01 through TW-04; [the report](TASK_WORKSPACE_VERIFICATION.md) records query scope, freshness wording, narrow layout and supported-setting documentation defects, passing runtime cases, and environment limits. This does not reverse the accepted design. No repair round was started; repair round remains 0.

The user subsequently approved repair round 1. The four corrections are implemented and await independent recheck. [Repair handoff](plans/TASK_WORKSPACE_REFINEMENTS_PLAN.md#repair-round-1)
