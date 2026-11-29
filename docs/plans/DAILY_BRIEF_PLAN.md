# Daily Brief functionality implementation plan

Updated: 2026-11-13. BRIEF-01/02, typed snapshots, selected-inbox TaskNotes acquisition/details/refresh/backup and gated Calendar agenda/API/settings/acquisition are implemented at their recorded scopes. Real TaskNotes timing/iCloud/additional formats and live Calendar access remain open. Issue setup/read/sync/projection is an unaccepted candidate; its approved P1 fixes passed scoped checks before rebase, not current combined-checkout acceptance. Calendar gates default off; Gmail and full cross-domain BRIEF-04/05 remain incomplete. See [verification](../VERIFICATION.md). Functionality prefix: BRIEF.

## When to read this doc

When implementing the first product API/UI, shared acquisition foundation or cross-domain rollout. Read the shared contracts first, then use the domain plans for source-specific work.

## 1. Goal and delivery scope

Make Daily Brief the first working product functionality on the shared domain foundation, not the owner of provider-specific source schemas. Deliver a real empty-state API/UI first, then shared SQLite/configuration/sync infrastructure and real calendar/task/email slices, followed by a connected operational delivery. AI is explicitly deferred from initial delivery.

Use [shared contracts](SHARED_CONTRACTS.md) for authority, identity, source state, configuration, persistence, milestone order and ownership. Domain producers: [email](EMAIL_PLAN.md), [tasks](TASK_PLAN.md), [calendars](CALENDAR_PLAN.md). These are one dependency graph, not four independently deployable systems.

User-selected initial providers: TaskNotes via an approved read-only task directory, Gmail / Google Workspace, and Google Calendar (both intended accounts and selected calendars). TaskNotes preceded Calendar acquisition; follow the [task MVP plan](TASK_PLAN.md) for its source evidence and scope. On 2026-11-10 the user advanced [GitHub/GitLab issue integrations](ISSUE_INTEGRATIONS_PLAN.md) as the next task-provider delivery before Calendar/Gmail, but not the later Tasks view. iCloud and Reminders remain subsequent work. Preserve seven sections, Polish UI, themes, read-only controls and opt-in sample mode. Local single-user Docker and SQLite remain selected; no source mutations/public hosting.

Initial operational delivery has no generated AI narrative or CoS suggestions. Email relevance can use only approved deterministic rules or remain explicitly uncertain. Changes since morning stays unavailable until BRIEF-G01 approves a non-AI baseline or later briefing-generation baseline. Retaining unavailable sections is intentional; do not call the full AI-powered product vision delivered.

## 2. Current state and confirmed decisions

`backend/app/main.py` retains independent health and metadata-only `GET /api/daily-brief` over consistent typed snapshots; samples stay frontend-only. TaskNotes owns its lifecycle-managed read-only reader, complete own bodies, reference-only archive metadata and detail/status APIs. Calendar adds a gated Google adapter, explicit selection, lifecycle sync, local rules/decisions and cached agenda/detail/settings. Issue code adds explicit connection/repository/workflow selection, independent acquisition/coverage, instance-owned cached tasks and read-only details. Google OAuth is identity/consent, not source selection or readiness. Provider I/O stays outside GETs; Gmail/generated briefings remain absent.

Keep the existing FastAPI/Uvicorn runtime, pinned requirements convention, Vite/nginx same-origin /api proxy and loopback Compose publication. Existing technical preferences are not reasons to replace working infrastructure. The historical scaffold and task-layout plans remain records of already implemented UI scope.

## 3. Canonical model and semantics

Daily Brief is a read model over canonical Task, Calendar/CalendarEvent and EmailMessage records; it is not a fourth source of truth. Provider details stay in adapters; source facts stay distinct from assessments and formatting.

Proposed DailyBrief response fields:

