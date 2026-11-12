import { copy } from "./copy";

export const availabilityValues = [
  "not_configured",
  "disabled",
  "pending",
  "ready",
  "partial",
  "unavailable",
] as const;
export type Availability = (typeof availabilityValues)[number];

export const reasonCodes = [
  "ai_deferred",
  "morning_baseline_unavailable",
  "task_rules_not_configured",
  "email_rules_not_configured",
  "attention_rules_not_configured",
  "timezone_required",
] as const;
export type ReasonCode = (typeof reasonCodes)[number];

type SourcePhase = "pending" | "ready" | "error" | "disabled";
type Capability = "tasks" | "calendars" | "emails";
type SourceRef = {
  account_id: string;
  resource_kind: "task" | "calendar" | "calendar_event" | "email";
  namespace: string;
  external_id: string;
  source_url: string | null;
};
type TemporalValue =
  | { kind: "date"; value: string }
  | { kind: "instant"; value: string };
type CoverageWindow = { start: TemporalValue; end: TemporalValue };
type SourceState = {
  connection_id: string;
  account_id: string;
  capability: Capability;
  scope: string;
  phase: SourcePhase;
  last_attempt_at: string | null;
  last_success_at: string | null;
  covered_window: CoverageWindow | null;
  stale: boolean;
  error_code: string | null;
};
export type Project = {
  id: string;
  name: string;
  display_color: string | null;
};
type Section<T> = {
  data: T;
  availability: Availability;
  stale: boolean;
  reason_code: ReasonCode | null;
};
type Metric = { value: number | null; availability: Availability; stale: boolean };
type TaskStatus = "backlog" | "todo" | "in_progress" | "done" | "canceled" | "unknown";
type EventStatus = "confirmed" | "tentative" | "canceled" | "unknown";
type EventSpan =
  | {
      kind: "timed";
      start_at: string;
      end_at: string;
      source_timezone: string | null;
    }
  | { kind: "all_day"; start_date: string; end_date_exclusive: string };
type EmailCategory = "action_required" | "worth_reading" | "unrecognized" | "ignore";

type TaskItem = {
  id: string;
  source: SourceRef;
  title: string;
  status: TaskStatus;
  source_status: string | null;
  blocked: boolean;
  priority: "low" | "normal" | "high" | null;
  deadline: TemporalValue | null;
  planned_for: string | null;
  opportunity_for: string | null;
  project_id: string | null;
};
export type TaskDetailResponse = {
  task: TaskItem & {
    source_priority: string | null;
    tags: string[];
    source_created_at: string | null;
    source_updated_at: string | null;
    source_collection_ref: string | null;
    source_location: string | null;
  };
  description: string | null;
  project: Project | null;
  source_state: SourceState | null;
  stale: boolean;
};
type TaskSectionData = {
  today: TaskItem[];
  optional: TaskItem[];
  future: TaskItem[];
  pending_rules: TaskItem[];
};
type TimelineItem = {
  id: string;
  source: SourceRef;
  calendar_id: string;
  calendar_name: string | null;
  title: string | null;
  span: EventSpan;
  status: EventStatus;
  busy: boolean | null;
};
type EmailItem = {
  id: string;
  source: SourceRef;
  subject: string | null;
  sender: { address: string; display_name: string | null } | null;
  received_at: string | null;
  preview: string | null;
  assessment: EmailCategory | null;
};
type ChangeItem = { id: string; description: string; observed_at: string | null };
export type DailyBriefResponse = {
  date: string | null;
  timezone: string | null;
  assembled_at: string;
  sources: SourceState[];
  projects: Project[];
  active_task_project_ids: string[];
  summary: Section<{ narrative: string | null; generated_at: string | null }>;
  metrics: {
    meetings: Metric;
    tasks: Metric;
    important_messages: Metric;
    alerts: Metric;
  };
  timeline: Section<TimelineItem[]>;
  tasks: Section<TaskSectionData>;
  attention: Section<{
    id: string;
    title: string;
    detail: string | null;
    related_item_ids: string[];
  }[]>;
  messages: Section<EmailItem[]>;
  changes: Section<{
    baseline_id: string | null;
    baseline_at: string | null;
    entries: ChangeItem[];
  }>;
};

