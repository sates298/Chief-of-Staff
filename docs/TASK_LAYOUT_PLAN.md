# Daily Brief task layout — 2026-11-05

## Approved direction

Implement the full-screen preview approved in this conversation on `develop`. Preserve all seven Daily Brief sections: AI summary, overview metrics, timeline, tasks, attention, messages, and changes since morning. Timeline and tasks share the first grid row; attention and messages share the second; changes span the full width. Keep the existing sidebar, manual scrolling, themes, API health behavior, and read-only scope.

The task panel contains `Na dziś`, a collapsed `Jeśli będzie okazja` group, and a collapsed `Nadchodzące` group. Preserve task status separately from timing/intention. Show a project filter. Color only project names, with a consistent mapping in both themes. Distinguish a real deadline, the user's explicit plan, and a CoS suggestion; do not infer these from workflow status.

## Implementation scope

- Frontend presentation only; no provider integration, persistence, scheduling, or LLM calls.
- Default view retains honest empty/unavailable data. Provide an explicit, clearly labeled sample view (`?demo=1`) and a way to return to the normal view so the approved populated layout can be inspected without claiming real data.
- Use typed frontend presentation data and separate illustrative fixtures. Preserve Polish UI copy separate from component logic. Reuse existing React/CSS; no new dependencies or task write controls.
- Keep layout responsive; allow wrapping metadata and project names.
- Implementation is delegated to a smaller-model agent as required by `AGENTS.md`; that agent owns frontend source files. The parent owns documentation and verification.

## Acceptance checks

- Typecheck and production build pass; Compose configuration validates.
- Direct and proxied API health responses retain their original behavior.
- All seven sections render in default and sample modes. Sample data is explicitly labeled and absent in normal mode.
- Sample project filtering, optional/future disclosures, source labels, and theme persistence work. Project color affects names only.
- Desktop and narrow layouts fit in light and dark themes. No task mutation controls or console errors.
- Rebuild the existing isolated `cos-scaffold` review instance if accessible; inspect logs. Record checks blocked by the environment rather than claiming success.

## TaskNotes connected MVP — approved requirements, 2026-11-09

The existing layout is retained. The [task implementation plan](plans/TASK_PLAN.md) now defines real-data grouping/count policy and read-only clickable details: In progress qualifies for Today without creating a planned date; rows keep compact metadata, details load the task's own body and source navigation. Add blocked/priority and “Bez projektu” presentation, independent source freshness and automatic visible refresh. No new task-management destination, mutation controls, linked-note body imports or blocker/dependent lists are approved. These extensions are planned, not implemented by this documentation change.

## Project-first task metadata — 2026-11-10

The user approved replacing task priority badges with colored circular indicators approximately one text line high. Show the Polish priority name on hover and keyboard focus, with an accessible name; unset priority has no indicator. Keep priority values and ordering unchanged.

Task-row project names use prominent tinted highlights instead of plain colored text. Assign distinct colors by stable project ID across the full selected cached task snapshot, not the visible Daily Brief rows or current project filter. Undated Backlog, later deadlines, blocked tasks and unknown statuses reserve a color; only Done/Canceled-only projects and projects without tasks release it. This reserves color for unknown states without classifying them as actionable.

Expose sorted unique `active_task_project_ids` in the metadata-only Daily Brief response. Derive it before task grouping without additional provider reads or persistence changes. Retain browser-local assignments across refresh, filtering, theme changes and reload; keep sample assignments separate. Released colors are reusable without recoloring projects that remain active. Use distinct initial palette colors and collision-free overflow rather than a modulo hash. Preserve readable project labels in both themes and narrow layouts; unrelated project-name presentations retain their existing style.
