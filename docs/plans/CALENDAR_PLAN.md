# Calendar domain implementation plan

Date: 2026-11-07. Status: CAL-01 canonical models and tests implemented in code; local Google account authorization/credential protection is implemented separately, but CAL-02 onward remains gated and no Calendar data integration exists. Integrated verification is recorded in ../VERIFICATION.md. Domain prefix: CAL.

## When to read this doc

When implementing or extending calendar/event models, adapters, timeline or conflict rules. Read the shared contracts first; follow the milestones and resolve their gates before live access.

## 1. Goal and delivery scope

Aggregate read-only events from replaceable calendar adapters into a unified timeline and factual attention signals. Calendar is a source container; CalendarEvent is an event/occurrence within it. First provider: Google Calendar with multiple Google accounts supported; validate a personal account first. Company Workspace accounts are conditional on employer permission and admin policy. iCloud is a subsequent adapter milestone, not a dependency of initial Google delivery.

Use [shared contracts](SHARED_CONTRACTS.md) for authority, identity, source state, configuration, persistence, milestone order and ownership. Sibling plans: [email](EMAIL_PLAN.md), [tasks](TASK_PLAN.md), [Daily Brief](DAILY_BRIEF_PLAN.md).

Initial delivery includes authorized calendar discovery/selection, canonical event occurrences, persisted bounded synchronization and Daily Brief timeline integration. Creating/editing/deleting events and writing generic Busy placeholders into another calendar are out of scope. AI recommendations are deferred.

## 2. Current state and confirmed decisions

Canonical Calendar, CalendarEvent and typed timed/all-day spans now live in backend/app/domain/calendars.py, with shared typed SQLite persistence and Daily Brief projections. Temporal helpers preserve exclusive date bounds and actual timezone-aware instants. The local Google authorization manager stores verified account metadata and OAuth grant state, but there are no connected Calendar sources, discovery, recurrence acquisition or approved conflict rules; API health remains independent of calendar freshness.

Confirmed: Calendar and CalendarEvent are separate canonical objects; source account identity can be shared with Gmail; Google first, iCloud later; local Docker and SQLite. The Google Desktop OAuth layer is limited to `openid`, `email`, `https://www.googleapis.com/auth/calendar.calendarlist.readonly`, and `https://www.googleapis.com/auth/calendar.events.readonly`. OAuth success does not select a calendar or authorize content persistence. Exact account/calendar selection, permissions for live access, recurrence/incremental semantics and attention policies still need evidence or approval; company Workspace access additionally requires employer permission and admin-policy approval.

## 3. Canonical model and semantics

| Type | Proposed minimum fields | Semantics |
| --- | --- | --- |
| Calendar | id, SourceRef, name, timezone?, source_updated_at? | Selectable source collection with stable identity; not a CoS Project |
| CalendarEvent | id, SourceRef, calendar_id, title?, span, status, busy?, source_updated_at? | One source occurrence; missing/private title and unknown busy state remain explicit |
| EventStatus | confirmed, tentative, canceled, unknown | Only verified provider mapping may establish a value |
| TimedSpan | start_at, end_at, source_timezone? | Aware instants with positive duration; preserve relevant source timezone |
| AllDaySpan | start_date, end_date_exclusive | Date-based interval; no midnight UTC approximation |
| EventAssessment | event_ids, rule, explanation, evaluated_at | Derived conflict/attention result, not source event mutation |

Use shared stable IDs/source keys. An event points to its canonical calendar ID; source account provenance remains available. Optional later project association is explicit and independent of calendar identity.

Recurring events are represented as occurrences in the requested time window, not by showing both a series master and each instance. Preserve source identity of an instance, including original occurrence identity when moved, as verified during CAL-02. Expanded windows and exception/cancellation handling must not change existing occurrence IDs. Do not invent recurrence IDs from titles or new start times.

All-day end dates are exclusive. Timed interval overlap uses half-open intervals [start, end), so back-to-back events do not conflict. An event spanning midnight appears where it overlaps the selected local day; clipping its visual display must not change stored source times. Reject/quarantine invalid temporal mappings with incomplete coverage, not an apparently successful silent drop.

Canceled is not confirmed; busy unknown is not busy=true. Private/redacted events retain only permitted fields. Free/busy blocks lacking verified event identity are not silently fabricated as ordinary CalendarEvent objects; if that is the only access available, resolve the model/scope at CAL-G01 before claiming an events integration.

## 4. Boundaries and file ownership

Domain-owned target files: backend/app/domain/calendars.py; backend/app/integrations/google_calendar/; calendar-specific migration/query changes inside persistence/; interval/recurrence/identity tests. Add icloud_calendar/ only when CAL-05 implements it.