export type Badge = {
  kind:
    | "deadline"
    | "planned"
    | "opportunity"
    | "suggestion"
    | "ignore"
    | "blocked"
    | "action_required"
    | "worth_reading"
    | "unclassified";
  label: string;
};
export type BriefItem = {
  id: string;
  title: string;
  detail: string;
  time?: string;
  projectId?: string;
  label?: string;
  sourceLabel?: string;
  badges: Badge[];
};
export type TaskGroup = "today" | "optional" | "future";
export type DisplayTask = {
  id: string;
  title: string;
  status: string;
  projectId: string | null;
  sourceLabel?: string;
  blocked: boolean;
  priority: "low" | "normal" | "high" | null;
  badges: Badge[];
};
type DisplayTaskData = Record<TaskGroup, DisplayTask[]> & {
  pendingRules: DisplayTask[];
};
type DisplaySection<T> = {
  data: T;
  availability: Availability | null;
  stale: boolean;
  reasonCode: ReasonCode | null;
};
export type MetricView = {
  id: "meetings" | "tasks" | "important_messages" | "alerts";
  value: number | null;
  availability: Availability | null;
  stale: boolean;
};
export type BriefPresentation = {
  date: string | null;
  timezone: string | null;
  projects: Project[];
  activeTaskProjectIds: string[];
  summary: DisplaySection<{ narrative: string | null }>;
  metrics: MetricView[];
  timeline: DisplaySection<BriefItem[]>;
  tasks: DisplaySection<DisplayTaskData>;
  attention: DisplaySection<BriefItem[]>;
  messages: DisplaySection<BriefItem[]>;
  changes: DisplaySection<BriefItem[]>;
};

const taskStatuses = ["backlog", "todo", "in_progress", "done", "canceled", "unknown"] as const;
const eventStatuses = ["confirmed", "tentative", "canceled", "unknown"] as const;
const emailCategories = ["action_required", "worth_reading", "unrecognized", "ignore"] as const;


function isObjectRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function object(value: unknown, path: string): Record<string, unknown> {
  if (!isObjectRecord(value)) throw new Error(`${path} must be an object`);
  return value;
}

function isOneOf<T extends string>(value: unknown, choices: readonly T[]): value is T {
  return typeof value === "string" && choices.some((choice) => choice === value);
}

function oneOf<T extends string>(value: unknown, choices: readonly T[], path: string): T {
  if (!isOneOf(value, choices)) throw new Error(`${path} is invalid`);
  return value;
}

function text(value: unknown, path: string): string {
  if (typeof value !== "string" || !value.trim()) throw new Error(`${path} must be text`);
  return value;
}

function nullableText(value: unknown, path: string): string | null {
  return value === null ? null : text(value, path);
}

function nullableString(value: unknown, path: string): string | null {
  if (value !== null && typeof value !== "string") {
    throw new Error(`${path} must be text or null`);
  }
  return value;
}

function stableId(value: unknown, path: string): string {
  const result = text(value, path);
  if (!/^[\da-f]{8}-[\da-f]{4}-5[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/i.test(result)) {
    throw new Error(`${path} must be a stable UUID`);
  }
  return result;
}

function boolean(value: unknown, path: string): boolean {
  if (typeof value !== "boolean") throw new Error(`${path} must be boolean`);
  return value;
}

function dateOnly(value: unknown, path: string): string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    throw new Error(`${path} must be YYYY-MM-DD`);
  }
  const parsed = new Date(`${value}T00:00:00.000Z`);
  if (!Number.isFinite(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== value) {
    throw new Error(`${path} is not a valid date`);
  }
  return value;
}

function nullableDate(value: unknown, path: string): string | null {
  return value === null ? null : dateOnly(value, path);
}

function instant(value: unknown, path: string): string {
  if (
    typeof value !== "string" ||
    !/(Z|[+-]\d{2}:\d{2})$/i.test(value) ||
    !Number.isFinite(Date.parse(value))
  ) {
    throw new Error(`${path} must be a valid timezone-aware instant`);
  }
  return value;
}

