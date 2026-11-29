# Task workspace refinements — 2026-11-29

Status: repair round 1 is implemented for TW-01 through TW-04. Initial independent verification returned FAIL. The corrections await independent recheck. See the [initial report](../TASK_WORKSPACE_VERIFICATION.md).

## Scope and boundaries

Highlight today, support multiple source selections, and align the existing task readers while removing the workspace-specific issue flag. SQLite remains the shared source of truth. Task workspace, Daily Brief, and details keep independent persisted reads with consistent transactions per request. A source update between requests may make one screen temporarily newer. There is no paired-response endpoint, shared browser snapshot, navigation rewrite, snapshot history, database migration, or new provider acquisition.

Code and technical documentation remain English; product copy is Polish. Existing source selection, assignment, coverage, workflow, freshness, retention, local browser security, and provider access requirements remain enforced. This change does not authorize live access, deployment, external mutations, or AI calls.

## Approved behavior

### Today

- Highlight the full current-day column with a subtle tint and border, label its header `Dziś`, and expose accessible current-date information.
- Keep task bars, deadline markers, and overlap shading readable in both themes and narrow layouts.
- Use the actual clock in the configured application timezone. Update at midnight and on tab return even if task refresh fails; do not invent a timezone.
- Preserve four-week navigation. No column is highlighted when today is outside the displayed range.

### Source multiselect

- Replace only the source filter with an expandable native checkbox list, select-all/clear controls, and a compact selection summary. Date, status, and project behavior is unchanged.
- Multiple source choices combine with OR; other filters combine with AND. An empty explicit selection yields an explicit empty result.
- Apply source scope to the timeline, board, overlap indicators, and counts. The undated In progress count remains scoped only by project and source.
- Persist locally and migrate an old single-source choice to a one-source subset. The old all choice becomes explicit all mode.
- All mode follows newly configured sources; an explicit subset does not. Missing source IDs must never broaden a subset to all. Unavailable sources remain selectable, with truthful uncertainty.

### Shared task facts and issue visibility

- Reuse focused issue eligibility/effective-status helpers in the existing persistence readers. Preserve provider identity, selected scope, assignment, generation/revision coverage, and deduplication requirements.
- Missing workflow remains unknown; never inherit an old In progress value. Matching task facts agree across workspace, brief, and details when the database is unchanged.
- Workspace includes all eligible cached tasks. Daily Brief retains its relevance policies, including only authoritatively mapped In progress issues; issue Todo/Backlog does not enter other brief groups even when overdue.
- Preserve provider-specific retention and issue terminal purge. Metadata lists/briefs remain body-free; details read persisted bodies on demand. GET requests never start acquisition.
- Remove `COS_TASKS_WORKSPACE_ISSUES_ENABLED`, its typed setting, callers, persistence branches/arguments, Compose/example declarations, and obsolete tests. Existing local CoS work-window planning for eligible issue tasks also loses that flag restriction; its other guards remain.
- Existing installations remove the obsolete environment setting before upgrade. The existing unsupported-configuration validation remains; no compatibility alias or operational flag is retained.

## Ownership and order

The Terra implementer owns application code, tests, Compose, `.env.example`, and its implementation handoff. The coordinator owns README and `docs/` updates. Preserve the original `HANDOFF.md`. No overlapping edits, automatic commit, push, or merge.

1. Align affected readers and remove the flag.
2. Add multiselect and saved-filter migration.
3. Add today highlighting and date refresh.
4. Update documentation and return observed self-check evidence.
5. Start independent acceptance only when explicitly selected.

## Acceptance and checks

Use synthetic sources/databases and existing test conventions. Cover source subsets, empty/all selections, legacy migration, missing/unavailable/new sources, midnight/timezone/tab return, and overlap rendering. Cover mixed providers, issue deduplication, unknown workflow, brief subset selection, task/detail agreement, stale cache, deselection, local planning, body privacy, and read-only GET behavior.

Implementation self-checks include targeted backend tests, frontend typecheck/build and relevant built-in Node tests, and Compose validation when available. A later independent verifier owns full-suite and isolated API/browser acceptance in light/dark, desktop/narrow, and keyboard scenarios. Record unrelated failures and environmental blockers without claiming acceptance.

Repository commands, using already installed dependencies:

```sh
(cd backend && python3 -m unittest discover -s tests)
(cd frontend && npm run typecheck && npm run build)
(cd frontend && node --experimental-strip-types --test src/*.test.mjs)
```

Use the existing isolated, source-free Compose recipe for runtime verification; never reuse a configured installation or private sources merely for verification. At most two repair rounds follow initial independent verification; each phase/repair round requires explicit selection. Preserve stable finding IDs and round counts in handoffs.

## Implementation handoff

GPT-6.1 Terra completed the application/configuration/tests on 2026-11-29; the coordinator updated documentation. The implementation uses shared eligible issue-row reads for workspace/brief and shared effective workflow status for details. Detail visibility retains its existing observation/freshness contract rather than inheriting the narrower workspace eligibility predicate. The missing-workflow regression covers workspace/detail unknown status and exclusion from Daily Brief. This preserves existing behavior while aligning task facts; independent request times remain accepted.

Implementer-reported checks:

