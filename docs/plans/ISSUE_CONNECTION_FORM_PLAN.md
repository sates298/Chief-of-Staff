# Issue connection form simplification

Status: Implemented; local production UI/API and synthetic connection-request verification passed. Live-provider acceptance remains outside this change.
Date: 2026-11-14.

## Objective

Reduce connection setup to the information the user actually needs to provide. Preserve the existing backend contract, credential protections and explicit repository selection.

This was the first of two settings changes. The subsequent [provider-card split](ISSUE_PROVIDER_CARDS_PLAN.md) is also implemented and reuses the simplified form. References below to the combined form/provider selector describe this first delivery, not the current settings layout. The [issue integration plan](ISSUE_INTEGRATIONS_PLAN.md) and [shared contracts](SHARED_CONTRACTS.md) remain authoritative for access, content, identity and synchronization policy. Neither UI change establishes live integration acceptance or authorizes provider access.

## Pre-change evidence

- `frontend/src/integrations.tsx`: `IssueIntegrationsPanel` owned provider selection, three endpoint fields, credentials, advanced network fields and the connection action. The implementation extracts local form state into `IssueConnectionForm`; status loading and protected API actions remain in the panel.
- `backend/app/api/issues.py`: `ConnectBody` requires explicit `base_url`, `api_root` and `web_root`; continue sending all three.
- `backend/app/domain/issues.py`: `ProviderInstance.validate_endpoints` requires GitLab web root to equal the instance address and API root to equal its base path plus `/api/v4`. GitHub supports only the fixed GitHub.com endpoint pair.
- Reuse existing form styles and native `<details>/<summary>` for progressive disclosure. No dependency is needed.

## Intended experience

| Provider | Default visible inputs | Advanced settings |
| --- | --- | --- |
| GitLab | Instance address, default `https://gitlab.com`; personal access token | Private-network permission, default off; optional preinstalled CA bundle filename; derived endpoints as read-only information |
| GitHub | Personal access token for issues; fixed GitHub.com identity shown as text | Optional Projects token with [current scope and identity requirements](../../README.md#credentials-and-scopes); fixed endpoints as read-only information |

Keep the provider selector until the second plan replaces it with separate cards. The Connect button and provider-specific read-permission instructions stay visible. Use Polish UI strings from `frontend/src/copy.ts`, including “Ustawienia zaawansowane”. Explain that connecting an account does not select repositories or make a source Daily-Brief-ready.

API and web roots are derived, not independently editable. Arbitrary overrides would contradict current backend validation; supporting them would require a separate backend/security decision and is outside these plans. Advanced settings remain editable only where the backend supports independent choices.

## Implementation

1. Keep the form in `frontend/src/integrations.tsx`; extract a small connection-form component with a provider input, local form state and an asynchronous submit callback. The existing panel retains status loading, CSRF, action serialization and API requests. Do not introduce a generic form framework.
2. Replace separate endpoint state with one GitLab instance address. Derive the complete request endpoints at submission and use the same derived values for advanced information. Preserve valid installation subpaths: `https://gitlab.example.com/tools` produces API root `https://gitlab.example.com/tools/api/v4` and web root equal to the instance address.
3. Accept surrounding whitespace and a trailing slash as user-input conveniences without changing host, port or installation path identity. Do not repair HTTP, embedded credentials, query strings, fragments or unsafe paths into acceptable endpoints; preserve the backend's validation and show a safe configuration error. Never send a token while the local address is known to be invalid.
4. Use native disclosure for advanced controls. Collapsing it must not discard entered values, bypass validation, or leave a hidden required input blocking submission without an accessible explanation. The optional Projects token must remain discoverable through visible explanatory copy.
5. Preserve password inputs, request headers/cookies/CSRF, no-store requests, duplicate-submit prevention and secret clearing after an attempted submission, including failure. Clear secret state on unmount and when changing provider in the temporary combined form. Do not store credentials in browser storage, URLs, logs or documentation.
6. Update reconnect instructions: users no longer enter API/web roots. Retain the warning that reconnecting GitHub requires resupplying the optional Projects credential to preserve that access. Existing connection network-policy controls remain available.

## Ownership, dependencies and non-goals

One implementation owner edits `frontend/src/integrations.tsx`, `frontend/src/copy.ts`, `frontend/src/styles.css`, and the applicable README/verification notes. Follow the repository's smaller-model implementation and specification-verification workflow. Do not edit those files concurrently with the card-split work; hand off only after this step is verified.

No backend, schema, provider adapter, OAuth, grant, scheduler or repository/workflow-selection changes. Do not enable private-network access automatically, disable TLS verification, change connected instance identities, or repair recorded unrelated failures.

## Acceptance and verification

- [x] Default GitLab setup exposes only instance address and token as connection inputs; GitHub exposes only its issue token. Scope guidance and Connect remain visible.
- [x] Advanced disclosure works with keyboard input and preserves entered optional settings when collapsed/reopened.
- [x] Inspected intercepted browser request bodies: GitLab.com, a custom host, a non-root installation path with surrounding spaces/trailing slash, and a custom port produce the existing complete API contract. Address changes update the derived endpoints without duplicate slashes.
- [x] Seventeen invalid address cases produced accessible configuration errors and zero connection requests. Private-network permission was false and CA null until explicitly configured.
- [x] GitHub Projects setup remains separate and optional; GitLab submits no Project token. Synthetic failure/success paths clear secrets; a held request and two synchronous submissions produce one request.
- [x] Repository discovery, selection and workflow actions remain in the existing panel without changes in this implementation. Source-free UI preserves Google/TaskNotes settings and explicitly separates connection from readiness. Existing configured/live repository workflows were not reaccepted.
- [x] Frontend typecheck/build and isolated Docker production build passed. Actual light/dark, desktop/narrow settings surfaces were exercised, including keyboard disclosure, error visibility and screenshots; no horizontal overflow or browser console entries were observed.
- [x] Source-free startup, health/status/brief and startup/request logs were inspected. All connection responses were intercepted in the browser with synthetic credentials; no live provider access or real secret persistence occurred.

Evidence and verification limits: [first-delivery results](../VERIFICATION.md#issue-connection-form-simplification--2026-11-14). The second plan is now implemented; see its [verification](../VERIFICATION.md#separate-issue-provider-cards--2026-11-14).

After smoke proof, update the README setup instructions and relevant verification notes, remove throwaway verification artifacts, and mark only observed acceptance items complete. Existing provider compatibility and full-acceptance gaps remain open.