function nullableInstant(value: unknown, path: string): string | null {
  return value === null ? null : instant(value, path);
}

function stringArray<T>(value: unknown, parser: (item: unknown, path: string) => T, path: string): T[] {
  if (!Array.isArray(value)) throw new Error(`${path} must be an array`);
  return value.map((item, index) => parser(item, `${path}[${index}]`));
}

function parseTemporal(value: unknown, path: string): TemporalValue {
  const row = object(value, path);
  const kind = oneOf(row.kind, ["date", "instant"] as const, `${path}.kind`);
  return kind === "date"
    ? { kind, value: dateOnly(row.value, `${path}.value`) }
    : { kind, value: instant(row.value, `${path}.value`) };
}

function parseCoverage(value: unknown, path: string): CoverageWindow | null {
  if (value === null) return null;
  const row = object(value, path);
  const start = parseTemporal(row.start, `${path}.start`);
  const end = parseTemporal(row.end, `${path}.end`);
  if (start.kind !== end.kind) throw new Error(`${path} endpoints must have matching kinds`);
  const startValue = start.kind === "date" ? start.value : Date.parse(start.value);
  const endValue = end.kind === "date" ? end.value : Date.parse(end.value);
  if (endValue <= startValue) throw new Error(`${path} must have positive duration`);
  return { start, end };
}

function parseSourceState(value: unknown, path: string): SourceState {
  const row = object(value, path);
  const phase = oneOf(row.phase, ["pending", "ready", "error", "disabled"] as const, `${path}.phase`);
  const lastSuccess = nullableInstant(row.last_success_at, `${path}.last_success_at`);
  const stale = boolean(row.stale, `${path}.stale`);
  if (phase === "ready" && lastSuccess === null) throw new Error(`${path}.last_success_at is required`);
  if (phase === "error" && lastSuccess !== null && !stale) throw new Error(`${path}.stale must be true`);
  const errorCode = nullableText(row.error_code, `${path}.error_code`);
  if (errorCode !== null && !/^[a-z][a-z0-9_-]{0,63}$/.test(errorCode)) {
    throw new Error(`${path}.error_code is invalid`);
  }
  return {
    connection_id: text(row.connection_id, `${path}.connection_id`),
    account_id: text(row.account_id, `${path}.account_id`),
    capability: oneOf(row.capability, ["tasks", "calendars", "emails"] as const, `${path}.capability`),
    scope: text(row.scope, `${path}.scope`),
    phase,
    last_attempt_at: nullableInstant(row.last_attempt_at, `${path}.last_attempt_at`),
    last_success_at: lastSuccess,
    covered_window: parseCoverage(row.covered_window, `${path}.covered_window`),
    stale,
    error_code: errorCode,
  };
}

function parseProject(value: unknown, path: string): Project {
  const row = object(value, path);
  const color = nullableString(row.display_color, `${path}.display_color`);
  return {
    id: text(row.id, `${path}.id`),
    name: text(row.name, `${path}.name`),
    display_color: color,
  };
}

function parseSourceRef(value: unknown, path: string): SourceRef {
  const row = object(value, path);
  return {
    account_id: text(row.account_id, `${path}.account_id`),
    resource_kind: oneOf(
      row.resource_kind,
      ["task", "calendar", "calendar_event", "email"] as const,
      `${path}.resource_kind`,
    ),
    namespace: text(row.namespace, `${path}.namespace`),
    external_id: text(row.external_id, `${path}.external_id`),
    source_url: nullableString(row.source_url, `${path}.source_url`),
  };
}

function parseSection<T>(
  value: unknown,
  parseData: (item: unknown, path: string) => T,
  path: string,
): Section<T> {
  const row = object(value, path);
  const reason = row.reason_code === null
    ? null
    : oneOf(row.reason_code, reasonCodes, `${path}.reason_code`);
  return {
    data: parseData(row.data, `${path}.data`),
    availability: oneOf(row.availability, availabilityValues, `${path}.availability`),
    stale: boolean(row.stale, `${path}.stale`),
    reason_code: reason,
  };
}

