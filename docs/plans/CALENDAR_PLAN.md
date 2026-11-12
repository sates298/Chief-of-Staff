# Calendar domain implementation plan

Date: 2026-11-07. Status: canonical models, a gated read-only Google Calendar vertical slice, agenda/settings/detail APIs and UI, source decisions, retention and private backup/restore code are implemented; independent verification is pending and no live event content was accessed. Calendar live acquisition requires verified local storage/backup, user-owned OAuth configuration and human consent; Workspace additionally requires employer/admin permission. Domain prefix: CAL.

## When to read this doc

When implementing or extending calendar/event models, adapters, timeline or conflict rules. Read the shared contracts first; follow the milestones and resolve their gates before live access.

## 1. Goal and delivery scope

Aggregate read-only events from replaceable calendar adapters into a unified timeline and factual attention signals. Calendar is a source container; CalendarEvent is an event/occurrence within it. First provider: Google Calendar with multiple Google accounts supported; validate a personal account first. Company Workspace accounts are conditional on employer permission and admin policy. iCloud is a subsequent adapter milestone, not a dependency of initial Google delivery.

Use [shared contracts](SHARED_CONTRACTS.md) for authority, identity, source state, configuration, persistence, milestone order and ownership. Sibling plans: [email](EMAIL_PLAN.md), [tasks](TASK_PLAN.md), [Daily Brief](DAILY_BRIEF_PLAN.md).

Initial delivery includes authorized calendar discovery/selection, canonical event occurrences, persisted bounded synchronization and Daily Brief timeline integration. Creating/editing/deleting events and writing generic Busy placeholders into another calendar are out of scope. AI recommendations are deferred.

## 2. Current state and confirmed decisions

Canonical Calendar, CalendarEvent and typed timed/all-day spans live in `backend/app/domain/calendars.py`. The read-only provider protocol and Google REST adapter are in `backend/app/integrations/`; per-calendar reconciliation/scheduling, typed rule/relationship/relevance storage and cached Daily Brief projection are implemented. The data-read gate defaults off. No selected calendar, live account, or provider event is claimed in this implementation report.

Confirmed implementation policy: selected readable Google calendars can be independently selected and marked participating. Coverage uses 7 days before through 30 days after the application local day, runs every 120 seconds and is stale after 300 seconds. Main event count, context/declined/excluded categories, accepted/provisional response, free/busy distinction, verified copy equivalence, conflicts, and count uncertainty follow the approved acceptance rules. iCloud/family access, event mutations, automatic Busy writes, AI and a time-grid view remain out of scope.

## 3. Canonical model and semantics

| Type | Proposed minimum fields | Semantics |
| --- | --- | --- |
| Calendar | id, SourceRef, name, timezone?, source_updated_at? | Selectable source collection with stable identity; not a CoS Project |
| CalendarEvent | id, SourceRef, calendar_id, title?, span, status, busy?, description?, location?, join_url?, participation?, series_id?, original_start?, equivalence_key? | One source occurrence; source facts and personal RSVP are distinct; no attendee list or arbitrary payload |
| EventStatus | confirmed, tentative, canceled, unknown | Provider event lifecycle only; it does not establish personal acceptance |
| TimedSpan | start_at, end_at, source_timezone? | Aware instants with positive duration; preserve relevant source timezone |
| AllDaySpan | start_date, end_date_exclusive | Date-based interval; no midnight UTC approximation |
| Relevance/relationship decisions | occurrence/series scope, optional choice, positive/negative directed relationships | Persisted CoS interpretation, separate from provider facts |

Use shared stable IDs/source keys. An event points to its canonical calendar ID; source account provenance remains available. Optional later project association is explicit and independent of calendar identity.

Recurring events are acquired as occurrences, not by showing both a series master and its instances. Preserve source scope and original occurrence identity when moved; the Google adapter uses recurrence identity plus the original start for stable occurrence IDs. Cross-account equivalence includes iCalUID plus occurrence identity; iCalUID alone does not merge different recurring instances. A title/time match never merges events. If verified copies disagree, show the variants and disagreement rather than choosing one silently.