| Field | Contract |
| --- | --- |
| date, timezone | Local date and IANA zone for this brief; null only in genuinely unconfigured scaffold mode |
| assembled_at | Captured response assembly time; never called sync or generation time |
| sources | Shared scoped SourceState records for participating domains |
| projects | Referenced canonical Project identities/display metadata |
| active_task_project_ids | Sorted unique project IDs with any selected cached task not Done/Canceled, before Daily Brief date/status grouping. Includes hidden Backlog, later deadlines and conservatively unknown statuses; empty without matching tasks. Drives browser-local reusable task-project colors, not actionable counts |
| summary | Section with nullable narrative and generated_at; initially disabled with reason ai_deferred and no generated timestamp |
| metrics | Named `events`, `context_events`, `optional_events`, tasks, important_messages and alerts using the shared Metric contract; no `meetings` alias |
| timeline | Section of chronological `AgendaData`: main commitments, context, optional/declined, excluded recovery, conflicts, counts/uncertainty and coverage/freshness |
| tasks | Three product groups today/optional/future with stable IDs and independent status/deadline/plan/blocked/priority facts. TaskNotes grouping/counts stay in TASK_PLAN. Issue policy adds only selected, open, eligible, authoritative mapped In progress to Today; issue Todo/Backlog stays outside every group even when dated. Unknown issue assignment/workflow prevents exact counts, not a backlog dump in pending_rules. Descriptions remain detail-only; see ISSUE_INTEGRATIONS_PLAN for acceptance gates |
| attention | Section of factual findings with stable IDs and references to affected canonical items |
| messages | Section of selected message projections and explicit assessment categories |
| changes | Section with baseline_id?, baseline_at? and factual change entries; unavailable without an approved baseline |

All product sections use one Section<T> convention: data, availability, stale and optional reason_code. Availability uses exactly the shared values; source details remain in sources and sections reference the relevant scope identities. Empty collections are not enough to describe source availability. Source state is not inferred from the content count.

For a source-free configuration: sources/projects/items are empty, sections are not_configured, metrics have value=null and availability=not_configured, summary is disabled with reason ai_deferred, and changes is not_configured with reason morning_baseline_unavailable. Never emit fixture content, a fake connected account, generated_at, last_success_at or a successful baseline. When a user configures real Calendar sources, the same read contracts report truthful freshness and coverage; sample records never populate normal mode. Explicitly unconfigured programmatic mode may still return null date/timezone and cannot claim a local-day calendar timeline.

Named numeric metrics are not formatted Polish strings or positional arrays. `metrics.events` counts distinct main accepted/provisional commitments only; contextual and optional counts are separate, linked blocks add none. Partial observations are labeled partial and count certainty is independent of freshness. Unknown source participation/availability is not silently classified as accepted/free. The Polish headline is `Wydarzenia`; old `metrics.meetings` is removed rather than aliased.

The UI uses project IDs and stable item IDs; names and titles are never React/data identity. Canonical deadlines/plans remain independent facts, allowing multiple badges instead of an exclusive kind. Polish display fallbacks do not alter canonical records.

## 4. Boundaries and file ownership

The [2026-11-29 workspace refinement](TASK_WORKSPACE_REFINEMENTS_PLAN.md) keeps Daily Brief, workspace and detail requests independent over the shared SQLite cache. Each read is internally consistent; updates between requests can temporarily yield different versions. Shared eligibility/status semantics prevent reader-specific task facts. Daily Brief retains its approved relevant subset and metadata-only output, including mapped In progress issues only. The removed workspace issue flag does not replace provider selection/access controls or authorize acquisition.

The integrator owns runtime composition, configuration, common/project contracts, migration ordering, persistence/read lifecycle, Daily Brief models/service, API composition, frontend integration, deployment and shared docs. TaskNotes adapter/reconciliation/details and Calendar adapter/acquisition/decisions are implemented in their domain modules. Coordinate shared writes and migrations explicitly; live source access remains gated by each domain's requirements.

Daily Brief composes consistent SQLite snapshots and deterministic rules with a captured clock. It performs no provider I/O or LLM calls from GET requests. Calendar settings/detail mutations write only local CoS metadata under shared local browser session/Host/Origin/CSRF protections. Do not add a generic registry/repository/event bus.

## 5. Configuration and acquisition

