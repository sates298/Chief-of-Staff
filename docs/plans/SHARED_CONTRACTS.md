# Shared architecture and contracts

Updated: 2026-11-13. Shared contracts, source-free Daily Brief, Google credential lifecycle, selected-inbox TaskNotes and gated Google Calendar are implemented at recorded scopes. TaskNotes' remaining live timing/iCloud/additional formats and Calendar storage/backup/consent gates remain open. The uncommitted issue integration candidate and its pre-rebase P1 evidence are preserved; no live issue source or current combined-checkout acceptance is claimed. See [verification](../VERIFICATION.md) for historical and post-rebase evidence.

This is the common contract for [email](EMAIL_PLAN.md), [tasks](TASK_PLAN.md), [calendars](CALENDAR_PLAN.md), [Daily Brief](DAILY_BRIEF_PLAN.md), and the separately staged [GitHub/GitLab issue integrations](ISSUE_INTEGRATIONS_PLAN.md). Read it before implementing any milestone. Domain plans use the same sections and milestone format: objective, scope, dependencies, acceptance, and verification. Technical details below are proposed implementation contracts unless identified as user-confirmed; unresolved choices are explicit gates, never assumed provider behavior.

2026-11-29 approved refinement: Tasks, Daily Brief and task details independently consume the same SQLite task cache, with a consistent transaction per request and shared issue eligibility/effective-status semantics. Read times may differ; exact cross-view/tab snapshot identity is not required. Workspace source multiselect controls presentation, and Daily Brief retains its relevance subset without serializing the whole backlog. Remove the former workspace-specific issue flag; provider selection/access requirements remain. See [scope and acceptance](TASK_WORKSPACE_REFINEMENTS_PLAN.md). Independent acceptance is pending.

## When to read this doc

Before implementing a domain model, adapter, persistence/sync change or Daily Brief milestone. This is the single home for cross-domain contracts; update dependent plans together if those contracts change.

## 1. Authority and delivery scope

Sources: [HANDOFF](../../HANDOFF.md), [agent instructions](../../AGENTS.md), [accepted decisions](../DECISIONS.md), [architecture](../ARCHITECTURE.md), [UI task specification](../TASK_LAYOUT_PLAN.md), and the user's planning decisions on 2026-11-06.

User-confirmed direction:

