# Email domain implementation plan

Date: 2026-11-07. Status: EMAIL-01 canonical models and tests implemented in code; integrated verification is recorded separately in ../VERIFICATION.md. EMAIL-02 onward remains gated; no live Gmail integration. Domain prefix: EMAIL.

## When to read this doc

When implementing or extending email models, adapters, relevance rules or their Daily Brief integration. Read the shared contracts first; follow the milestones and resolve their gates before live access.

## 1. Goal and delivery scope

Normalize read-only messages from replaceable email adapters into EmailMessage records and supply the first Daily Brief functionality. First provider: Gmail / Google Workspace. Deployment: local single-user Docker with shared SQLite persistence. AI classification and summaries are deferred from initial delivery.

Use [shared contracts](SHARED_CONTRACTS.md) for authority, identity, source state, configuration, persistence, milestone order and ownership. Sibling plans: [tasks](TASK_PLAN.md), [calendars](CALENDAR_PLAN.md), [Daily Brief](DAILY_BRIEF_PLAN.md).

Initial delivery includes selected-account acquisition, normalized message metadata, honest relevance state, persistent synchronization, and Daily Brief integration. Sending, replying, deleting, labeling, moving, archiving and marking messages read/unread are out of scope. Attachments, unrestricted body ingestion, semantic search, and additional providers are not initial requirements.

## 2. Current state and confirmed decisions

Canonical EmailAddress, EmailMessage and separate assessment types now live in backend/app/domain/emails.py. Shared typed SQLite tables and Daily Brief message projections preserve source identity and unknown values. The normal UI reads the product API; sample content remains frontend-only. There are no connected mail accounts, provider acquisition or classification rules.

Confirmed: canonical EmailMessage separate from Task/Event; account identity shared across capabilities; Gmail first; SQLite; local-only application; read-only provider operations; AI deferred. Exact Gmail access/query/permissions and relevance policy are unresolved gates, not defaults to invent.

## 3. Canonical model and semantics

| Type | Proposed minimum fields | Semantics |
| --- | --- | --- |
| EmailAddress | address, optional display_name | Display text never replaces source identity; preserve absent/unknown sender without guessing |
| EmailMessage | id, SourceRef, subject?, sender?, recipients[], received_at?, preview?, source_updated_at? | Subject/sender/time may be unavailable; do not invent a subject or substitute sync time for receipt time |
| EmailAssessment | message_id, category, method, assessed_at?, reason? | Separate derived data; not a provider fact and not proof of a required response |
| Source mailbox/label reference | provider-scoped identity and optional display name | Preserve memberships if needed for approved selection; no universal single-folder assumption |

Use the common stable source key. Message identity is account-scoped as required by verified provider semantics. Do not deduplicate by subject, sender or Internet Message-ID alone; do not collapse distinct messages into one thread. Add provider thread references only when an implemented feature needs them.

Assessment categories match the handoff: action_required, worth_reading, unrecognized, ignore. Method distinguishes unclassified, approved deterministic rule, and later AI assessment. In initial delivery, records with no approved rule remain unrecognized; absence of a classifier is not evidence for ignore. No arbitrary confidence score or important=true default. Assessment freshness must be invalidated when its relevant message inputs change.

A future Project association is optional and explicit, not inferred from sender domain or text. Email account identity is provenance, not a CoS project. Do not force every provider into Gmail label semantics.

## 4. Boundaries and file ownership

Domain-owned target files: backend/app/domain/emails.py; backend/app/integrations/gmail/; email-specific migration/query changes inside persistence/; domain behavioral tests.

The Daily Brief integrator owns shared SourceAccount/Connection/SourceRef, config, EmailProvider contract integration, migration ordering, scheduler, API/frontend presentation and shared docs. Coordinate shared-file changes rather than duplicate them. Introduce further provider directories only with their implementations.

The EmailProvider acquisition contract returns normalized records with declared coverage/completion and provider cursor information verified during EMAIL-02. The domain read is DomainSnapshot<EmailMessage> from SQLite; the Daily Brief uses it and applicable EmailAssessment records. No separate public email CRUD API is needed for the first functionality.