function parseMetric(value: unknown, path: string): Metric {
  const row = object(value, path);
  const count = row.value;
  if (count !== null && (typeof count !== "number" || !Number.isInteger(count) || count < 0)) {
    throw new Error(`${path}.value must be a non-negative integer or null`);
  }
  return {
    value: count,
    availability: oneOf(row.availability, availabilityValues, `${path}.availability`),
    stale: boolean(row.stale, `${path}.stale`),
  };
}

function parseTask(value: unknown, path: string): TaskItem {
  const row = object(value, path);
  return {
    id: stableId(row.id, `${path}.id`),
    source: parseSourceRef(row.source, `${path}.source`),
    title: text(row.title, `${path}.title`),
    status: oneOf(row.status, taskStatuses, `${path}.status`),
    source_status: nullableText(row.source_status, `${path}.source_status`),
    blocked: boolean(row.blocked, `${path}.blocked`),
    priority: row.priority === null
      ? null
      : oneOf(row.priority, ["low", "normal", "high"] as const, `${path}.priority`),
    deadline: row.deadline === null ? null : parseTemporal(row.deadline, `${path}.deadline`),
    planned_for: nullableDate(row.planned_for, `${path}.planned_for`),
    opportunity_for: nullableDate(row.opportunity_for, `${path}.opportunity_for`),
    project_id: nullableText(row.project_id, `${path}.project_id`),
  };
}

export function parseTaskDetailResponse(value: unknown): TaskDetailResponse {
  const row = object(value, "task detail");
  const taskRow = object(row.task, "task detail.task");
  const task = parseTask(taskRow, "task detail.task");
  return {
    task: {
      ...task,
      source_priority: nullableText(taskRow.source_priority, "task detail.task.source_priority"),
      tags: stringArray(taskRow.tags, text, "task detail.task.tags"),
      source_created_at: nullableInstant(
        taskRow.source_created_at,
        "task detail.task.source_created_at",
      ),
      source_updated_at: nullableInstant(
        taskRow.source_updated_at,
        "task detail.task.source_updated_at",
      ),
      source_collection_ref: nullableString(
        taskRow.source_collection_ref,
        "task detail.task.source_collection_ref",
      ),
      source_location: nullableString(taskRow.source_location, "task detail.task.source_location"),
    },
    description: nullableString(row.description, "task detail.description"),
    project: row.project === null ? null : parseProject(row.project, "task detail.project"),
    source_state: row.source_state === null
      ? null
      : parseSourceState(row.source_state, "task detail.source_state"),
    stale: boolean(row.stale, "task detail.stale"),
  };
}

function parseTimeline(value: unknown, path: string): TimelineItem {
  const row = object(value, path);
  const spanRow = object(row.span, `${path}.span`);
  let span: EventSpan;
  if (spanRow.kind === "timed") {
    const start = instant(spanRow.start_at, `${path}.span.start_at`);
    const end = instant(spanRow.end_at, `${path}.span.end_at`);
    if (Date.parse(end) <= Date.parse(start)) throw new Error(`${path}.span must have positive duration`);
    const sourceTimezone = nullableText(spanRow.source_timezone, `${path}.span.source_timezone`);
    if (sourceTimezone !== null) new Intl.DateTimeFormat("en", { timeZone: sourceTimezone });
    span = { kind: "timed", start_at: start, end_at: end, source_timezone: sourceTimezone };
  } else if (spanRow.kind === "all_day") {
    const start = dateOnly(spanRow.start_date, `${path}.span.start_date`);
    const end = dateOnly(spanRow.end_date_exclusive, `${path}.span.end_date_exclusive`);
    if (end <= start) throw new Error(`${path}.span must have positive duration`);
    span = { kind: "all_day", start_date: start, end_date_exclusive: end };
  } else {
    throw new Error(`${path}.span.kind is invalid`);
  }
  return {
    id: stableId(row.id, `${path}.id`),
    source: parseSourceRef(row.source, `${path}.source`),
    calendar_id: text(row.calendar_id, `${path}.calendar_id`),
    calendar_name: nullableString(row.calendar_name, `${path}.calendar_name`),
    title: nullableString(row.title, `${path}.title`),
    span,
    status: oneOf(row.status, eventStatuses, `${path}.status`),
    busy: row.busy === null ? null : boolean(row.busy, `${path}.busy`),
  };
}

