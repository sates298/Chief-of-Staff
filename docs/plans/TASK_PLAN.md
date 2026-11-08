# Task domain implementation plan

Date: 2026-11-07. Status: TASK-01 canonical models and tests implemented in code; integrated verification is recorded separately in ../VERIFICATION.md. TASK-02 onward remains gated; TaskNotes access is undecided. Domain prefix: TASK.

## When to read this doc

When implementing or extending task models, adapters, source mappings or daily grouping. Read the shared contracts first; follow the milestones and resolve their gates before live access.

## 1. Goal and delivery scope

Normalize read-only tasks from replaceable adapters into Task records, preserving workflow facts separately from dates, daily intention and CoS recommendations. First provider: Obsidian TaskNotes. Its access method is explicitly undecided; no mounted-vault or API approach is approved. Apple Reminders and Jira are later adapter milestones, not dependencies of the first TaskNotes slice.

Use [shared contracts](SHARED_CONTRACTS.md) for authority, identity, source state, configuration, persistence, milestone order and ownership. Sibling plans: [email](EMAIL_PLAN.md), [calendars](CALENDAR_PLAN.md), [Daily Brief](DAILY_BRIEF_PLAN.md).

Initial delivery targets normalized, persisted TaskNotes data and the existing today/optional/future task presentation. No completing, editing, creating or deleting tasks; no source file writes; no AI suggestions in initial delivery. The source remains authoritative for workflow status and explicit plans.

## 2. Current state and confirmed decisions

Canonical Task and TaskStatus now live in backend/app/domain/tasks.py, with shared typed SQLite persistence and Daily Brief projections. Project references use stable IDs; source status, true deadlines, plans and opportunities remain independent. Normal mode consumes the product API, while records without approved grouping rules remain inspectable in a pending-rules diagnostic outside the three product groups. No source adapter or real task acquisition exists.

Confirmed: provider-neutral Task; optional CoS Project; source collection/grouping separate from CoS project; TaskNotes first; local Docker and SQLite; AI deferred. The former exclusive display kind has been replaced by independent badges. Provider mapping and product grouping policies remain unresolved; do not infer them from the illustrative sample.

## 3. Canonical model and semantics

| Type | Proposed minimum fields | Semantics |
| --- | --- | --- |
| Task | id, SourceRef, title, status, source_status?, deadline?, planned_for?, opportunity_for?, project_id?, source_collection_ref?, source_updated_at? | Source facts and confirmed mappings only; project and dates are optional |
| TaskStatus | todo, in_progress, done, canceled, unknown | Canonical workflow meaning; source mapping must be verified, not inferred from text similarity |
| Deadline | DateValue or InstantValue from shared types | A true deadline, not a reminder or scheduled start |
| planned_for / opportunity_for | Optional date after verified source mapping | Explicit plan and optional opportunity are distinct from deadline and status |
| TaskAssessment | task_id, target_date, recommendation?, reason?, method, assessed_at? | Separate derived data; no AI assessments produced initially |
| TaskProjection | task_id, group, factual reasons/badges, project reference | Daily Brief read model; not written back into Task as source truth |

Titles are source text, not IDs. If a source task lacks a required usable title, handle that as a normalization decision at TASK-G02; do not synthesize private content or silently drop it while claiming full coverage. Unknown status is not todo. Missing planned_for is not today. A Reminders notification time is not automatically a deadline. A calendar event ending never completes a task.

Project is a minimal shared CoS object: id, name, optional display_color. A source list, folder, tag or Jira project may map explicitly to it but is not automatically the same identity. No project is valid. Initial one-project-per-task is a proposed simplifying contract; confirm actual source examples before enforcing it and revisit if real multiple membership is needed. Do not collapse two providers' similarly named groups by name alone.

Due date, plan and optional opportunity can coexist. Multiple display badges must be possible; status does not select a group. Recommendations must carry provenance and remain distinguishable from user intention. No recommendation is invented to fill the sample UI's suggestion row.

## 4. Boundaries and file ownership

Domain-owned target files: backend/app/domain/tasks.py; backend/app/integrations/tasknotes/ after TASK-G01; task-specific migration/query changes inside persistence/; domain behavioral tests. Reminders and Jira adapters are added only in approved later work.

The Daily Brief integrator owns shared identity/time/project models, project mappings/config integration, TaskProvider contract integration, migration sequence, scheduler, API/frontend changes and common docs. Domain rules operate on canonical tasks, not provider clients. Provider-specific field interpretation stays in its adapter/mapping configuration.