- Typed application timezone, SQLite, TaskNotes source selection/mappings and Calendar per-account/calendar selection are implemented. Google identity is separate from credentials and capability-specific health.
- SQLite migrations preserve source uniqueness and consistent snapshots. Short write transactions reconcile one complete scope and checkpoint; no provider I/O occurs inside them. Incomplete reads preserve cache and successful coverage.
- TaskNotes uses bounded read-only acquisition and a lifecycle-managed refresh service. Calendar uses bounded complete rolling-window reads every 120 seconds, 300-second freshness, independent per-calendar reconciliation and cached GETs.
- Calendar gates `COS_CALENDAR_DATA_ENABLED` and `COS_CALENDAR_BACKUP_READY` default false. Operators must verify actual private storage/backup; readiness is an attestation. Restore validates private schema/integrity, expires Calendar content and marks enabled coverage pending/stale.
- Calendar disable hides cached data; explicit clear invalidates pending commits and removes content/decisions. Busy rules use selected participating calendars, literal `busy`, and full containment; equivalence and directed reservation stay separate, with multiple-block relationships and explicit uncertainty.
- Logs contain safe IDs/error classes, never credentials, titles, bodies or vault data. Gmail remains future work. No AI runtime, vector store, Redis, Celery, arbitrary rule builder or full calendar grid is introduced.

## 6. Daily Brief interface

Initial HTTP surface:

- GET /api/health: preserve HTTP 200 and {"status":"ok"}; process reachability only.
- GET /api/daily-brief: current configured local day, server-selected timezone, typed response above. Initial API has no historical/future-day query promise; current source snapshots are not historical archives. Add date navigation only with defined coverage/history semantics.

