# Open questions

Planning choices resolved on 2026-11-06: local single-user Docker, SQLite, TaskNotes first, Gmail / Google Workspace first, Google Calendar before iCloud, and AI deferred from initial delivery. Current delivery status is tracked in the roadmap; provider roadmap choices alone do not grant access.

The user confirmed Europe/Warsaw. Calendar uses 7 days back / 30 days ahead, acquisition every 120 seconds and stale after 300 seconds. TaskNotes has an approved seven-day future horizon and one-minute visible-update target; email query bounds remain undecided.

TaskNotes requirements and the selected Brain inbox connection are exercised, including reference-only archive frontmatter. See [TASK_PLAN](plans/TASK_PLAN.md) and [verification](VERIFICATION.md) for limits. The authoritative gates are in [shared contracts](plans/SHARED_CONTRACTS.md#8-open-decision-gates):

- Current TaskNotes paths, 4.11.1 settings/mappings, unique filenames, dependencies and non-root mounts are verified. Real Obsidian navigation, changed-file timing, iCloud eviction/permissions and blocked reads remain unexercised; additional date/recurrence formats need evidence.
- Calendar live access requires a user-owned Desktop OAuth client and human consent; Workspace also requires employer/admin permission. iCloud/family access remains deferred.
- Calendar content gates default off. Verify actual SQLite/volume permissions and private backup/restore destination; backup readiness is an attestation, not an audit. See verification for exercised local mapping/reconciliation/retention/security checks and remaining live limits.
- TaskNotes cadence must satisfy its approved one-minute target; Calendar horizon/cadence/freshness are approved. Email bounds/content/relevance remain undecided.
- TaskNotes current-cache privacy and backup have evidence; credential-key recovery, Gmail retention and protected Calendar deployment remain separate gates.
- Decide morning baseline capture/relevant changes and later AI runtime/data permissions separately. Neither is implemented.
- TaskNotes project mappings use distinct link-target identity without project-body reads. Cross-provider mappings and persistent color preferences remain open; names never merge identity.
- PWA/mobile, wider deployment/authentication and future UI libraries remain outside local delivery.
