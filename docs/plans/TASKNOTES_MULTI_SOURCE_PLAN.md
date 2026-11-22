# TaskNotes defaults and multiple sources

Date: 2026-11-13. Status: TN-MULTI-01 through TN-MULTI-04 and implementation portions of TN-MULTI-05 are implemented. The initial independent @vision pass failed; one implementer correction pass passed the reachable synthetic gates and scenarios, with no second independent pass. No additional live source directory is authorized.

## 1. Outcome and decisions

The user approved planning multiple TaskNotes integrations with usable, editable defaults and host-side folder registration. No restart button, Docker socket access, background host helper or whole-vault mounts. This plan extends the delivered single-source slice in [TASK_PLAN](TASK_PLAN.md); its normalization, read-only, cache, privacy and Daily Brief policies remain authoritative except for the configuration changes explicitly described here. Follow [shared contracts](SHARED_CONTRACTS.md).

Normal setup requires a task-folder path and, optionally, an archive-folder path. Each integration has its own configuration, enable switch and freshness/error state. Daily Brief combines enabled integrations without merging equal filenames, titles or project names across sources. Users do not supply a complete mapping schema, source key, plugin version or Obsidian navigation metadata to import tasks.

Docker folder access is a separate operator action. Register folders once with a host command; then configure integrations against registered folders in the UI without recreation. A new or changed mount requires backend recreation through that command, not through the application. Host runtime continues to use explicitly selected folders directly.

Non-goals: task mutations, archive indexing/import, plugin-settings discovery, arbitrary mapping scripts, new task workspace/source filters, native backend deployment, source-cache purge, AI and automatic Google credential unlock.

## 2. Pre-implementation evidence (historical)

| File | Existing constraint / reusable behavior |
| --- | --- |
| `backend/app/domain/tasknotes.py` | Mapping defaults are empty; source key/root and further readiness inputs must be supplied. Archive root/prefix are paired. |
| `backend/app/persistence/sqlite.py` | `tasknotes_configuration` is explicitly singleton. Selection guards and save/read operations assume one source. Task/project identities and reconciliation already carry account/scope. |
| `backend/app/integrations/tasknotes/service.py` | One sequential source loop; Docker paths are `/source` and `/archive`. |
| `backend/app/integrations/tasknotes/reader.py` | Requires vault name/prefix, constructs Obsidian links unconditionally, and uses prefixes for project/dependency resolution as well as navigation. |
| `backend/app/api/integrations.py` | One TaskNotes configuration/status GET and PUT, with existing Host/origin/CSRF protections. |
| `frontend/src/tasknotes.tsx`, `copy.ts` | One form, empty mapping JSON, and a verified custom 4.11.1 example held in UI copy. |
| `compose.tasknotes*.yaml`, `backend/app/config.py` | Single mounted host task/archive paths. Base Compose remains source-free. |

The pre-implementation assessment exercised disposable synthetic folders/database in the running backend: distinct source keys produced distinct task/project IDs; saving a second configuration replaced the first selection; path-only configuration remained incomplete. This records the prior implementation limits, not evidence for the delivered multi-source changes.

## 3. Default configuration contract

### One backend-owned preset

Introduce a named, versioned CoS preset, `tasknotes-v1`, based on the repository's verified custom TaskNotes 4.11.1 mapping. Label it as the CoS default, not a claim about every TaskNotes installation. Serve defaults from the backend; remove the independently maintained mapping example from frontend copy.

| Setting | Proposed default |
| --- | --- |
| Recognition/title | `tags` contains `task`; title from filename |
| Status | `backlog` -> Backlog; `to-do` -> Todo; `in-progress` -> In progress; `done` -> Done; `blocked` -> Backlog plus blocked flag |
| Completion | Only `done` resolves dependencies |
| Priority | `none` -> null; `low`, `normal`, `high` map directly |
| Projects/tags | `projects` / `tags` |
| Source timestamps | `dateCreated` / `dateModified` |
| Dependencies | `blockedBy`, unresolved-only semantics |
| Recurrence | `recurrence`; retain rejection of nonempty recurrence |
| Deadline | `due`, using date-or-datetime mode; preserve date-only values |
| Timezone | Snapshot configured application timezone when creating the source; currently Europe/Warsaw. Show and allow editing it. |
| Scheduled/opportunity | Unmapped: do not reinterpret `scheduled` as a CoS plan without its own semantic approval |
| Archive/exclusions | None unless selected; never assume an `Archive` or `Templates` folder exists |
| Installed version | Optional informational metadata, never fabricated |

