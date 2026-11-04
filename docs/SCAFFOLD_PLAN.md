# Scaffold plan — 2026-11-03

## Evidence and scope

The `develop` worktree initially contains only a placeholder README and an untracked `HANDOFF.md`. Preserve the handoff verbatim. The user now authorizes a runnable scaffold, superseding the handoff's earlier documentation-only task.

Sources: `HANDOFF.md` and the prior chat **Wizualizacje UI React**, including the confirmed light Command Center direction, manual light/dark themes, Polish copy, and seven main Daily Brief sections. This iteration defines style and layout with empty content; it does not implement the full MVP.

## Implementation tasks

1. **Runtime scaffold.** Create a Python/FastAPI placeholder API and React/TypeScript/Vite UI. Docker Compose builds both; a static UI server forwards `/api` to the backend. Bind published ports to loopback. Include health checks, deterministic dependency manifests/lockfiles, Docker ignores, and simple local development commands. No database or external services.
2. **UI shell.** Build a desktop-first left sidebar and responsive card grid with a subdued light background, white cards, soft borders, restrained accent color, clear typography, and compact spacing. Implement manual light/dark selection and retain preference locally. The sidebar contains the selected Daily Brief destination; users scroll through its sections manually. Add other product destinations when their screens exist.
3. **Daily Brief placeholders.** Include AI summary; four overview metrics (meetings, tasks, important messages, alerts); today's timeline; priorities; attention; messages; and changes since morning. Use honest Polish empty states and unavailable metrics where no sources exist. Show no fabricated tasks, appointments, email, summary, timestamps, or claims of live synchronization. No task checkboxes, editing controls, or external write actions. Optional Looking Ahead is deferred.
4. **Prove wiring.** UI checks backend health through the same-origin `/api` route; distinguish checking, reachable, and failed states without presenting health as synchronization freshness. Keep scaffolding details out of prominent product content. Separate Polish copy from component logic. A retry control may retry only the health check.
5. **Documentation.** Replace the placeholder README with run/stop/check instructions and current limits. Record minimal architecture and scaffold technology rationale; list unresolved integration/auth/storage/AI decisions. Keep the original product handoff as the full context rather than duplicating it.

## Acceptance and verification

- Frontend typecheck and production build pass.
- Compose configuration validates; both images build and containers become healthy.
- API health returns 200 and expected JSON directly and through UI proxy; unknown API paths remain errors.
- Actual browser renders all seven sections in Polish without mock data, console errors, or horizontal overflow at desktop and narrow widths.
- Theme toggle works, persists on reload, and keeps text legible; keyboard navigation and visible focus are supported.
- Backend failure produces an honest disconnected state and retry recovers after restart. No fake integration success states.
- Inspect startup/request logs and final diff. Compare implementation to this checklist; record results and limitations.

## Deferred decisions

Provider implementations and access methods; normalized domain contracts; synchronization schedules; authentication and secrets; persistence; LLM framework/model; PWA and production deployment. No approval for these features is implied by the scaffold.

## Navigation refinement — 2026-11-03

Approved follow-up: reserve sidebar navigation for product capabilities, starting with a single selected Daily Brief link. Keep theme selection at the bottom. Move the existing seven section targets into a compact, Polish-labeled “Przejdź do” control within the Daily Brief content. A labeled native select is sufficient; no router, dependencies, future destination placeholders, or expandable sidebar tree is needed.

Implementation scope: frontend navigation markup, copy, styling, and a decision-log entry. Preserve all empty sections, themes, health handling, and Docker configuration. Verification: typecheck/build, rebuild existing review instance, exercise sidebar and all jump destinations including keyboard use, inspect desktop/narrow layouts and both themes, and refresh preview images and verification notes.

## Manual scrolling refinement — 2026-11-03

This supersedes the in-page jump control above. The user prefers manual scrolling: remove the “Przejdź do” selector, its copy/styles, and section-selection/hash synchronization logic. Keep the selected Daily Brief sidebar entry, all seven content sections, and theme controls. Retain useful section IDs and ordinary browser anchor behavior without custom jump features. Verify typecheck/build, rebuilt UI in desktop/narrow layouts and both themes, and absence of the selector; refresh previews and verification notes.