The Daily Brief integrator owns common temporal/source/account types, shared config and CalendarProvider contract integration, migration ordering, scheduler, API/frontend changes and common docs. The adapter maps provider recurrence/time semantics; core interval rules consume canonical occurrences without importing Google/iCloud clients.

CalendarProvider needs read-only discovery of authorized calendars and bounded occurrence acquisition with declared scope/coverage and verified cursor semantics. Domain queries return DomainSnapshot<CalendarEvent> and referenced Calendar metadata from SQLite. No calendar editing API or speculative full-calendar UI is part of this first functionality.

## 5. Configuration and acquisition

- Explicit per-account included calendar IDs; readable labels/colors are display data, not selection identity. Reconnect does not create new logical accounts/calendars.
- Required application timezone, bounded acquisition horizon, refresh/stale policy, and approved handling of all-day, tentative/declined and free/busy information. Verify attendees/response data only if the chosen attention policy needs it; do not ingest complete attendee lists speculatively.
- CAL-G01 verifies actual account/calendar selection, consent, Calendar API documentation/client versions, recurrence expansion, exceptions, cancellation and full/incremental reconciliation. The implemented account-authorization scopes are narrow and read-only, but live OAuth success is not a Calendar source and does not approve provider-content persistence.
- The checkpoint belongs to a specific selected calendar/query contract. A changed window/filter requires compatible re-acquisition, not blind cursor reuse. New window coverage must not be claimed from old-window success.
- A complete reconciliation can remove absent occurrences only within its verified scope. An expired cursor, inaccessible calendar or partial page failure retains cached records and cannot imply mass cancellation/deletion.
- Calendar metadata changes update the same calendar object. Deselecting a calendar hides it without deleting the source; expiration/retention of cached data follows SH-G02-DATA. A canceled occurrence updates/removes active presentation based on verified provider evidence.
- Multiple accounts can contain copied representations of the same meeting. Preserve source identity. Do not merge by title/time or treat cross-account copies as two competing commitments without CAL-G02-approved equivalence/conflict policy.

## 6. Daily Brief interface

For a requested local date, compute the day's actual UTC boundaries using the selected IANA zone; do not assume every day has 24 hours. Query timed and all-day spans with appropriate semantics. Supply stable occurrence/calendar IDs, original time/date span, display source, status, and applicable attention assessments.

The UI derives past/current/upcoming state using captured current time and refreshes that state as time advances without requiring a new provider sync or AI generation. All-day events need distinct presentation. A historical event does not complete any linked task.

The meetings metric requires an agreed event inclusion policy under CAL-G02: not every all-day calendar entry is necessarily a meeting. Count the complete approved query, not just rendered rows. With missing/stale source coverage use the shared availability contract and visibly partial counts.

Attention rules use canonical spans and approved busy/participation/equivalence policy. No automatic write-back. Matching-copy ambiguity must not produce an authoritative conflict claim. Conflicts and any source changes are separately traceable; morning comparison remains gated by BRIEF-G01.

## 7. Implementation milestones

### CAL-01 — Canonical calendar/event contracts

- Objective: model source containers, event occurrences and time semantics independently of providers.
- Scope: typed Calendar/CalendarEvent, status, TimedSpan/AllDaySpan, stable source references, interval validation and derived assessment shape.
- Dependencies: shared identity/time agreement; coordinate with BRIEF-01. No live authorization required.
- Acceptance: all-day is not a timestamp; event identity includes verified source scope; invalid/naive timed spans are rejected; back-to-back timed events do not overlap; no relationship implies task completion.
- Verification: focused temporal/identity tests covering date-only ranges, midnight spans and DST local-day boundaries. Provider recurrence compatibility is not claimed yet.

### CAL-02 — Verify Google access and calendar selection

- Objective: establish an authorized, evidence-backed source contract for one user-approved Google account first; validate additional/company accounts only when authorized.
- Scope: confirm the approved account and selected calendars, consent/read-only permissions, source IDs/time zones, recurrence/exception identity, pagination, cancellation and incremental behavior.
- Dependencies: CAL-01, CAL-G01, SH-G01, SH-G02-CREDENTIAL, SH-G02-DATA; may proceed alongside shared infrastructure.
- Acceptance: actual container can read permitted calendar metadata and bounded occurrences; no source mutation permission/operation is required; sanitized real examples map correctly, including a recurring exception and all-day event where available. Any unavailable account remains an explicit blocker, not a fake connection.
- Verification: authorized live read and documented normalized mapping/coverage evidence without leaking event descriptions, tokens or attendee details.

### CAL-03 — Persisted Google Calendar adapter and synchronization

