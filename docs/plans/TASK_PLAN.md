# TaskNotes MVP and task domain implementation plan

Updated: 2026-11-09. Status: requirements approved; implementation plan, not a delivery record. The original TASK-01 canonical model/storage foundation exists; the extensions below, TaskNotes acquisition, grouping, task details and automatic refresh do not. Domain prefix: TASK. Exercised implementation evidence belongs in [verification](../VERIFICATION.md).

## When to read this doc

Before task domain, TaskNotes, task persistence, Daily Brief task rules or task-detail work. Read [shared contracts](SHARED_CONTRACTS.md) first. This plan is the authoritative TaskNotes MVP scope and replaces its previously unresolved access/grouping choices.

## 1. Outcome, scope and exclusions

Deliver TaskNotes as the first connected provider slice, ahead of Calendar acquisition: real tasks in the existing Daily Brief, with read-only task details and source navigation. TaskNotes remains authoritative; the same canonical task data must be reusable by a later task workspace and other providers.

Approved:

- Read all non-archived TaskNotes tasks from one configurable task directory, including subfolders, independently of whether Obsidian is running. The user's source is the Brain vault in iCloud; its exact host path is not yet verified.
- Exclude the configured archive folder. The user reports that built-in auto-archive moves notes there. Do not equate Done/Canceled with archived.
- The user approved a narrow exception for dependencies referencing archived notes: read only the referenced note's bounded status frontmatter under an explicitly configured archive root/prefix. Do not read archive bodies, index or enumerate the archive, or import archived tasks/projects.
- Read each task's complete own body, not bodies of embedded/linked notes, project notes or unrelated vault notes.
- Show compact task rows; clicking opens attributes, description when present and a usable source link/path.
- Make readable local file changes visible in the running dashboard within one minute. Configuration may be local; Integracje must show source connection/freshness/failure status.
- Cache current task data and bodies without version history. Retain Done/Canceled for future consumers, but exclude them from Daily Brief.
- Remove cached tasks/bodies after verified archival/deletion. Failed/incomplete reads preserve cache and show a freshness warning.
- Manual local SQLite backup/restore is sufficient; no scheduled backups. Snapshots can retain removed bodies until the user deletes those backups.

Excluded: task mutations, source auto-archiving, AI, personal CoS plans, a task-management screen, additional providers, blocker/dependent lists in details, recurrence generation, and whole-vault indexing. Source manual ordering is not a Daily Brief sorting requirement.

## 2. Current code and source evidence

Existing code:

- `backend/app/domain/tasks.py` defines Task and TaskStatus, but lacks Backlog, priority, blocked, description, tags and source-created metadata.
- `backend/app/persistence/sqlite.py` owns migrations, source-state reads and typed upserts. Task writes do not reconcile removals; project writes are separate transactions. `source_accounts` currently permits Google only.
- `backend/app/daily_brief/service.py` places every task in `pending_rules`; nonempty task data has no exact daily count yet.
- `backend/app/config.py` rejects unknown `COS_` variables. `backend/app/main.py` has no acquisition lifecycle. Base Compose has no source bind mount.
- `frontend/src/main.tsx` fetches Daily Brief on mount/retry only and has no clickable task details. `frontend/src/brief.ts` validates the current narrower task contract. Integracje currently manages Google accounts only.
- Neither backend requirements nor frontend dependencies include a YAML or Markdown parser.

Source evidence is deliberately narrower than the approved product scope:

