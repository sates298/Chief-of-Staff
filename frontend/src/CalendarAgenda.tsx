import { useEffect, useRef, useState } from "react";
import { copy } from "./copy";
import type {
  BriefPresentation,
  CalendarAgendaDisplayItem,
  CalendarEventDetail,
  CalendarEventVariant,
  CalendarRelationshipDecisionView,
} from "./brief";
import { calendarMutation, fetchCalendarEventDetail } from "./calendarApi";

type Props = {
  section: BriefPresentation["timeline"];
  timezone: string | null;
  request: "loading" | "error" | "ready";
  onChanged: () => void;
  interactive: boolean;
};

type RelationshipKind = "equivalent" | "reserves" | "separate";
type Scope = "occurrence" | "series";

function warningLabel(code: string): string {
  return copy.agenda.warnings[code as keyof typeof copy.agenda.warnings] ?? code;
}

function externalLink(url: string | null, label: string) {
  if (!url) return null;
  return <a href={url} target="_blank" rel="noopener noreferrer">{label}</a>;
}

function attendanceLabel(item: Pick<CalendarAgendaDisplayItem, "participation">): string {
  return copy.agenda.attendance[item.participation];
}

function availabilityLabel(value: boolean | null): string {
  if (value === true) return copy.agenda.availability.busy;
  if (value === false) return copy.agenda.availability.free;
  return copy.agenda.availability.unknown;
}

function variantAttendanceLabel(response: CalendarEventVariant["participation"]): string {
  if (response === "accepted") return copy.agenda.attendance.accepted;
  if (response === "declined") return copy.agenda.attendance.declined;
  if (response === "tentative" || response === "needs_action") return copy.agenda.attendance.provisional;
  return copy.agenda.attendance.unknown;
}

function sourceStatusLabel(state: CalendarEventDetail["source_states"][number]): string {
  if (state.error_code) {
    return copy.calendarSettings.sourceErrors[
      state.error_code as keyof typeof copy.calendarSettings.sourceErrors
    ] ?? copy.availability.unavailable;
  }
  if (state.phase === "error") return copy.availability.unavailable;
  return copy.availability[state.phase];
}

function sourceCoverageLabel(
  state: CalendarEventDetail["source_states"][number],
  timezone: string | null,
): string {
  if (!state.covered_window) return copy.eventDetail.noSourceCoverage;
  const format = (value: { kind: "date"; value: string } | { kind: "instant"; value: string }) =>
    value.kind === "date"
      ? value.value
      : new Intl.DateTimeFormat("pl-PL", {
        dateStyle: "short",
        timeStyle: "short",
        timeZone: timezone ?? undefined,
      }).format(new Date(value.value));
  return `${format(state.covered_window.start)}–${format(state.covered_window.end)}`;
}

