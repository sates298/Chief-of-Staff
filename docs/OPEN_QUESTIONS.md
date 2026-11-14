# Open questions

Planning choices resolved on 2026-11-06: local single-user Docker, SQLite, TaskNotes first, Gmail / Google Workspace first, Google Calendar before iCloud, and AI deferred from initial delivery. Current delivery status is tracked in the roadmap; provider roadmap choices alone do not grant access.

The user confirmed Europe/Warsaw. Calendar uses 7 days back / 30 days ahead, acquisition every 120 seconds and stale after 300 seconds. TaskNotes has an approved seven-day future horizon and one-minute visible-update target; email query bounds remain undecided.

TaskNotes requirements and the selected Brain inbox connection are exercised, including reference-only archive frontmatter. See [TASK_PLAN](plans/TASK_PLAN.md) and [verification](VERIFICATION.md) for limits. The authoritative gates are in [shared contracts](plans/SHARED_CONTRACTS.md#8-open-decision-gates):

- Current TaskNotes paths, 4.11.1 mappings, unique filenames, reference-only dependency metadata and non-root mounts have recorded evidence. Actual Obsidian navigation, changed-file timing, iCloud eviction/permissions/blocked reads and additional formats remain open.
- Calendar live access requires a user-owned Desktop OAuth client, human consent and any Workspace employer/admin permission. Its default-off content/backup flags require verified actual storage permissions and private backup/restore; readiness is an attestation, not an audit. Local mapping/reconciliation/retention/security evidence is in [verification](VERIFICATION.md); iCloud/family access is deferred.
- GitHub/GitLab R01–R14 requirements and approved read-only scope breadth remain in the [issue plan](plans/ISSUE_INTEGRATIONS_PLAN.md). Three P1 fixes passed scoped checks before rebase; the board-selector discrepancy and current combined-checkout acceptance remain unresolved. No live source is claimed.
- Resolve ISSUE-G01–G05 for each intended source: GitLab version/tier/board/native semantics; GitHub user/organization Projects and private-issue cross-grants; exact least privilege/expiry/approval; employer/client content permission; negative evidence; TLS/network reachability; and observed quota/load. A same-human Project credential does not prove private issue status access.
- TaskNotes' one-minute target, issue five-minute source-to-open-browser target and Calendar's approved window/cadence/freshness remain separate. Issue 240-second polling and 300-second staleness constants do not prove timing. Additional source dates/recurrence need evidence; deadlines and explicit plans remain independent.
- Calendar inclusion/busy/attendance/equivalence/conflict and event metric policies are approved; live compatibility is not. Email bounds/content/relevance and uncertainty rules remain undecided.
- Encrypted token files/macOS Keychain handling and TaskNotes current-cache/private backup have their recorded evidence. Credential-key recovery, Gmail retention and protected Calendar/issue deployment remain separate gates.
- Decide morning baseline capture/relevant changes and later AI runtime/data permissions separately; neither is implemented.
- TaskNotes maps distinct source link targets without project-body reads. Issue repositories map explicitly to existing/new CoS projects, never by equal name. Browser-local color reservations are implemented; broader persistent preferences and other-provider mappings remain open.
- PWA/mobile, broader deployment/authentication and future UI libraries remain outside the local delivery.
