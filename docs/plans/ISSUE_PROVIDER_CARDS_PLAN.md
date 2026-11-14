# Separate GitHub and GitLab settings cards

Status: Implemented; local production UI/API and synthetic mixed-provider/action verification passed. Live-provider acceptance remains outside this change.
Date: 2026-11-14.

## Objective

Replace the combined GitHub/GitLab issue configuration card with two provider-specific cards inside the existing Integracje settings page. Keep one shared issue-management controller and unchanged backend/provider behavior.

Dependency: complete and verify the [connection-form simplification](ISSUE_CONNECTION_FORM_PLAN.md) first. This plan reuses that form; it does not implement a second version. The [issue integration plan](ISSUE_INTEGRATIONS_PLAN.md) and [shared contracts](SHARED_CONTRACTS.md) remain authoritative. Planning is not authorization for real provider access, and separate cards do not resolve current live-acceptance gaps.

## Pre-change evidence

- `frontend/src/integrations.tsx`: `IntegrationsView` mounts one `IssueIntegrationsPanel`.
- The issue panel owns one status loader, a 30-second visible-page refresh, cancellation/generation guards, serialized management actions and repository/workflow drafts.
- Its rendered output combined one provider-selecting form, all connections and a deduplicated repository summary across providers. The implementation now renders two fixed-provider cards from that same controller.
- Account state and repository state already carry provider and instance identifiers. Use those fields for grouping, never display names or repository paths.

## Intended experience

Render cards in a stable order: **GitHub**, then **GitLab**. Each card contains:

1. Provider-specific read-only integration explanation and simplified connection form.
2. Its connected identities, including instance address where relevant, safe errors and existing credential/management controls.
3. Its repository configuration and coverage summaries, with the current discovery, selection, CoS project mapping and workflow actions.
4. An honest provider-specific empty state when no identities are connected.

Remove the provider dropdown. GitHub stays fixed to GitHub.com. GitLab retains support for GitLab.com and multiple custom instances/accounts. Do not create sidebar destinations, routes, tabs or a Tasks workspace. Keep the existing stacked card layout; this is not a settings redesign.

Each form owns independent in-memory input state: typing a GitHub token must never populate or clear the GitLab form. Provider-specific help must not mention the other provider. Both cards continue to distinguish account connection from repository readiness.

## Implementation

1. Keep one mounted issue-management owner for status fetching, its refresh interval, cancellation, CSRF, mutation serialization and shared account/repository actions. Render two cards from that owner; do not mount two complete copies of `IssueIntegrationsPanel` or duplicate the controller in separate provider implementations.
2. Instantiate the simplified connection form once per fixed provider. Remove the obsolete selector/change-provider path. Preserve stable form identity across status refreshes so polling does not remount forms or erase drafts.
3. Filter connections and repository summaries by provider before rendering each card. Preserve repository deduplication by `(instanceId, externalId)` and complete same-repository coverage across accounts. Keep one network-policy editor per GitLab instance; do not compare an original-array index with an index from a filtered array.
4. Retain shared CoS project choices: a GitHub repository and GitLab repository may intentionally map to the same CoS project. Do not filter CoS projects by provider or merge repository/account/instance identities by names.
5. Preserve repository editor generation/revision checks, Escape/focus return and all existing refresh, disconnect, selection, reconnect, Projects-token and network-policy actions. Only one repository editor need be open across both cards, as today; do not redesign the workflow.
6. Keep the current global action lock: while one management request runs, disable conflicting controls in both cards. Show its progress/error with the initiating provider or connection. A global vault/status failure may affect both cards; neither should imply the other provider is ready merely because a shared request succeeded. Avoid duplicating live-region announcements for one shared failure.
7. Give card headings and any explicitly associated controls provider-qualified unique IDs. Keep Polish strings in `frontend/src/copy.ts`; split combined titles, empty states and reconnect help. Reuse current responsive/theme styling and add only the styles the new structure needs.

## Ownership and non-goals

One implementation owner edits `frontend/src/integrations.tsx`, `frontend/src/copy.ts`, `frontend/src/styles.css`, and applicable README/verification notes after the first plan's handoff. Follow the repository's smaller-model implementation and specification-verification workflow. Do not run both implementations concurrently against the same files.

No new endpoints, provider API calls on render, database migration, credential format, authentication mechanism, synchronization loop, grant scope or repository eligibility policy. Do not rewrite Google/TaskNotes settings or repair unrelated known backend/provider failures.

## Acceptance and verification

- [x] Integracje displays GitHub then GitLab cards without a provider selector. Actual source-free Google/TaskNotes settings still render.
- [x] Simplified forms and advanced settings remain independent and stable through refresh. Submitted secrets clear on success/failure, locally invalid attempts and unmount. A synchronously lock-rejected second form keeps its unsent secret.
- [x] Real source-free requests showed one scheduled status request per 30 seconds, with a measured 30,000 ms gap; a synchronous visibility event triggers one request. Synthetic late-response and global-failure scenarios preserved generation guards and one shared error announcement.
- [x] Source-free, GitHub-only, GitLab-only and mixed synthetic states showed the expected per-card accounts, empty states and repository summaries.
- [x] Interleaved synthetic accounts with overlapping repository names/IDs across providers and GitLab instances stayed separate. One shared repository retained both account coverage rows, with one policy editor per GitLab instance.
- [x] Both providers selected the same CoS project. Synthetic workflow saves, revision-conflict recovery, discovery, selection, deselection and disconnect retained the intended IDs; cancelled native confirmations sent no action.
- [x] Held synthetic requests prevented overlapping actions across cards; progress and permission errors appeared only in the initiating provider card. Connection and repository readiness remained distinct.
- [x] Frontend typecheck/build and Docker production build passed on the final code. Actual light/dark desktop and narrow settings, keyboard disclosure, cross-card editor Escape/focus return, unique IDs, readable errors and horizontal overflow were checked; console inspection returned no entries.
- [x] Source-free health/status/brief and startup/request logs were inspected. Mixed connections, credentials and management responses were intercepted browser fixtures, not real account access or persistence.

Evidence, scoped corrections and remaining limits: [recorded results](../VERIFICATION.md#separate-issue-provider-cards--2026-11-14).

After smoke proof, update README setup/navigation wording and relevant verification notes, remove throwaway verification artifacts, and mark only exercised acceptance items complete. Historical provider failures and unverified live capabilities remain unchanged.
