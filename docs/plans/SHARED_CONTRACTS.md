# Shared architecture and contracts

Updated: 2026-11-09. Status: shared implementation contracts, source-free base Daily Brief, local Google account-authorization lifecycle, and connected read-only TaskNotes acquisition/cache/details/backup. The selected Brain inbox is live-verified with installed TaskNotes 4.11.1 mappings and the approved reference-only archive frontmatter exception. Real iCloud failure/change timing and additional source formats remain unverified. Other provider acquisition remains unimplemented. Evidence and limits are recorded in ../VERIFICATION.md.

This is the common contract for [email](EMAIL_PLAN.md), [tasks](TASK_PLAN.md), [calendars](CALENDAR_PLAN.md), and [Daily Brief](DAILY_BRIEF_PLAN.md). Read it before implementing any milestone. Domain plans use the same sections and milestone format: objective, scope, dependencies, acceptance, and verification. Technical details below are proposed implementation contracts unless identified as user-confirmed; unresolved choices are explicit gates, never assumed provider behavior.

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

Implemented code provides canonical domains, typed SQLite tables/migrations and consistent snapshots, independent process health, `GET /api/daily-brief`, and a local Google account-authorization lifecycle with encrypted refresh-token files. By default the database and UI remain source-free; an explicitly configured TaskNotes reader can persist mapped inbox task metadata/bodies and source state, with an optional reference-only archive frontmatter resolver, without Google credentials. Task detail and integration endpoints return persisted local state only. No Calendar/Gmail adapter or data acquisition, classification rules, baseline or AI are implemented. OAuth does not select or ready a Calendar source. The historical [scaffold plan](../SCAFFOLD_PLAN.md) describes the earlier UI/health-only scope. See [verification](../VERIFICATION.md) for exercised evidence rather than treating every roadmap milestone as complete.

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
    calendars.py
    emails.py
  security/                       # Encrypted credential files and key handoff/lifecycle
  integrations/
    google_auth.py                # Google-specific OAuth/OIDC lifecycle
    contracts.py                  # Future category-specific read contracts
    tasknotes/                    # Configurable read-only adapter; live source evidence remains gated by TASK-G01/G02
    google_calendar/              # Calendar data adapter, not Google account OAuth
    gmail/
    apple_reminders/              # Later approved milestones
    icloud_calendar/
    jira/
  persistence/                    # SQLite schema, migrations, read/write queries
  sync/                           # Scheduling, reconciliation, per-source state
  daily_brief/
    models.py                     # Presentation read model, not canonical entities
    service.py                    # Snapshot composition and deterministic rules
  api/
    health.py
    daily_brief.py
    integrations.py               # Google account management and persisted TaskNotes source status/configuration
    tasks.py                      # Persisted read-only task-detail endpoint