Deadline/timezone defaults are proposed CoS interpretation policy, not newly verified installed-provider facts. Verify supported ISO date/aware datetime/offset-free datetime behavior with synthetic examples and disclose the timezone in Advanced settings. Unsupported formats fail safely with a diagnostic; do not silently discard a deadline. Inspect additional real formats only after authorization. Do not change the existing integration's date behavior during migration.

### Defaults, overrides and stability

- Create accepts `task_root` plus optional archive root, display name, navigation metadata and mapping overrides. A source saved for import is enabled, but remains pending/access-required until usable; saving must not claim synchronization success.
- Generate an immutable source identity on creation, independent of absolute path, display name and mount token. Users normally never edit source keys.
- Persist the preset version and fully resolved, validated mappings. Return effective configuration to the editor. Changes to shipped defaults never silently reinterpret existing integrations.
- Partial mapping overrides apply at top-level mapping-field granularity. Omission keeps the selected preset's field; explicit null clears an optional field; a supplied dictionary/list replaces that whole field, not an implicit recursive merge. Validate the resolved object and report actionable field errors.
- Update preserves omitted settings and mappings. Advanced settings can edit effective fields, clear optional mappings and explicitly reset mappings to the preset. Reset never changes identity or folder selection and warns before replacing custom mappings.
- Migrated configurations retain all explicit values, including nulls and empty mappings. Mark them as custom unless their effective mapping exactly matches the preset. Never fill missing legacy fields silently.

### Path-only import and optional archive

Remove vault name, vault-relative prefix and installed version from import-readiness gates. Emit an Obsidian URL only when navigation metadata is explicitly supplied; otherwise show the selected folder plus source-relative task location. Never guess a vault boundary or inspect `.obsidian`/parent folders.

Do not implement this by replacing every unknown vault prefix with an empty string: empty already means a known vault-root selection in the current reader. Keep unknown versus known-empty distinct. Resolve unqualified unique filenames and genuinely task-relative links within the selected scope. Preserve vault-qualified project targets as source-scoped references. If a qualified/relative target requires unavailable vault context to disambiguate it, return an explicit diagnostic rather than guessing or merging projects.

Allow an archive root without requiring its vault-relative prefix. In that mode, retain bounded exact-basename lookup for unqualified dependency links; qualified archive links require explicit prefix metadata. No archive listing, suffix guessing, cross-source dependency lookup or archive body access. Preserve NFC/NFD/inode ambiguity safeguards. When archive is inside the selected task root, automatically exclude that exact subtree from normal scanning; reject equal roots. Absence of an archive does not imply referenced blockers are complete.

## 4. Multiple-source storage, API and lifecycle

### Storage and migration

Append a migration replacing the singleton table with `tasknotes_sources`, keyed by immutable integration ID and carrying source identity, configuration, preset version, scope, revision and timestamps. For new sources, a generated namespaced source key can also serve as integration ID. Preserve the legacy source key verbatim when migrating; IDs must be URL-encoded by callers.

- Preserve current scope ID, account/connection IDs, task/project IDs, body cache and source state. Do not recompute old scopes merely because the storage shape changes. No existing Google tables/grants/credentials are altered.
- Make save, lookup, enable/disable and scope-validity checks source-specific. Updating B never disables or reconciles A.
- Increment a source revision on configuration changes. Successful scans and pending/failure writes must match integration ID, enabled state, selected scope and captured revision in the same transaction. Discard results from superseded configurations, even when mappings change without changing scope.
- Preserve existing filename identity: rename-as-new; subfolder move preserves identity. Changing a task root/selection hides the previous scope without inferring deletion. Mapping/navigation/archive metadata changes retain inbox scope but invalidate in-flight results and request reconciliation.
- Reject duplicate normalized task-root registrations and overlapping task roots across active integrations, including trivial path aliases. This avoids importing the same files twice under different generated identities. Do not follow symlink roots to widen access. Independent vaults remain separate even with equal contents.
- Disabling hides only that integration's cached tasks and invalidates in-flight writes; reenabling reconciles the same identity. Cache purge and destructive source removal are not part of this change.
- Register a pending state for every enabled configured source, including one whose mount is missing, so aggregate availability cannot silently ignore it.

### API cutover

