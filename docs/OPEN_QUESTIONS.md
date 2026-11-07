# Open questions

Planning choices resolved on 2026-11-06: local single-user Docker, SQLite, TaskNotes first, Gmail / Google Workspace first, Google Calendar before iCloud, and AI deferred from initial delivery. These are roadmap choices, not implemented capabilities.

The user confirmed `Europe/Warsaw` as the application timezone on 2026-11-07. Other SH-G01 choices remain open.

The authoritative implementation gates and their blocking milestones are in [shared contracts](plans/SHARED_CONTRACTS.md#8-open-decision-gates):

- TaskNotes access method is deliberately undecided. Verify installed version, source identity, actual schema and read-only Docker reachability before implementing its adapter.
- Confirm authorized Google accounts/calendars and Gmail labels/query/content scope, consent/credential setup, provider semantics and read-only permissions. iCloud, Reminders and Jira need their own later evidence.
- Select query horizons, sync cadence and freshness bounds; do not infer these from Polish UI or fixture dates.
- Confirm real task status/date/project mappings and daily-grouping precedence. A reminder is not automatically a deadline; workflow status is not daily intention.
- Approve calendar inclusion/busy/attendance and duplicate/conflict policies, email relevance/uncertainty rules, and metric semantics.
- Secrets handling is decided (encrypted token file, macOS Keychain key; see [decisions](DECISIONS.md)). Still select permitted stored content, retention/deletion, backup/restore, and confirm company Workspace admin/employer approval for reading company mail and calendars.
- Decide whether changes since morning should use a non-AI data baseline while AI is deferred; define capture time and relevant changes before claiming this section works.
- Before later AI work, choose runtime/model, generation policy and permission to transmit selected personal data. No model or orchestration framework is selected.
- Define explicit source-to-CoS-project mappings and any persistent color preferences; names alone must not merge identities.
- PWA/mobile, broader deployment/authentication and a future UI library remain outside the selected local operational delivery.