```

Dependency direction: adapters normalize into domain models; sync coordinates adapters and persistence; Daily Brief queries canonical snapshots and produces a read model; API exposes that read model. Domain code imports none of these outer layers. The UI never consumes raw provider payloads.

The integration owner owns main.py, config.py, shared account/security composition, Google OAuth orchestration, domain/common.py, domain/projects.py, integration contracts, persistence/sync infrastructure, API composition, frontend changes, and shared documentation. Domain implementers own their canonical domain model, concrete data adapter, domain-specific database migration/query changes, and behavioral tests. Sequence migration numbers and shared-file changes through the integration owner; do not let independent workers invent competing infrastructure.

## 3. Identity, accounts, collections, and projects

| Concept | Proposed minimum contract | Invariant |
| --- | --- | --- |
| SourceAccount | id, provider, external_identity, display_name | Stable provider principal or verified local-source identity; not an email address guessed from a label. Google identity is the verified `sub`; email is display metadata |
| Connection | id, account_id, adapter, enabled, credential_ref, validated adapter settings | Access configuration; reconnecting does not change source identity |
| SourceRef | account_id, resource_kind, namespace, external_id, optional source_url | Stable source key is (account_id, resource_kind, namespace, external_id) |
| Canonical entity | id, source, optional source_updated_at | Unique source key maps to one stable internal ID |
| Project | id, name, optional display_color | Identity survives renaming; not a source list/calendar/account |
| Project mapping | source selector -> project_id | Explicit mapping; never merge projects by equal display names |

The adapter defines namespace from verified provider identity scope. Include collection/occurrence scope where necessary. Do not key records by display titles, timestamps, connection IDs, or content hashes alone. The user-approved TaskNotes exception uses the actual source filename as external_id: rename means new task, duplicate filenames must not merge, and subfolder moves alone preserve identity. SourceRef does not carry tokens or the entire account object. Provenance records the connection that observed a version separately from stable identity. Multiple connections to the same source key must not create duplicates.

Google account authorization state is not a category `Connection` or `SourceState`. The implemented `GoogleAuthorization` tracks the OAuth grant and opaque credential reference only; it does not imply a selected Calendar/Gmail scope, provider acquisition, or `ready` availability.

An account can support calendar and email adapters without duplicating account identity. TaskNotes uses a selected local-source identity independent of host/container mount path, with filename identity inside that scope; verify its concrete construction at TASK-G01. Automatically map distinct TaskNotes project references to separate Projects under the approved task policy; equal names never merge providers. Cross-provider copies remain separate unless a later explicit equivalence policy is approved.

## 4. Time and extensibility

- Application timezone is required configuration before date-dependent behavior. The user confirmed `Europe/Warsaw` on 2026-11-07; it is the application and Compose default, not an inference from Polish UI. Use IANA zones and timezone-aware instants. Persist instants consistently in UTC while preserving source zone/date semantics when meaningful.
- Task deadline: optional tagged DateValue(date) or InstantValue(at). Never convert an absent date to today or a date-only deadline to midnight.
- Events: tagged TimedSpan(start_at, end_at, optional source_timezone) or AllDaySpan(start_date, end_date_exclusive). End must be after start. Do not represent an all-day event as a midnight UTC event.
- Unknown optional values remain null; unknown source states remain explicitly unknown. Malformed required values produce an identified normalization failure, not silent defaults or a fabricated entity.
- Add a typed optional canonical field when a product feature needs its shared meaning; update validation, migrations, adapter mappings, and contract consumers together. Do not add speculative fields to every entity.
- Keep provider-specific details inside adapters by default. Any retained extension metadata must be explicitly justified, namespaced, validated, and excluded from general API/log output. No arbitrary user-defined schema or mapping script engine.

## 5. Shared source and read contracts

Provider work exposes category-specific read operations and explicit bounded acquisition/coverage results. Final transport signatures, pagination, cursor types and provider exceptions are fixed with the first verified adapter, not guessed in this plan. Add TaskProvider, CalendarProvider or EmailProvider protocols only when concrete consumers need them; no empty registry/framework for one adapter. Collection discovery is required only where a provider exposes meaningful selectable collections.

Domain reads use a shared DomainSnapshot<T> shape: items, source_states, availability, and snapshot_at. Daily Brief obtains all domain reads from one consistent SQLite read transaction and uses one captured clock value. The first empty-state milestone can construct genuine not_configured snapshots without implementing fake repositories or providers.

SourceState is scoped to a connection, domain capability, and selected collection/query scope; calendar success does not imply Gmail success even for the same account. Proposed fields: connection_id, account_id, scope, phase, last_attempt_at, last_success_at, covered_window when applicable, stale, and safe error_code. Phases: pending, ready, error, disabled. First success establishes last_success_at; a failed attempt never advances it. Staleness is derived using approved freshness settings, not an invented universal interval.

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

- Use typed per-adapter configuration, selected source IDs, explicit project mappings, and bounded sync/freshness settings. TaskNotes archive metadata access is opt-in: `dependency_archive_root` (absolute host path) and `dependency_archive_prefix` (vault-relative prefix) are paired settings; Docker additionally requires `TASKNOTES_ARCHIVE_HOST_PATH` to match and `COS_TASKNOTES_MOUNTED_ARCHIVE_HOST_PATH` for a fixed read-only `/archive` mount. The base and task-only stacks remain archive-free. Google refresh tokens are stored only in the approved encrypted file store and referenced by opaque ID; tokens never enter SQLite, environment values or logs. Provider content retention/persistence remains gated by SH-G02-DATA.
- One persistent SQLite database on a Docker volume, schema migrations, source-key uniqueness, per-domain records, project mappings, and per-scope sync state. Do not build a generic document database or repository framework.
- Persist source changes and the successful checkpoint in one transaction only after the corresponding declared scope is reconciled. A failed or incomplete listing must not delete unseen records or advance its completed checkpoint. Record attempt/failure metadata independently without marking partial acquisition complete.
- Missing items are not automatically deleted. Use explicit provider tombstones or a verified complete reconciliation for the selected scope. Changing a date window/source filter is not evidence of deletion. Deselecting a source hides it from queries without claiming a provider-side deletion.
- One lifecycle-managed in-process scheduler in a single API process is the initial proposal; SQLite/scheduler operation does not support multiple API workers without a revised design. No Redis/Celery requirement. Scheduler and request reads use separate transactions; no network calls while holding write transactions.
- Bound provider work and retries; distinguish expired authorization, rate limits, transient failures, and invalid mappings. Set actual limits from provider documentation and agreed freshness requirements. Never loop indefinitely or log sensitive payloads.
- Dashboard reads do not trigger provider acquisition. Restart uses persisted checkpoints and cached data; repeated acquisition is idempotent. Approval of a polling interval is not approval to regenerate AI content.
- Before importing provider content, resolve SH-G02-DATA: permitted fields, retention/deletion, local access safeguards and SQLite backup/restore. The Google account-authorization base already has a separately approved encrypted-token/Keychain flow and loopback/CSRF protections; completion of its security verification is tracked separately. Local-only publication is not a substitute for the trusted-OS-user boundary, and remote/Tailscale administration is excluded.
- TaskNotes-specific SH-G02-DATA policy is approved: current selected-inbox metadata and complete own task bodies may be cached locally without version history; verified inbox archival/deletion removes that cache, while failed/incomplete reads preserve it with warnings. The additional approved archive exception permits only bounded frontmatter reads for specific dependency references under the paired explicit root/prefix, or exact-basename fallback for unresolved unqualified wikilinks. Confirm the configured TaskNotes tag/property marker from that same frontmatter before trusting status; if tag recognition would require a body read, fail incomplete. Never read/cache/serialize archive bodies or import/list/index archive entities. Archive config changes do not change selected-inbox scope or authorize deletion. Manual SQLite backup/restore is implemented using the stdlib SQLite backup API; backups retain removed data until explicitly deleted. Actual read-only Docker/macOS/iCloud access and live runtime safeguards still require proof; this grants nothing for Calendar/Gmail content or credential-key recovery.
- TaskNotes-specific task semantics and Daily Brief policy are in [the task plan](TASK_PLAN.md#6-daily-brief-and-detail-behavior): nullable priority mapping preserves raw source value; explicit blocked statuses map to Backlog plus an independent flag; dependency-derived blocked state preserves stage; only configured completed statuses resolve dependencies; Done/Canceled are excluded from the brief. Today includes In progress as display policy without fabricating a plan; next-seven-day future horizon; metric counts distinct Today tasks. Synthetic projection/detail behavior is implemented; verify source reachability, date mapping and the one-minute visibility target against the authorized live source. Acquisition and frontend refresh are separate; provider I/O never occurs in GET handlers.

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

## 8. Open decision gates

| Gate | Must resolve before | Required question/evidence |
| --- | --- | --- |
| SH-G01 | Date-driven grouping and real sync | Europe/Warsaw confirmed. TaskNotes one-minute visibility and seven-day future horizon approved; prove actual cadence/freshness limits. Calendar/email query bounds and freshness remain open |
| SH-G02-CREDENTIAL | Local Google account authorization | Approved credential mechanism and exact narrow Google scopes are implemented; coordinator security/runtime verification remains. Live user authorization requires a user-owned Desktop client and human consent. This does not authorize Calendar data acquisition |
| SH-G02-DATA | Provider content acquisition/persistence | TaskNotes content/cache and backup policy, current live read-only access, exact own-body persistence and archive-frontmatter privacy are exercised. Real failure stress remains open. Calendar/Gmail retention requires separate approval |
| TASK-G01 | Live TaskNotes acquisition | Current selected inbox path, 19 unique task filenames, installed 4.11.1 settings and non-root read-only mounts are verified. Actual Obsidian navigation, eviction/permission loss and changed-file timing remain unexercised |
| TASK-G02 | Live TaskNotes normalization | Current statuses, explicit unset priority, blocked status, aware metadata timestamps and four dependencies (including two archived Done targets) are verified. Additional deadline formats and recurrence remain outside the exercised source |
| TASK-G03 | Task projection rules | Policy is approved in TASK_PLAN and deterministic grouping/count behavior is implemented; verify all policy cases through the authorized source and actual UI |
| CAL-G01 | Google Calendar adapter implementation | Authorized accounts/calendars, verified API/permissions, recurrence and incremental-sync semantics |
| CAL-G02 | Calendar attention metrics | Busy/free, declined/tentative, all-day and cross-account duplicate/conflict policy |
| EMAIL-G01 | Gmail adapter implementation | Authorized accounts, label/query scope, verified API/permissions and permitted metadata/body access |
| EMAIL-G02 | Important-message metrics/classification | Approved relevance rules, unrecognized-message presentation, history horizon and content/privacy limits |
| BRIEF-G01 | Changes since morning | Whether to add a non-AI morning data baseline while AI is deferred, when it is captured and which changes count; otherwise keep section explicitly unavailable |
| BRIEF-G02 | Later AI functionality | Provider/model, approved data transmission/retention, classification/suggestion policy and generation/refresh behavior |

An unresolved gate blocks its dependent implementation, not creation of these plans. Ask the user for product/security decisions; inspect actual provider documentation and source examples for technical facts. Do not invent TaskNotes endpoints, OAuth scopes, schemas, status mappings, default schedules, or a model choice.

## 9. Shared verification and completion

Every domain milestone defines observable behavior, not just files to create. Permanent tests target identity, normalization, boundaries, transitions and errors. Test doubles are confined to tests; no fixture-backed production providers. Verification must include a real read-only adapter exercise once authorized, then persisted readback and actual Daily Brief HTTP/UI output. Inspect sanitized logs; no secret/message/body dumps.

Cross-domain checks: same-source reconnect preserves identity; TaskNotes rename-as-new is the approved source-specific exception to rename stability; provider failure leaves other domains usable; repeated sync is idempotent; partial acquisition does not imply deletion; restart retains data and correct freshness; date-only and DST behavior preserve meaning; source health differs from process health; no provider mutations or accidental Gmail read-state changes; sample data never appears in normal mode. Record evidence and environment blockers without claiming unrun checks.

Documentation-only verification for these plans checks shared terminology, milestone dependencies, unresolved gates, section structure, and relative links. It is not evidence that the planned application works.