Retain `/api/integrations/tasknotes` as the collection URL, not a singleton compatibility shim:

| Route | Contract |
| --- | --- |
| `GET /api/integrations/tasknotes` | Collection of source configuration/status projections, aggregate availability and CSRF token |
| `POST /api/integrations/tasknotes` | Create from minimal settings and optional overrides; return generated identity and effective configuration |
| `GET /api/integrations/tasknotes/defaults` | Named preset and effective creation defaults; same management access protections |
| `GET /api/integrations/tasknotes/{id}` | One configuration/status; unknown ID is 404 |
| `PATCH /api/integrations/tasknotes/{id}` | Edit, reset mappings or enable/disable one source with revision checking; conflict is 409 |

Register the static defaults route before the ID route. Migrate every frontend/backend caller and remove singleton PUT behavior. Reuse bounded JSON input, strict validation, Host/origin/request-header/CSRF rules and no-store responses. No API route starts scans, modifies mounts or invokes Docker. Avoid bulk configuration writes and arbitrary host-file reads.

### Scheduling and aggregation

Use lifecycle-owned per-source scheduling, one non-overlapping scan per source at the existing 30-second cadence. Healthy sources must progress while another source fails or stalls. Do not serialize all folders behind one global scan loop or hold SQLite transactions during I/O. Use a finite, documented supported source/resource limit with an explicit creation error at the limit, not silent omission.

Filesystem scans now run in supervised spawned child processes with bounded timeouts and explicit termination/reaping. The lifecycle cancels and reaps a source's in-flight scan when its revision changes or it is disabled; SQLite guards also reject stale pending/success/failure writes. This avoids detached filesystem threads but does not prove real iCloud/File Provider failure behavior. @vision must verify the actual runtime cancellation/shutdown path; report untested platform failure modes as limits.

Reuse canonical snapshots and Daily Brief grouping. Healthy + failed/pending/stale sources yields partial availability, with cached failed-source content preserved and clearly stale. All disabled remains disabled; healthy empty remains ready. Ensure revision-invalidated settings do not appear freshly verified before a new successful scan. Keep bodies out of collection/status and Daily Brief responses. Preserve task-detail selection, refresh and project filters.

## 5. Host-side folder registration

Implemented operator interface:

```sh
./scripts/tasknotes-source add "/absolute/path/to/Tasks" --archive "/absolute/path/to/Archive"
./scripts/tasknotes-source list
./scripts/tasknotes-source apply
```

`add` registers access and applies it; `--archive` is optional. Repeating the same registration is idempotent; adding/replacing an archive updates that registration. `apply` reapplies generated deployment configuration after operator edits. Neither command creates or enables a CoS integration, reads source Markdown or writes source folders. Keep source configuration in the UI rather than maintaining a second configuration database in the script.

Implementation:

1. Store a private, git-ignored local registry of selected absolute host directories and opaque mount tokens. Record the Compose project, ordered existing Compose files, interpolation env files and project directory; validate backend environment and ports against the running container. Obtain context from Docker labels where possible and require explicit CLI arguments where context cannot be recovered. Never guess a new project/volume or lose an existing Google override.
2. Validate absolute existing directories, symlink/traversal boundaries, duplicate/overlapping task roots and archive exclusions. Do not auto-create missing source directories. Use structured serialization and process argument arrays, not interpolated shell commands or handwritten YAML escaping. Paths with spaces/Unicode must work.
3. Generate a Compose override with separate read-only task/archive binds at `/sources/<mount-token>/tasks` and `/sources/<mount-token>/archive`, all with `create_host_path: false`. Generate a bounded private runtime manifest mapping host selections to container paths and mount it read-only. Mount only selected folders, never their common parent.
4. Update `AppConfig` and source access inspection to consume that manifest, match the configured host paths exactly and verify each actual mount and runtime UID independently. Retain source identity independently of registry/mount tokens. Base stack needs no manifest or source mounts.
5. Validate the combined Compose configuration before activation. Stage files atomically; preserve last-known-good registry/override. Recreate only backend using the existing project and file set, without `down`, volume removal, credential copying or changes to frontend/ports/security gates. Skip recreation for an unchanged active mount manifest; report drift instead of assuming files prove active access.
6. Wait for backend health and inspect sanitized startup/mount failures. A healthy process is not proof of a synchronized source; report those separately. On failure, exit nonzero, preserve diagnostics without private content, and provide an explicit restore-last-configuration action. Do not silently claim rollback restored service.
7. Explain that backend recreation discards the in-memory Google credential key. The existing manual unlock flow may be needed afterward; never read Keychain or unlock automatically.