- Objective: provide idempotent, restart-safe acquisition with correct occurrence reconciliation.
- Scope: concrete adapter, discovery/selection configuration, shared scheduler hookup, schema/migrations, transactional calendar/event/checkpoint writes and per-calendar error isolation.
- Dependencies: CAL-01, CAL-02, BRIEF-03; approved bounds/retention.
- Acceptance: repeated sync/restart preserves occurrence IDs; moved/canceled exceptions reconcile; partial pages or invalid cursors do not erase valid cached data; a failure in one calendar/account does not prevent other scopes from advancing successfully.
- Verification: pagination/exception/reconciliation tests plus real authorized sync, SQLite readback and restart. Confirm active source coverage and inspect sanitized logs.

### CAL-04 — Timeline, metrics and factual attention

- Objective: render a real multi-account calendar timeline with honest freshness and approved conflict rules.
- Scope: local-day query, sorting/clipping, past/current/upcoming state, all-day display, approved meetings/conflicts metrics and source distinctions.
- Dependencies: CAL-03, CAL-G02, BRIEF-02.
- Acceptance: events from selected calendars appear under one timeline; canceled/excluded events follow approved policy; source copies do not create unapproved false conflicts; passing time changes visual state without modifying records/tasks; partial accounts are visibly partial.
- Verification: deterministic interval/copy-policy tests followed by actual Daily Brief HTTP and UI inspection across date boundaries, both themes and narrow layout; simulate one source failure without suppressing mail/tasks.

### CAL-05 — iCloud and subsequent attributes

- Objective: add iCloud without restructuring canonical consumers or weakening read-only scope.
- Scope: verify actual iCloud access method, shared-family calendar access, credentials and container reachability; implement a separate adapter with documented recurrence/cancellation/identity mappings.
- Dependencies: CAL-04 and explicit iCloud authorization/access decisions. Do not assume a CalDAV/server API approach until verified. Optional new attributes require a concrete feature.
- Acceptance: iCloud and Google events share canonical contracts/timeline; unsupported metadata stays unknown; source-account isolation and read-only behavior hold; no Busy-placeholder writes are introduced.
- Verification: real authorized iCloud read plus mapping/recurrence tests, persistent readback and multi-provider Daily Brief output. Lack of an access method blocks this adapter rather than producing a stub.

## 8. Acceptance and verification matrix

| Scenario | Required result |
| --- | --- |
| All-day event in another zone | Correct local date semantics without UTC date shifting |
| DST transition / event across midnight | Actual local-day bounds and correct overlap/clipped display |
| Back-to-back busy events | No interval conflict at their shared endpoint |
| Recurring exception moved or canceled | Stable occurrence identity and correct active timeline |
| Same event represented in two accounts | Provenance retained; only approved equivalence/conflict policy applied |
| Calendar renamed/reconnected | Same canonical calendar identity |
| One calendar fails or a window expands | Honest incomplete coverage; no false full success or deletion |
| Current time passes an event end | Visual state updates; no task completion or source write |
| No selected events after successful sync | Ready empty result, distinct from unavailable source |

These are future implementation checks, not checks run while writing the plan.

## 9. Dependencies, decision gates, and rollout

Read [shared gates](SHARED_CONTRACTS.md#8-open-decision-gates). CAL-G01 resolves actual accounts/API semantics; CAL-G02 resolves event inclusion, attendance/busy and duplicate/conflict policies; SH-G01/02-CREDENTIAL/02-DATA cover time/freshness, credential verification and content retention/access/backup. Resolve product choices with the user and technical facts with verified documentation/source data.

Rollout: CAL-01 -> CAL-02 -> CAL-03 -> CAL-04, then BRIEF-04. Google account authorization and Calendar discovery remain technically independent of TaskNotes access. The user-selected [implementation order](../ROADMAP.md) now delivers the TaskNotes connected slice first, then reuses its shared acquisition foundation for Calendar. Full Calendar scope still requires all configured required accounts; CAL-05 adds iCloud later.

## 10. Risks, extensions, and completion evidence

Risks: timezone/date conversion errors, recurrence ID churn, treating incomplete windows as deletions, counting shared copies twice, missing account scope and overstating calendar health. Mitigate with typed temporal values, declared query coverage, verified recurrence semantics and explicit inclusion/equivalence rules.

Extensibility: add optional location/join-link/attendance fields only when an actual feature needs them; each gets privacy and mapping decisions. Source calendar and optional CoS project remain different objects. Write-based availability mirroring requires a separate approved design and is not hidden in this roadmap.

Completion evidence for CAL-04 includes real authorized reads for selected Google accounts/calendars, persisted canonical metadata/occurrences, exception/restart behavior, actual Daily Brief timeline/metrics/UI, read-only evidence and safe failure logs. Source discovery or an empty placeholder timeline alone is not completion.