All-day end dates are exclusive. Timed interval overlap uses half-open intervals [start, end), so back-to-back events do not conflict. An event spanning midnight appears where it overlaps the selected local day; stored source times are not clipped. Reject/quarantine invalid required temporal mappings without claiming complete coverage.

Canceled occurrences are explicit provider evidence, never fabricated spans. A changed rolling window or failed/inaccessible page does not mean cancellation. Reconciliation records explicit cancellation separately from no-longer-in-window; source disable/deselection hides data without source deletion. Private/redacted event values remain absent. Descriptions are stored as plain readable text, not raw HTML.

## 4. Boundaries and file ownership

Domain-owned target files: backend/app/domain/calendars.py; backend/app/integrations/google_calendar/; calendar-specific migration/query changes inside persistence/; interval/recurrence/identity tests. Add icloud_calendar/ only when CAL-05 implements it.

The Daily Brief integrator owns common temporal/source/account types, shared config and CalendarProvider contract integration, migration ordering, scheduler, API/frontend changes and common docs. The adapter maps provider recurrence/time semantics; core interval rules consume canonical occurrences without importing Google/iCloud clients.

CalendarProvider needs read-only discovery of authorized calendars and bounded occurrence acquisition with declared scope/coverage and verified cursor semantics. Domain queries return DomainSnapshot<CalendarEvent> and referenced Calendar metadata from SQLite. No calendar editing API or speculative full-calendar UI is part of this first functionality.

## 5. Configuration and acquisition

- Explicit per-account included calendar IDs with independent enable, freshness, availability and safe error state. OAuth success is not source selection or readiness.
- Application timezone defaults Europe/Warsaw. Calendar horizon is seven days back and thirty days ahead, relative to local day; query end is exclusive and records intersecting the horizon are retained, including ongoing multi-day events.
- Poll selected calendars every 120 seconds and derive staleness after 300 seconds. Each calendar is independently acquired and committed atomically; incomplete pagination/failure cannot advance coverage or delete unseen records. Pagination, events, body size, timeout and retries are bounded.
- Google list and event reads use the existing read-only scopes/credential vault. Full bounded reads are used; moving windows do not reuse incompatible sync tokens. No acquisition occurs during agenda/detail GETs.
- Per selected calendar, successful normalized content, cancellation/reconciliation and coverage commit in one SQLite transaction. A source generation guard prevents in-flight acquisition from committing after explicit clear-source-data; account disconnect stops future acquisition. Deselecting hides data and does not imply source deletion.
- Provider content is rolling cache only. Retain events intersecting the 7d-back/30d-ahead window; clear/expire out-of-window content without retaining old titles/descriptions solely for annotations. Keep only bounded minimal IDs/relationship observations needed for correction and broken-reservation warnings; relationship observations expire after 90 days and are capped at 10,000 newest pairs. Restores expire content and mark source coverage stale/pending.
- Source duplicates are grouped only by verified occurrence equivalence or explicit local decision; disagreements remain visible. Separate event equivalence from directed many-to-many reservation links. Reservation links never merge event groups.
- Busy rule enabled by default: literal case-insensitive title marker `busy` over selected participating calendars; each block must fully contain a non-block target. A block may reserve multiple events and multiple blocks may reserve one event; do not infer Busy-to-Busy. Partial overlap is ineligible and half-open timed intervals do not overlap at a shared endpoint. Disagreement between verified source-copy marker variants remains uncertain.
- Relationship precedence: for grouping and directed reservation pairs, occurrence decisions across verified copies precede matching series decisions, which precede automatic rules. Series decisions match only occurrences with the same original start. At one scope, `SEPARATE` or rejected `RESERVES` vetoes until reset; positive `RESERVES` produces one manual link. A more-specific positive overrides lower-scope decisions, and manual origin wins deduplication. Relationship API requests require an explicit scope; the UI defaults to occurrence.