TaskProvider acquisition returns normalized records with verified source scope, completion/coverage and cursor/reconciliation evidence. Task reads expose DomainSnapshot<Task> from SQLite. Do not add a public task editing API or an abstraction with provider-specific methods in its name.

## 5. Configuration and acquisition

- TASK-G01 first determines whether Docker reads a documented reachable API, read-only files, or another explicitly approved mechanism. Verify the installed TaskNotes version, schema, stable IDs, source discovery and read-only behavior. Do not assume REST endpoints, plugin fields or file formats.
- Configure selected source scope, verified status/date mappings, explicit project mappings and approved optional/future grouping policies. Reject malformed mapping configuration; preserve unmapped statuses as unknown rather than completed/pending guesses.
- Stable identity must survive account reconnect and, where the source supports it, note moves/renames. A file path alone is not accepted as stable identity without evidence. If the source lacks a persistent ID, request a user-approved identity policy; do not mutate notes to insert IDs silently.
- Read source snapshots without changing TaskNotes metadata. A read-only adapter must not trigger an operation that updates a note or task as a side effect.
- Shared sync persists records/checkpoints transactionally after declared coverage is reconciled. Source absence during failed listing, inaccessible folder, filter changes or a temporary API failure is not deletion evidence.
- Keep source status and timing provenance available for mapping diagnostics, but do not dump vault contents or arbitrary raw metadata into logs, SQLite or API responses. Data retention follows SH-G02-DATA.

## 6. Daily Brief interface

The Daily Brief receives canonical task snapshots, shared Projects and approved assessments. It produces today, optional and future groups with stable task IDs and independent badges for deadline, explicit plan and any later CoS suggestion. Source labels and status are informational; project filtering stays local to the displayed task groups and does not alter global overview metrics silently.

Grouping precedence, completed/canceled visibility, unknown-state behavior and the future horizon require TASK-G03. Candidate rules to review, not accepted behavior: surface true overdue/due-today deadlines and explicit today plans; put explicitly optional opportunities in optional; put eligible later deadlines/plans in future. Decide how collisions and dates outside the horizon behave using actual source examples. Do not equate in_progress with planned today, or place all unclassified tasks in today's group.

Until a rule is approved, unclassifiable tasks must not disappear behind an apparently complete daily view. The projection needs an explicit unclassified/unavailable indication and must not report an exact daily task count from unknown mappings. No fourth permanent product group is approved by this plan; resolve presentation at TASK-G03.

The tasks metric is proposed to count distinct actionable task IDs in the approved today group, not duplicate badge/group appearances; its exact inclusion of completed/canceled items is gated by TASK-G03. Deadline-overdue attention must not treat done/canceled or unknown status as definitively unfinished. Task freshness comes from SourceState, not modified times alone. Source completion transitions may feed future morning comparisons only under BRIEF-G01.

## 7. Implementation milestones

### TASK-01 — Canonical contracts and semantic examples

- Objective: represent source facts without baking presentation assumptions into Task.
- Scope: typed Task/TaskStatus, optional typed deadline/plan/opportunity, project/source references and separate projection/assessment contracts; sanitized examples for coexistence and unknown values.
- Dependencies: shared identity/time/project agreement; coordinate with BRIEF-01. No live access method is needed to define the contract.
- Acceptance: a task can have both deadline and explicit plan; no project is valid; unknown workflow stays unknown; no date is inferred from status; IDs differ for distinct sources even when titles match.
- Verification: focused validation and semantic tests for those consumer-visible invariants. No claim of actual TaskNotes compatibility before TASK-02.

### TASK-02 — Resolve TaskNotes access and mappings

- Objective: turn the explicitly unknown access mechanism into an evidence-backed read-only contract.
- Scope: ask the user for access choice; inspect installed version and sanitized real examples; verify Docker reachability, identity, selected scope, status/date/project semantics and completeness signals.
- Dependencies: TASK-01, TASK-G01, TASK-G02, SH-G01, SH-G02-CREDENTIAL, SH-G02-DATA; ask rather than assume plugin/API/file details.
- Acceptance: an authorized read works in the target environment without source mutations; actual examples establish identity and each mapped field; unsupported semantics remain unknown. If access remains undecided, TASK-03 is blocked explicitly while independent domain work continues.
- Verification: live authorized read, source read-only evidence and documented field mapping. No copied private vault/task bodies in repository fixtures.

### TASK-03 — Persisted TaskNotes adapter and synchronization

