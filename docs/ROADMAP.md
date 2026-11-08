# Roadmap

Updated: 2026-11-07. Planned implementation order, not a record of completed features. The source-free Daily Brief is implemented; local Google credential protection and account authorization are implemented pending coordinator verification. Calendar acquisition, cross-provider task workspace, personal planning, selected manual actions, Busy-block automation and AI remain future work.

Initial delivery remains read-only and must satisfy the [shared contracts and decision gates](plans/SHARED_CONTRACTS.md). Later actions are product direction, not approval for live writes: revise the relevant contracts, permissions and acceptance criteria before implementation. AI must remain unable to execute mutations.

## 1. Shared prerequisites

- **Google credential-security gate — approved and implemented for local account authorization; coordinator verification pending.** See [accepted credential decision](DECISIONS.md#2026-11-07-credential-storage-and-google-account-scope-accepted-implemented-coordinator-verification-pending). It does not approve provider data acquisition.
- **Key recovery/backup remains deferred.** Permanent key loss requires confirmed reset, account reconnection and manual revocation of old Google grants.
- [ ] Implement typed adapter connection settings and explicit source selection; persisted Google account/authorization metadata is not a selected Calendar source.
- [ ] Agree acquisition horizons, refresh intervals and freshness thresholds; keep the confirmed Europe/Warsaw timezone.
- [ ] Define permitted stored provider content, retention, deletion and local access safeguards before importing personal data.
- [ ] Implement and exercise SQLite backup and restore before relying on connected data. This content-data gate is separate from the implemented credential-security base.

## 2. Google Calendar: first connected vertical slice

- [ ] Verify read-only Calendar authorization, source semantics and selected-calendar behavior for one Google account. Existing Google account authorization alone does not satisfy this milestone.
- [ ] Implement the Google Calendar adapter with canonical occurrence identity, recurrence exceptions, cancellations and faithful time/date mappings.
- [ ] Complete transactional source reconciliation and checkpoints without treating incomplete reads or changed windows as deletions.
- [ ] Add bounded, lifecycle-managed scheduled acquisition independently of Daily Brief reads and future AI generation.
- [ ] Display real persisted events in normal Daily Brief mode with accurate coverage, freshness and recoverable source failures.
- [ ] Expand acquisition to selected calendars across user-approved Google accounts; company Workspace accounts require employer permission and Workspace admin-policy approval.

## 3. TaskNotes

- [ ] Resolve TaskNotes access, installed schema, stable identity and read-only Docker reachability; discovery can accompany Calendar work.
- [ ] Verify source mappings for workflow status, true deadlines, explicit plans, optional opportunities and project references.
- [ ] Implement the read-only TaskNotes adapter using the shared acquisition, persistence and freshness conventions.
- [ ] Approve and implement daily-group precedence, completed/canceled visibility, unknown-state handling and the upcoming-task horizon.

## 4. Gmail

- [ ] Verify Gmail authorization, selected accounts/labels/query bounds and permitted metadata or preview access.
- [ ] Implement bounded read-only Gmail acquisition with stable message identity and no changes to read state or labels.
- [ ] Approve relevance and count rules, keeping unresolved messages explicitly unclassified rather than automatically important.

## 5. Connected operational Daily Brief

- [ ] Approve and implement meeting inclusion, busy/participation handling, cross-account equivalence and factual conflict rules.
- [ ] Configure explicit source-to-CoS-project mappings and persistent display preferences without merging projects by name.
- [ ] Verify TaskNotes, Gmail and Google Calendar together through acquisition, SQLite, API and UI, including restart and isolated failures.

## 6. Optional non-AI morning changes

- [ ] Decide whether to introduce a non-AI morning baseline and approve its capture time, coverage and relevant change types; this is not a prerequisite for the task workspace.
- [ ] If approved, implement baseline capture and changes-since-morning comparison without inferring deletion from incomplete synchronization.

## 7. Unified Tasks workspace — first post-Daily Brief milestone

- [ ] Add a dedicated task view beyond today's dashboard, with filters for project, source, status and dates, including overdue, upcoming and unscheduled work.
- [ ] Keep TaskNotes as an authoritative task provider for now; do not introduce native task storage merely to replace it.
- [ ] Add Apple Reminders after verifying an access mechanism compatible with Docker; preserve source ownership of personal and recurring reminders.
- [ ] Integrate GitHub Issues, GitLab Issues and Jira as needed, verifying each provider's access, identity, workflow and project mappings separately.
- [ ] Preserve source links, factual dates/status and per-source freshness or failures across the workspace.

Completion: outstanding commitments can be found across the selected task providers and filtered by project without opening each source application.

## 8. Personal daily planning

- [ ] Let the user select and order tasks for today across providers.
- [ ] Store the personal plan in CoS separately from source tasks; selecting a task must not change its source deadline, workflow status or explicit source plan.
- [ ] Define how completion, source removal or temporary source unavailability affects saved plan entries.

Completion: the user can maintain one personal daily plan while the original systems remain authoritative for the tasks.

## 9. Selected manual task actions

- [ ] Start with changing task status for one provider after verifying its write interface, allowed transitions and required permissions.
- [ ] Require an explicit user action; validate the target and operation, handle concurrent source changes, and show failures without claiming success.
- [ ] Verify successful source updates through readback and refreshed CoS state before expanding to other providers.
- [ ] Add comments only where a provider has a verified comment capability; do not assume TaskNotes supports the same model as issue trackers.
- [ ] Keep provider credentials and mutation tools inaccessible to AI. AI suggestions are non-executing proposals; manual actions use a separate validated execution path.

Completion: the user can perform an approved action in CoS and observe the result in the source and refreshed workspace. No general task deletion or AI mutation capability is implied.

## 10. Busy-block automation

- [ ] Approve explicit source-calendar -> destination-calendar rules and permissions independently of AI.
- [ ] Publish private "Busy" blocks without copying source titles, descriptions or other private details.
- [ ] Track blocks created by CoS so repeated runs do not duplicate them and source changes/cancellations update or remove only their corresponding CoS-managed blocks.
- [ ] Prevent mirrored blocks from feeding back into synchronization loops; handle failures visibly without modifying unrelated events.

Completion: selected commitments protect availability in destination calendars, including updates and cancellations, without duplicates, privacy leaks or loops.

## 11. AI assistance

- [ ] Approve the AI runtime/model, permitted input data, privacy limits and generation/refresh policy.
- [ ] Add Polish Daily Brief synthesis, suggested priorities and email classification as separate assessments, not source facts.
- [ ] Keep narrative generation independent of routine synchronization and keep AI suggestions distinct from the user's daily plan.
- [ ] Enforce the no-mutation boundary outside the model; prompts alone are not a security control.

## Deferred or conditional capabilities

- **Native task storage:** reconsider only if TaskNotes or the other task providers become limiting. TaskNotes remains the selected initial integration; native tasks are not a prerequisite for planning or manual provider actions.
- **Dedicated Calendar tab:** Apple Calendar already provides the combined calendar view. Defer a CoS calendar screen and filtering of mirrored Busy blocks; retain the Daily Brief timeline. Calendars remain owned by Google, iCloud and other source systems.
- **iCloud acquisition:** retain as a later read-only adapter for the existing timeline when needed, after verifying access, shared-family calendar behavior and permissions; it does not require a dedicated Calendar tab.
- **Expanded email interface:** defer a cross-mailbox attention queue and triage actions. Keep the initial Gmail acquisition and Daily Brief message scope above; do not build another mail client with composing, folders or full inbox management.