Google provider facts were checked against the primary [events.list reference](https://developers.google.com/workspace/calendar/api/v3/reference/events/list), [event resource reference](https://developers.google.com/workspace/calendar/api/v3/reference/events), and [calendarList.list reference](https://developers.google.com/workspace/calendar/api/v3/reference/calendarList/list): `singleEvents=true` expands recurring events into instances; `showDeleted=true` includes cancelled events/instances; pagination is complete only when no nextPageToken remains; `timeMin` and `timeMax` are exclusive event-end/event-start bounds and cannot be combined with syncToken. Google documents `originalStartTime` as immutable and unique for an occurrence even when moved, while recurring instances have distinct event IDs but share iCalUID. The adapter uses recurrence ID plus original start for stable source identity and iCalUID plus occurrence identity only for cross-copy equivalence. All-day `end.date` is exclusive; timed `dateTime` carries offset/timezone. Only the attendee entry with `self=true` is normalized, and no attendee list is retained. `calendarList.list` identifies `freeBusyReader` as busy-only access; the adapter excludes it because it cannot read event details required by this contract.

## 6. Daily Brief interface

For a requested local date, compute the day's actual UTC boundaries using the selected IANA zone; do not assume every day has 24 hours. Query timed and all-day spans with appropriate semantics. Supply stable occurrence/calendar IDs, original time/date span, display source, status, and applicable attention assessments.

The UI derives past/current/upcoming state using captured current time and refreshes that state as time advances without requiring a new provider sync or AI generation. All-day events need distinct presentation. A historical event does not complete any linked task.

The headline metric is `metrics.events` and the Polish label is `Wydarzenia`; count distinct main accepted/provisional commitments, not blocks. Context, declined optional and excluded groups retain separate counts/views. Linked blocks add no count. Count uncertainty and partial coverage are explicit. Conflicts use confirmed vs possible certainty, do not duplicate equivalent source copies, and suppress only direct block-versus-linked-event findings; full block intervals still conflict with unrelated events.

The detail API returns per-source freshness/coverage, variants, sanitized descriptions, attendance/availability, source/join links, linked block calendars/titles/full intervals/origin, disagreements, warnings, saved local decisions with reset controls, and local choice. The modal can explicitly separate a provider-grouped source variant for this occurrence. Local relevance and relationship APIs write only CoS decisions under the shared Host/Origin/browser session/CSRF pattern; source event endpoints remain read-only. The UI includes discovery/selection, Busy marker/scope settings, centered native details modal and excluded-event recovery.

## 7. Implementation milestones

### CAL-01 — Canonical calendar/event contracts

- Objective: model source containers, event occurrences and time semantics independently of providers.
- Scope: typed Calendar/CalendarEvent, status, TimedSpan/AllDaySpan, stable source references, interval validation and derived assessment shape.
- Dependencies: shared identity/time agreement; coordinate with BRIEF-01. No live authorization required.
- Acceptance: all-day is not a timestamp; event identity includes verified source scope; invalid/naive timed spans are rejected; back-to-back timed events do not overlap; no relationship implies task completion.
- Verification: focused temporal/identity tests are authored; independent verification remains pending. Google recurrence handling is implemented in CAL-02/03 code but requires live/provider validation.

### CAL-02 — Verify Google access and calendar selection

Implementation status: read-only Google discovery and mapping are implemented; independent verification, consented live exercise, storage/backup prerequisite and account permission remain.

- Objective: establish an authorized, evidence-backed source contract for one user-approved Google account first; validate additional/company accounts only when authorized.
- Scope: confirm the approved account and selected calendars, consent/read-only permissions, source IDs/time zones, recurrence/exception identity, pagination, cancellation and incremental behavior.
- Dependencies: CAL-01, CAL-G01, SH-G01, SH-G02-CREDENTIAL, SH-G02-DATA; may proceed alongside shared infrastructure.
- Acceptance: actual container can read permitted calendar metadata and bounded occurrences; no source mutation permission/operation is required; sanitized real examples map correctly, including a recurring exception and all-day event where available. Any unavailable account remains an explicit blocker, not a fake connection.
- Verification: authorized live read and documented normalized mapping/coverage evidence without leaking event descriptions, tokens or attendee details.

### CAL-03 — Persisted Google Calendar adapter and synchronization

Implementation status: adapter, persisted selection, atomic scope reconciliation and in-process scheduler are implemented in code; independent verification and live persisted-readback evidence are pending.

- Objective: provide idempotent, restart-safe acquisition with correct occurrence reconciliation.
- Scope: concrete adapter, discovery/selection configuration, shared scheduler hookup, schema/migrations, transactional calendar/event/checkpoint writes and per-calendar error isolation.
- Dependencies: CAL-01, CAL-02, BRIEF-03; approved bounds/retention.
- Acceptance: repeated sync/restart preserves occurrence IDs; moved/canceled exceptions reconcile; partial pages or invalid cursors do not erase valid cached data; a failure in one calendar/account does not prevent other scopes from advancing successfully.
- Verification: pagination/exception/reconciliation tests plus real authorized sync, SQLite readback and restart. Confirm active source coverage and inspect sanitized logs.

### CAL-04 — Timeline, metrics and factual attention

Implementation status: `metrics.events`, agenda/detail/settings, deterministic grouping/rules/conflicts and local correction controls are implemented; behavior/UI verification is pending. No full Calendar page or event writes are included.

- Objective: render a real multi-account calendar timeline with honest freshness and approved conflict rules.
- Scope: local-day occurrences, compact chronological agenda, past/current/upcoming state, all-day display, `metrics.events`, contextual/optional/excluded counts, source disagreement and approved conflict rules.
- Dependencies: CAL-03, user-approved acceptance policy and BRIEF-02. Independent verification and live account exercise remain separate evidence gates.
- Acceptance: selected calendar events appear in one agenda; source copies do not create duplicate counts/conflicts; passing time changes presentation only; partial accounts are visibly partial; linked blocks retain full spans and names.
- Verification: deterministic interval/copy-policy tests and actual Daily Brief HTTP/UI inspection across date boundaries, themes and narrow layout; exercise one source failure without suppressing other domains. Not yet executed for this implementation.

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

These are implementation acceptance scenarios; focused behavior tests are authored and independent verification is pending. Live-source scenarios remain blocked until consent and privacy gates are met.

## 9. Dependencies, decision gates, and rollout

Read [shared gates](SHARED_CONTRACTS.md#8-open-decision-gates). CAL-G01 adapter/selection/query semantics are implemented; independent verification, actual authorized account access and the content-storage gate remain. CAL-G02 policy is approved and represented in code; independent rule/API/UI behavior verification remains. SH-G01 Calendar horizon/cadence are resolved. SH-G02-CREDENTIAL, SH-G02-DATA and applicable employer/admin permission still gate live access.

Rollout: CAL-01 -> CAL-02 -> CAL-03 -> CAL-04, then BRIEF-04. Google account authorization and Calendar discovery remain technically independent of TaskNotes access. The user-selected [implementation order](../ROADMAP.md) now delivers the TaskNotes connected slice first, then reuses its shared acquisition foundation for Calendar. Full Calendar scope still requires all configured required accounts; CAL-05 adds iCloud later.

## 10. Risks, extensions, and completion evidence

Risks: timezone/date conversion errors, recurrence ID churn, treating incomplete windows as deletions, counting shared copies twice, missing account scope and overstating calendar health. Mitigate with typed temporal values, declared query coverage, verified recurrence semantics and explicit inclusion/equivalence rules.

Extensibility: add optional location/join-link/attendance fields only when an actual feature needs them; each gets privacy and mapping decisions. Source calendar and optional CoS project remain different objects. Write-based availability mirroring requires a separate approved design and is not hidden in this roadmap.

Completion evidence for CAL-04 includes real authorized reads for selected Google accounts/calendars, persisted canonical metadata/occurrences, exception/restart behavior, actual Daily Brief timeline/metrics/UI, read-only evidence and safe failure logs. Source discovery or an empty placeholder timeline alone is not completion.