An explicit `adopt-context` command handles enabling a backend file-secret override after registration. Supply the complete revised context only after that configuration is active on the same running installation. It permits only backend-secret differences in rendered Compose configuration, retaining the project, project directory and interpolation env-file list. Verify the candidate's actual mounts, existing source mounts, active manifest/folder access and backend health before saving the revised registry and last-known-good context. Adoption never recreates containers or changes source identities. Normal `add`, `apply` and `restore` remain strict; do not infer context changes from `.env` or require manual registry edits.

The UI can save a source before access is registered. Show `Wymagany dostęp do folderu` and an illustrative command with a copyable path; do not execute it. Already registered folders need no recreation for add/edit/enable operations in the UI.

Clean cutover: the host command can import active legacy `/source` and optional `/archive` binds into its registry on first registration, then removes the obsolete TaskNotes override files from the Compose file set. SQLite migration preserves the legacy integration identity/scope and task cache. Fixed-path environment variables and runtime aliases are removed; a missing new manifest is an honest access-required state, never a reason to mount a parent or delete cached tasks.

## 6. UI and affected files

`frontend/src/tasknotes.tsx`: source list/cards, `Dodaj integrację`, path-first create/edit form, optional archive, enable switch, per-source freshness/error and separate edit state. Advanced settings contain mappings, exclusions, timezone and optional vault/prefix/version metadata. Render defaults returned by the backend, not a second hardcoded preset. Warn on reset and preserve unsaved work across polling. Source cards use optional display labels with stable short IDs as fallback; labels are not identities. Distinguish unknown navigation from an explicitly empty vault prefix.

`copy.ts` / `styles.css`: Polish copy separated from logic; accessible forms/errors/disclosures. Task details identify their integration so equal filenames across vaults remain distinguishable. No new workspace/source filter is required.

Primary code ownership:

| Slice | Files |
| --- | --- |
| Shared integration owner | `domain/tasknotes.py`, `config.py`, `persistence/sqlite.py`, `api/integrations.py`, `main.py`, shared API/default/revision contracts and migration numbers |
| Reader/runtime implementer | `integrations/tasknotes/reader.py`, `service.py`, focused acquisition tests after shared contracts are fixed |
| Deployment helper | `scripts/tasknotes-source`, `backend/app/config.py`, manifest validation in `integrations/tasknotes/service.py`, `.gitignore`; generated private Compose override and manifest, no static per-source override |
| Frontend implementer | `tasknotes.tsx`, affected task-detail/integrations consumers, `copy.ts`, `styles.css` |

Implementation was assembled by one owner with non-overlapping file changes; the separate @vision pass owns the integrated verification described below. The earlier worker-splitting note was planning guidance, not additional permission or a request for more implementation workers.

## 7. Ordered delivery and acceptance

### TN-MULTI-01 — Defaults and multi-source contracts/storage (corrective checks passed; not independently reverified)

Implemented: preset resolution, minimal create input, immutable identity, optional navigation/archive context, per-source records/revisions and migration; persistence callers use the source-specific contract. Acceptance: migration retains exact old behavior/IDs/cache/Google state; minimal creation resolves usable defaults; custom overrides/nulls/reset and two sources round-trip independently; stale revisions cannot commit. The initial @vision pass failed; the correction pass exercised these behaviors through the full suite, populated synthetic migration/backup fixture and live API, as recorded in `docs/VERIFICATION.md`; no second independent pass was run.

### TN-MULTI-02 — Reader, independent sync and management API (corrective checks passed; not independently reverified)

Implemented: navigation is not a readiness gate; qualified dependencies/projects retain source scope or diagnose unavailable context; enabled sources scan independently and the collection/default/per-source routes replace singleton PUT. Acceptance: two sources flow through reader -> SQLite -> Daily Brief/detail; edits/disable/failures/removals in A cannot affect B; missing mounts remain counted as unavailable coverage; path-only imports need no fabricated link. Reader/cache, worker-process and live API/UI scenarios ran in the correction pass; the initial @vision failure remains historical and no second independent pass was run.

### TN-MULTI-03 — Registration command and deployment cutover (corrective checks passed; not independently reverified)