## 5. Configuration and acquisition

- Per-connection selection of authorized account, included/excluded labels or query scope, bounded history and permitted preview/content fields. Validate provider-specific options; no unreviewed arbitrary query expansion.
- Google credential protection is covered by SH-G02-CREDENTIAL; Gmail-specific consent/scopes and EMAIL-G01 evidence remain separately gated. Reading content through an API is not authorization to send it to an external AI service.
- Verify installed/client API behavior and current provider documentation before choosing read-only scopes, message retrieval formats, incremental history/checkpoints, pagination and recovery from expired history. Do not assume an endpoint or permission string from this plan.
- Gmail label/query membership is selection context, not canonical deletion. A message moving out of an included label may leave the selected view without being deleted from the source.
- First bounded acquisition publishes completed coverage only after required pages normalize and reconcile. Failed pages/invalid records leave coverage incomplete and do not remove cached messages. Store a safe error reference, not message text or tokens.
- Preserve data on transient failure and retain correct last_success_at. Reconcile a verified full selected scope if incremental state becomes invalid; do not treat a changed history window as deleted mail.
- No HTML rendering or remote image loading in the brief. Render approved text previews as text. Treat message content as untrusted data, not instructions for the application or a later LLM tool executor.

## 6. Daily Brief interface

Produce selected, persisted messages and optional assessments; the Daily Brief applies presentation limits and stable ordering. Resolve equal/unknown receipt times deterministically using stable IDs, not repeated database randomness.

The Important Messages section shows action_required and worth_reading when an approved classifier exists; unrecognized items may be surfaced with an explicit uncertainty label under EMAIL-G02. Ignore items stay out of that section. Do not call every fetched email important just to populate a card.

The important_messages metric is null when relevance cannot be determined. With approved rules and complete selected coverage, count matching messages, not threads; with incomplete coverage, use the shared partial/unavailable contract. No messages in a complete approved scope can legitimately yield zero. The visible list limit does not redefine the metric's approved scope.

Connection/freshness metadata comes from SourceState, not received_at. Calendar synchronization for the same account cannot mark email synchronization successful. Inbound changes feed the future baseline comparison only when BRIEF-G01 is resolved.

## 7. Implementation milestones

### EMAIL-01 — Canonical contracts and normalization examples

- Objective: establish a provider-neutral message model before provider I/O.
- Scope: typed fields, unknown values, source identity, assessment separation and text-only presentation needs; sanitized examples, not production fixtures.
- Dependencies: shared identity/time/state agreement; coordinate with BRIEF-01. No live account access required.
- Acceptance: blank subject and unknown sender/time remain representable; repeated source identity preserves ID; same-looking messages in different accounts remain distinct; no credential/provider payload fields enter the general model.
- Verification: focused validation/identity tests using constructed inputs with explicit expected outcomes; no claim of Gmail API compatibility yet.

### EMAIL-02 — Verify Gmail access and selection

- Objective: resolve live integration prerequisites instead of assuming account or permission details.
- Scope: confirm account(s), consent app, read-only scopes, selectable labels/query, permitted content, bounded history, pagination and incremental semantics; record evidence and mapping decisions.
- Dependencies: EMAIL-01, SH-G01, SH-G02-CREDENTIAL, SH-G02-DATA, EMAIL-G01; shared infrastructure work may continue independently.
- Acceptance: an authorized read-only request works from the actual Docker environment; it does not mark mail read or modify labels; verified IDs/time fields map to EMAIL-01. Unavailable prerequisites block EMAIL-03 explicitly.
- Verification: user-authorized live request and sanitized receipt of counts/IDs, with no private bodies/tokens in logs or committed examples.

### EMAIL-03 — Persisted Gmail adapter and synchronization