- Backend: `PYTHONPATH=.:tests /private/tmp/cos-reminders-test-venv/bin/python -m unittest test_task_workspace test_shared_contracts test_issues` from `backend/`: 41 tests passed. Existing unclosed SQLite connection ResourceWarnings were reported. System Python lacked Pydantic; the existing virtualenv was used without installing dependencies.
- Frontend: `npm run typecheck && npm run build` from `frontend/`: passed.
- Node: `node --experimental-strip-types --test frontend/src/sourceSelection.test.mjs frontend/src/project-colors.test.mjs` from the root: 4 tests passed.
- Compose: `docker compose --env-file /dev/null -f compose.yaml config -q`: passed.
- Diff whitespace check: passed.

These are implementation self-checks, not independent acceptance. Full backend suite, running API direct/proxy checks, browser light/dark/narrow/keyboard behavior, and runtime midnight/visibility scenarios remain for an explicitly selected independent verifier. No real provider data/credentials were accessed; no schema migration, deployment, provider writes, commits, or push occurred. Repair round remains 0; no independent findings have been issued.

## Initial independent verification — 2026-11-29

GPT-6.2 Sol completed the explicitly selected independent pass. Verdict: FAIL. Stable findings are TW-01 (Brief query materializes the eligible backlog), TW-02 (picker freshness wording after failed refresh), TW-03 (long source names overflow the expanded narrow picker), and TW-04 (obsolete flag still present in the README supported-settings list). See the [full report](../TASK_WORKSPACE_VERIFICATION.md) for locations, reproduction, required corrections, and all observed evidence. The preceding self-check handoff remains historical.

Frontend typecheck/build, four Node tests, Compose static configuration, and direct/proxied synthetic FastAPI/SQLite plus Chromium checks ran. Full backend suite: 277 tests, one skip, and the separately documented unchanged GitLab board-selector error. Docker runtime was unavailable in the sandbox; the disposable loopback API/static proxy fallback succeeded. No live sources were accessed or repairs applied. Repair round remains 0; any correction round and subsequent verification require explicit selection.

## Repair round 1

- TW-01. The shared SQLite reader applies the authoritative In progress filter in SQL for Daily Brief. The new regression observes one returned issue row for Daily Brief and 201 for Tasks.
- TW-02. The source picker uses historical wording for cached source statuses after a failed refresh and current wording on recovery. Missing sources retain their unavailable label.
- TW-03. The expanded picker constrains its width and wraps long repository names inside native checkbox labels.
- TW-04. The README supported settings list matches the backend allowlist. The retired flag appears only in upgrade guidance.

Terra reported passing 42 targeted backend tests, frontend typecheck and production build, and four Node tests. The coordinator checked the README against the backend allowlist and ran `git diff --check`. The corrected failure and recovery wording and the 375 px long-label layout await independent browser recheck.

## Follow-up: multiselect for every task filter

Extend the source picker pattern to Date, Status, and Project. Each filter supports select all, clear, and a saved subset. Choices within one filter match as alternatives. A task must satisfy all four filters. Restore prior single values as one-choice subsets. A saved subset stays restricted if a project or source is temporarily missing.

Date supports the existing presets and one custom range. Selecting the custom range from All starts a date subset with that range. An existing subset can combine the range with presets. Preserve the existing date and work-window matching rules. The undated In progress shortcut continues to set only Date and Status, and its count continues to use only Project and Source.

Use the existing workspace response and client-side filtering. Check keyboard interaction, filter combinations, persistence and migration, and the expanded picker in both themes and at narrow widths.

## Follow-up: task workspace styling

Use a consistent, locally available sans-serif stack for the Tasks workspace and its native controls. Give task titles clear visual priority over project and source labels. Use compact board lanes with counts, readable timeline dates in Polish order, and shared control styles for filters, navigation, and planning. Preserve theme support, keyboard focus, full source labels in the picker, and contained scrolling for the timeline and board on narrow screens.

## Follow-up: plan from the task timeline

- Show `Zaplanuj` on editable rows displayed in `Daty zadań`. A mouse click activates selection for that task. Keyboard activation opens the existing date dialog, which also supports ranges outside the four-week view.
- Preview the inclusive date range while dragging in the task row. Save on release over a date in that row, including a one-day click and reverse drags. Escape, a release outside the row, loss of the target, and pointer cancellation discard the selection before saving.
- Use the existing work-window PUT and its eligibility and security checks. The preview is temporary and the saved range changes only after a successful response. A failed save leaves the prior range visible and allows another attempt. The board retains its date dialog and removal action.
- Verify with disposable synthetic data in both themes and desktop and narrow layouts. Check forward and reverse drags, single-day selection, replacement and reload, cancellation, API failure, terminal tasks, and keyboard entry. The gesture adds no schema or API changes.

Scoped verification used Chromium at 1440 px and 375 px with a disposable loopback FastAPI and SQLite fixture. Drag preview, replacement and readback, single-day selection, cancellation, failed save and retry, terminal-row controls, and keyboard dialog entry passed. Frontend typecheck, production build, 11 frontend tests, nine task workspace backend tests, and Compose configuration validation passed. Docker daemon access was unavailable in the sandbox. No live provider data was used.