Implemented: private host registry, per-folder manifest/mounts, runtime validation, idempotent registration, LKG recovery and existing-stack-aware backend recreation. Acceptance: task folders plus optional archive mount narrowly read-only; invalid paths/configuration do not disrupt the stack; data/credential volumes, project, files, ports, Google overrides and security gates survive recreation. The correction pass exercised the retained synthetic project, invalid preflight, health-gated no-op and explicit malformed-manifest restore; no real Google credentials were used.

### TN-MULTI-04 — Simple multi-source UI (corrective checks passed; not independently reverified)

Implemented: source cards, path-first setup, advanced effective defaults/edit/reset, per-source status and host-command access guidance. Acceptance: add integrations without mapping JSON, edit only one source, disable/re-enable another, and retain combined data/filter/detail behavior. The correction pass exercised the current production bundle with path-only/Unicode setup, Advanced reset/save, real status polling, independent switches, read-only source-specific details, Escape focus return and 1440/390px light/dark checks; no second independent pass was run.

### TN-MULTI-05 — Integrated verification and rollout

The single assigned @vision verification pass occurred on 2026-11-13 and failed; its full report and red gate remain preserved in `docs/VERIFICATION.md`. The implementer then corrected all ten findings plus the discovered deployment-health bypass, ran the full 185-test backend suite, frontend typecheck/build/project colors, base/Google/TaskNotes/combined Compose validation, disposable live CLI/IPC/API/production-UI scenarios and runtime checks. These corrections are not independently reverified; no further reviewer or live source access was authorized.

Required scenario matrix:

- Fresh install; existing singleton database; backup -> isolated restore -> resync; source-free and Google-plus-TaskNotes deployment.
- Minimal defaults, partial overrides, null clearing, whole-map replacement, reset, rejected invalid mapping, persisted timezone and unchanged legacy interpretation after upgrade.
- Same filename/title/project label across sources remains distinct; duplicate/overlapping roots rejected; subfolder move, rename, root reselection and optional navigation retain approved identity semantics.
- Per-source revision races: mapping/root/archive edit, disable and re-enable during acquisition cannot accept obsolete success or failure results.
- Healthy empty, unmounted/pending, complete failure, stale cached source and mixed-source coverage produce correct status/count uncertainty.
- B updates and appears within the one-minute target while A fails or stalls; scans do not overlap; shutdown/recreation leaves no detached workers. Record real iCloud limits separately from synthetic blocked-read evidence.
- Archive nested in tasks is excluded; reference-only frontmatter lookup works without prefix for unqualified references; qualified references lacking context fail explicitly. No archive enumeration/body reads, cross-source lookup, symlink/traversal escape or project-body access.
- Host command with spaces/Unicode, nonexistent folder, unchanged rerun, conflicting roots, malformed manifest, absent Docker, invalid Compose, backend health failure and recovery; unrelated containers/volumes remain untouched.
- Actual UI light/dark, desktop/narrow and keyboard: no schema required, Advanced edits/reset work, per-source failures are distinct, body/detail privacy is preserved, no restart control, and navigation is absent rather than wrong when metadata is unknown.

Rollout requires a private verified database backup, migration of current mount registration, one-source parity before adding a second authorized source, and API/UI/mount evidence after backend recreation. Reverting application code alone cannot undo a database migration: rollback uses the matching pre-upgrade backup and previous deployment configuration with backend stopped; preserve newer files for diagnosis rather than overwriting them.

## 8. Historical estimate and remaining verification gates

Planning estimate, not measured implementation time: 3–5 developer days for the combined extension and integrated verification. Process-isolated blocked-I/O handling, macOS/iCloud access failures or existing-stack discovery/recovery can increase that estimate. No narrower completion claim is allowed if those cases expose a correctness gap.

The correction pass exercised actual child-process timeout/reaping, independent source progress, Compose no-op health validation and explicit LKG restore after corrupting the synthetic manifest; supported date/archive/reference cases remain covered by the behavioral suite. The initial @vision failure is retained and corrections were not independently reverified. Real iCloud failure/change timing and any new source authorization remain evidence gates, not permission to broaden folder access.

## 9. Implementation status

TN-MULTI-01 through TN-MULTI-04 and implementation portions of TN-MULTI-05 are implemented and exercised in one corrective pass after the initial @vision FAIL. The final backend suite passed 185 tests; frontend/Compose gates and live synthetic CLI/IPC/API/production-UI checks passed, with limits documented separately. This is not a second independent verification or deployment approval.
