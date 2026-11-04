# Decisions

## 2026-11-03: Read-only Daily Brief (accepted)

The product presents information without changing tasks, events, or messages. Write actions require a separate approved design. The broader requirements are in `HANDOFF.md`.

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
