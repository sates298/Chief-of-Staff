# Chief of Staff

Read `HANDOFF.md` for product context, `docs/ROADMAP.md` for implementation order, and `docs/SCAFFOLD_PLAN.md` for the implemented scaffold scope. Before backend/domain work, read [shared contracts](docs/plans/SHARED_CONTRACTS.md) and the relevant email, task, calendar, or Daily Brief plan linked there. Initial delivery is a read-only personal Daily Brief. Later roadmap stages (task workspace, personal planning, selected manual actions, Busy-block automation) may write to source systems only after their own approved design; until then, no code may mutate tasks, events, or messages. AI never executes mutations.

- Work in the worktree requested by the user. Inspect branch and dirty files first; preserve existing work, including the original handoff.
- Code, comments, technical documentation, and commits use English. Product UI uses Polish (`pl-PL`); keep copy separate from logic.
- Follow plan → implementation by a smaller-model subagent → verification against the specification. Coordinate file ownership; no overlapping edits. Do not merge, reset, or push automatically.
- Keep the implementation small. Add real providers, credentials, synchronization, write paths, or LLM calls only when the relevant plan and decision gates approve them. Never invent connected accounts, real data, sync times, or generated briefings.
- Preserve boundaries between presentation, API, and future domain/provider code. Add abstractions when an implementation needs them, rather than building speculative frameworks.
- Domain roadmaps describe future implementation, not live-access approval. Follow their shared contracts and decision gates; ask unresolved product/security questions and verify provider facts instead of inventing them.
- Update the README and relevant docs when commands, scope, or architecture change. Record unresolved product choices instead of silently deciding them.
- Verify type/build checks, Compose configuration, running API responses, and the UI in light/dark and narrow layouts. Document any checks blocked by the environment.

See `README.md` for verified setup and validation commands once the scaffold is implemented.
