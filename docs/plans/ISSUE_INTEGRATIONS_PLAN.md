# GitHub and GitLab issue integrations

Updated: 2026-11-14. Accepted R01–R14 and public ISSUE-00 evidence remain authoritative. The branch is now rebased onto `develop` at `5e13762`, including TaskNotes multi-source changes. Schema 13 preserves upstream migrations 1–6 before issue migrations 7–13; see [current rebase compatibility checks](../VERIFICATION.md#rebase-onto-tasknotes-multi-source-develop--2026-11-14). The earlier rebase onto `429d428` used schema 11 and reported 224 backend tests with a known GitLab error, a Calendar relationship failure and one skip. That [historical evidence](../VERIFICATION.md#rebase-onto-develop-verification) is not acceptance of this combined checkout. Full acceptance remains unverified; no unrelated repair loop or assumed upgrade of prerebase issue-bearing schema-10/schema-11 installations is authorized. Read [shared contracts](SHARED_CONTRACTS.md) first.

## 1. Outcome and boundaries

Deliver reusable, persisted read-only GitHub/GitLab tasks and show eligible active work in the existing Daily Brief. This is the next integration delivery after TaskNotes, ahead of Calendar/Gmail acquisition. It does not require the later Tasks workspace or declare the all-domain BRIEF-04 milestone complete.

One master plan is sufficient, but implement it as the seven independently checked stages in section 10, not one large change. Shared identity/security work precedes provider implementation. Default provider order: GitLab first because its repository issue acquisition can use REST, then GitHub with a separate Projects read path. This order is an engineering proposal, not a reduction of the two-provider scope; an unavailable provider gate need not block the other provider's independent work.

### Settings UX follow-up plans — 2026-11-14

The requested settings changes have separate implementation plans:

1. [Simplify the connection form](ISSUE_CONNECTION_FORM_PLAN.md) — implemented and locally verified: GitLab instance address and token, GitHub token, derived endpoints and provider-specific advanced settings. See [verification](../VERIFICATION.md#issue-connection-form-simplification--2026-11-14); connection responses were intercepted synthetic browser cases, not live-provider acceptance.
2. [Split GitHub and GitLab configuration cards](ISSUE_PROVIDER_CARDS_PLAN.md) — implemented and locally verified: two provider-specific cards reuse the simplified forms and retain one status/action controller. See [verification](../VERIFICATION.md#separate-issue-provider-cards--2026-11-14); mixed-account and management-action scenarios used intercepted synthetic browser responses, not live-provider acceptance.

Implement and verify them in that order through one shared-file owner. Repository selection, backend contracts, read-only/security boundaries and the acceptance gaps recorded below remain unchanged. API/web roots are derived rather than independently editable because the existing backend constrains their values.

### Accepted requirements

| ID | Requirement |
| --- | --- |
| R01 | Multiple accounts on GitHub.com, GitLab.com, and explicitly configured custom GitLab instances. GitHub Enterprise Server is excluded. |
| R02 | Explicit repository selection per connection. New repositories remain excluded. Discovery of selectable names is not approval to import their issue content. |
| R03 | Import every accessible unfinished issue in selected repositories whose assignee set is empty or intersects the user's connected identities on that same instance. Assignment to the user plus colleagues qualifies. |
| R04 | One source issue produces one task even when multiple connections observe it. Distinct instances and providers never merge by usernames, emails, titles, paths, or issue numbers. |
| R05 | Daily Brief includes only issues explicitly mapped to In progress in one selected authoritative workflow per repository. Todo/Backlog stays cached but outside every brief task group, even when dated/overdue. TaskNotes rules remain unchanged. |
| R06 | Cache eligible issues even without a usable workflow mapping. Unknown/unmapped/missing workflow values do not become In progress; Integracje must identify the mapping problem. |
| R07 | Source closure OR an explicitly mapped terminal workflow status (Done/Canceled) means finished. Remove the cached task; later reopening/nonterminal transition may make it eligible again. |
| R08 | Cache metadata and complete own issue descriptions locally. No comments, attachments, linked bodies, embedded assets, code checkout, source writes, or AI access. |
| R09 | No task/version history. Verified completion, reassignment outside the eligible set, or verified source deletion removes current cached metadata and description. Failed acquisition preserves cached data with an honest warning. |
| R10 | Deselecting a repository/disconnecting a connection purges content no longer covered by another selected connection. Disconnect removes its local credential. Do not delete shared CoS projects, unrelated tasks, or existing backups. |
| R11 | Each repository explicitly maps to an existing or newly created CoS project; several repositories/providers may intentionally share that project. No name-based merge. |
| R12 | Automatic background acquisition targets source-change visibility within five minutes under healthy connectivity and available quota, including an already-open Daily Brief. |
| R13 | Guided application registration, approval, or suitable credential entry in CoS is acceptable. Exact authorization methods remain evidence-gated; no silent fallback to broad read/write grants. |
| R14 | The future read-only Tasks view will aggregate all source tasks. This delivery prepares canonical data/read boundaries but adds no Tasks tab, list API solely for that screen, personal planning, or task actions. |

User acceptance of local caching does not establish employer/client permission. Obtain that permission before live acquisition. Planning is not authorization to inspect accounts, repository content, or credentials.

## 2. Existing implementation and required changes

Inspected repository code, not a proposed greenfield architecture:

- `domain/accounts.py`: `Provider` supports Google/TaskNotes only. `source_accounts` has a provider constraint and `(provider, external_identity)` uniqueness; different GitLab instances can reuse numeric user IDs.
- `domain/common.py`: `SourceRef.account_id` is required. `entity_id()` hashes `(account_id, resource_kind, namespace, external_id)`. Using the authenticating account for issue identity would duplicate issues and change IDs when that account disconnects.
- `domain/tasks.py`: canonical stages, description, nullable priority/deadline, project and source timestamps already exist. Do not add native task storage or another task model owned by Daily Brief.
- `persistence/sqlite.py`: separate task bodies, append-only migration sequence, snapshots, scoped state and TaskNotes reconciliation already exist. Snapshot visibility and detail lookup join tasks to source states by account/scope. `_task_state_freshness()` currently uses the universal `TASK_FRESHNESS_SECONDS = 60`; detail freshness picks the first active state. These assumptions must change for instance-scoped multi-account issues without changing TaskNotes' target.
- `daily_brief/service.py`: `_task_groups()` currently places all undated Todo in Optional and dated unfinished tasks in Today/Upcoming. Applying it unchanged would flood the brief with imported issues. `_task_metric()` treats all pending-rule tasks as count uncertainty; distinguish unknown issue workflow from a deliberately excluded known Todo.
- `api/tasks.py`: the persisted detail route accepts only validated Obsidian source links. Add verified provider HTTPS links without weakening the existing Obsidian validator.
- `main.py`: TaskNotes owns its lifecycle service. Reuse the single-process startup/shutdown pattern, not its file-reader/mount logic. No issue scheduler/adapter exists.
- `security/credential_store.py`: existing context-bound AES-GCM credential files and Keychain handoff are reusable. `main.py` currently binds one store to `google.refresh`; Google account/OIDC orchestration is not a provider-neutral authorization service.
- `frontend/src/{integrations.tsx,tasknotes.tsx,brief.ts,main.tsx,copy.ts}`: reuse Integracje, metadata-only brief refresh, persisted detail dialog, Polish strings, validation, keyboard behavior and themes. Frontend source references and detail types assume account ownership today.

Do not modify the original handoff or rewrite existing TaskNotes/Google behavior to resemble an issue provider.

## 3. Provider evidence and limits

Official documentation inspected on 2026-11-10 supplies API direction, not proof for the user's accounts or installed GitLab versions:

| Topic | Evidence and implementation consequence |
| --- | --- |
| GitHub issue identity | [Global node IDs](https://docs.github.com/en/graphql/guides/using-global-node-ids): REST `node_id` corresponds to GraphQL `id`. Persist the opaque ID; do not decode it or use repository names/issue numbers as identity. |
| GitHub issue reads | [Issues REST API](https://docs.github.com/en/rest/issues/issues): issue endpoints can include pull requests. Explicitly exclude records with `pull_request`; use raw own Markdown, not rendered HTML or comments. Pin a verified API version at implementation. |
| GitHub workflow | [Projects API](https://docs.github.com/en/issues/planning-and-tracking-with-projects/automating-your-project/using-the-api-to-manage-projects): Project, field and option IDs are separate; items/fields are paginated. Read the selected Project's single-select status values, not issue open/closed as In progress. |
| GitHub authorization | [Token limitations](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens): fine-grained tokens are owner-scoped and cannot access user-owned Projects. | User-owned Project reads may use `read:project`-only if needed; its broader reach over accessible Projects is an approved design choice, not live grant evidence. Keep private issue access separately restricted and verify cross-grant identity/status mapping before claiming compatibility. Never request classic `repo` or Project-write scopes. |
| GitLab identity/pagination | [REST conventions](https://docs.gitlab.com/api/rest/): `id` is instance-wide; `iid` is project-local and normally used in issue URLs/lookups. Persist global issue/project IDs; retain IID/path only as location metadata. Follow actual pagination links/headers, not default first-page results. |
| GitLab issue reads | [Issues API](https://docs.gitlab.com/api/issues/): private-resource `404` can mean lack of access. Use selected-project endpoints, explicit issue/scope/state filters and the full `assignees` array, not deprecated `assignee`. Global issue queries can default to created-by-me. |
| GitLab board semantics | [Project boards API](https://docs.gitlab.com/api/boards/): lists can be label-backed, and boards can have scoping filters. A board column is not automatically an exclusive issue status; an assignee list must not imply In progress. |
| GitLab native status | [Work item status](https://docs.gitlab.com/user/work_items/status/): native statuses depend on version/tier; current documentation identifies Premium/Ultimate and introduction in 18.2. Verify the actual instance's readable schema/API before implementing that mapping. |
| GitLab authorization | [OAuth provider](https://docs.gitlab.com/integration/oauth_provider/): OAuth applications can be user-, group-, or instance-owned; instance-wide app creation is admin-gated on Self-Managed. OAuth `read_api` is read-only but broad within accessible resources. [Access-token scopes](https://docs.gitlab.com/security/tokens/access_token_scopes/) separately document `read_api` for personal, group, and project tokens; `read_repository` is not an issue-API substitute, and `api` grants writes. | `read_api` breadth is an approved design choice with strict CoS repository selection; guided OAuth setup or suitable personal-token entry remains subject to host policy. No token, account, or host was accessed; exact identity/query scope behavior remains unverified. |
| Quota | [GitHub REST limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api), [GraphQL limits](https://docs.github.com/en/graphql/overview/rate-limits-and-query-limits-for-the-graphql-api), and [GitLab REST limits](https://docs.gitlab.com/api/rest/#rate-limits): budgets depend on authentication/instance, GraphQL can return errors with HTTP 200, and multiple credentials can share a user budget. Pace by the actual budget, not token count. |
### ISSUE-00 public-document evidence — 2026-11-10

| Topic | Verified public API fact | Local/live evidence boundary |
| --- | --- | --- |
| GitHub principal and issue identity | [GraphQL global node IDs](https://docs.github.com/en/graphql/guides/using-global-node-ids) are immutable; authenticated REST [`/user`](https://docs.github.com/en/rest/users/users#get-the-authenticated-user) returns `node_id`, the opaque GraphQL `id`. [Issue REST](https://docs.github.com/en/rest/issues/issues) exposes `state` (`open`/`closed`), the full `assignees` array, raw `body`, and a `pull_request` discriminator; explicitly exclude pull requests. | No account/principal probe or repository read is authorized. |
| GitHub Projects and ownership | [Projects REST](https://docs.github.com/en/rest/projects/projects) and [GraphQL examples](https://docs.github.com/en/issues/planning-and-tracking-with-projects/automating-your-project/using-the-api-to-manage-projects) document separate user-owned (`/users/{username}` / `user`) and organization-owned (`/orgs/{org}` / `organization`) ProjectV2 reads. Project fields and single-select options have distinct IDs and connections are paginated. Queries require `read:project`; documented token examples include classic PATs and GitHub App installation tokens. | Fine-grained PATs exclude user-owned Projects. User-owned Project reads may use `read:project`-only if needed; accepting its accessible-Project read reach is design approval, not grant proof. Private issue access remains separately restricted; cross-grant identity and status-to-issue mapping are unverified. |
| GitHub read grants and quotas | [GitHub App permissions](https://docs.github.com/en/apps/creating-github-apps/setting-up-a-github-app/choosing-permissions-for-a-github-app) are split by repository, organization, enterprise and account; permissions require endpoint/query testing. [REST quotas](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api) and [GraphQL quotas](https://docs.github.com/en/graphql/overview/rate-limits-and-query-limits-for-the-graphql-api) vary by user/app/installation; GraphQL may return HTTP 200 with errors and bounded nested connections have a node cap. | No selected-source size, principal-budget sharing, SSO, app approval or five-minute feasibility evidence exists. |
| GitLab principal and issue identity | [REST conventions](https://docs.gitlab.com/api/rest/) distinguish instance-wide `id` from project-local `iid`; IDs must remain instance-scoped. [Users API](https://docs.gitlab.com/api/users/) and [Issues API](https://docs.gitlab.com/api/issues/) expose authenticated-user ID, the full `assignees` array (the singular `assignee` is deprecated), and `state` values `opened`/`closed` (list filters also accept `all`). Project-scoped issue lists avoid the global endpoint's `created_by_me` default. A private-project `404` may mean lack of membership, not deletion. | No host, GitLab version/tier, verified principal, repository, or permission-denied behavior was inspected. |
| GitLab board and native status | [Boards API](https://docs.gitlab.com/api/boards/) returns board lists and label-backed list metadata; board-level assignee, milestone and label filters can scope results. A column is not inherently an exclusive lifecycle status. [Native work-item status](https://docs.gitlab.com/user/work_items/status/) is Premium/Ultimate, introduced in 18.2 and generally available in 18.4; status categories map to binary open/closed, and custom lifecycles are namespace-specific. | Public docs do not establish an intended instance's readable status API/schema, tier/version, group-board scope or unambiguous mapping. |
| GitLab read-only authorization | [OAuth scopes](https://docs.gitlab.com/integration/oauth_provider/) document `read_api` across API-visible groups/projects and `read_user` profile access including `/user`; [access-token scopes](https://docs.gitlab.com/security/tokens/access_token_scopes/) document `read_api` for personal, group, and project tokens, whose reachable resources differ by token type. A personal token can reach all groups/projects available to its user and includes package/container registry access; `read_repository` covers Git-over-HTTP/repository files, not issue API access. `api` grants full read/write API access. | `read_api` breadth is accepted design, but CoS must acquire issue content only from its explicit repository allowlist. Exact credential, identity endpoint, issue/workflow queries and host compatibility remain unverified; no live grant or source read occurred. |

**Approved auth-scope design; live evidence remains open:** GitHub user-owned Projects may use `read:project`-only if needed, accepting its broader read reach over accessible Projects; never use classic `repo` or Project-write scopes. Keep private issue access separately restricted and do not claim the selected Project and issue grants work together until cross-grant human identity and status-to-issue mapping are proven. Organization-owned Projects may use a GitHub App candidate with selected-repository Issues read plus organization Project read, subject to API/query support and owner/SSO approval. GitLab `read_api` breadth is approved with strict CoS repository selection: issue content may be acquired/persisted only from the explicit allowlist even though the credential can read other API resources. Guided OAuth setup or manual entry of a documented personal access token is acceptable where the instance permits it; OAuth registration is not mandatory. Verify the exact human-identity, issue and workflow queries under the selected credential; do not invent extra scopes or implement a speculative combined grant. These are design decisions only: actual grants, host/schema compatibility, employer/client permission, source coverage and quota remain deferred; never use GitLab `api`, admin, impersonation or write scopes.

These are public API facts only. No personal/company/client source, credentials, real hosts, repositories, principals, grants, source counts, or quotas were inspected. ISSUE-G01/G02 and the actual scale portion of ISSUE-G05 remain open; no connected account or provider workflow is claimed.

Required compatibility inventory for each intended connection: instance base URL/API root, installed GitLab version/tier where discoverable, network/TLS prerequisites, verified personal principal ID, repository IDs, workflow kind/IDs, exact read endpoints or GraphQL query fields, exact permissions, quota and organization/SSO approval. Record sanitized results, never private descriptions/titles or credentials, in implementation verification notes.

### Current worktree implementation status — 2026-11-11
 
The table retains pre-rebase milestone evidence, not current full acceptance. The rebased Calendar/security/color and issue checkout now has a bounded [verification report](../VERIFICATION.md#rebase-onto-develop-verification): frontend/build/color and isolated startup pass, while backend discovery remains red on the known GitLab selector and an additional Calendar relationship assertion. The latter's cause is not established. Explicit migration/UI gaps and all live grant/host/content/quota gates remain; no failing gate was repeated or repaired automatically.
 
| Stage | Status | Current boundary |
| --- | --- | --- |
| ISSUE-00 | BLOCKED | Public documentation/design only; intended hosts, grants, content permission, compatibility, quota and scale unproved. |
| ISSUE-01 | PARTIALLY VERIFIED | The earlier schema-11 rebase preserved upstream migrations 1–4 and appended issue migrations 5–11; its synthetic upstream-v4 upgrade retained SQL rows/bodies/grants with integrity/FKs valid, and selected issue/TaskNotes snapshot smoke passed. The latest rebase must also preserve the newer TaskNotes migration prefix; see the latest verification entry for exercised checks. Ready Calendar event visibility and complete public readback/migration/race coverage remain gaps. The old experimental issue-only schema-10 trial was not read or tested. |
| ISSUE-02 | UNVERIFIED | Empty status and limited source-free guards pass; synthetic secure connection, credential lifecycle, revision409, network/cleanup/reconnect flow unproved. |
| ISSUE-03 | FAILED / PARTIALLY VERIFIED | Reader crash fixed; nonempty native-status client-to-storage/brief and partial-workflow smoke pass. Board-selector contract test still errors; native/live compatibility unproved. |
| ISSUE-04 | PARTIALLY VERIFIED | Reader crash fixed; nonempty ProjectV2 client-to-storage/brief and partial-workflow smoke pass. Private cross-grant and owner/SSO/live evidence absent. |
| ISSUE-05 | PARTIALLY VERIFIED / UNVERIFIED | Targeted acquisition/storage cases and persistence regressions pass; complete scheduler/quota/concurrency and measured five-minute evidence absent. |
| ISSUE-06 | PARTIALLY VERIFIED | Frontend typecheck/local and Docker production builds, isolated startup/API and diagnostic UI pass. Earlier narrow backup proof retained; full operations/existing-source acceptance incomplete. |
 
The code's 240-second poll and 300-second issue/workflow freshness threshold do not establish R12. Direct calculation independently preserves TaskNotes' 59/60-second and issue 299/300-second boundaries, not independent workflow/healthy-alternate timing. Selected-project board matching source avoids the earlier undocumented list endpoint, but this does not prove public selector/scoping/native compatibility or working provider acquisition.
 
| Requirement | Stage status | Current implementation boundary |
| --- | --- | --- |
| R01 | PARTIALLY VERIFIED / BLOCKED | Both real clients process synthetic nonempty results; storage supports synthetic account/instance cases. Intended hosts/grants unverified; GHES excluded. |
| R02 | UNVERIFIED | Explicit selection exists in storage; discovery/selection/client filtering not exercised end to end. |
| R03 | PARTIALLY VERIFIED | Both nonempty provider paths and all 22 persistence cases run without prior errors; complete live accessible-source acquisition is unproved. |
| R04 | PARTIALLY VERIFIED | Two observers of one normalized fact yield one task/body and two states; cross-host identity and concurrency unproved. |
| R05 | PARTIALLY VERIFIED | Both mapped-active client results enter Today through real storage/composition; failed-workflow facts remain cached/nonactionable. Full live/coexistence proof absent. |
| R06 | PARTIALLY VERIFIED | Synthetic failed-workflow facts survive client-to-storage/detail without Today inclusion; missing-workflow/Project-credential contract cases pass. No intended host accepted. |
| R07 | PARTIALLY VERIFIED | Formerly blocked persistence cases now pass, including terminal/reopen/stale generations. Complete independent multi-observer runtime matrix was not repeated. |
| R08 | PARTIALLY VERIFIED | Real clients preserve synthetic full body; detail-only behavior passes storage/composition and failed-workflow HTTP smoke. Complete live privacy boundary unproved. |
| R09 | PARTIALLY VERIFIED | Unknown hides actionable task with retained detail; failed read preserves stale/partial active cache; full deletion/reassignment/history matrix unproved. |
| R10 | PARTIALLY VERIFIED | First observer deselection preserves shared detail; last removes body/detail; credential/crash/shared-project flow unproved. |
| R11 | UNVERIFIED | Synthetic explicit mapping persists; API revision409/concurrency and UI mapping flow unproved. |
| R12 | BLOCKED | No observed live sizes, quota or measured five-minute source-to-visible path; working scoped synthetic reads are not timing acceptance. |
| R13 | UNVERIFIED / SECURITY GATE | Actual production setup/diagnostic UI renders; secure intake, scopes/principal, expiry, reconnect and SSO remain unproved end to end. |
| R14 | PARTIALLY VERIFIED | Two-provider canonical flow passes scoped synthetic read/storage/composition; no Tasks/AI/source writes added. Complete selected-source reuse acceptance absent. |
 
**Credential boundary:** the UI accepts a GitLab personal access token or GitHub fine-grained personal access token for selected repositories. Use GitLab `read_api` only, with strict CoS repository selection; the scope is broad across API-visible resources. GitHub issue tokens should be fine-grained with selected-repository Issues and Metadata read-only permissions, never classic `repo`. GitHub Project status reads use a separate credential with exactly `read:project`, and current code checks the same human identity. This scope may read other accessible Projects, and it does not prove private issue status is visible across grants. Scope and access requirements remain operator/provider gates, not live evidence.
 
`GET /api/integrations/issues` exposes persisted local status. Setup/discovery/configuration/selection/refresh/disconnect use protected local routes under that prefix; `GET /api/tasks/{task_id}` returns persisted task details and validated source navigation; `GET /api/daily-brief` remains provider-I/O-free. No provider setup action writes to source issues. Deselect/disconnect purge only current uncovered cache; SQLite backups may still retain older descriptions and credentials remain in the separate encrypted volume.
 
The earlier final full pass failed and did not trigger automatic repairs. The user later explicitly approved three P1 fixes and one bounded independent check: those fixes pass exercised checks, but one board-selector error and broader/live gates remain. Both [historical](../VERIFICATION.md#final-issue-integration-verification) and [latest scoped](../VERIFICATION.md#approved-p1-fixes-verification) evidence are preserved. No further repair/retry follows without authorization. No real provider credentials, private source or source mutations were accessed.

### Blocking gates

| Gate | Required evidence | Blocks |
| --- | --- | --- |
| ISSUE-G01 | Actual host/workflow compatibility, explicit source selection and permission to copy its metadata/descriptions locally. Include user-owned versus organization-owned GitHub Projects and relevant GitLab project/group boards. | Live content discovery/import for that source |
| ISSUE-G02 | For each intended source, establish the exact approved auth mechanism and minimum read permissions for identity, selected issues and workflow reads; understand token expiry/refresh, app approval, SSO and installation identity. | Blocks final host-specific auth/query selection for a live connection and live authorization claims, not local implementation or synthetic testing of a selected documented flow. The approved `read_api` and `read:project` breadth choices are design only; no grant or API compatibility is proven. |
| ISSUE-G03 | Identity/coverage migration, source-reference consumers, eligibility, purge and stale-worker barriers are proved without damaging Google/TaskNotes data. | Persisted issue acquisition |
| ISSUE-G04 | Complete pagination, workflow-only change detection, safe negative evidence, privacy-safe reads and bounded runtime work are proved for the actual APIs. | Claiming complete source coverage/ready state |
| ISSUE-G05 | Realistic selected-source counts and quotas support the measured five-minute end-to-end target; mixed-account/failure/UI/backup evidence passes. | Final integration completion |

Resolve ISSUE-G02 before selecting the final host-specific auth/query combination for a live source or claiming live access; documented, user-approved auth-flow mechanics and credential protections may be implemented and tested locally with synthetic credentials without live grants/probes. Do not implement a speculative combined grant or claim compatibility until the exact issue/workflow queries and verified human-identity endpoint/scope behavior are established. GitHub App authorization is a candidate for organization/private-repository reads; verify personal-Project coverage and keep private issue permission separately restricted. GitLab `read_api` is accepted only with strict CoS allowlisting of issue content. Where the approved read design cannot meet the required workflow with safely restricted acquisition, document the exact blocker and request a specific security decision. Never quietly request classic `repo`, GitLab `api`, or impersonation/admin scopes. A readable issue-only connection can still satisfy R06 without claiming workflow readiness, but it does not prove the complete workflow capability.

## 4. Proposed shared contracts and identity cutover

These are implementation decisions proposed by this plan; R01-R14 are the accepted product policy. Freeze concrete Python/HTTP types at ISSUE-01 before handing them to implementers.

### Identity, not observing credentials

1. Add a persistent `ProviderInstance` for GitHub.com or each GitLab base URL. Store provider, canonical HTTPS base URL/API root and a stable internal ID. Distinguish host/port and a verified installation base path where relevant. Do not merge aliases or change instance identity implicitly on redirects. GitHub web/API hosts are the explicit pair `github.com`/`api.github.com`.
2. A connected personal account is `(instance_id, provider_principal_id)`. Verify with authenticated `/user` or GraphQL `viewer`, not a form username, email, or installation/bot identity. Keep display names/logins separate. Multiple credentials may belong to one account; installations/project tokens cannot establish who the human user is by themselves.
3. Change `SourceRef` to permit exactly one owner: existing `account_id` OR new `instance_id`. Account-owned Google/TaskNotes records keep their exact current identity tuple and UUIDs; issue records use `(instance_id, resource_kind=task, namespace=issues, immutable_issue_id)`, with an explicit instance discriminator in UUID input. `account_id` is null for issues, never a fabricated instance-as-user account or whichever credential happens to be available.
4. Repository identity is `(instance_id, immutable_repository_id)`. Paths, issue numbers/IIDs, account labels and URLs are mutable provenance, not keys. Verify ID continuity for rename/transfer/move; do not invent equivalence if a provider move creates a different issue ID. An issue moving outside selected repositories loses coverage, not its historical source identity.
5. Keep observing connection/principal, repository, current acquisition scope and workflow mapping separate from canonical issue identity. Change account/scope joins in snapshots, detail reads and validation to explicit issue coverage joins. SourceState still describes the observing connection/account; it is not the entity owner.
6. Maintain one repository-level workflow/project configuration shared by its selected connections. Reject conflicting mappings rather than letting whichever account syncs last overwrite them. Disconnect/reconnect must not change repository configuration, task IDs or the shared project reference while other connections cover it.

This intentionally revises the account-only source-key proposal in shared contracts. It is not permission to change the IDs of already stored account-owned records. Migrate every affected serializer, reader, validator, frontend consumer, sample contract and behavioral test together; no deprecated account-owned issue path or compatibility shim.

### Persisted records

Use typed SQLite tables/columns, not arbitrary provider payload JSON. Proposed responsibilities; the integration owner fixes DDL and append-only migration numbers:

| Record | Fields/invariants needed now |
| --- | --- |
| Provider instances | Stable ID, provider, canonical endpoint configuration; no credentials. |
| Source accounts | Existing fields plus nullable instance FK for issue accounts. Preserve Google/TaskNotes IDs and their uniqueness; issue-principal uniqueness includes instance. Rebuild provider/unique constraints safely with existing Google authorization FKs intact. |
| Issue connections | Stable ID, account FK, supported auth kind, enabled/auth state, opaque credential reference, verified permissions and safe errors. Allow several credentials for the same principal; no token/client-secret/private-key material in SQLite. |
| Issue repositories | Instance FK, immutable external ID, current display path/URL and repository-level project/workflow settings. Workflow selection and option mappings are typed and carry a revision. |
| Repository selections | Connection/repository coverage edges, enabled state and current configuration generation. Explicit allowlist only. |
| Issue facts | Task FK, repository FK, immutable issue ID, display number/IID, source open/closed state, raw authoritative workflow value, mapping/readiness diagnostic and current assignees (provider IDs and minimal display metadata). Unique instance/issue key. No source history or raw payload bag. |
| Current observations | Task/connection/repository coverage and last observed generation/time; no extra description copies or version history. Failed observations cannot negate another connection's verified coverage. |
| Existing task/body tables | Canonical normalized attributes and one own-description body per task. Extend identity uniqueness/FKs for instance ownership. Metadata-only snapshot reads must not load body columns. |
| Source state/checkpoints | Per selected connection/repository, with acquisition completeness, independent workflow readiness, effective freshness target and current configuration generation. Separate issue and workflow checkpoints where the API requires them. |

Keep canonical tasks usable outside Daily Brief. Add typed issue provenance/assignment projections at the persistence/domain read boundary rather than making future consumers parse Daily Brief responses or provider JSON. Expose minimal provider/host/repository/issue reference and assignment display in brief/details where needed. Do not create dummy assignees for TaskNotes or synthesize a CoS plan from workflow state.

### Eligibility and workflow mapping

Let `M(instance)` be the set of explicitly connected verified personal principal IDs on that instance. A temporary token expiry/locked vault does not erase a connected identity; explicit disconnect removes it only when no remaining connection represents that principal.

```text
assigned_to_me = intersection(issue.assignee_ids, M(issue.instance)) is nonempty
assignment_eligible = issue.assignee_ids is empty OR assigned_to_me
finished = issue.closed OR authoritative_workflow maps to Done/Canceled
cache_eligible = selected coverage AND assignment_eligible AND NOT finished
brief_eligible = cache_eligible AND authoritative_workflow maps to In progress
```

Missing/incomplete assignee data is unknown, not unassigned. An unavailable workflow cannot prove terminal status; retain otherwise source-open eligible issues with unknown mapping, but never invent In progress. Preserve raw status values and distinguish a known unmapped value from transport failure. Map known Todo/Backlog values only when distinct source meanings exist; no requirement to invent that distinction.

GitHub selectors contain Project ID, status field ID and explicit option-ID mappings. GitLab selectors identify one native lifecycle/status source OR one project/group board and selected status-bearing lists/label IDs plus its scoping predicates. Only one authority is active per repository. Validate disjoint active/terminal mappings. For multiple matching incompatible GitLab columns, mark status ambiguous rather than guessing an ordering. Workflow renames retain ID-based mappings; deletion/replacement of selected field/options requires remapping and must not reuse a matching display name silently.

Changing M(instance), repository selection, project mapping or workflow configuration increments the relevant generation and re-evaluates affected cached eligibility. Never purge tasks still assigned to another connected identity. A newly connected identity can make previously excluded issues eligible, so perform a complete catch-up rather than waiting for those issues to change again.

## 5. Acquisition and reconciliation

### Read scope and transport

- Discover only the minimal account/repository/workflow metadata needed for explicit selection. Import issue content only from selected repositories. If a shared Project/board API necessarily returns references outside selected repositories, discard them before content hydration/persistence; do not query unrelated bodies. Verify query field selection avoids descriptions for excluded items.
- Prefer selected-repository issue enumeration plus authoritative workflow reads. Do not use an account-global created/assigned issue endpoint as the complete task universe; it misses unassigned work and other connected identities. Use server-side eligibility filters only when their union is proved equivalent to R03.
- GitHub: REST for repository issues and verified identity; GraphQL read-only queries for selected Projects/status fields and any necessary node lookups. Filter out PRs and Project draft items. A GraphQL POST containing a query is permitted; GraphQL mutations and REST content writes are not.
- GitLab: selected project REST issues, explicit `scope=all`/state/type semantics as applicable; project/group board configuration reads or a verified native work-item status API. Exclude incidents, epics, merge requests and standalone work-item tasks from this issue-only delivery.
- Complete every page, including nested assignees/labels/Project fields/items where used. Follow verified cursor/Link semantics; reject repeated cursors, truncation, oversized responses and GraphQL partial errors as incomplete coverage. A `304` validates only its exact cached request representation, not a changed query/workflow/selection.
- Page/request/response/body/run limits are required safety bounds, not silent import caps. Measure them against selected-source sizes. An exceeded bound produces partial/error state and preserves cache; do not claim that the first N issues satisfies “all unfinished issues.” Descriptions may be bounded for transport safety, but never silently truncated and presented as complete.

### Reconciliation procedure

1. Capture selected connections, repository/workflow revision, the instance's identity-set generation and relevant checkpoints. One non-overlapping repository reconciliation owns canonical writes; bounded parallelism is only across independent repositories within actual shared quota budgets.
2. Outside SQLite write transactions, acquire bounded complete views for applicable connections. Include issue state/assignees and the authoritative workflow. Metadata filtering precedes description hydration where the API permits it; discard unavoidable unrelated response fields, never log/store them.
3. Normalize and union current observations by immutable instance/issue identity. Treat confidential/restricted visibility as connection-specific; do not assume every account sees the same listing. Resolve contradictory current observations through a bounded authoritative reread or mark that issue/scope incomplete. Never use last-finishing request as conflict resolution or resurrect an issue from an older cached observation.
4. In one short transaction, recheck all captured generations and that the connection is still selected/usable for this operation. Discard outdated results after disconnect, deselection, identity-set change or remapping. Persist canonical metadata/body, current coverage, safe removals and the corresponding completed checkpoint atomically. Incomplete scope results never perform an absence sweep or advance a complete-success checkpoint.
5. A failed connection records attempt/error independently. Successful independent scopes can progress; a failed repository does not roll back other repositories. Entity-level verified closure/terminal/reassignment can remove that entity after safe version/conflict checks without pretending the entire listing completed.
6. Reopening a purged issue requires rediscovery: source-open enumeration and workflow reads must also include open issues currently in terminal workflow columns, even though their bodies are not retained. Otherwise a Done -> In progress change would be invisible.

### Negative evidence and races

- An issue missing from an In progress view has not been deleted. A missing eligible-filter result can mean reassignment, closure, changed board scope, transfer, lost visibility or pagination drift.
- Confirm removal through an explicit current source state or a verified complete same-scope reconciliation whose visibility semantics are established. Prefer direct reread before destructive absence-based removal. `401`, `403`, an isolated `404`, null GraphQL nodes, page failures and permission loss are not deletion proof; preserve affected cache with a safe access/coverage warning.
- A confirmed source closure or mapped terminal state invalidates all older observations of that source issue, not just the current credential's edge. A failed second connection must not keep a confirmed finished issue alive. Conversely, deselecting one connection removes only its coverage until the last eligible selected coverage disappears.
- Configuration changes hide/purge the newly unselected local scope, not claim provider deletion. Disconnect/deselect and in-flight reconciliation must serialize through the generation check. Readers cannot retrieve purged descriptions through an old task ID.
- Issue `updated_at` alone is insufficient evidence for Project-field changes, board changes or workflow reopening. Poll the selected workflow independently unless actual API evidence proves a complete equivalent delta. Checkpoint overlap/dedup and periodic complete reconciliation are mandatory when using verified deltas; never promote a partial or filtered delta to a full snapshot.
- Neither provider promises a cross-page transaction snapshot. Verify pagination under concurrent updates, use overlap/direct rereads for destructive changes, and report incomplete coverage instead of asserting certainty where the API cannot establish it.

## 6. Credentials, network boundaries and local management

Reuse the encrypted credential store, Keychain handoff, same-origin API and local trusted-OS-user deployment. Do not reuse Google OIDC/scopes or reinterpret `GoogleAuthorization` as an issue connection.

- Store provider-specific credential envelopes under distinct associated-data contexts in the existing protected credential directory. Reuse its ownership/mode checks and non-root operation. Preserve existing Google ciphertext/context and key initialization/reset safety: a nonempty issue credential store must also prevent accidental key reinitialization.
- Keep long-lived tokens, refresh tokens, OAuth secrets and any app signing keys outside SQLite, logs, environment variables, browser storage, source control and backups of the task database. Use the existing private-file secret convention for initial application configuration, or encrypted storage where implemented. Access tokens remain memory-only; refresh/rotation is serialized per grant and provider-specific.
- Persist staging/reconnect/locked/policy-blocked/local-delete-failed states honestly. A credential authenticating the wrong account is not a successful reconnect. Replacement retains stable principal/connection/task IDs and must not revoke another still-used grant.
- Extend local management's existing Host/Origin checks, session cookie, CSRF, request-header and no-store protections. For browser consent, bind single-use state/PKCE where supported to the provider instance, expected principal on reconnect, redirect URI and initiating local session. Do not use a callback-supplied arbitrary host as a token endpoint.
- Custom GitLab hosts are an explicit outbound allowlist, not arbitrary URL fetch parameters. Require HTTPS and certificate verification; validate scheme, credentials, query/fragment, port, base path, API root and redirects. Reject loopback/link-local/metadata targets. Private/VPN hosts and custom CA chains require explicit approved endpoint/network configuration and actual container reachability proof; never disable TLS verification or broaden access to a subnet implicitly. Validate pagination/redirect destinations against the same endpoint policy before sending authorization headers. Avoid environment-inherited proxies unless explicitly approved.
- Provider issue navigation is a separate browser HTTPS allowlist tied to the verified instance/repository. Do not follow source links on the backend or fetch description images/links. Preserve exact validated Obsidian links for TaskNotes. Escape descriptions as text in the current dialog; a Markdown renderer is not required.
- Disconnect first disables local use and invalidates active generations, then purges uncovered tasks/bodies and removes that connection's local secret. Credential-file deletion and SQLite changes are not one transaction: use a persisted idempotent cleanup state resumed after restart. If local deletion fails, stop acquisition and show the failure; never claim successful disconnect while the credential remains usable.
- Do not automatically revoke a shared app installation/PAT/grant or copy Google's grant-wide revocation behavior. Use a provider-verified narrowly scoped revocation only if its impact is established; otherwise provide the provider's manual access-removal instructions. Local disconnect must not depend on successful remote revocation.

## 7. Daily Brief, details and future Tasks boundary

### Projection

Dispatch issue-source inclusion before the existing generic deadline/Todo rules. Eligible In progress issues go once into `today`; no issue appears in `optional` or `future`. Known Todo/Backlog issues do not appear in `pending_rules` merely because they are excluded from the brief. Do not serialize hundreds of unmapped issue titles as a substitute backlog; expose repository-level workflow diagnostics through Integracje and safe source/section status instead.

The task metric counts distinct Today IDs across TaskNotes and issue sources before project filtering. Unknown workflow/eligibility coverage makes the total partial/indeterminate as appropriate, not an exact zero. Preserve observed subset counts only with explicit partial labeling; do not let an issue-only acquisition success clear a missing-workflow warning. Reuse existing ordering for included tasks using verified dates/priority; source ordering is not personal CoS planning.

No fabricated deadlines/priorities: GitLab issue `due_date` preserves date-only meaning; GitHub does not gain an issue deadline from a milestone due date or arbitrary Project date field. Optional additional field mapping needs verified semantics and an explicit mapping decision, not title/label heuristics. Labels remain source tags; source priority is null unless a real approved mapping exists.

### Reusable read boundary

- Keep canonical snapshots and typed issue provenance outside Daily Brief models. Refactor only where necessary so task details/future consumers can reuse them; no generic repository framework or speculative Tasks API.
- Extend the existing persisted `GET /api/tasks/{task_id}` and its actual frontend validator/dialog for instance-owned tasks, all relevant source-state coverage, provider/repository/issue reference and useful assignment display. Never arbitrarily select the first account's freshness when another credential covers the issue.
- Daily Brief stays metadata-only; descriptions are read consistently from SQLite on detail requests. Query only relevant active issue rows plus aggregate repository/coverage diagnostics for the brief, rather than loading/serializing the entire imported backlog on every browser refresh. Canonical full-task readers remain separate. No provider calls in brief/detail/status GETs. Explicit bounded repository/workflow discovery endpoints may call providers and must be clearly separated from cached status reads.
- Preserve no-store/Host/Origin protection, source-safe links, null versus empty description, stale details, 404 after verified purge and safe 503 on storage failure. An open dialog refreshes/removes its old body when the issue disappears. Late responses after close/selection/account changes must be discarded.
- Replace the detail response's singular `source_state` with `source_states` for all task providers in one contract cutover; TaskNotes normally returns one state, issues can return several. Update the snapshot/model/API/frontend validators/dialog/tests together, without an old-field alias. The response-level stale/availability reflects usable union coverage, while individual failed connections remain inspectable. An enabled repository with unknown workflow/assignment inclusion makes the task metric null and partial when other usable data exists; a known complete empty scope can yield zero. A known cached subset after failure can retain its observed numeric count only with partial/stale labeling.

### Integracje

Reuse the existing destination, with provider-specific setup components rather than expanding one giant mixed-provider form. Required flow: register/verify instance -> authorize/verify human account -> discover/select repositories -> map each to an existing/new CoS project -> select/validate one workflow and option mappings when available -> enable acquisition -> show pending/complete/partial/error states.

Distinguish authenticated, repository-selected, issue-cache-current and workflow-ready. A connected account with no selected repository is not a ready task source. A repository with cached issues but missing workflow mapping remains imported and explicitly not Daily-Brief-ready. Show per-connection/repository last attempt/success, elapsed staleness, safe error and next permitted attempt when rate-limited; no secrets/raw responses. Shared repository configuration is shown once, with its covering accounts.

Use Polish copy in `copy.ts`; preserve light/dark, narrow layout, focus/keyboard behavior, existing project filters and open dialogs during refresh. Do not add a disabled placeholder Tasks navigation entry.

### Proposed local API surface

These are local configuration operations, not writes to source issues. The integration owner freezes request/response DTOs in ISSUE-01/02; provider auth routes are finalized only after ISSUE-G02.

| Route | Contract |
| --- | --- |
| `GET /api/integrations/issues` | Persisted safe instances, accounts/connections, selected repository configuration, available CoS projects, cleanup state and per-scope acquisition/workflow diagnostics. No provider calls or secrets. |
| `POST /api/integrations/issues/instances` | Register an explicitly approved provider endpoint; validate outbound policy before any subsequent authenticated request. Reuse an already registered identical instance. |
| Provider-specific connect/authorize/callback routes | Implement only the verified auth flow selected at ISSUE-00. Verify the human principal, store the secret outside SQLite and return safe connection metadata. No universal token endpoint or unconditional support for every auth method. |
| `POST /api/integrations/issues/connections/{id}/repository-discovery` | Explicit bounded/paginated selectable metadata lookup, with CSRF/session protection. Does not select repositories or import issues. |
| `POST /api/integrations/issues/connections/{id}/workflow-discovery` | Read minimal workflow/field/option metadata for a verified repository candidate; no unrelated issue body acquisition. |
| `PUT /api/integrations/issues/repositories/{id}/configuration` | Atomic explicit selection/covering-connection changes, one workflow mapping and either an existing project ID or a new project definition. Require expected revision; conflicts return 409. Enabling requires a project mapping, but workflow may remain incomplete under R06. Never silently overwrite another connection's repository-level mapping. |
| `DELETE /api/integrations/issues/connections/{id}/repositories/{repository_id}` | Deselect this coverage edge, invalidate in-flight generations and purge only newly uncovered content. |
| `DELETE /api/integrations/issues/connections/{id}` | Idempotent disconnect and persisted local credential/content cleanup. Return pending/failed cleanup honestly; do not claim completion before local deletion succeeds. |
| Existing brief/detail routes | Continue persisted reads with the shared source-reference/detail contract cutover; no future-workspace task-list endpoint in this delivery. |

Keep validation errors safe, storage failures as safe 5xx, unavailable discovery/auth as identified provider errors and cached-status reads independent of those operations. Protect mutation/configuration endpoints using the existing local management boundary; never put a token in a path/query parameter.

## 8. Freshness, scheduling and failure isolation

The five-minute requirement is source-change -> completed acquisition -> persisted snapshot -> open-browser refresh, not a five-minute timer plus acquisition time. Proposed starting budget: a healthy repository begins a cycle at least every 240 seconds, completes required issue/workflow work within 45 seconds, and existing foreground refresh takes at most 10 seconds; reserve the remaining 5 seconds. This is a measured feasibility target, not a claim about arbitrary source sizes or quotas. Initial bootstrap coverage is pending until complete; record bootstrap time separately.

One lifecycle-managed issue scheduler in the existing single API process, with non-overlapping repository jobs, bounded workers, bounded socket/connect/read/total-run work, cancellation/shutdown and shared per-principal/installation quota pacing. Do not block the event loop with synchronous requests; reuse pinned `requests` only with bounded worker execution, or deliberately add/pin an async client if needed. No webhooks/public ingress, Redis, Celery or multi-worker API deployment.

Derive issue staleness at 300 seconds since the last complete successful relevant acquisition; acquisition failures immediately mark affected cached data stale/partial. Derive workflow freshness independently so fresh titles cannot hide an old status. Keep TaskNotes at its approved 60-second threshold; remove the universal task freshness assumption without changing its semantics. All brief/detail/integration reads use one consistent effective-freshness calculation, with union coverage aware of healthy alternate credentials and explicit errors on failed selected connections.

Honor `Retry-After`, reset headers, GitHub GraphQL costs/errors and instance-specific GitLab limits. Bounded backoff and cooldown do not occupy a SQLite transaction or delay unrelated hosts. Do not rotate credentials to evade a shared user/installation rate limit. Expired/revoked grants require a reconnect state; transient failures preserve cache and actual last success. A stuck/stopped scheduler cannot remain green because the last stored phase was ready.

At ISSUE-00 record selected repositories, eligible/open issue counts, shared Project sizes, number of principal/installation budgets and worst-case page/query costs. At ISSUE-05 measure bootstrap, steady-state issue changes, workflow-only changes and reopened terminal issues. If the budget fails, optimize query shape/paging/reuse within approved scope or obtain an explicit cadence/scope decision; never silently drop repositories/backlog or relax the target.

## 9. File ownership and implementation contracts

| Owner | Files/responsibility |
| --- | --- |
| Integration owner | `domain/common.py`, `domain/accounts.py`, task/project shared contracts, `config.py`, `main.py`, migrations/queries in `persistence/sqlite.py`, shared issue eligibility/coverage/lifecycle, API composition, source-safe links, all frontend changes and shared documentation. Owns every shared-file integration and migration number. |
| GitLab implementer | Concrete modules under `integrations/gitlab/`, provider-specific auth/read/normalization and behavioral tests; exact API/schema evidence for supported instances. No independent edits to shared persistence/frontend/runtime files. |
| GitHub implementer | Concrete modules under `integrations/github/`, provider-specific auth/REST/GraphQL read/normalization and behavioral tests; personal/organization Project capability evidence. Same shared-file restriction. |
| Verification owner | Check implementation against R01-R14 and the scenario matrix, actual HTTP/UI/log/backup evidence; report gaps rather than narrowing acceptance. |

New shared issue domain/service modules belong under `domain/` and `integrations/` only when concrete provider consumers need them. Preserve category boundaries; provider adapters return typed data/coverage, not SQLite sessions, FastAPI responses or Daily Brief groups. A small shared issue-acquisition contract may be extracted once its first real consumer exists; no universal provider registry or empty adapters.

Before worker implementation, the integration owner fixes and supplies: SourceRef/UUID rules, typed acquisition result (repository, generation, observations, completeness by issue/workflow scope, safe errors/checkpoints), repository/workflow settings, identity-set semantics, purge precedence, source-state aggregation and HTTP/TypeScript shapes. Auth interfaces remain provider-specific where grants differ. No worker invents competing contracts.

Follow plan -> smaller-model implementation worker -> coordinator verification. Use visible supervised Orca workers for delegated implementation; assign disjoint provider files and a single shared integration owner. Workers do not run build/lint/tests/formatters mid-flight; coordinator runs the stage's integrated checks after edits are assembled. Begin each stage by checking current branch/dirty files and preserving unrelated work. No automatic merge, reset, push or live content access.

## 10. Ordered implementation stages

### ISSUE-00 — Compatibility and security evidence

- **Objective:** resolve source-specific uncertainty before selecting credential flows or promising workflow coverage.
- **Scope:** sanitized compatibility inventory from section 3; exact endpoint/query/permission matrix for GitHub personal/organization Projects and intended GitLab variants; content authorization and custom-host network requirements; source-size/quota estimate. Use public docs first. Actual human consent and narrowly scoped live reads require explicit source permission.
- **Dependencies:** accepted requirements only. No dependency on the future Tasks view, Calendar/Gmail consent or provider write access.
- **Acceptance:** ISSUE-G01/G02 resolved per intended source, or a precise blocked capability and needed permission/security decision recorded. Distinguish personal identity credentials from app/project bot credentials. Do not count a blocked variant as supported.
- **Verification:** official source links plus authorized read-only identity/repository/workflow probes when available; sanitized status/count/type evidence, not secret/raw-body dumps. No issue mutation or private fixture copied into git.

### ISSUE-01 — Identity, canonical storage and policy cutover

- **Objective:** make one issue retain one task ID across accounts before introducing live issue persistence.
- **Scope:** instance-owned SourceRef/UUID path; account/provider constraints; typed issue/repository/coverage/generation records; atomic reconcile/purge and metadata/detail reads; explicit issue-only brief policy and per-source freshness. Update every affected shared consumer together. Keep new issue acquisition disabled; existing TaskNotes acquisition continues unchanged.
- **Dependencies:** identity facts from ISSUE-00; exact shared contracts supplied by the integration owner. No credential needed for synthetic verification.
- **Acceptance:** fresh and existing databases migrate safely; Google/TaskNotes IDs, grants, body ownership and behavior survive. Two accounts observing one issue yield one task; different hosts with equal numeric IDs remain distinct. Known issue Todo/Backlog never enters any brief group, unknown mappings do not become exact counts, and TaskNotes keeps existing placement/freshness. Stale-generation writes cannot restore purged content.
- **Verification:** deterministic policy/real-SQLite transition tests plus a disposable runtime script exercising reconciliation -> snapshot/detail -> purge/reopen with synthetic observations. Prove migration rollback and FK integrity. No fixture-backed production adapter.

### ISSUE-02 — Secure management and configuration

- **Objective:** deliver the local lifecycle/configuration boundary needed by both real provider slices without claiming authorization or sync success that has not happened.
- **Scope:** instance allowlist/TLS policy, provider-separated encrypted credential contexts, connection lifecycle/generation checks, repository coverage selection, explicit project creation/mapping, workflow configuration validation, per-source cached status APIs and Integracje components. Add provider-specific authorize/discovery controls only with their real implemented provider flow in ISSUE-03/04; do not ship fake success buttons or placeholder Tasks UI.
- **Dependencies:** ISSUE-01; ISSUE-G02 before wiring each provider's real authorization. The shared shell is not a connected-provider milestone.
- **Acceptance:** valid local setup persists and rejects conflicting repository mappings; management is Host/Origin/CSRF protected; no secrets echo in status/UI/logs. Deselect/disconnect cleanup is idempotent, shared coverage survives, interrupted deletion resumes after restart, key-lock/error states remain honest and existing Google/TaskNotes setup is usable.
- **Verification:** local HTTP/SQLite/filesystem security and lifecycle cases; actual Integracje in light/dark/narrow/keyboard layouts. Exercise setup validation through a running app without fabricating a provider account or repository. Real account flow is proved in each provider slice.

### ISSUE-03 — GitLab complete vertical slice

- **Objective:** real selected GitLab issues flow through authorization, acquisition, persistence, brief and full persisted details.
- **Scope:** approved GitLab auth and verified personal identity; selected-project issue pagination; selected project/group board semantics or verified native status source; raw assignees/descriptions/dates; independent workflow polling; complete reconciliation; scheduler registration; actual provider setup/status/navigation UI. Implement each intended workflow variant through its evidence gate, not a guessed universal GitLab status endpoint.
- **Dependencies:** ISSUE-00 for each host, ISSUE-01/02, ISSUE-G01/G02/G03. Native-status and board capabilities may have distinct compatibility evidence; neither may be falsely advertised based on the other.
- **Acceptance:** source-open mine/unassigned issues import across complete pages; active ones appear once in Today, non-active remain persisted only; workflow-missing import works; terminal/remap/reopen behavior and safe removal hold. Custom-instance identity/TLS and account isolation work. GitLab is usable without a GitHub credential.
- **Verification:** provider boundary tests with synthetic responses; actual authorized hosted/custom GitLab read -> SQLite -> direct/proxy HTTP -> actual UI/details. Human-made or already existing source transitions prove status-only changes, assignment and closure/reopening; CoS must not perform those mutations. Unavailable live variants remain explicitly unverified, not covered by a sandbox-only claim.

### ISSUE-04 — GitHub complete vertical slice

- **Objective:** the same end-to-end behavior for GitHub.com without assuming GitLab workflow/auth semantics.
- **Scope:** approved personal identity and selected repository reads, explicit PR exclusion, immutable IDs, selected personal/organization Project field/option mapping and complete nested pagination, workflow-only changes, bounded GraphQL query errors/quotas, terminal and archived-item semantics, provider setup/navigation/status UI. Reuse shared coverage/policy/storage rather than create a second reconciliation framework.
- **Dependencies:** ISSUE-00 GitHub capability/permissions, ISSUE-01/02 and ISSUE-G01/G02/G03. Default integration order follows ISSUE-03; independent provider files may be developed earlier once contracts are frozen, without overlapping shared edits.
- **Acceptance:** personal/company identities remain distinct but both count as me on GitHub.com; one issue seen through both remains one task. One authoritative Project wins over contradictory unrelated Projects. Missing/removed/archived Project items are not source deletion or automatic completion. Selected-repository filtering does not hydrate/cache unrelated Project content. GitHub is usable without a GitLab credential.
- **Verification:** synthetic REST/GraphQL behavioral failures/pagination/permission cases and authorized real personal/organization Project reads -> SQLite -> HTTP -> actual UI/details, with real workflow-only transition evidence. Prove PR/draft exclusion and no GraphQL mutation/API write. Do not call user-owned Projects supported based solely on organization-Project proof.

### ISSUE-05 — Mixed-account lifecycle, reliability and freshness proof

- **Objective:** prove the required multi-account behavior, not merely two working single-account demos.
- **Scope:** cross-account deduplication, duplicate credentials for one principal, shared repository configuration, visibility differences/confidential issues, identity-set changes, cleanup during in-flight work, credential refresh/reconnect, failures/quotas, restart, full catch-up and five-minute timing at observed scale.
- **Dependencies:** ISSUE-03/04 and ISSUE-G04 for tested APIs. Shared mechanisms must already satisfy these invariants; this stage extends integrated proof and fixes gaps, not postpones their design.
- **Acceptance:** full scenario matrix passes; one failed host/account cannot block TaskNotes or other issue sources; source health/readiness and metrics stay honest; no finished/deselected task survives through stale observation coverage or a late response. No silent caps or broader authorization. ISSUE-G05 is closed with measured evidence or explicitly remains blocking final completion.
- **Verification:** deterministic time/concurrency/SQLite tests, bounded HTTP fault exercises, actual multi-account/host HTTP/UI/log inspection, timed human source changes and app/container restart. Record selected-source counts, maximum observed latency, quota/headroom and exact unexercised cases without logging content.

### ISSUE-06 — Operational acceptance and handoff

- **Objective:** safely operate both integrations alongside existing data, with reproducible setup/recovery and no falsely completed roadmap claims.
- **Scope:** private backup -> isolated restore of the migrated schema, missing-credential/locked-key recovery, cleanup resumption, complete source-free/Google/TaskNotes/issue configurations, final specification review and delivered-only documentation.
- **Dependencies:** ISSUE-05; no unresolved required ISSUE gate for sources claimed as supported.
- **Acceptance:** R01-R14 work end to end on authorized tested variants; README has actual auth/setup/selection/status/purge/backup commands and limits; verification records distinguish delivered capability from untested installations. Restores start stale/reconcile before claiming readiness and do not resurrect deliberately deselected content as current. Key recovery remains deferred; no Tasks workspace or AI/mutation scope is smuggled in.
- **Verification:** backend suite, frontend typecheck/build, Compose validation/build/health, direct/proxy API, actual light/dark/narrow/keyboard normal/sample UI, sanitized logs, restart and private isolated backup/restore. Record provider permissions and source-state evidence, never credential values. Review resulting changes against the full accepted requirement table.

## 11. Required behavioral and runtime matrix

Use the existing `unittest` convention, isolated temporary SQLite/files, synthetic provider responses and controlled clocks. Mock external HTTP/time boundaries, not canonical normalization or persistence. New permanent tests must protect consumer-visible invariants, not wording, method forwarding, copied configuration or source text. UI/runtime and authorized real-provider proof are required in addition to tests.

Requirement-to-stage traceability:

| Requirements | Primary implementation/proof |
| --- | --- |
| R01, R02, R11, R13 | ISSUE-00/02 host/auth/configuration gates and contracts; ISSUE-03/04 real provider setup; ISSUE-05 multi-account proof |
| R03, R04 | ISSUE-01 eligibility/identity/coverage; ISSUE-03/04 complete provider reads; ISSUE-05 identity-set/dedup/visibility transitions |
| R05, R06, R07 | ISSUE-01 provider-specific projection and completion precedence; ISSUE-03/04 authoritative workflow reads; ISSUE-05 workflow-only changes/remapping |
| R08 | ISSUE-02 credential/network/content protections; ISSUE-03/04 own-description acquisition/details; ISSUE-06 privacy evidence |
| R09, R10 | ISSUE-01/02 transactional coverage/purge/cleanup; ISSUE-05 failures and in-flight races; ISSUE-06 restart/backup/restore limits |
| R12 | ISSUE-03/04 bounded background acquisition; ISSUE-05 measured end-to-end/quota acceptance |
| R14 | ISSUE-01 canonical storage and reusable read boundary; ISSUE-06 confirms no Tasks screen, planning, AI or provider action leaked into scope |

| Case | Required observation |
| --- | --- |
| Same issue, two accounts/credentials | One stable task ID/body, no double count; reconnect/disconnect of one observer does not change it. |
| Equal GitLab IDs on two instances; equal repo names | Separate accounts/repos/tasks; no name/email merge. |
| Assignees empty / me / me+colleague / others / unknown | First three qualify; others excluded; unknown cannot become unassigned or exact coverage. |
| Connected identity expires versus explicitly disconnects | Expiry preserves the identity/cache with warning; removing its final connection recalculates affected assignments without dropping other identities' work. |
| Undated/due/overdue issue Todo/Backlog | Persisted when eligible, absent from Today/Optional/Upcoming and not a backlog dump in pending rules. Same TaskNotes examples keep existing grouping. |
| Missing workflow or an unmapped/replaced field/option | Import survives; no fabricated In progress or exact daily total; repository-level diagnostic is visible. |
| One authority versus conflicting Projects/board columns | Ignore unrelated workflows; ambiguous values within the selected authority are diagnostic, never first-match wins. |
| Open issue with selected Done; closed issue with selected In progress | Both purge metadata/body and disappear from open details. Reopening/nonterminal status can reimport without changing source-derived ID. |
| Workflow-only edit, including terminal -> active | Detected within the target even if issue `updated_at` is unchanged and the terminal issue had been purged. |
| PR/draft/incident/standalone work-item task | Not imported as an issue task. |
| Shared board/Project includes unselected repositories | No unrelated bodies requested/hydrated/cached; safe minimal references discarded. |
| Pagination over default page size; nested page failure; concurrent edits | Every eligible issue is accounted for or coverage is incomplete; no first-page success or false absence deletion. |
| Issue absent, permission-denied `404`, null GraphQL node | Preserve cache with access/coverage warning unless independent verified deletion/eligibility evidence exists. |
| Partial/200-with-errors/timeout/429/exhausted budget | No complete checkpoint, no absence purge, actual last success preserved; other hosts and TaskNotes continue. |
| New identity/repository or mapping change during sync | Generation barrier rejects old writes; complete catch-up discovers previously excluded unchanged issues. |
| Terminal issue observed through one account; second account fails | Verified terminal state invalidates old coverage and cannot be resurrected from the failed account's cached observation. |
| Deselect/disconnect with shared coverage and open detail | Purge only uncovered content; no old-body read after purge, no late-write resurrection; shared project/other-source tasks survive. |
| Crash during credential deletion/refresh/configuration | Safe persisted state resumes idempotently; no credential exposed and no false connected/disconnected status. |
| Malicious origin, URL redirect, pagination host, body or embedded image | Request rejected/no secret forwarding; escaped description cannot execute or trigger extra content fetches. |
| Stopped scheduler / fresh issue data but stale workflow | Five-minute staleness appears consistently in brief/detail/Integracje; TaskNotes retains its one-minute policy. |
| Actual user source changes while UI open | Measured <=300 seconds under healthy observed quota/load; project selection/dialog state remains intact. |
| Existing populated DB, restart and isolated backup/restore | Google grants/TaskNotes identity/body/FKs preserved; issue cache persists honestly stale; missing secrets require reconnect, not fake ready. |

Planned source-free synthetic startup/API check only; it must not inherit private Compose configuration, source mounts, credentials, or host databases. Confirm the loopback ports are unused first; choose different values if necessary. This creates fresh volumes under a unique disposable project and is not a recipe for an existing configured installation.
 
```sh
export VERIFY_PROJECT="cos-issue-verify-$(date +%s)-$$"
export BACKEND_PORT=18081
export FRONTEND_PORT=18082
export COS_PUBLIC_ORIGIN="http://127.0.0.1:${FRONTEND_PORT}"
docker compose --env-file /dev/null -f compose.yaml -p "$VERIFY_PROJECT" config -q
docker compose --env-file /dev/null -f compose.yaml -p "$VERIFY_PROJECT" up --build -d
docker compose --env-file /dev/null -f compose.yaml -p "$VERIFY_PROJECT" ps
curl --fail "http://127.0.0.1:${BACKEND_PORT}/api/health"
curl --fail "http://127.0.0.1:${FRONTEND_PORT}/api/health"
curl --fail "http://127.0.0.1:${FRONTEND_PORT}/api/daily-brief"
```
 
Add actual authorized provider/source configuration only to the operator's existing Compose project and after resolving its gates; never add source mounts or credentials to this synthetic check.

Also exercise actual implemented issue status/setup/discovery and persisted task-detail endpoints. Do not publish private response bodies in verification notes. Live source transitions are performed by the human in the provider UI, not by CoS scripts; synthetic HTTP fixtures cover failure/edge cases without modifying real company/client resources.

## 12. Completion and release discipline

After each stage, update only its delivered status and actual evidence in [verification](../VERIFICATION.md), README and architecture/decision records as appropriate. Keep this plan's unresolved gates visible until exercised. No build/runtime/authorization success is claimed by this planning change.

For rollback, take a private pre-migration SQLite backup and record code/schema versions. Do not run older code against a newer schema; use an explicit stopped-backend restore of the matching snapshot only with confirmation. Existing encrypted Google credentials are not rolled back by a database backup. An older backup can contain previously purged issue content: inspect/confirm selected scopes before enabling acquisition or exposing restored issue data, and start freshness as stale/pending. Document backup deletion separately from current-cache removal; no forensic secure-erasure guarantee is implied for SQLite pages/WAL or user-retained backups.

Done means both providers satisfy the approved multi-account/instance/task/brief/lifecycle policy, required tested workflow variants pass their evidence gates, the actual UI and running API demonstrate the behavior, and the future Tasks view can reuse persisted canonical tasks without provider or Daily Brief coupling. Missing live credentials/approval/network access blocks only the corresponding evidence and must be reported exactly; it is not permission to substitute a fixture provider or silently drop a required capability.