function Dialog({
  groupId,
  timezone,
  onClose,
  onChanged,
}: {
  groupId: string | null;
  timezone: string | null;
  onClose: () => void;
  onChanged: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [detail, setDetail] = useState<CalendarEventDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [scope, setScope] = useState<Scope>("occurrence");
  const [candidateId, setCandidateId] = useState("");
  const [relationshipKind, setRelationshipKind] = useState<RelationshipKind>("equivalent");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (groupId && !dialog.open) dialog.showModal();
    if (!groupId && dialog.open) dialog.close();
  }, [groupId]);
  useEffect(() => {
    setScope("occurrence");
    setCandidateId("");
  }, [groupId]);

  useEffect(() => {
    if (!groupId) return;
    const controller = new AbortController();
    setDetail(null);
    setLoading(true);
    setError(false);
    fetchCalendarEventDetail(groupId, controller.signal)
      .then((value) => setDetail(value))
      .catch(() => { if (!controller.signal.aborted) setError(true); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [groupId, reload]);

  const saveRelevance = async (choice: "relevant" | "irrelevant" | null) => {
    if (!detail) return;
    setSaving(true);
    setMessage("");
    try {
      await calendarMutation("/api/calendar/decisions/relevance", {
        group_id: detail.item.id,
        scope,
        choice,
      });
      setMessage(copy.eventDetail.saved);
      onChanged();
      setReload((value) => value + 1);
    } catch {
      setMessage(copy.eventDetail.saveFailed);
    } finally {
      setSaving(false);
    }
  };

  const saveRelationship = async (accepted = true) => {
    if (!detail || !candidateId) return;
    const candidate = detail.relationship_candidates.find((item) => item.id === candidateId);
    if (!candidate) return;
    const leftId = relationshipKind === "reserves" && !detail.item.is_block
      ? candidate.id
      : detail.item.id;
    const rightId = relationshipKind === "reserves" && !detail.item.is_block
      ? detail.item.id
      : candidate.id;
    setSaving(true);
    setMessage("");
    try {
      await calendarMutation("/api/calendar/decisions/relationships", {
        left_group_id: leftId,
        right_group_id: rightId,
        kind: relationshipKind,
        scope,
        accepted,
      });
      setMessage(copy.eventDetail.saved);
      onChanged();
      if (relationshipKind === "reserves") setReload((value) => value + 1);
      else onClose();
    } catch {
      setMessage(copy.eventDetail.saveFailed);
    } finally {
      setSaving(false);
    }
  };

  const resetRelationship = async (decision: CalendarRelationshipDecisionView) => {
    setSaving(true);
    setMessage("");
    try {
      await calendarMutation("/api/calendar/decisions/relationships/reset", {
        left_id: decision.left_id,
        right_id: decision.right_id,
        kind: decision.kind,
        scope: decision.scope,
      });
      onChanged();
      if (decision.kind === "reserves") setReload((value) => value + 1);
      else onClose();
    } catch {
      setMessage(copy.eventDetail.saveFailed);
    } finally {
      setSaving(false);
    }
  };

  const separateSourceVariant = async (eventId: string) => {
    if (!detail || detail.source_variants.length < 2) return;
    setSaving(true);
    setMessage("");
    try {
      await calendarMutation("/api/calendar/decisions/separate-variants", {
        left_event_id: detail.source_variants[0].id,
        right_event_id: eventId,
      });
      onChanged();
      onClose();
    } catch {
      setMessage(copy.eventDetail.saveFailed);
    } finally {
      setSaving(false);
    }
  };

  return (
    <dialog
      className="calendar-dialog"
      ref={dialogRef}
      aria-labelledby="calendar-dialog-title"
      onClose={onClose}
      onClick={(event) => { if (event.target === event.currentTarget) dialogRef.current?.close(); }}
    >
      <div className="calendar-dialog-header">
        <h2 id="calendar-dialog-title">{copy.eventDetail.details}</h2>
        <button type="button" className="icon-button" aria-label={copy.eventDetail.close} onClick={() => dialogRef.current?.close()}>×</button>
      </div>
      <div className="calendar-dialog-body">
        {loading && <p role="status">{copy.eventDetail.loading}</p>}
        {error && <p role="alert">{copy.eventDetail.loadError}</p>}
        {detail && (
          <>
            <h3>{detail.item.title ?? copy.itemFallback.eventTitle}</h3>
            {detail.item.variants.map((variant) => (
              <p className="calendar-detail-meta" key={variant.id}>
                <strong>{variant.calendar_name}</strong> · {formatVariantTime(variant, timezone)}
              </p>
            ))}
            <p className="calendar-detail-meta">
              {copy.eventDetail.attendance}: {attendanceLabel(detail.item)} · {copy.eventDetail.availability}: {availabilityLabel(detail.item.availability)}
            </p>
            {detail.item.variants.length > 1 && <p className="calendar-warning">{copy.eventDetail.disagreements}</p>}
            <section>
              <h4>{copy.eventDetail.sources}</h4>
              {detail.source_variants.map((variant) => (
                <article className="calendar-source-detail" key={variant.id}>
                  <h5>{variant.calendar_name} · {variant.title ?? copy.itemFallback.eventTitle}</h5>
                  {variant.description ? (
                    <div className="calendar-description">
                      <strong>{copy.eventDetail.description}</strong>
                      <p>{variant.description}</p>
                    </div>
                  ) : <p>{copy.eventDetail.noDescription}</p>}
                  {variant.location && <p><strong>{copy.eventDetail.location}:</strong> {variant.location}</p>}
                  <p className="calendar-detail-links">
                    {externalLink(variant.join_url, copy.eventDetail.join)}
                    {variant.join_url && variant.source_url ? " · " : ""}
                    {externalLink(variant.source_url, copy.eventDetail.sourceLink)}
                  </p>
                  <p>{copy.eventDetail.attendance}: {variantAttendanceLabel(variant.participation)} · {copy.eventDetail.availability}: {availabilityLabel(variant.busy)}</p>
                </article>
              ))}
            </section>
            {detail.source_variants.length > 1 && (
              <section>
                <h4>{copy.eventDetail.separateVariantsTitle}</h4>
                <p>{copy.eventDetail.separateVariantHelp}</p>
                {detail.source_variants.slice(1).map((variant) => (
                  <article className="calendar-source-detail" key={variant.id}>
                    <strong>{variant.calendar_name} · {variant.title ?? copy.itemFallback.eventTitle}</strong>
                    <button type="button" disabled={saving} onClick={() => void separateSourceVariant(variant.id)}>
                      {copy.eventDetail.separateVariant}
                    </button>
                  </article>
                ))}
              </section>
            )}
            <section>
              <h4>{copy.eventDetail.sourceFreshness}</h4>
              {detail.source_states
                .filter((state) => detail.source_variants.some((variant) => variant.calendar_id === state.scope))
                .map((state) => {
                  const name = detail.source_variants.find((variant) => variant.calendar_id === state.scope)?.calendar_name;
                  return (
                    <article className="calendar-source-detail" key={`${state.account_id}:${state.scope}`}>
                      <h5>{name ?? copy.calendarSettings.unknownCalendar}</h5>
                      <p>{sourceStatusLabel(state)}{state.stale ? ` · ${copy.availability.stale}` : ""}</p>
                      {state.last_success_at && (
                        <p>{copy.calendarSettings.lastSuccess}: {new Intl.DateTimeFormat("pl-PL", {
                          dateStyle: "short",
                          timeStyle: "short",
                          timeZone: timezone ?? undefined,
                        }).format(new Date(state.last_success_at))}</p>
                      )}
                      <p><strong>{copy.eventDetail.sourceCoverage}:</strong> {sourceCoverageLabel(state, timezone)}</p>
                    </article>
                  );
                })}
              {detail.source_states.length === 0 && <p>{copy.eventDetail.noSourceCoverage}</p>}
            </section>
            {detail.item.linked_blocks.length > 0 && (
              <section>
                <h4>{copy.eventDetail.blocks}</h4>
                {detail.item.linked_blocks.map((block) => (
                  <article className="calendar-linked-block" key={block.group_id}>
                    <strong>{block.title ?? copy.itemFallback.eventTitle}</strong>
                    <span>{block.calendar_names.join(", ")} · {block.variants.map((variant) => formatVariantTime(variant, timezone)).join(" · ")}</span>
                    <small>{block.origin === "rule" ? copy.agenda.originRule : copy.agenda.originManual}</small>
                    {block.warnings.map((warning) => <p className="calendar-warning" key={warning}>{warningLabel(warning)}</p>)}
                  </article>
                ))}
              </section>
            )}
            {detail.item.warnings.length > 0 && (
              <section>
                <h4>{copy.eventDetail.warnings}</h4>
                {detail.item.warnings.map((warning) => <p className="calendar-warning" key={warning}>{warningLabel(warning)}</p>)}
              </section>
            )}
            <section className="calendar-local-controls">
              <h4>{copy.eventDetail.relevance}</h4>
              <label>{copy.eventDetail.scope}
                <select value={scope} onChange={(event) => setScope(event.target.value as Scope)}>
                  <option value="occurrence">{copy.eventDetail.occurrence}</option>
                  <option value="series" disabled={!detail.series_available}>{copy.eventDetail.series}</option>
                </select>
              </label>
              {!detail.series_available && <small>{copy.eventDetail.seriesUnavailable}</small>}
              <div className="calendar-control-buttons">
                <button type="button" aria-pressed={detail.item.relevance === null} disabled={saving} onClick={() => void saveRelevance(null)}>{copy.eventDetail.automatic}</button>
                <button type="button" aria-pressed={detail.item.relevance === "relevant"} disabled={saving} onClick={() => void saveRelevance("relevant")}>{copy.eventDetail.relevant}</button>
                <button type="button" aria-pressed={detail.item.relevance === "irrelevant"} disabled={saving} onClick={() => void saveRelevance("irrelevant")}>{copy.eventDetail.irrelevant}</button>
              </div>
              <h4>{copy.eventDetail.relationship}</h4>
              <label>{copy.eventDetail.candidate}
                <select value={candidateId} onChange={(event) => setCandidateId(event.target.value)}>
                  <option value="">{copy.eventDetail.candidate}</option>
                  {detail.relationship_candidates.map((candidate) => (
                    <option value={candidate.id} key={candidate.id}>
                      {candidate.title ?? copy.itemFallback.eventTitle} · {candidate.calendar_names.join(", ")}
                    </option>
                  ))}
                </select>
              </label>
              <label>{copy.eventDetail.relationship}
                <select value={relationshipKind} onChange={(event) => setRelationshipKind(event.target.value as RelationshipKind)}>
                  <option value="equivalent">{copy.eventDetail.sameEvent}</option>
                  <option value="reserves">{copy.eventDetail.reserves}</option>
                  <option value="separate">{copy.eventDetail.separate}</option>
                </select>
              </label>
              <div className="calendar-control-buttons">
                <button type="button" disabled={saving || !candidateId} onClick={() => void saveRelationship(true)}>{copy.eventDetail.save}</button>
                {relationshipKind === "reserves" && (
                  <button type="button" disabled={saving || !candidateId} onClick={() => void saveRelationship(false)}>{copy.eventDetail.rejectReservation}</button>
                )}
              </div>
              {detail.relationship_decisions.length > 0 && (
                <div className="calendar-saved-decisions">
                  <h5>{copy.eventDetail.savedDecisions}</h5>
                  {detail.relationship_decisions.map((decision) => (
                    <p key={`${decision.left_id}:${decision.right_id}:${decision.kind}:${decision.scope}`}>
                      {decision.kind === "equivalent" ? copy.eventDetail.decisionEquivalent
                        : decision.kind === "reserves" ? copy.eventDetail.decisionReserves
                          : copy.eventDetail.decisionSeparate}
                      {" · "}{decision.scope === "series" ? copy.eventDetail.series : copy.eventDetail.occurrence}
                      {decision.kind === "reserves" && !decision.accepted ? ` · ${copy.eventDetail.rejectReservation}` : ""}
                      {" "}<button type="button" disabled={saving} onClick={() => void resetRelationship(decision)}>{copy.eventDetail.resetRelationship}</button>
                    </p>
                  ))}
                </div>
              )}
              {message && <p role="status">{message}</p>}
            </section>
          </>
        )}
      </div>
    </dialog>
  );
}

function formatVariantTime(variant: CalendarEventVariant, timezone: string | null): string {
  const span = variant.span;
  if (span.kind === "all_day") return `${copy.timeline.allDay}: ${span.start_date}–${span.end_date_exclusive}`;
  if (!timezone) return `${span.start_at}–${span.end_at}`;
  const format = new Intl.DateTimeFormat("pl-PL", { dateStyle: "short", timeStyle: "short", timeZone: timezone });
  return `${format.format(new Date(span.start_at))}–${format.format(new Date(span.end_at))}`;
}

function warningItems(item: CalendarAgendaDisplayItem) {
  return item.warnings.map((warning) => <span className="calendar-warning-chip" key={warning}>{warningLabel(warning)}</span>);
}

function AgendaGroup({
  title,
  items,
  empty,
  onOpen,
  interactive,
}: {
  title: string;
  items: CalendarAgendaDisplayItem[];
  empty: string;
  onOpen: (item: CalendarAgendaDisplayItem, button: HTMLButtonElement) => void;
  interactive: boolean;
}) {
  return (
    <details className="calendar-agenda-group">
      <summary><span>{title}</span><small>{items.length}</small></summary>
      {items.length
        ? <div className="calendar-agenda-list">{items.map((item) => (
          <AgendaRow key={item.id} item={item} onOpen={onOpen} interactive={interactive} />
        ))}</div>
        : <p className="group-empty">{empty}</p>}
    </details>
  );
}

function AgendaRow({
  item,
  onOpen,
  interactive,
}: {
  item: CalendarAgendaDisplayItem;
  onOpen: (item: CalendarAgendaDisplayItem, button: HTMLButtonElement) => void;
  interactive: boolean;
}) {
  return (
    <article className={`calendar-agenda-row time-${item.timeStatus}`}>
      <time>{item.time}</time>
      <div className="calendar-agenda-content">
        <button
          type="button"
          className="calendar-event-title"
          disabled={!interactive}
          aria-label={`${copy.agenda.openDetails}: ${item.title}`}
          onClick={(event) => onOpen(item, event.currentTarget)}
        >
          {item.title}
        </button>
        <p className="calendar-event-meta">{item.calendarNames.join(", ")} · {attendanceLabel(item)} · {availabilityLabel(item.availability)}</p>
        {item.linkedBlocks.map((block, index) => (
          <p className="calendar-linked-line" key={`${block.title}-${index}`}>
            <span>{copy.agenda.linkedBlock}: <strong>{block.title}</strong></span>
            <span>{block.calendarNames.join(", ")} · {block.time}</span>
            <small>{block.origin === "rule" ? copy.agenda.originRule : copy.agenda.originManual}</small>
          </p>
        ))}
        {item.relationshipReview && <span className="calendar-warning-chip">{copy.agenda.relationshipReview}</span>}
        {warningItems(item)}
      </div>
    </article>
  );
}


export function CalendarAgenda({ section, timezone, request, onChanged, interactive }: Props) {
  const [groupId, setGroupId] = useState<string | null>(null);
  const opener = useRef<HTMLButtonElement | null>(null);
  const restoreFocus = () => {
    setGroupId(null);
    window.setTimeout(() => opener.current?.focus(), 0);
  };
  const open = (item: CalendarAgendaDisplayItem, button: HTMLButtonElement) => {
    if (!interactive) return;
    opener.current = button;
    setGroupId(item.id);
  };
  const data = section.data;
  const allItems = [...data.main, ...data.context, ...data.optional, ...data.excluded];
  const titles = new Map<string, string>();
  for (const item of allItems) {
    titles.set(item.id, item.title);
    for (const block of item.linkedBlocks) titles.set(block.groupId, block.title);
  }
  const status = request !== "ready"
    ? request === "loading" ? copy.briefRequest.loading : copy.availability.request
    : section.availability
      ? copy.availability[section.availability]
      : copy.availability.request;

  return (
    <section className="content-card card calendar-agenda" id="plan" aria-labelledby="calendar-agenda-heading">
      <div className="card-heading">
        <div className="section-icon" aria-hidden="true">◷</div>
        <div className="card-heading-copy">
          <h2 id="calendar-agenda-heading">{copy.timeline.title}</h2>
          <p>{copy.timeline.description}</p>
        </div>
        <span className={`availability ${section.stale ? "stale" : section.availability ?? "pending"}`}>
          {section.availability ? copy.availability[section.availability] : status}
          {section.stale ? ` · ${copy.availability.stale}` : ""}
        </span>
      </div>
      {request === "ready" && section.availability === "ready" && data.countUncertain && data.countExplanation && (
        <p className="calendar-warning">{data.countExplanation}</p>
      )}
      {request === "ready" && data.main.length > 0 ? (
        <div className="calendar-agenda-list">
          {data.main.map((item) => <AgendaRow key={item.id} item={item} onOpen={open} interactive={interactive} />)}
        </div>
      ) : <p className="group-empty">{status}</p>}
      {request === "ready" && data.conflicts.length > 0 && (
        <section className="calendar-conflicts" aria-label={copy.agenda.conflicts}>
          <h3>{copy.agenda.conflicts}</h3>
          {data.conflicts.map((conflict) => (
            <p key={conflict.id}>
              <strong>{conflict.certainty === "confirmed" ? copy.agenda.conflict.confirmed : copy.agenda.conflict.possible}:</strong>{" "}
              {titles.get(conflict.first_group_id) ?? copy.itemFallback.eventTitle} · {titles.get(conflict.second_group_id) ?? copy.itemFallback.eventTitle}
            </p>
          ))}
        </section>
      )}
      {request === "ready" && <>
        <AgendaGroup title={`${copy.agenda.context} · ${data.contextualCount}`} items={data.context} empty={copy.timeline.empty} onOpen={open} interactive={interactive} />
        <AgendaGroup title={`${copy.agenda.optional} · ${data.optionalCount}`} items={data.optional} empty={copy.timeline.empty} onOpen={open} interactive={interactive} />
        <AgendaGroup title={`${copy.agenda.excluded} · ${data.excludedCount}`} items={data.excluded} empty={copy.timeline.empty} onOpen={open} interactive={interactive} />
      </>}
      <p className="muted calendar-freshness">{copy.timeline.detail}</p>
      <Dialog groupId={groupId} timezone={timezone} onClose={restoreFocus} onChanged={onChanged} />
    </section>
  );
}