- Parent-verified installed facts: TaskNotes 4.11.1; tag recognition uses `tags`/`task`, and `storeTitleInFilename=true`. Property keys are `status`, `priority`, `due`, `scheduled`, `projects`, `dateCreated`, `dateModified`, `blockedBy` and `recurrence`.
- The installed custom statuses are `backlog`, `to-do`, `in-progress`, `done` and `blocked`; only `done` is completed. `blocked` must map to Backlog plus the independent blocked flag. Priorities are `none`, `low`, `normal` and `high`; `none` is an explicit unset mapping, not low/normal.
- The four observed dependency references include two unfinished inbox blockers and two archived Done blockers. No recurrence or multi-project items were observed; two archived Done targets require metadata-only resolution, including NFC/NFD filename variants.
- The user approves filename-based identity and explicitly accepts rename-as-new. Live Brain path/access, non-root Docker/macOS read, iCloud availability and end-to-end runtime behavior remain unverified.
- Official documentation inspected during planning identifies itself as plugin 4.16.1, not the installed version: [core concepts](https://tasknotes.dev/obsidian/core-concepts/), [property settings](https://tasknotes.dev/obsidian/settings/task-properties/), [property types](https://tasknotes.dev/obsidian/settings/property-types-reference/) and [task management](https://tasknotes.dev/obsidian/features/task-management/). Use verified 4.11.1 source facts for this implementation; official newer-version guidance is not evidence for other installed behavior.

## 3. Unified task and project contracts

Implementation names below are proposed technical contracts; product meanings are approved. Preserve existing fields and update every serializer, SQLite reader/writer, HTTP model and frontend consumer in the same cutover.

| Field | Contract |
| --- | --- |
| `id`, `source` | Keep shared SourceRef and `entity_id`. Scope identity to a stable selected local source, not a temporary mount/connection ID |
| `source.external_id` | Exact filename, including extension, within that source namespace. Rename means new identity; changing only the containing subfolder does not |
| `title` | Required usable source title, selected using the verified installed title-storage rule; filename identity is not permission to invent a title |
| `description` | Optional complete task body, excluding YAML frontmatter; preserved as source text, fetched for details rather than included in Daily Brief |
| `status`, `source_status` | Backlog, Todo, In progress, Done, Canceled, plus existing Unknown fallback; preserve the original stored source value |
| `blocked` | Independent flag, never another workflow status. Explicit source `blocked` maps to Backlog + blocked; dependency-derived blocking preserves the source workflow stage |
| `priority`, `source_priority` | Optional low/normal/high with original value preserved. Absence is not Normal; a deadline does not rewrite priority |
| `deadline` | Optional DateValue or InstantValue; means must finish by, not planned execution time |
| `planned_for`, `opportunity_for` | Retain existing optional fields. Never fill from a deadline or workflow stage; no TaskNotes mapping without verified distinct source semantics |
| `project_id` | One optional reference to a separate Project. Missing project has UI label/filter “Bez projektu”, not a synthetic database Project |
| `tags` | Source tags; no arbitrary raw frontmatter bag |
| `source_created_at`, `source_updated_at` | Optional verified source timestamps; separate from attempt, sync success and response assembly times |
| Source location | Persist enough source-relative location to display a useful path and construct an encoded, verified Obsidian open link. A container-only path is not sufficient |
| `source_collection_ref` | Retain source grouping/provenance separately from CoS Project identity |

Keep Project minimal: stable ID, name, optional display color. Automatically create/map each distinct TaskNotes project reference to its own Project, scoped to the source. Normalize link target separately from display aliases; never merge by display name, across providers or across differently qualified links. Project IDs survive display-name/alias changes for the same target; a changed target needs explicit continuity evidence/mapping rather than a guessed merge. Do not open project note bodies to construct these objects.

Duplicate filenames across subfolders must be detected, not merged or silently changed to path-based identity. More than one project on an actual task is an identified unsupported mapping, not permission to choose the first. Preserve affected cached data, expose a diagnostic and do not claim complete normalized coverage.

Unknown source statuses remain Unknown and inspectable through the existing pending-rules diagnostic. Do not classify them as unfinished/overdue or report an exact task total when their membership is indeterminate.

- Dependency mapping follows the supplied 4.11.1 completion rule: only `done` is complete. A nonempty dependency list does not necessarily mean blocked. The approved archive exception reads bounded frontmatter only for a specific referenced note under the explicitly configured archive root/prefix, or the exact basename of an unresolved unqualified wikilink; it does not read bodies, list/index archive files, or import archived entities. Missing, ambiguous, unknown, unreadable, changing or unsafe targets make the scan incomplete and preserve the same-scope cache/checkpoint. Do not infer completion from absence or replace this rule with “any link means blocked.” Blocker lists remain deferred.

Preserve date-only values. For offset-free source date-times, verify the installed interpretation and source zone before mapping to aware instants; never silently assume UTC. Source recurrence remains source-owned: import actual task-file facts, do not synthesize occurrences. If real recurring data needs instance semantics to avoid false completion/overdue claims, resolve that in discovery before claiming all tasks are supported.

## 4. Boundaries, interfaces and ownership

Reuse the existing FastAPI monolith, SQLiteStore, SourceRef/SourceState, snapshot availability, Polish copy and same-origin frontend.

| Area | Planned files and responsibilities |
| --- | --- |
| Domain | Extend `backend/app/domain/tasks.py`; narrowly extend `domain/accounts.py` for verified local TaskNotes provenance. Project remains separate |
| Adapter | Add only the required files under `backend/app/integrations/tasknotes/`: safe frontmatter parsing, installed-schema mapping, bounded read-only directory scan and explicit completeness result |
| Configuration/runtime | Extend `config.py`, `main.py`; add an opt-in `compose.tasknotes.yaml` alongside existing overrides |
| Persistence | Extend `persistence/sqlite.py` with new migrations, project mappings, metadata/body reads, atomic source reconciliation and safe attempt/failure writes; add a small manual backup/restore utility here |
| Acquisition | Add minimal lifecycle-managed scheduling under `backend/app/sync/`; one source job, no provider I/O in GET handlers |
| API/read models | Extend `daily_brief/models.py` and `service.py`; add task-detail read models/route in `backend/app/api/tasks.py`; expose independent TaskNotes status through the integrations API |
| Frontend | Update `brief.ts`, `main.tsx`, `integrations.tsx`, `copy.ts`, `styles.css` and affected sample contracts; task details are an actual read-only surface, not a future placeholder |
| Verification | Extend behavioral backend tests; new adapter/detail/backup tests only for meaningful source, storage and consumer-visible failure cases; actual browser proof for UI |

Use one integration owner for shared configuration, migrations, persistence, API composition and contracts. Smaller-model implementation workers follow repository rules; separate adapter/frontend ownership only after the shared contracts are fixed. No overlapping edits or competing migration numbers. Run integrated checks after the changes are assembled, not independently mid-flight.

The file reader can expose a small typed acquisition result: selected scope, normalized tasks/projects, completeness, safe diagnostics and observation time. Do not add a provider registry, generic repository framework, write port or HTTP API client for this file-only adapter. A shared category protocol is needed only when a real consumer benefits from it.

## 5. Configuration, safety and reconciliation design

### Local setup

- Keep the base stack source-free. The opt-in task override bind-mounts only the selected task directory read-only at `/source`, with `create_host_path: false`; a missing path must not become an empty directory.
- The separately opt-in archive override is `compose.tasknotes-archive.yaml`. `dependency_archive_root` is an absolute host path and `dependency_archive_prefix` a safe vault-relative prefix; both are required together. Docker additionally requires `TASKNOTES_ARCHIVE_HOST_PATH` to match the configured root, binds it read-only at `/archive` with `create_host_path: false`, and passes the same path as `COS_TASKNOTES_MOUNTED_ARCHIVE_HOST_PATH`.
- Use typed settings for enabled state, stable local source key, task root, archive-relative inbox exclusion, source-link vault name/prefix, verified field/status/priority mappings and the optional archive metadata scope. Container paths are fixed; UI and source identities retain host/vault-relative values.
- The verified 4.11.1 mapping uses tag detection `tags`/`task`, filename titles, the source fields and status/priority values documented above. `none` maps explicitly to null; only `done` is complete; source `blocked` maps Backlog plus the independent blocked flag. Date fields remain unmapped until their representation is configured.
- Keep the SourceRef namespace and acquisition scope stable for the selected inbox directory, not derived from each file's parent folder. Preserve subfolder location as provenance/path so a move does not change entity identity or silently deselect the record. Archive root/prefix changes are metadata-resolution/config revisions, not evidence to delete or hide inbox tasks.
- Bind the source key to the user's selected Brain task source, not its absolute host/container path. Reconnecting or remounting the same source preserves account/namespace IDs; a different source requires a distinct key.
- Do not mount the whole vault, Obsidian configuration directory or iCloud root. The archive override, when explicitly enabled, mounts only the authorized archive directory; it does not authorize indexing, unrelated note access or body reads.
- Validate archive exclusion against the selected root. The normal inbox scanner never reads the out-of-scope archive; the separately configured exception opens only specific dependency targets, safely relative to `/archive`. Reject traversal and symlink escapes.
- Prove access as the actual non-root backend UID and macOS/Docker identity. Docker must verify exact configured/mounted host-root agreement and a real read-only `/archive` mount before using archive metadata. Do not widen source permissions, run as root, or use an empty fallback when TCC/FileProvider access is missing.

### Reading and persistence

- Use the existing pinned safe YAML loader with duplicate-key and alias checks and bounded input, not a hand-written parser or unsafe object construction. Malformed, unreadable, oversized or incomplete input makes a scan incomplete, never complete empty.
- Recognize tasks using the verified TaskNotes identification rule, not “every Markdown file is a task.” Recursively traverse only the selected inbox directory; do not follow directory/file symlinks out of scope. Preserve each permitted inbox task's complete own body, without loading referenced assets.
- For a specific dependency outside the inbox, resolve only under the configured archive prefix or by exact basename for an unresolved unqualified wikilink. Open paths relative to a pinned archive-root descriptor without traversal/symlink escapes. Read only bounded frontmatter with unbuffered reads stopping exactly at the closing delimiter; confirm the configured TaskNotes tag/property task marker from this frontmatter before trusting status. If tag recognition would require body access, fail incomplete rather than read the body. Do not read, cache, serialize or import archive bodies, tasks or projects, and do not list/index the archive.
- Bound archive dependency lookup count and frontmatter bytes; deduplicate NFC/NFD filename variants by inode without normalizing inbox entity filenames. Detect changing root/files and close descriptors. Unknown completion/status, missing, ambiguous, unsafe, unreadable, changing or unavailable targets make the scan incomplete.
- Detect inbox files changing/disappearing during a scan and incomplete directory enumeration. Establish a stable complete local listing before absence can authorize removal; root availability and selected inbox scope must match the previous snapshot.
- Do file I/O and normalization outside the SQLite write transaction. Commit projects, source-to-project mappings, canonical metadata/bodies, verified removals and successful source checkpoint together. Existing separate project/task upserts are not sufficient for this operation.
- On failure, write only safe attempt/error metadata. Preserve prior tasks/bodies and last successful checkpoint; do not advance success or infer archive/deletion. A configured healthy empty source is ready with zero; a missing/unreadable source is not.
- Filter changes, disabling the source and changing the mounted root are not deletion evidence. Hide deselected data without calling it source-deleted; remove inbox content only after verified archival/deletion in the same declared inbox scope.
- Keep body storage/query separate from routine dashboard reads so polling does not load or serialize every description. Details must read metadata, description, project and source state consistently. Use typed read projections rather than making unloaded content appear to be a verified empty description.
- Append migrations, including safely widening the Google-only account-provider constraint; preserve existing Google account IDs, grants and foreign keys. Do not edit applied migrations or overload Google authorization as a file-source connection.

### Refresh and local privacy

- Start acquisition independently of dashboard requests and Google credential unlock. One lifecycle-owned, non-overlapping source job in one API process; no Redis, Celery, watchers or multi-worker deployment.
- Proposed starting cadence: scan every 30 seconds, refresh an open Daily Brief every 10 seconds, reserving less than 20 seconds for scan/commit/read. Measure the real source and prove end-to-end visibility within 60 seconds; do not use 60-second backend plus 60-second frontend polling.
- Bound file/scan work using the observed source size and make over-limit work visibly incomplete. Avoid event-loop blocking, overlapping scans and detached work during shutdown. An async timeout does not by itself cancel a blocked iCloud filesystem read; verify local-file availability and worker shutdown before accepting the runtime.
- Failed attempts immediately show stale/error state when cache exists. Also derive staleness from elapsed time since the last successful acquisition so a stopped/stuck job cannot remain green; proposed threshold is the one-minute freshness target. Source-modified time is not freshness.
- Frontend refreshes must not blank the last good view, lose project filters, reset disclosures or close an open detail view. Prevent overlapping requests; abort/discard old requests on route/sample changes. Returning to the tab refreshes its cached view.
- Integracje shows TaskNotes configured/pending/ready/stale/error independently of Google credential-vault state, consent or key availability. Its status read does not trigger a scan. Source-free operation and existing Google management must still work.
- Preserve loopback/trusted-OS-user deployment and no CORS. Validate local content-read boundaries against hostile Host/origin access, and apply no-store to body responses. Logs/errors contain safe identifiers/codes, not filenames/titles, bodies, raw frontmatter or private absolute host paths.

## 6. Daily Brief and detail behavior

Apply these rules in order, using one captured clock and configured `Europe/Warsaw` local date:

| Precedence | Placement |
| --- | --- |
| 1 | Exclude Done/Canceled from every Daily Brief task group and task count; retain their non-archived canonical data |
| 2 | Unknown/unmapped states remain diagnostic, not assumed actionable |
| 3 | `Na dziś`: every In progress task, or any known unfinished task due today/overdue, including Backlog and Blocked; no overdue age cutoff |
| 4 | `Jeśli będzie okazja`: undated Todo, ordered High, Normal, Low, then unset priority |
| 5 | `Nadchodzące`: remaining known unfinished tasks with deadline tomorrow through local today + 7 days, inclusive |
| 6 | Keep other tasks imported but out of Daily Brief, including undated Backlog and later deadlines not already included by In progress |

Each task appears once; preserve independent deadline/status/blocked/project badges. In progress choosing “Na dziś” is explicitly approved display policy, not a fabricated `planned_for` or CoS plan.

Proposed deterministic ordering for otherwise unspecified ties: Today by overdue/due-today deadlines before other current work, then deadline, priority and stable ID; Upcoming by deadline, priority and stable ID. Optional uses the approved priority order, then stable ID. Instant deadlines retain their time; date-only deadlines do not become midnight instants.

The overview task metric counts distinct known unfinished IDs in Today before project filtering. Existing project filters scope task groups only; include “Bez projektu” without inventing a Project. Known cached subset counts must be labeled partial/stale; indeterminate status mappings must not produce an exact zero/total. Keep the diagnostic rather than inventing a fourth product group.

`GET /api/daily-brief` stays a metadata-only snapshot read with existing section/metric availability. Do not declare Calendar, email, attention rules, AI or morning changes ready merely because tasks work. This slice does not add new alert/attention policies.

Proposed new read routes:

- `GET /api/tasks/{task_id}`: persisted task detail, referenced Project and source freshness. No provider/file read and no arbitrary path parameter. Return honest 404 for absent/verified removed tasks, stale cached details on source failure, and safe 503 on storage failure; never synthesize a blank successful description on fetch failure.
- `GET /api/integrations/tasknotes`: safe file-source configuration/availability, last attempt/success and error codes, independent of Google sessions/credentials. Preserve existing account-management security behavior.

Make the task title a keyboard-accessible detail action. A native dialog is sufficient: attributes, full body when present, explicit no-description/loading/error/stale/removed states, source link and useful source-relative path. Support Escape, focus containment/return, narrow screens and both themes. Ignore late detail responses for a different/closed task.

MVP body display can use escaped text with preserved whitespace: the approved requirement is complete content, not a rich editor/renderer. Do not execute raw HTML/scripts, fetch images/embeds, resolve wikilink contents or expose editable controls. Validate/encode the separate source-navigation link; do not render arbitrary source URI schemes as executable links.

If a task changes while details are open, refresh its cached details without replacing selection. Verified removal must clear the old body and show an unavailable/removed state rather than keep an apparently current orphan. Keep sample data frontend-only; sample mode must never request real task detail IDs.

## 7. Ordered implementation milestones

### TASK-02 — Read-only discovery and field contract

- Objective: establish the installed source contract before implementing its adapter.
- Scope: obtain approved macOS/Docker read access to the exact task directory; identify archive boundary, task marker, installed version/minimal settings export, title mode, status/priority/date/project/timestamp/dependency formats, filename uniqueness and source-link inputs. Inspect recurring/multi-project data if present; measure source size and iCloud local availability.
- Dependencies: approved read-only scope, OS filesystem permission and the minimal installed settings needed to finish discovery. This milestone supplies TASK-G01/G02 evidence; it does not require its own completed discovery result. Inspection is not permission to persist private fixture content in git.
- Acceptance: documented field/value mapping and blocking semantics match representative actual source examples; a non-root read works without Obsidian or source writes. Any outside-scope dependency, identity collision or recurrence issue has an explicit resolution before claiming complete support.
- Verification: actual authorized host/container read and mount inspection, sanitized counts/mapping results, unchanged source content. Current macOS denial is a prerequisite, not a completed read.

### TASK-01 extension / BRIEF-03 prerequisite — Contracts, migrations and backup

- Objective: make the existing canonical/storage base ready for this approved content.
- Scope: extend typed task/account/read contracts, explicit project mappings and SQLite migrations; add local configuration and opt-in mount; implement manual SQLite backup/restore using the stdlib backup API rather than copying a live database file.
- Dependencies: TASK-02 schema facts for source-dependent choices; existing shared contracts and SH-G02-DATA safeguards.
- Acceptance: new/old databases retain task dates, Google identities/grants and foreign keys; tasks without project/priority/deadline/body remain valid. Backup is consistent, private and restorable; restore is explicit with backend stopped and no source writes. Restored source freshness is stale/pending until reconciliation.
- Verification: migration/round-trip/rollback tests, backup -> isolated restore -> integrity/readback proof. SQLite backup does not back up encrypted credential files or Keychain; document Google credential-reference consistency and require reconnect rather than claiming restored credentials when files are absent. No scheduled backup, key reset or silent overwrite.

### TASK-03 — File acquisition, atomic reconciliation and lifecycle

- Objective: establish repeatable persisted acquisition independently of UI reads.
- Scope: verified safe parser/mapping, complete directory scan, projects/body persistence, source-scoped removals and source state; bounded startup/periodic scheduling and shutdown.
- Dependencies: TASK-02; completed contract/storage/backup prerequisite; verified read-only mount and local access safeguards before personal data import.
- Acceptance: repeated scans preserve IDs and do not duplicate tasks; rename is new identity; subfolder move with same unique filename preserves identity and updates source location. Archive/deletion removes only the verified scoped cache; failure retains old data. Empty healthy scope differs from missing mount.
- Verification: synthetic filesystem and SQLite behavioral tests for transitions/partial reads, source isolation and transaction rollback; actual authorized read -> persistence -> restart -> readback; readonly mount metadata and source content checks.

### TASK-04 — Projection, detail/status API and actual UI

- Objective: deliver the complete user-visible slice, not just an adapter or diagnostic.
- Scope: approved groups/counts/ordering and compact badges, body-free brief, detail/status reads, native read-only details, “Bez projektu” filtering, independent Integracje source status, and automatic API/UI refresh.
- Dependencies: TASK-03 and BRIEF-02; approved grouping rules above close TASK-G03 policy questions.
- Acceptance: all section 6 cases hold through SQLite -> HTTP -> browser; full body appears only on detail request; source links are usable on the host; failure/staleness/removal is honest. No task workspace, source mutation or fabricated suggestion is introduced.
- Verification: focused projection/detail/privacy tests followed by actual normal/sample browser inspection in light/dark and desktop/narrow layouts. Show locally available file changes in an already-open dashboard within 60 seconds, including when Obsidian is closed.

### TASK-05 — Later consumers/providers, not part of this MVP

- Objective: reuse canonical tasks for the later workspace and approved provider adapters.
- Scope: future task-management view, blocker/dependent lists and Apple Reminders/issue-provider integrations only after their own access/product decisions.
- Dependencies: TASK-04; provider-specific read/identity/workflow evidence. Manual writes still require a separate approved design.
- Acceptance: new consumers do not depend on Daily Brief payloads or raw TaskNotes files; source ownership and unknown-state semantics remain intact.
- Verification: provider-specific real reads and consumer behavior when those separate milestones are commissioned.

## 8. Verification matrix and execution

| Area | Permanent behavioral coverage / runtime proof |
| --- | --- |
| Normalization | Verified 4.11.1 title/status/priority keys and completion; explicit `none` -> null with raw priority retained; blocked -> Backlog + independent flag; Done excluded; safe YAML and unknown mappings |
| Identity/projects | Equal titles in distinct sources; filename rename vs subfolder move; duplicate inbox filenames not merged; NFC/NFD archive lookup deduplicated by inode without normalizing inbox identity; stable project references; projectless task; multiple-project diagnostic |
| Reconciliation | Idempotent updates; atomic project/task/checkpoint rollback; complete empty scope; missing/ambiguous/unknown/unreadable/changing/symlink/traversal archive target preserves inbox cache/checkpoint; archive bodies never read/cached; config changes do not hide selected inbox tasks |
| Projection | Undated In progress Today; old overdue Backlog + blocked Today; undated Todo optional priority order; +7 included/+8 excluded; no duplicates; Done/Canceled excluded even with past deadlines; unknown-state count is not exact |
| Time/freshness | Warsaw midnight/DST, aware instant vs date-only deadlines; failed/stopped job becomes stale; last success does not advance on failure; restart preserves cache and identity |
| Detail/API | Metadata brief excludes bodies; correct full detail and project; 404 removal vs 503 storage failure; stale cache; invalid ID cannot read files; untrusted body/URI cannot execute or fetch extra content |
| Backup/restore | Consistent live SQLite snapshot; explicit isolated restore/integrity; private backup permissions; preserved domains/foreign keys; stale source state; no Keychain/credential-store mutation |
| Actual UI/runtime | Correct three groups/count/filter, projectless filter, full-body/no-body dialog, keyboard/focus/close, late responses/removal, honest source status with Google unavailable, light/dark/narrow, normal/sample isolation, no source writes |

Follow the existing unittest convention with temporary synthetic sources/databases and deterministic clocks. No private copied vault content in repo fixtures. Existing TASK-01, SQLite and Daily Brief tests provide useful starting cases; extend their consumer-visible invariants instead of pinning old placeholder wording or asserting forwarding/source text. No new frontend test framework is required; actual browser proof is mandatory.

Planned checks after implementation, not executed by this planning change:

```sh
# From backend/
python3 -m unittest discover -s tests
# From frontend/
npm run typecheck
npm run build
# From repository root, after the new override exists and paths are configured
docker compose -f compose.yaml -f compose.tasknotes.yaml config -q
docker compose -f compose.yaml -f compose.tasknotes.yaml up --build -d
docker compose ps
curl http://127.0.0.1:8000/api/health
curl http://127.0.0.1:8080/api/health
curl http://127.0.0.1:8080/api/daily-brief
docker compose logs
```

Also exercise the implemented detail/status URLs, manual backup/restore and source-free/base and Google-plus-TaskNotes Compose combinations. Inspect source mounts as the runtime UID, compare source contents before/after authorized reads, and inspect sanitized logs without exporting personal task payloads. Use synthetic sources to drive rename/archive/failure transitions; do not automate changes to the real Brain vault.

## 9. Gates, risks and rollout

Product decisions are settled; technical evidence remains required:

- TASK-G01/G02: the selected 19-task inbox, installed TaskNotes 4.11.1 settings, filename recognition/identity, status/priority mappings, aware source timestamps and four dependency relationships are live-verified. Two archived Done targets are resolved through the approved frontmatter-only exception. Obsidian navigation, real source-change timing, additional deadline formats and recurrence still require separate verification.
- SH-G02-DATA: own-body/current-cache retention and manual backups are approved and exercised; live non-root read-only access, exact own-body persistence and archive-header-only reads are verified for the selected roots. Calendar/Gmail content and credential-key recovery remain separately gated.
- SH-G01: TaskNotes visibility target and seven-day horizon are approved. Cadence/timeouts/size limits must be measured against the source; Calendar/email bounds remain separate.
- TASK-G03: grouping, exclusion and count policy are approved. Unknown normalization never becomes fake actionable data or an exact count.

Main risks: iCloud eviction/permission loss masquerading as deletion; duplicate filename collision; incomplete or unsafe archive dependency resolution; incorrect mappings of date semantics; stale UI despite fresh database; body leakage through list payloads/logs/embeds; migration/restore damage to existing Google state. The gates and verification cases above address these risks; they are not reasons to silently narrow “all non-archived tasks.”

Rollout: discovery -> contract/storage/backup prerequisite -> acquired persisted snapshots -> projection/details/status/UI -> full live verification. Shared infrastructure is built only as needed by this real slice, then reused by Calendar/Gmail. TaskNotes does not depend on Google consent or credential unlock. Do not claim the all-provider BRIEF-04 milestone complete after this task-only delivery.

## 10. Completion and handoff

Done means a real authorized Brain task can flow through read-only file acquisition, SQLite, Daily Brief metadata and its clickable full detail; an already-open dashboard updates within the target; archive/removal/failure/restart/backup behave as specified; and actual light/dark/narrow/keyboard UI and sanitized logs have been inspected. Record evidence and exact environment blockers in [verification](../VERIFICATION.md).

Update README with the actual implemented configuration, mount, source-link and manual backup/restore commands; update architecture and shared contracts to describe only delivered behavior. Preserve the original handoff and existing user work. This plan neither launches implementation nor claims live source access.

## Implementation status addendum — 2026-11-09

The source-independent TaskNotes slice is implemented: canonical task/project fields, separate body persistence and metadata-only Daily Brief reads, explicit persisted source configuration, a bounded read-only file adapter/synchronizer, project mappings, deterministic task groups/counts, secured persisted detail/status APIs, a Polish read-only dialog, and manual private SQLite backup/restore to a new target. This addendum updates delivery status only; the requirements and acceptance gates above remain authoritative.

The selected Brain inbox is now connected and live-verified: 19 canonical tasks, explicit installed mappings, reference-only archived dependency status, body-free Daily Brief, exact persisted own bodies, actual details UI, private backup and restart. Source-content fingerprints remained unchanged. This does not claim all-source compatibility: real iCloud eviction/blocked reads, changed-file timing, actual Obsidian navigation and additional deadline/recurrence formats remain unexercised. Unsupported or incomplete data still preserves the previous cache and reports a diagnostic. See the live connection section in the verification report.