function parseEmail(value: unknown, path: string): EmailItem {
  const row = object(value, path);
  let sender: EmailItem["sender"] = null;
  if (row.sender !== null) {
    const senderRow = object(row.sender, `${path}.sender`);
    sender = {
      address: text(senderRow.address, `${path}.sender.address`),
      display_name: nullableString(senderRow.display_name, `${path}.sender.display_name`),
    };
  }
  return {
    id: stableId(row.id, `${path}.id`),
    source: parseSourceRef(row.source, `${path}.source`),
    subject: nullableString(row.subject, `${path}.subject`),
    sender,
    received_at: nullableInstant(row.received_at, `${path}.received_at`),
    preview: nullableString(row.preview, `${path}.preview`),
    assessment: row.assessment === null
      ? null
      : oneOf(row.assessment, emailCategories, `${path}.assessment`),
  };
}

function parseChange(value: unknown, path: string): ChangeItem {
  const row = object(value, path);
  return {
    id: text(row.id, `${path}.id`),
    description: text(row.description, `${path}.description`),
    observed_at: nullableInstant(row.observed_at, `${path}.observed_at`),
  };
}

function parseTaskGroups(value: unknown, path: string): DailyBriefResponse["tasks"]["data"] {
  const row = object(value, path);
  return {
    today: stringArray(row.today, parseTask, `${path}.today`),
    optional: stringArray(row.optional, parseTask, `${path}.optional`),
    future: stringArray(row.future, parseTask, `${path}.future`),
    pending_rules: stringArray(row.pending_rules, parseTask, `${path}.pending_rules`),
  };
}

export function parseDailyBrief(value: unknown): DailyBriefResponse {
  const row = object(value, "response");
  const timezone = nullableText(row.timezone, "response.timezone");
  if (timezone !== null) new Intl.DateTimeFormat("en", { timeZone: timezone });
  const projects = stringArray(row.projects, parseProject, "response.projects");
  const projectIds = new Set(projects.map((project) => project.id));
  if (projectIds.size !== projects.length) throw new Error("response.projects contains duplicate IDs");
  const activeTaskProjectIds = stringArray(
    row.active_task_project_ids,
    text,
    "response.active_task_project_ids",
  );
  const activeTaskProjectIdSet = new Set(activeTaskProjectIds);
  if (activeTaskProjectIdSet.size !== activeTaskProjectIds.length) {
    throw new Error("response.active_task_project_ids contains duplicate IDs");
  }
  for (const projectId of activeTaskProjectIds) {
    if (!projectIds.has(projectId)) {
      throw new Error(`response.active_task_project_ids references an unknown project`);
    }
  }

  const summary = parseSection(row.summary, (data, path) => {
    const item = object(data, path);
    return {
      narrative: nullableString(item.narrative, `${path}.narrative`),
      generated_at: nullableInstant(item.generated_at, `${path}.generated_at`),
    };
  }, "response.summary");
  const metricsRow = object(row.metrics, "response.metrics");
  const timeline = parseSection(
    row.timeline,
    (items, path) => stringArray(items, parseTimeline, path),
    "response.timeline",
  );
  const tasks = parseSection(row.tasks, parseTaskGroups, "response.tasks");
  const attention = parseSection(
    row.attention,
    (items, path) => stringArray(items, (item, itemPath) => {
      const finding = object(item, itemPath);
      return {
        id: text(finding.id, `${itemPath}.id`),
        title: text(finding.title, `${itemPath}.title`),
        detail: nullableString(finding.detail, `${itemPath}.detail`),
        related_item_ids: stringArray(finding.related_item_ids, text, `${itemPath}.related_item_ids`),
      };
    }, path),
    "response.attention",
  );
  const messages = parseSection(
    row.messages,
    (items, path) => stringArray(items, parseEmail, path),
    "response.messages",
  );
  const changes = parseSection(row.changes, (data, path) => {
    const item = object(data, path);
    return {
      baseline_id: nullableText(item.baseline_id, `${path}.baseline_id`),
      baseline_at: nullableInstant(item.baseline_at, `${path}.baseline_at`),
      entries: stringArray(item.entries, parseChange, `${path}.entries`),
    };
  }, "response.changes");

  for (const task of [
    ...tasks.data.today,
    ...tasks.data.optional,
    ...tasks.data.future,
    ...tasks.data.pending_rules,
  ]) {
    if (task.project_id !== null && !projectIds.has(task.project_id)) {
      throw new Error(`task ${task.id} references an unknown project`);
    }
  }

  return {
    date: nullableDate(row.date, "response.date"),
    timezone,
    assembled_at: instant(row.assembled_at, "response.assembled_at"),
    sources: stringArray(row.sources, parseSourceState, "response.sources"),
    projects,
    active_task_project_ids: activeTaskProjectIds,
    summary,
    metrics: {
      meetings: parseMetric(metricsRow.meetings, "response.metrics.meetings"),
      tasks: parseMetric(metricsRow.tasks, "response.metrics.tasks"),
      important_messages: parseMetric(metricsRow.important_messages, "response.metrics.important_messages"),
      alerts: parseMetric(metricsRow.alerts, "response.metrics.alerts"),
    },
    timeline,
    tasks,
    attention,
    messages,
    changes,
  };
}