- One read-only system with provider-independent Task, Calendar, CalendarEvent, and EmailMessage models, separate provider adapters, and minimal extensible attributes.
- Source accounts/collections describe provenance; optional CoS projects describe organizational context across sources. Do not make a universal Container superclass.
- Plans start with scaffold work and continue through a connected operational delivery and subsequent MVP capabilities. On 2026-11-07 the user authorized the integrated scaffold across all four plans: canonical domains, shared configuration/SQLite foundation and a working Daily Brief API/UI. This supersedes the earlier documentation-only task, not the remaining live-access or product/security gates.
- Local single-user Docker; preserve loopback publication and same-origin API proxying. SQLite is the selected persistence engine for connected operation.
- TaskNotes is the first connected provider slice, ahead of Calendar acquisition. Its approved access is one configurable read-only task directory, not a whole-vault mount or Obsidian API. A separately approved exception reads only bounded status frontmatter for specific archived dependency targets within an explicit root/prefix; archive bodies, indexing and archived entity import remain forbidden. Follow the [TaskNotes MVP plan](TASK_PLAN.md) for requirements, source-evidence gates and implementation order. Gmail / Google Workspace is the first email integration. Google Calendar, including the two configured Google accounts when authorized, precedes iCloud.
- AI is deferred from initial delivery. No generated narrative, classification, or suggestions are fabricated. Initial operational delivery is not completion of the full AI-powered product vision.
- On 2026-11-10 the user selected GitHub/GitLab issues as the next read-only integration delivery, before Calendar/Gmail acquisition but without implementing the later Tasks view. The [issue plan](ISSUE_INTEGRATIONS_PLAN.md#1-outcome-and-boundaries) records accepted multi-account/host eligibility, authoritative workflow, content, purge, project and five-minute freshness requirements; exact provider authorization/live-access evidence remains gated.

Implemented code provides typed canonical domains, consistent SQLite snapshots, independent health and product API/UI. TaskNotes persists explicitly selected inbox metadata/own bodies and optional referenced archive frontmatter only. Calendar adds default-off gated Google acquisition, explicit selections, separate sync/freshness, deterministic relationships/relevance and cached agenda/detail/settings. Issue code adds instance-owned identity/coverage, encrypted manual-token management, explicit repository/project/workflow mapping, bounded readers, lifecycle scheduling and read-only detail/brief projection. OAuth/configured metadata never establishes ready sources; base configuration remains source-free. Gmail, morning baseline and AI stay unimplemented. Historical [scaffold](../SCAFFOLD_PLAN.md) and [verification](../VERIFICATION.md) records are not current combined-checkout acceptance.

## 2. Shared architecture and file ownership

One FastAPI modular monolith. Canonical models have no FastAPI, provider-client, database-session, or LLM dependencies. Pydantic validation is allowed. Prefer composition over a generic entity hierarchy.

Current implementation and future approved placement; unimplemented adapter/sync directories are created only when required by their milestone:

```text
backend/app/
  main.py                         # Composition root and lifecycle
  config.py                       # Typed application/connection settings
  domain/
    accounts.py                   # SourceAccount and Google authorization metadata
    common.py                     # SourceRef, temporal value types
    projects.py                   # Project, explicit source-to-project mappings
    tasks.py
    calendars.py                   # Provider-independent calendar and event data
    calendar_decisions.py           # Local rule/relevance/relationship contracts
    calendar_agenda.py              # Canonical grouping and conflict rules
    emails.py
  security/                       # Encrypted credential files and key handoff/lifecycle
  integrations/
    google_auth.py                # Google-specific OAuth/OIDC lifecycle
    contracts.py                  # Read-only category-specific provider contracts
    issues/                       # GitHub/GitLab clients, bounded transport and lifecycle service
    tasknotes/                    # Configurable read-only TaskNotes acquisition
    google_calendar/              # Google Calendar data adapter, separate from OAuth
    gmail/
    apple_reminders/              # Later approved milestones
    icloud_calendar/              # Later provider reuses canonical calendar contracts
    jira/
  persistence/                    # SQLite schema, migrations, read/write queries
  sync/                           # Scheduling, reconciliation, per-source state
    calendar_sync.py                # Lifecycle-managed Google Calendar acquisition
  daily_brief/
    models.py                     # Presentation read model, not canonical entities
    service.py                    # Snapshot composition and deterministic rules
  api/
    health.py
    daily_brief.py
    integrations.py               # Google account and TaskNotes configuration/status
    tasks.py                      # Persisted read-only task details
    calendar.py                   # Cached Calendar details and local settings/decisions
    issues.py                     # Local issue connections/discovery/configuration/cleanup
```

Dependency direction: adapters normalize into domain models; sync coordinates adapters and persistence; Daily Brief queries canonical snapshots and produces a read model; API exposes that read model. Domain code imports none of these outer layers. The UI never consumes raw provider payloads.

The integration owner owns main.py, config.py, shared account/security composition, Google OAuth orchestration, domain/common.py, domain/projects.py, integration contracts, persistence/sync infrastructure, API composition, frontend changes, and shared documentation. Domain implementers own their canonical domain model, concrete data adapter, domain-specific database migration/query changes, and behavioral tests. Sequence migration numbers and shared-file changes through the integration owner; do not let independent workers invent competing infrastructure.

## 3. Identity, accounts, collections, and projects

| Concept | Proposed minimum contract | Invariant |
| --- | --- | --- |
| SourceAccount | id, provider, external_identity, display_name, optional instance_id | GitHub/GitLab principals are instance-scoped in the local ISSUE-01 contract; no principal or host has been live-verified |
| Connection | id, account_id, adapter, enabled, credential_ref, validated adapter settings | Existing source access configuration; issue-specific `IssueConnection` stores account observations and generations separately; reconnecting does not change source identity |
| SourceRef | resource_kind, namespace, external_id, optional source_url; exactly one of account_id or instance_id | Account-owned tuple/UUIDs are unchanged. Issue tasks use instance + immutable provider issue ID independently of observing credentials; pending independent verification |
| Canonical entity | id, source, optional source_updated_at | Unique source key maps to one stable internal ID |
| Project | id, name, optional display_color | Identity survives renaming; not a source list/calendar/account |
| Project mapping | source selector -> project_id | Explicit mapping; never merge projects by equal display names |

The adapter defines namespace from verified provider identity scope. Include collection/occurrence scope where necessary. Do not key records by display titles, timestamps, connection IDs, or content hashes alone. The user-approved TaskNotes exception uses the actual source filename as external_id: rename means new task, duplicate filenames must not merge, and subfolder moves alone preserve identity. SourceRef does not carry tokens or the entire account object. Provenance records the connection that observed a version separately from stable identity. Multiple connections to the same source key must not create duplicates.

The accepted issue deduplication requirement required a clean revision of the account-only SourceRef/UUID and visibility joins. The ISSUE-01 implementation now separates instance-owned resource identity from connection/principal/repository coverage, preserves existing account-owned IDs, and migrates consumers together; assembled code awaits independent verification. Never encode an instance as a fake user account or make the first observing account the owner. Same-source observations across credentials may merge only by configured instance/resource identity; cross-provider copies still remain separate. Live principal/host identity verification is still gated.

Google account authorization state is not a category `Connection` or `SourceState`. The implemented `GoogleAuthorization` tracks the OAuth grant and opaque credential reference only; it does not imply a selected Calendar/Gmail scope, provider acquisition, or `ready` availability.

An account can support calendar and email adapters without duplicating account identity. TaskNotes uses a selected local-source identity independent of host/container mount path, with filename identity inside that scope; verify its concrete construction at TASK-G01. Automatically map distinct TaskNotes project references to separate Projects under the approved task policy; equal names never merge providers. Cross-provider copies remain separate unless a later explicit equivalence policy is approved.

## 4. Time and extensibility

- Application timezone is required configuration before date-dependent behavior. The user confirmed `Europe/Warsaw` on 2026-11-07; it is the application and Compose default, not an inference from Polish UI. Use IANA zones and timezone-aware instants. Persist instants consistently in UTC while preserving source zone/date semantics when meaningful.
- Task deadline: optional tagged DateValue(date), InstantValue(at), or FloatingDeadline(local wall time). Never convert an absent date to today or a date-only deadline to midnight.
- Apple Reminders timed floating deadlines retain a tagged local wall-time value rather than being converted to an instant; explicitly zoned deadlines retain the source zone alongside their instant. These source-independent mappings still require live EventKit format verification.
- Events: tagged TimedSpan(start_at, end_at, optional source_timezone) or AllDaySpan(start_date, end_date_exclusive). End must be after start. Do not represent an all-day event as a midnight UTC event.
- Unknown optional values remain null; unknown source states remain explicitly unknown. Malformed required values produce an identified normalization failure, not silent defaults or a fabricated entity.
- Add a typed optional canonical field when a product feature needs its shared meaning; update validation, migrations, adapter mappings, and contract consumers together. Do not add speculative fields to every entity.
- Keep provider-specific details inside adapters by default. Any retained extension metadata must be explicitly justified, namespaced, validated, and excluded from general API/log output. No arbitrary user-defined schema or mapping script engine.
- The workspace-only CoS work window is an inclusive pair of dates, separate from canonical task facts and Daily Brief. It follows the cached task record through failed reads and backup/restore, and is deleted on physical cache purge. Visibility and source eligibility gate edits; retained terminal TaskNotes entries permit clearing only. The 2026-11-29 workspace refinement removes the former issue opt-in flag, including its local planning restriction.

## 5. Shared source and read contracts

Provider work exposes category-specific read operations and bounded acquisition/coverage results. The implemented CalendarProvider and Google REST adapter support readable-calendar discovery and normalized occurrence acquisition with cancellation evidence and complete/incomplete results. Calls bound pagination, retries, response size, events and time; no attendee lists or raw payloads are retained. TaskNotes has its concrete read-only directory adapter. Add other provider protocols only when consumers require verified contracts; no empty registry/framework.

Domain reads use a shared snapshot shape: items, source_states, availability, and snapshot_at. Daily Brief obtains the domain reads from one consistent SQLite read transaction and uses one captured clock value. Calendar agenda and detail endpoints consume that cached snapshot; neither starts provider acquisition.

SourceState is scoped to a connection, domain capability, and selected collection/query scope; calendar success does not imply Gmail success for the same account. Calendar freshness is derived against 300 seconds; acquisition is requested every 120 seconds. Failed attempts do not advance last_success_at or completed coverage.

Domain availability uses the same values everywhere:

| Value | Meaning |
| --- | --- |
| not_configured | No connection/scope configured for this capability |
| disabled | Configured scopes exist but all are explicitly disabled |
| pending | Enabled sources have no completed usable snapshot yet |
| ready | All selected enabled scopes have usable, current, complete coverage for this query |
| partial | Some usable data exists, but at least one selected scope is missing, failed, stale, or incomplete |
| unavailable | Sources are configured but no usable data covers the query after failures |

A complete successful empty result is ready, not unavailable. Cached data survives acquisition failure and is visibly stale/partial. An error with no cached coverage is unavailable. Store observed source timestamps, sync success time, snapshot assembly time, and any future briefing-generation time as distinct values. Do not use one updated_at field for all meanings.

An authorized Google account is identity/consent metadata only. It does not create a Calendar `SourceState`, select any calendar, or establish `ready`/metrics; only a later verified acquisition can do that.

Shared Metric contract: value: nonnegative integer or null; availability: the domain availability above; stale: boolean. For partial coverage a numeric value counts only the observed subset and must be labeled partial, never presented as an exact cross-source total. Unknown relevance/classification is not a count of zero.

## 6. Configuration, SQLite, and synchronization

- TaskNotes uses backend-owned, versioned `tasknotes-v1` CoS defaults based on the verified custom mapping; they are not asserted to be universal plugin defaults. New integrations need a task root and may omit archive, mapping JSON, source identity, plugin version and navigation metadata. Partial overrides distinguish omission, explicit null and whole-field replacement; persisted configurations retain effective mappings and an explicit reset action restores the named preset.
- TaskNotes configuration is per integration, with immutable generated identity, independent revisions/scopes/freshness and a finite limit of eight sources. Migration preserves legacy mappings, nulls, source/account/connection and scope/task/project IDs; pending/success/failure writes are rejected when their captured revision is superseded. Duplicate/overlapping task roots are rejected.
- TaskNotes archive root is optional without a prefix; that combination permits only safe unqualified-basename dependency lookup. Qualified archive lookup requires a prefix. Archive access never enumerates or imports files, reads bodies or loads vault/plugin settings; nested archive trees remain excluded from task scans. Navigation is optional, and unknown vault/prefix is distinct from an explicitly known empty prefix.
- Docker TaskNotes access is host-registered, per-folder read-only bind mounts with `create_host_path: false` and a private runtime manifest. The source-free base stack has no TaskNotes mounts. `scripts/tasknotes-source` validates staged/final Compose context, checks active manifest content and selected read-only folders, and requires backend health before a no-op success or after recreation. Explicit `restore` force-recreates only the backend from last-known-good configuration, then verifies health and mount access; this does not assert per-source TaskNotes readiness. Application code has no Docker socket, restart endpoint or Keychain unlock path. Backend recreation may require the operator's existing manual Google-key unlock.
- Calendar coverage spans 7 local days back through 30 ahead, Europe/Warsaw default, 120-second acquisition and 300-second staleness. Issue polling is 240 seconds with independent 300-second issue/workflow freshness; TaskNotes retains 60 seconds. These constants do not prove real end-to-end latency.
- Persist typed domain records, identities, project mappings, decisions and per-scope state in one SQLite database. Preserve the authoritative upstream migration prefix and append uncommitted issue migrations after it. No document-database/repository framework or implicit upgrade of the experimental prerebase issue-only schema history.
- Commit complete reconciliation and success checkpoints atomically per selected scope. Failed/incomplete reads preserve cache/checkpoints; track attempts independently. Missing rows, changed windows and permission-denied responses are not automatically source deletion/cancellation.
- Calendar deselection hides content; explicit clear rejects in-flight commits through generation guards. GitHub/GitLab have a stronger approved local-retention rule: final uncovered deselection/disconnect, verified terminal/closure or ineligible reassignment purges current metadata/body, not shared projects/other coverage/backups. Failure/404 is not removal proof; TaskNotes behavior is unchanged. See the [issue lifecycle](ISSUE_INTEGRATIONS_PLAN.md#5-acquisition-and-reconciliation).
- Lifecycle services use separate transactions within one API process; multiple API workers require a revised design. No provider I/O under SQLite write transactions, no Redis/Celery, no GET-triggered acquisition/AI and no indefinite retry loops.
- Store Google and issue tokens only in distinct encrypted credential contexts outside SQLite; opaque references are not secrets. Never log credentials, titles/descriptions, attendees, bodies or raw payloads. Bound timeouts/rates and distinguish authorization, quota, transient and mapping failures.
- Calendar content/backup gates default false. Verify trusted actual storage/private backup destinations before enabling; attestation is not an audit. Private restore validates schema/permissions, expires out-of-window Calendar content and starts sources stale/pending; issue credentials are not restored or fabricated. Backup retention/rotation/off-host protection and credential-key recovery remain external/deferred.
- TaskNotes selected-inbox metadata and complete own bodies may be cached without history; verified archival/deletion removes cache, failures preserve stale content. Archive lookup reads bounded frontmatter only for specific dependency references under the paired root/prefix or exact-basename fallback. Confirm the configured task marker from that frontmatter; body-required recognition fails incomplete. No archive bodies, indexing or entity import. Archive config changes preserve the selected inbox scope and trigger reconciliation.
- TaskNotes policy remains in [TASK_PLAN](TASK_PLAN.md#6-daily-brief-and-detail-behavior): nullable raw-preserving priority, explicit blocked -> Backlog plus flag, dependency blocking preserving stage, only configured completed statuses resolving dependencies, Done/Canceled excluded. Today includes In progress without fabricating a plan; future horizon is seven days and the metric counts distinct Today tasks. Acquisition and frontend refresh remain separate.
- Issue policy stays in [ISSUE_INTEGRATIONS_PLAN](ISSUE_INTEGRATIONS_PLAN.md): explicit selected repositories, connected-identity/unassigned eligibility, instance-owned identity, one authoritative workflow, mapped In progress only in Today, no Todo/Backlog groups or pending-rules dump. Keep actual grants/host variants, employer/client content permission, private Project cross-grants, quota and measured timing gates open. Provider roadmaps do not authorize real content or source mutations.
- Apple Reminders uses explicitly selected local lists, source-owned current unfinished occurrences, five-minute per-list freshness and complete same-scope reconciliation. Undated and later reminders stay in canonical storage but do not enter the Daily Brief; due/overdue reminders enter Today and tomorrow through day seven enter Upcoming. Restore removes its pairing, selections and live cache. EventKit access and end-to-end timing remain separately gated.
  Apple documents [full Reminders authorization](https://developer.apple.com/documentation/eventkit/accessing-the-event-store), [floating and all-day due components](https://developer.apple.com/documentation/eventkit/ekreminder/duedatecomponents), and local [list](https://developer.apple.com/documentation/eventkit/ekcalendar/calendaridentifier) and [item](https://developer.apple.com/documentation/eventkit/ekcalendaritem/calendaritemidentifier) identifiers that can change after a full sync.

## 7. Cross-domain milestone order

| Milestone | Owner | Dependency and outcome |
| --- | --- | --- |
| BRIEF-01 | Daily Brief integrator | Shared minimal types and real unconfigured HTTP response; no external data |
| EMAIL-01, TASK-01, CAL-01 | Respective domains | Shared type agreement; canonical models and normalization semantics |
| BRIEF-02 | Daily Brief integrator | BRIEF-01; normal UI consumes API while sample fixtures remain isolated |
| BRIEF-03 | Daily Brief integrator | Domain models; shared configuration, SQLite, migrations, source reads, and sync lifecycle |
| CAL-02 / EMAIL-02 / TASK-02 | Respective domains | Resolve provider-specific evidence and approvals; may proceed during shared infrastructure work |
| CAL-03 / EMAIL-03 / TASK-03 | Respective domains | BRIEF-03 plus each domain's preceding milestone; real persisted acquisition |
| CAL-04 / EMAIL-04 / TASK-04 | Respective domains | Domain acquisition; feed Daily Brief with semantic and failure checks |
| BRIEF-04 | Daily Brief integrator | Three first-provider domain slices, configuration decisions, UI and failure verification; connected operational delivery, no AI |
| CAL-05 / EMAIL-05 / TASK-05 | Respective domains | Subsequent providers/attributes with unchanged shared boundaries |
| BRIEF-05 | Daily Brief integrator | Explicit later approval for AI, classification and morning-baseline behavior |

A partially connected system may display the working domains honestly, but do not call BRIEF-04 complete while TaskNotes access or another first-provider dependency is blocked. Do not require fake domain results to unblock BRIEF-01/02.

The 2026-11-10 issue delivery remains a separate task-provider extension, advanced before Calendar/Gmail acquisition and the Tasks workspace. ISSUE-00–06 implementation code is now ASSEMBLED / UNVERIFIED; follow the [issue plan](ISSUE_INTEGRATIONS_PLAN.md#10-ordered-implementation-stages) for gates and stage status. It reuses TaskNotes/shared foundations without completing future CAL/EMAIL acquisition or BRIEF-04. Both provider slices and final integrated evidence remain required.

## 8. Open decision gates

| Gate | Must resolve before | Required question/evidence |
| --- | --- | --- |
| SH-G01 | Date-driven grouping and real sync | Europe/Warsaw; TaskNotes one-minute visibility/seven-day future policy; Calendar 7 days back/30 ahead, 120-second acquisition/300-second stale. Prove live timing; email bounds remain open |
| SH-G02-CREDENTIAL | Local Google account authorization | Narrow read-only scopes and credential mechanism implemented; independent verification, user-owned client and human consent remain live prerequisites |
| SH-G02-DATA | Provider content acquisition/persistence | TaskNotes selected-source privacy/cache/backup evidence exercised. Calendar gates default off pending actual private volume/backup evidence; Gmail retention remains undecided |
| TASK-G01 | Live TaskNotes acquisition | Current inbox paths, 19 filenames, installed 4.11.1 and non-root read-only mounts verified. Obsidian navigation, eviction/permissions and changed-file timing remain unexercised |
| TASK-G02 | Live TaskNotes normalization | Current statuses, unset priority, blocked state, aware metadata and four dependencies (two archived Done) verified; additional deadline formats/recurrence remain outside exercised data |
| TASK-G03 | Task projection rules | Approved policy and deterministic groups/counts implemented; verify additional authorized source/UI cases |
| CAL-G01 | Live Google Calendar acceptance | Adapter, occurrence/exception mapping, pagination/cancellation/reconciliation implemented; authorized real exercise follows storage/backup, consent and employer prerequisites |
| CAL-G02 | Calendar attention metrics | Participation, provisional/declined, all-day, copy equivalence, reservation/conflict/count rules implemented; see verification evidence and remaining live limits |
| EMAIL-G01 | Gmail adapter implementation | Authorized accounts, label/query scope, verified API/permissions and permitted metadata/body access |
| EMAIL-G02 | Important-message metrics/classification | Approved relevance rules, unrecognized-message presentation, history horizon and content/privacy limits |
| BRIEF-G01 | Changes since morning | Whether to add a non-AI morning data baseline while AI is deferred, when it is captured and which changes count; otherwise keep section explicitly unavailable |
| BRIEF-G02 | Later AI functionality | Provider/model, approved data transmission/retention, classification/suggestion policy and generation/refresh behavior |
| ISSUE-G01–G05 | Issue live access, authorization, storage cutover, complete acquisition and final acceptance respectively | See the [issue gate table](ISSUE_INTEGRATIONS_PLAN.md#blocking-gates): accepted requirements do not settle actual host compatibility, exact grant scopes, employer/client permission, negative evidence or measured quota feasibility |

An unresolved gate blocks its dependent implementation, not creation of these plans. Ask the user for product/security decisions; inspect actual provider documentation and source examples for technical facts. Do not invent TaskNotes endpoints, OAuth scopes, schemas, status mappings, default schedules, or a model choice.

## 9. Shared verification and completion

Every domain milestone defines observable behavior, not just files to create. Permanent tests target identity, normalization, boundaries, transitions and errors. Test doubles are confined to tests; no fixture-backed production providers. Verification must include a real read-only adapter exercise once authorized, then persisted readback and actual Daily Brief HTTP/UI output. Inspect sanitized logs; no secret/message/body dumps.

Cross-domain checks: same-source reconnect preserves identity; TaskNotes rename-as-new is the approved source-specific exception to rename stability; provider failure leaves other domains usable; repeated sync is idempotent; partial acquisition does not imply deletion; restart retains data and correct freshness; date-only and DST behavior preserve meaning; source health differs from process health; no provider mutations or accidental Gmail read-state changes; sample data never appears in normal mode. Record evidence and environment blockers without claiming unrun checks.

Documentation-only verification for these plans checks shared terminology, milestone dependencies, unresolved gates, section structure, and relative links. It is not evidence that the planned application works.