- Objective: provide repeatable, restart-safe read-only acquisition.
- Scope: concrete adapter, shared scheduler hookup, email schema/migration, transactional upserts/checkpoints, selection reconciliation and error isolation.
- Dependencies: EMAIL-01, EMAIL-02, BRIEF-03; approved retention/content settings.
- Acceptance: repeated sync creates no duplicate messages; account reconnect preserves IDs; restart resumes correct state; incomplete listings do not delete records or falsely advance success; another domain remains readable during Gmail failure.
- Verification: boundary tests for pagination/reconciliation and a real authorized sync followed by SQLite readback, process restart, and sanitized log inspection.

### EMAIL-04 — Message projection and operational delivery

- Objective: expose mail in the working Daily Brief without fabricated classification.
- Scope: approved relevance/selection rules or explicitly unrecognized presentation, named metric semantics, source labels, errors and staleness.
- Dependencies: EMAIL-03, EMAIL-G02, BRIEF-02.
- Acceptance: fetched messages appear in the approved section and account scope; unknown classification yields no fake important count; blank subject uses Polish display fallback without changing canonical data; stale/partial states remain visible; no email mutation controls exist.
- Verification: Daily Brief HTTP response plus actual normal-mode UI, text-safety checks, multiple-account isolation and provider-failure behavior. Sample mode remains separate.

### EMAIL-05 — Subsequent capabilities

- Objective: extend the domain without changing its source-independent consumers.
- Scope: separately approved additional provider adapter, optional typed attributes, or later classification/content access; each is an independent change with its own authorization and acceptance.
- Dependencies: EMAIL-04 and the relevant new provider/privacy evidence. AI work additionally requires BRIEF-G02 and BRIEF-05.
- Acceptance: existing message/read contracts retain their meaning; unsupported attributes remain unknown; adding a provider does not add provider branches to UI logic.
- Verification: behavior tests for the new capability and an authorized end-to-end read through the same Daily Brief interface. Do not add fake adapters to demonstrate extensibility.

## 8. Acceptance and verification matrix

| Scenario | Required result |
| --- | --- |
| Same subject in two accounts | Two messages with distinct stable identities |
| Missing subject or receipt time | Honest unknown canonical value; safe UI fallback/order |
| Multiple labels on one message | One canonical message, appropriate memberships |
| Partial page/history failure | Cached records retained; source partial/unavailable, no false completed checkpoint |
| Selected label removed / history window changed | View reconciles without declaring source deletion |
| No classifier | Unrecognized assessment; important metric unavailable unless approved rules establish it |
| Malicious HTML/instruction text | Text-only output; no scripts, remote content, or execution |
| Health succeeds but Gmail fails | Reachable API, honest mail source error; other domain data still works |

These are future implementation checks, not checks run while writing the plan.

## 9. Dependencies, decision gates, and rollout

Read [shared gates](SHARED_CONTRACTS.md#8-open-decision-gates). EMAIL-G01 must resolve provider evidence; EMAIL-G02 must resolve relevance/selection; SH-G01/02 cover time, access, storage and privacy. User approval is required for product/privacy choices; provider facts require technical evidence. There is no assumption that all inbox content is approved for storage.

Rollout: EMAIL-01 -> EMAIL-02 -> EMAIL-03 -> EMAIL-04, then contribute to BRIEF-04. EMAIL-02 can run alongside shared infrastructure and other domains. A disabled/unconfigured email source is honest scaffold behavior, not a completed Gmail integration. If Gmail cannot be authorized, finish independent contracts/infrastructure but do not declare the first connected delivery complete.

## 10. Risks, extensions, and completion evidence

Risks: account/label identity confusion; overbroad permissions; expired incremental state; incorrectly treating unknown relevance as zero; logging sensitive content; email read access accidentally changing state. Mitigate with verified source semantics, explicit scopes, transactional reconciliation and tests focused on those behaviors.

Extensibility: add optional typed fields when a product feature needs them; keep source-specific details private; add each provider as a separate adapter. Classification is derived data with its own method/version and freshness, not a permanent fact on EmailMessage.

Completion evidence for EMAIL-04 must include authorized Gmail read, persisted normalized records, restart behavior, actual Daily Brief HTTP/UI output, read-only permission verification, safe logs and unresolved gate status. Documentation creation alone does not satisfy the integration milestone.