function formattedDate(value: string): string {
  return new Intl.DateTimeFormat("pl-PL", { dateStyle: "medium", timeZone: "UTC" }).format(
    new Date(`${value}T00:00:00.000Z`),
  );
}

function previousCalendarDate(value: string): string {
  const date = new Date(`${value}T00:00:00.000Z`);
  date.setUTCDate(date.getUTCDate() - 1);
  return date.toISOString().slice(0, 10);
}

function formattedInstant(value: string, timezone: string | null): string {
  if (!timezone) return value;
  return new Intl.DateTimeFormat("pl-PL", {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: timezone,
  }).format(new Date(value));
}

function displayTaskStatus(status: TaskStatus): string {
  return copy.taskStatus[status];
}

function sourceLabel(source: SourceRef): string {
  return source.namespace;
}

function displayText(value: string | null, fallback: string): string {
  return value?.trim() ? value : fallback;
}

function temporalBadge(
  value: TemporalValue,
  timezone: string | null,
  kind: Extract<Badge["kind"], "deadline" | "planned" | "opportunity">,
): Badge {
  const label = value.kind === "date"
    ? formattedDate(value.value)
    : formattedInstant(value.value, timezone);
  return { kind, label: `${copy.badgePrefix[kind]}: ${label}` };
}

function taskPresentation(task: TaskItem, timezone: string | null): DisplayTask {
  const badges: Badge[] = [];
  if (task.deadline) badges.push(temporalBadge(task.deadline, timezone, "deadline"));
  if (task.planned_for) {
    badges.push({ kind: "planned", label: `${copy.badgePrefix.planned}: ${formattedDate(task.planned_for)}` });
  }
  if (task.opportunity_for) {
    badges.push({ kind: "opportunity", label: `${copy.badgePrefix.opportunity}: ${formattedDate(task.opportunity_for)}` });
  }
  if (task.blocked) badges.push({ kind: "blocked", label: copy.badgePrefix.blocked });
  return {
    id: task.id,
    title: task.title,
    status: displayTaskStatus(task.status),
    blocked: task.blocked,
    priority: task.priority,
    projectId: task.project_id,
    sourceLabel: sourceLabel(task.source),
    badges,
  };
}

function itemTime(item: TimelineItem, timezone: string | null): string | undefined {
  if (item.span.kind === "all_day") {
    const endDate = previousCalendarDate(item.span.end_date_exclusive);
    const start = formattedDate(item.span.start_date);
    const range = item.span.start_date === endDate ? start : `${start}–${formattedDate(endDate)}`;
    return `${copy.timeline.allDay}: ${range}`;
  }
  return `${formattedInstant(item.span.start_at, timezone)}–${formattedInstant(item.span.end_at, timezone)}`;
}

