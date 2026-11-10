# Open questions

Planning choices resolved on 2026-11-06: local single-user Docker, SQLite, TaskNotes first, Gmail / Google Workspace first, Google Calendar before iCloud, and AI deferred from initial delivery. Current delivery status is tracked in the roadmap; provider roadmap choices alone do not grant access.

The user confirmed `Europe/Warsaw` as the application timezone on 2026-11-07. Other SH-G01 choices remain open.

TaskNotes requirements were approved on 2026-11-09. Its configurable read-only implementation and current Brain inbox connection are now exercised, including the separately approved reference-only archive frontmatter boundary. See the [implementation plan](plans/TASK_PLAN.md) and verification report for remaining limits.

The authoritative implementation gates and their blocking milestones are in [shared contracts](plans/SHARED_CONTRACTS.md#8-open-decision-gates):

- Current Brain paths, TaskNotes 4.11.1 settings, recognition, unique task filenames, custom status/priority mappings, dependency completion and non-root read-only mounts are verified. Remaining live checks include actual Obsidian navigation, changed-file visibility, iCloud eviction/permission loss and blocked filesystem reads. No archive bodies, project bodies or unrelated configuration were inspected.
- Confirm authorized Google accounts/calendars and Gmail labels/query/content scope, consent/credential setup, provider semantics and read-only permissions. iCloud, Reminders and Jira need their own later evidence.
- Prove TaskNotes cadence/scan bounds and elapsed-time freshness against its approved visibility target; Calendar/email query horizons, sync cadence and freshness remain open.
- Additional source deadline/recurrence formats need verification; no such values were present in the exercised inbox. Deadlines remain separate from plans. In progress -> Today is approved display policy, not an inferred planned date; unknown mappings cannot become exact counts.
- Approve calendar inclusion/busy/attendance and duplicate/conflict policies, email relevance/uncertainty rules, and metric semantics.
- Secrets handling is decided (encrypted token file and macOS Keychain key; see decisions). TaskNotes current-cache privacy/access and private backup/restore are exercised. Credential-key recovery, Calendar/Gmail retention and Workspace admin/employer approval remain separate gates.
- Decide whether changes since morning should use a non-AI data baseline while AI is deferred; define capture time and relevant changes before claiming this section works.
- Before later AI work, choose runtime/model, generation policy and permission to transmit selected personal data. No model or orchestration framework is selected.
- TaskNotes project mapping uses distinct source link-target identities without reading project bodies. Cross-provider mappings and persistent color preferences remain open; names alone must not merge identities.
- PWA/mobile, broader deployment/authentication and a future UI library remain outside the selected local operational delivery.
