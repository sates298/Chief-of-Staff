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