export function toBriefPresentation(brief: DailyBriefResponse): BriefPresentation {
  const calendarItems = brief.timeline.data.map((item) => ({
    id: item.id,
    title: displayText(item.title, copy.itemFallback.eventTitle),
    detail: item.calendar_name ?? "",
    time: itemTime(item, brief.timezone),
    label: copy.eventStatus[item.status],
    sourceLabel: sourceLabel(item.source),
    badges: [],
  }));
  const taskGroups: DisplayTaskData = {
    today: brief.tasks.data.today.map((task) => taskPresentation(task, brief.timezone)),
    optional: brief.tasks.data.optional.map((task) => taskPresentation(task, brief.timezone)),
    future: brief.tasks.data.future.map((task) => taskPresentation(task, brief.timezone)),
    pendingRules: brief.tasks.data.pending_rules.map((task) => taskPresentation(task, brief.timezone)),
  };
  const messageItems = brief.messages.data.map((item) => {
    const badge: Badge = item.assessment === null
      ? { kind: "unclassified", label: copy.emailAssessment.unclassified }
      : {
          kind: item.assessment === "unrecognized" ? "unclassified" : item.assessment,
          label: copy.emailAssessment[item.assessment],
        };
    const sender = displayText(item.sender?.display_name ?? null, item.sender?.address ?? "");
    return {
      id: item.id,
      title: displayText(item.subject, copy.itemFallback.emailSubject),
      detail: displayText(item.preview, sender),
      time: item.received_at ? formattedInstant(item.received_at, brief.timezone) : undefined,
      sourceLabel: sourceLabel(item.source),
      badges: [badge],
    };
  });
  return {
    date: brief.date,
    timezone: brief.timezone,
    projects: brief.projects,
    activeTaskProjectIds: brief.active_task_project_ids,
    summary: {
      data: { narrative: brief.summary.data.narrative },
      availability: brief.summary.availability,
      stale: brief.summary.stale,
      reasonCode: brief.summary.reason_code,
    },
    metrics: [
      { id: "meetings", ...brief.metrics.meetings },
      { id: "tasks", ...brief.metrics.tasks },
      { id: "important_messages", ...brief.metrics.important_messages },
      { id: "alerts", ...brief.metrics.alerts },
    ],
    timeline: {
      data: calendarItems,
      availability: brief.timeline.availability,
      stale: brief.timeline.stale,
      reasonCode: brief.timeline.reason_code,
    },
    tasks: {
      data: taskGroups,
      availability: brief.tasks.availability,
      stale: brief.tasks.stale,
      reasonCode: brief.tasks.reason_code,
    },
    attention: {
      data: brief.attention.data.map((item) => ({
        id: item.id,
        title: item.title,
        detail: item.detail ?? "",
        badges: [],
      })),
      availability: brief.attention.availability,
      stale: brief.attention.stale,
      reasonCode: brief.attention.reason_code,
    },
    messages: {
      data: messageItems,
      availability: brief.messages.availability,
      stale: brief.messages.stale,
      reasonCode: brief.messages.reason_code,
    },
    changes: {
      data: brief.changes.data.entries.map((item) => ({
        id: item.id,
        title: item.description,
        detail: "",
        time: item.observed_at ? formattedInstant(item.observed_at, brief.timezone) : undefined,
        badges: [],
      })),
      availability: brief.changes.availability,
      stale: brief.changes.stale,
      reasonCode: brief.changes.reason_code,
    },
  };
}

export function emptyBriefPresentation(): BriefPresentation {
  const unavailable = <T,>(data: T): DisplaySection<T> => ({
    data,
    availability: null,
    stale: false,
    reasonCode: null,
  });
  return {
    date: null,
    timezone: null,
    projects: [],
    activeTaskProjectIds: [],
    summary: unavailable({ narrative: null }),
    metrics: [
      { id: "meetings", value: null, availability: null, stale: false },
      { id: "tasks", value: null, availability: null, stale: false },
      { id: "important_messages", value: null, availability: null, stale: false },
      { id: "alerts", value: null, availability: null, stale: false },
    ],
    timeline: unavailable([]),
    tasks: unavailable({ today: [], optional: [], future: [], pendingRules: [] }),
    attention: unavailable([]),
    messages: unavailable([]),
    changes: unavailable([]),
  };
}