The TaskNotes MVP also adds persisted read-only task details and independent TaskNotes integration status as specified in [TASK_PLAN](TASK_PLAN.md#6-daily-brief-and-detail-behavior). Its source acquisition is independent of these GETs. Automatic frontend refresh, safe detail presentation and failure/removal states are part of that slice, not an additional task workspace.

A healthy API can return HTTP 200 with partial/unavailable domain sections because provider failures are represented explicitly. A failure to read the application database/service is a real API failure, not a fabricated source-free success; choose a safe 5xx response and let the UI show request failure while preserving clearly labeled cached presentation if implemented. Unknown routes remain JSON 404 through nginx, not SPA HTML.

Normal mode fetches the product endpoint, validates its boundary and displays loading, failed, empty, disabled, partial, stale and ready states distinctly. A product-fetch retry retries the read only, never starts sync or generation. Health remains an independent signal. API failures must not silently fall back to sample data or pretend no sources were configured.

Sample mode remains opt-in, explicitly labeled and frontend-only. Shared display components may render fixtures, but their sample provenance is never confused with sources/freshness. Switching to normal mode resets project filtering and consumes real response state. Frontend consumer types must be migrated together; no alias that keeps the old misleading Task.kind/metrics:string[] contract alive in normal mode.

Domain responsibilities and metric definitions:

| Section/metric | Producer and rule boundary |
| --- | --- |
| Timeline / `events` | Calendar supplies local-day occurrences and distinct accepted/provisional count; context/optional/excluded counts and source-copy/conflict policy remain separate |
| Tasks / tasks | TASK-04 supplies TaskNotes groups/counts. The issue candidate adds only selected, open, eligible, mapped In progress; counts unique Today IDs before project filtering, preserves unknown/partial coverage, and adds neither a Tasks workspace nor changed TaskNotes grouping |
| Messages / important_messages | EMAIL-04 supplies selected messages and assessments; EMAIL-G02 decides relevance/count semantics |
| Attention / alerts | Deterministic approved calendar/task/email findings; deduplicate by stable finding/item identities; unknown rules/coverage remain visible |
| Summary | No narrative or timestamp until later approved generation |
| Changes | No before/after claims until a persisted, explicitly identified baseline exists |

Each metric covers its approved source/query scope, not just the number of currently rendered rows. Task project filtering scopes task groups only, as in the existing UI; overview totals do not silently change with it. Attention must not count one issue twice because two sections reference it. Initial factual rules cannot make unsupported claims such as an unread email necessarily requiring a response.

## 7. Implementation milestones

### BRIEF-01 — Shared contracts and honest product endpoint

Implementation status: response models and source-free composition are implemented; behavioral tests and actual direct/proxy HTTP checks passed. See the verification record for scope and evidence.

- Objective: establish the first real product API without pretending providers exist.
- Scope: shared minimal source/time/project types and response schema; organize routes; compose genuine source-free state; keep health/proxy behavior. Record reason codes and schema decisions for domain owners.
- Dependencies: shared planning agreement only. No live account, database or AI required; domain model definitions can proceed from the same shared contract without a circular dependency.
- Acceptance: actual HTTP response has all seven sections and named unavailable metrics, no sample/private content or invented timestamps/accounts; unset timezone is explicit; health unchanged and unknown API routes still fail.
- Verification: focused tests of availability/serialization boundaries and actual running HTTP responses directly and through the proxy. Record OpenAPI shape and sanitized startup/request logs.

### BRIEF-02 — Normal frontend consumes Daily Brief

Implementation status: normal-mode fetch, runtime response validation, availability/request states, sample isolation, and three product task groups plus a pending-rules diagnostic are implemented. Typecheck/build and actual desktop/narrow browser checks in both themes passed, including real storage failure and read-retry recovery.

- Objective: prove the end-to-end product read boundary before connecting accounts.
- Scope: replace hardcoded normal-mode product data with the response, migrate presentation types/keys, preserve layout/themes/filter/disclosures/sample isolation and implement honest loading/error states.
- Dependencies: BRIEF-01; domain first-provider adapters are not required.
- Acceptance: all sections reflect API availability; failed product read is not displayed as a successful empty account; health still reports reachability only; sample mode remains labeled and never becomes an automatic fallback; no provider write controls appear.
- Verification: existing typecheck/build and actual browser desktop/narrow in light/dark, normal/sample switching, product API failure/recovery and unknown-route proxy behavior. No new UI tests solely to pin wording/wiring.

### BRIEF-03 — Shared persistent acquisition foundation

Implementation status: typed SQLite persistence, consistent snapshots, Calendar migrations/records/selection/decision storage, bounded reconciliation, lifecycle scheduler and private backup/restore utility are implemented in code. Calendar content gates remain off by default; restore/storage and acquisition verification are pending. The earlier Google credential verification record is separate and does not establish current Calendar verification or live access.

- Objective: support real domain slices with one coherent configuration/storage/sync implementation.
- Scope: shared SQLite schema/migrations/read snapshots, account/connection/project mapping, persistent volume, lifecycle-managed scheduler, per-scope source state/checkpoints and safe failures. Domain owners add their specific migrations/queries through this integration point.
- Dependencies: BRIEF-01, EMAIL-01, TASK-01, CAL-01; SH-G01; SH-G02-CREDENTIAL for authorized account management and SH-G02-DATA before provider-content operations. Provider verification can run in parallel.
- Acceptance: migrations work from clean/previous schema; restart retains IDs/state; consistent reads never combine half-committed scopes; incomplete acquisition cannot delete cache or mark successful coverage; process/scheduler ownership is explicit; backup/restore is demonstrated before real data reliance.
- Verification: focused persistence/transaction tests are authored; the independent verifier must cover migrations, isolation, retention, restore and source-clear races. No checks for this Calendar implementation were run in this task; live adapter smoke proof still requires consent, private storage/backup and account permission.

### BRIEF-04 — Connected operational delivery without AI

- Objective: deliver the first useful read-only Daily Brief from selected real providers.
- Scope: integrate Calendar-04 plus EMAIL-04 and TASK-04; configured polling/freshness, local-day agenda, task rules/filtering, message uncertainty, factual attention, restart and per-source failures. Calendar API/UI and sync code are implemented; no Gmail or TaskNotes sources are yet available. Summary remains visibly unavailable; changes remains unavailable unless an approved baseline exists.
- Dependencies: BRIEF-02, BRIEF-03, Calendar-04, EMAIL-04, TASK-04 and their required gates. TaskNotes access remains a real dependency, not assumed solved. Calendar live source access additionally requires verified local content/backup safeguards, user consent and any employer permission.
- Acceptance: only authorized selected sources appear in normal mode with correct IDs/date semantics/coverage; one failing source leaves others usable; data persists across restart; no fake AI output or baseline claims; no provider mutation; scope/policy decisions documented.
- Verification: authorized first-provider acquisition -> SQLite -> HTTP -> actual UI, source change/resync, restart, partial outage, sanitized logs and both themes/narrow layouts. No integration-wide exercise is claimed here.

### BRIEF-05 — Explicit later morning baseline and AI capabilities

- Objective: add the deferred analysis/change functionality without coupling generation to sync.
- Scope: first resolve BRIEF-G01 for any non-AI morning data baseline; independently resolve BRIEF-G02 for provider/model/privacy, classification/recommendations and generation schedule. Implement each approved capability as a complete vertical slice; this milestone does not authorize arbitrary AI calls.
- Dependencies: BRIEF-04 and explicit decisions for each sub-capability. BRIEF-G01 can be resolved earlier to bring a separately verified non-AI baseline into BRIEF-04; it must not be silently inferred from deferring AI.
- Acceptance: persisted baseline has ID, actual capture time and source coverage; changes compare stable IDs and normalized business fields, not observation timestamps; absence from incomplete sync is not deletion/completion. Approved generation records its own timestamp/input coverage; morning narrative remains accessible; sync never regenerates it automatically. AI recommendations/classifications are distinguished from source facts and user plans.
- Verification: deterministic baseline/change-boundary tests and actual capture -> source change -> sync -> HTTP/UI comparison; for approved AI, exercise the real selected runtime with permission, failure/unavailability, input privacy and safe output rendering. No fake response qualifies as generated output.

## 8. Acceptance and verification matrix

| Scenario | Required result |
| --- | --- |
| No connections / source-free scaffold | Real not_configured response and unavailable metrics, no sample content |
| Sources configured but first sync pending | Pending, not a fabricated empty successful day |
| Empty complete selected source | Ready empty data and valid zero where rules establish it |
| One source fails after success | Cached partial/stale data and correct last success; other sources still usable |
| Same Google account for email and calendar | Shared identity, independent scoped sync/authorization state |
| Date-only task / all-day or DST event | Domain meaning preserved through HTTP and Polish display |
| Product API request fails while health works | Reachability visible but product error is not hidden |
| Project filter / duplicate item titles | Filter by stable ID; no cross-project accidental identity or total changes |
| Restart / failed reconciliation | Persistent data/checkpoints; no false deletion or half-committed projection |
| AI/baseline not enabled | Honest unavailable sections with null narrative/generation/baseline metadata |
| Sample mode disabled | No illustrative task/event/message can leak into normal mode |

These are future implementation checks, not checks run while writing the plan.

## 9. Dependencies, decision gates, and rollout

Read the [shared dependency table](SHARED_CONTRACTS.md#7-cross-domain-milestone-order) and [shared gates](SHARED_CONTRACTS.md#8-open-decision-gates). Daily Brief owns integration order; it does not dictate unverified provider facts. Resolve user policy/security questions explicitly and inspect actual provider/source documentation for technical facts.

Recommended sequence:

1. BRIEF-01 and canonical EMAIL-01/TASK-01/CAL-01 from the shared agreement.
2. BRIEF-02 plus shared BRIEF-03; verify providers in EMAIL-02/TASK-02/CAL-02 as prerequisites allow.
3. TaskNotes acquisition/projection/details/UI slice first, including only the shared acquisition/backup infrastructure it needs. The user-selected next delivery is now ISSUE-00–06 for GitHub/GitLab; Calendar and Gmail follow under their own approvals. Issue delivery does not depend on Google acquisition or a Tasks screen; TaskNotes remains independent of credential unlock.
4. BRIEF-04 only when all selected first-provider slices and their policies work. A partially connected deployment may be used honestly but is not this milestone's completion.
5. Domain provider extensions and separately approved BRIEF-05 capabilities.

Do not overwrite current UI work or change the original handoff. Update README/architecture/decisions/verification when each actual milestone lands; distinguish planned commands and evidence from commands actually exercised.

## 10. Risks, extensions, and completion evidence

Risks: four domains inventing different IDs/status envelopes or schedulers; Daily Brief becoming a provider schema; misleading zero metrics; sync time presented as AI freshness; unknown grouping/classification hidden by empty lists; false claims of baseline changes; exposing local personal data through an unprotected deployment. Shared contracts, integrator ownership and explicit gates address these risks.

Extensibility: new adapters normalize into the same domain contracts; new screens consume canonical reads without importing Daily Brief response types; new attributes are typed and migrated locally; additional AI operations have independent privacy/generation policy. Revisit process ownership and database choice before multi-instance/multi-user deployment rather than adding speculative infrastructure now.

Completion evidence is milestone-specific: BRIEF-01/02 proves an API-connected scaffold; BRIEF-04 proves real first-provider read-only operation with SQLite and honest deferred sections; BRIEF-05 proves only the separately approved baseline/AI capabilities actually exercised. These levels must never be reported interchangeably.