- Objective: provide repeatable task acquisition that survives restart and isolates source failures.
- Scope: concrete adapter using TASK-02 evidence, shared scheduler hookup, schema/migrations, idempotent upserts, checkpoint/reconciliation and safe failure reporting.
- Dependencies: TASK-01, TASK-02, BRIEF-03; approved retention/source scope.
- Acceptance: source status changes update the same canonical task; repeated sync creates no duplicates; rename/move behavior follows verified identity rules; failed/incomplete reads retain cache without declaring deletion/success; restart preserves IDs and state.
- Verification: adapter-boundary/reconciliation tests plus an authorized real read -> SQLite -> restart -> readback exercise and sanitized logs. Source files/tasks remain unchanged by CoS.

### TASK-04 — Task grouping, filtering and attention

- Objective: render real tasks in the existing read-only Daily Brief with approved semantics.
- Scope: TASK-G03-approved grouping/count rules, multiple badges, stable project colors/identity, filtering, empty/unknown/partial states and factual deadline attention.
- Dependencies: TASK-03, TASK-G03, BRIEF-02.
- Acceptance: workflow does not masquerade as daily intention; a planned-and-due task preserves both facts; completed and unknown tasks follow the approved policy; filter uses project IDs; no task mutation control or fabricated suggestion appears.
- Verification: deterministic date/status boundary tests using approved examples, followed by Daily Brief HTTP and actual UI inspection in both themes/narrow layout, including a TaskNotes failure with calendar/mail still usable.

### TASK-05 — Additional adapters and attributes

- Objective: add Apple Reminders and later Jira without changing the core task consumers.
- Scope: one real adapter per provider, each preceded by access/permissions/schema mapping verification; optional canonical attributes only when required by a feature.
- Dependencies: TASK-04 and explicit provider choices/access. Reminders requires a verified host/device/server access design compatible with Docker; Jira requires instance/auth/workflow evidence. Neither mechanism is assumed.
- Acceptance: the same task contracts and UI consume both old and new adapters; unsupported dates/status remain honest; source projects/lists map explicitly; per-source failure does not erase TaskNotes data.
- Verification: real read-only provider exercise plus identity/date/status tests and persisted Daily Brief output. Separate acceptance for each provider; do not treat one placeholder adapter as delivery of both.

## 8. Acceptance and verification matrix

| Scenario | Required result |
| --- | --- |
| In-progress task without a plan/deadline | No automatic claim it is planned today |
| Deadline and explicit plan both present | Both facts preserved and displayed under approved grouping rules |
| Date-only deadline across DST | No midnight-instant conversion or shifted date |
| Unknown provider status | Unknown canonical status, not falsely active/completed |
| Task with no project | Visible under approved policy; no fabricated default project |
| Equal titles / project rename | Stable separate task IDs; project identity survives rename |
| Task completed in source | Same canonical task transitions; no completion inferred from elapsed time |
| Failed/partial acquisition or source deselection | Cache retained; correct coverage/view; no false deletion |
| AI deferred | No generated priority/suggestion passed off as a user plan |

These are future implementation checks, not checks run while writing the plan.

## 9. Dependencies, decision gates, and rollout

Read [shared gates](SHARED_CONTRACTS.md#8-open-decision-gates). TASK-G01 is intentionally unresolved by user choice. TASK-G02 needs actual source evidence; TASK-G03 needs user approval of presentation rules. SH-G01/02 supply timezone, scope, security and retention choices. Complete TASK-01 independently; TASK-02 precedes live implementation.

Rollout: TASK-01 -> TASK-02 -> TASK-03 -> TASK-04, then BRIEF-04; TASK-05 adds providers separately. Google Calendar/Gmail and Daily Brief scaffold work need not wait for TaskNotes access. However, BRIEF-04 cannot be claimed complete without its selected first task integration; report any partial deployment as partial.

## 10. Risks, extensions, and completion evidence

Risks: confusing deadlines/reminders/plans; changing IDs on note moves or reconnect; silently mapping unknown workflows; treating a source grouping as a CoS project; hiding unclassified tasks; adding write side effects through a host bridge. Mitigate with actual examples, explicit mappings, stable source keys and read-only evidence.

Extensibility: typed optional fields and local migrations; new adapter per provider; source facts separated from recommendations; no universal workflow or arbitrary config scripting engine. Multi-project membership, recurrence and rich descriptions are separate justified changes, not assumptions hidden in the initial model.

Completion evidence for TASK-04 includes approved access/mappings/grouping, real source read, persisted canonical tasks, source transition and restart behavior, actual Daily Brief HTTP/UI results, safe logs and proof that CoS did not modify the source. An empty task panel is valid scaffold behavior, not completion of this integration.
