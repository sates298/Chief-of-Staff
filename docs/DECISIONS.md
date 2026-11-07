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

Workflow status is independent of daily intention. Preserve the distinction between a deadline, the user's explicit plan, and a CoS suggestion. Neither `todo` nor `in progress` implies a task belongs in today's plan. Source-specific classification rules remain unresolved until integrations are designed.

## 2026-11-05: Explicit sample view for reviewing the layout (accepted for this iteration)

The approved visual preview contains illustrative data, while the scaffold has no connected sources. Keep the normal view empty/unavailable and provide an opt-in, clearly labeled sample view at `?demo=1`. Fixtures demonstrate all seven sections and the task interactions without claiming real accounts, generated briefings, or synchronization. The health indicator continues to report actual API reachability independently. This does not authorize provider integration, AI calls, or task mutations.

## 2026-11-06: Canonical domains and separate provider adapters (accepted direction; not implemented)

Use minimal, extensible provider-independent Task, Calendar, CalendarEvent and EmailMessage models. Keep source account/collection identity separate from optional CoS Project identity; do not force all categories into one generic Container or treat daily intention as workflow status. Daily Brief projects canonical data rather than defining provider schemas.

Rationale: replaceable integrations and reusable data outside the first dashboard. Consequence: adapters normalize source semantics, while unknown fields remain explicit; the sample frontend types are not canonical contracts. See [shared contracts](plans/SHARED_CONTRACTS.md) for proposed technical details and gates.

## 2026-11-06: Domain roadmap scope and first connected delivery (accepted planning choices; not implemented)

Create scaffold-first plans with a roadmap through connected operation and later MVP capabilities. Target local single-user Docker with SQLite. Start tasks with TaskNotes, email with Gmail / Google Workspace, and calendars with Google before iCloud. TaskNotes access remains explicitly undecided.

Defer AI from initial delivery. Narrative generation and AI suggestions must remain unavailable, not fabricated; a non-AI morning baseline is a separate unresolved decision. This is not a claim that the full AI-powered product is delivered. Live account access, provider schemas, security/retention policies, date/grouping/relevance rules and subsequent providers require their documented decisions/evidence.

Rationale: deliver one coherent read-only system incrementally without choosing unknown access methods or AI technology. Consequence: four compatible plans share one architecture and dependency graph; a selected first-provider blocker prevents declaring the connected milestone complete. See [Daily Brief rollout](plans/DAILY_BRIEF_PLAN.md#9-dependencies-decision-gates-and-rollout).

## 2026-11-07: Integrated scaffold implementation record

The code now provides the source-free `GET /api/daily-brief` read model, normal-mode UI consumption, and the configuration/SQLite/read-snapshot portion of BRIEF-03. SQLite stores typed domain records and scoped source state; no provider adapters, acquisition, scheduler, credentials, classification policy, generated summary, or morning baseline are implemented. Task rows without approved mapping rules remain visible in a pending-rules diagnostic outside the three product groups.

This records implementation scope, not completion of full BRIEF-03/04/05. Coordinator verification of the scoped scaffold passed: backend behavior, frontend typecheck/build, actual HTTP/UI, Compose, SQLite process restart and Docker volume persistence. Exact evidence and remaining limits are in [verification](VERIFICATION.md#integrated-backend-scaffold--2026-11-07); no live-provider access or acquisition was tested.

## 2026-11-07: Warsaw timezone and faithful calendar presentation (accepted)

Use Europe/Warsaw as the default application timezone in local development and Compose, with a valid IANA override through COS_TIMEZONE. Empty or absent environment values retain the default. Compute real local-day boundaries rather than a fixed UTC offset; persist instants in UTC and keep all-day values date-only.

Calendar readiness and exact empty counts require complete coverage of the requested day. Preserve canceled, tentative, confirmed and unknown source statuses visibly without deciding an event-exclusion policy. Render all-day spans as single dates or inclusive display ranges while leaving the canonical exclusive end unchanged. Refresh windows, source selection, meeting/conflict rules and other existing gates remain unresolved.

## 2026-11-07: Credential storage and Google account scope (accepted; not implemented)

Store Google OAuth refresh tokens encrypted (AES-GCM) in a dedicated file on a separate secrets volume, never in SQLite content rows, environment variables, logs, images or git. The encryption key lives in the host macOS Keychain and is injected at container start as a temporary secret file; the OAuth client configuration is a gitignored Compose file secret. Access tokens stay in memory. Use read-only scopes, a Desktop OAuth client with PKCE, `state` validation and a loopback-only redirect; run the container as non-root with `0600` secret files.

Accounts in scope: one personal Google account and two company Google Workspace accounts. Gmail may read message content, which requires `gmail.readonly` (a restricted scope) rather than `gmail.metadata`. External "Testing" OAuth apps receive 7-day refresh tokens, so the personal account needs a production-status (unverified) app; Workspace admin policy may block or require allowlisting of the app for company accounts.

Still open: employer permission and Workspace admin policy for company accounts, whether the two Workspace accounts belong to one organization, stored-content limits, retention/deletion and backup/restore. Permission to read content is not permission to persist all bodies indefinitely.

## 2026-11-07: Product direction beyond the read-only Daily Brief (accepted direction; not implemented)

Deliver the connected, read-only, non-AI Daily Brief first. Afterwards, the product may grow into a cross-provider task workspace, a personal daily plan stored in CoS, selected manual task actions, Busy-block calendar automation and AI assistance, in the order given in the [roadmap](ROADMAP.md). The source systems stay authoritative; CoS is not a replacement task manager or mail client.

Each write capability needs its own approved design before implementation: provider write interface, minimal permissions, allowed operations, concurrency/failure handling, readback verification and privacy limits. Read access approved so far does not imply write access. AI may only propose; mutations run through a separate validated execution path that AI cannot reach. How write credentials are separated from the read-only grants is an open decision.
