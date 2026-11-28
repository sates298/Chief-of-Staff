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
  account_id: string | null;
  instance_id: string | null;
  resource_kind: "task" | "calendar" | "calendar_event" | "email";
  namespace: string;
  external_id: string;
  source_url: string | null;
};
type TemporalValue =
  | { kind: "date"; value: string }
  | { kind: "instant"; value: string };
type TaskTemporalValue = TemporalValue | { kind: "floating"; value: string };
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
type ParticipationResponse = "accepted" | "declined" | "tentative" | "needs_action";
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
  deadline: TaskTemporalValue | null;
  planned_for: string | null;
  opportunity_for: string | null;
  project_id: string | null;
};
export type IssueAssignee = {
  external_id: string;
  login: string | null;
  display_name: string | null;
};
export type IssueProvenance = {
  provider: "github" | "gitlab";
  instance_id: string;
  instance_web_root: string;
  repository_id: string;
  repository_external_id: string;
  repository_path: string;
  repository_web_path: string;
  issue_external_id: string;
  number: string;
  source_state: "open" | "closed";
  workflow_value: string | null;
  assignees: IssueAssignee[];
  assignees_known: boolean;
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
  source_states: SourceState[];
  stale: boolean;
  issue: IssueProvenance | null;
  reminders_list_name: string | null;
};
type TaskSectionData = {
  today: TaskItem[];
  optional: TaskItem[];
  future: TaskItem[];
  pending_rules: TaskItem[];
};
export type CalendarEventVariant = {
  id: string;
  calendar_id: string;
  calendar_name: string;
  title: string | null;
  span: EventSpan;
  status: EventStatus;
  busy: boolean | null;
  participation: ParticipationResponse | null;
  description: string | null;
  location: string | null;
  join_url: string | null;
  source_url: string | null;
  series_id: string | null;
  original_start: TemporalValue | null;
};
export type CalendarBlockLink = {
  group_id: string;
  title: string | null;
  calendar_names: string[];
  variants: CalendarEventVariant[];
  origin: "rule" | "manual";
  warnings: string[];
};
export type CalendarAgendaItem = {
  id: string;
  title: string | null;
  span: EventSpan | null;
  calendar_names: string[];
  variants: CalendarEventVariant[];
  category: "commitment" | "context" | "optional" | "excluded";
  participation: "accepted" | "provisional" | "declined" | "unknown";
  availability: boolean | null;
  relevance: "relevant" | "irrelevant" | null;
  linked_blocks: CalendarBlockLink[];
  warnings: string[];
  relationship_review: boolean;
  is_block: boolean;
};
export type CalendarConflict = {
  id: string;
  first_group_id: string;
  second_group_id: string;
  certainty: "confirmed" | "possible";
  reason: string;
};
type AgendaData = {
  main: CalendarAgendaItem[];
  context: CalendarAgendaItem[];
  optional: CalendarAgendaItem[];
  excluded: CalendarAgendaItem[];
  conflicts: CalendarConflict[];
  event_count: number;
  contextual_count: number;
  optional_count: number;
  excluded_count: number;
  count_uncertain: boolean;
  count_explanation: string | null;
};
export type CalendarRelationshipDecisionView = {
  left_id: string;
  right_id: string;
  kind: "equivalent" | "reserves" | "separate";
  scope: "occurrence" | "series";
  accepted: boolean;
};
export type CalendarEventDetail = {
  item: CalendarAgendaItem;
  source_variants: CalendarEventVariant[];
  relationship_candidates: CalendarAgendaItem[];
  relationship_decisions: CalendarRelationshipDecisionView[];
  source_states: SourceState[];
  series_available: boolean;
};

export type CalendarCatalogItem = {
  account_id: string;
  calendar_external_id: string;
  calendar_id: string;
  name: string;
  timezone: string | null;
  access_role: string | null;
  discovered_at: string;
  selected: boolean;
  participating: boolean;
};
export type CalendarAccount = {
  id: string;
  display_name: string;
  authorization_status: string;
  credential_status: string;
  capabilities: string[];
  last_error_code: string | null;
};
export type CalendarSettingsData = {
  csrf_token: string;
  source_gate_errors: string[];
  accounts: CalendarAccount[];
  catalogs: CalendarCatalogItem[];
  source_states: SourceState[];
  selections: { account_id: string; calendar_external_id: string; selected: boolean; participating: boolean }[];
  rules: { busy_rule_enabled: boolean; busy_markers: string[]; calendar_scope: string[] };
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
    events: Metric;
    context_events: Metric;
    optional_events: Metric;
    tasks: Metric;
    important_messages: Metric;
    alerts: Metric;
  };
  timeline: Section<AgendaData>;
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
export type CalendarAgendaDisplayItem = {
  id: string;
  title: string;
  time: string;
  timeStatus: "past" | "current" | "upcoming" | "all_day";
  calendarNames: string[];
  category: CalendarAgendaItem["category"];
  participation: CalendarAgendaItem["participation"];
  availability: boolean | null;
  linkedBlocks: {
    groupId: string;
    title: string;
    calendarNames: string[];
    time: string;
    origin: "rule" | "manual";
    warnings: string[];
  }[];
  warnings: string[];
  relationshipReview: boolean;
};
export type AgendaDisplay = {
  main: CalendarAgendaDisplayItem[];
  context: CalendarAgendaDisplayItem[];
  optional: CalendarAgendaDisplayItem[];
  excluded: CalendarAgendaDisplayItem[];
  conflicts: CalendarConflict[];
  eventCount: number;
  contextualCount: number;
  optionalCount: number;
  excludedCount: number;
  countUncertain: boolean;
  countExplanation: string | null;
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
  id: "events" | "context_events" | "optional_events" | "tasks" | "important_messages" | "alerts";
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
  timeline: DisplaySection<AgendaDisplay>;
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

function calendarDisplayName(value: string): string {
  if (value === "Unnamed calendar") return copy.calendarSettings.unnamedCalendar;
  if (value === "Unknown calendar") return copy.calendarSettings.unknownCalendar;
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

function calendarCountExplanation(value: unknown, path: string): string | null {
  if (value === null) return null;
  oneOf(value, ["calendar_relationships_uncertain"] as const, path);
  return copy.agenda.countUncertain;
}

function stableId(value: unknown, path: string): string {
  const result = text(value, path);
  if (!/^[\da-f]{8}-[\da-f]{4}-5[\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/i.test(result)) {
    throw new Error(`${path} must be a stable UUID`);
  }
  return result;
}

function accountId(value: unknown, path: string): string {
  const result = text(value, path);
  if (!/^[\da-f]{8}-[\da-f]{4}-[45][\da-f]{3}-[89ab][\da-f]{3}-[\da-f]{12}$/i.test(result)) {
    throw new Error(`${path} must be an account UUID`);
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

function parseTaskTemporal(value: unknown, path: string): TaskTemporalValue {
  const row = object(value, path);
  if (row.kind !== "floating") return parseTemporal(value, path);
  if (typeof row.value !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/.test(row.value) || Number.isNaN(Date.parse(`${row.value}Z`))) throw new Error(`${path}.value is invalid`);
  return { kind: "floating", value: row.value };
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
  const accountId = nullableText(row.account_id, `${path}.account_id`);
  const instanceId = nullableText(row.instance_id, `${path}.instance_id`);
  if ((accountId === null) === (instanceId === null)) {
    throw new Error(`${path} must have exactly one account or instance owner`);
  }
  return {
    account_id: accountId,
    instance_id: instanceId,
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
    deadline: row.deadline === null ? null : parseTaskTemporal(row.deadline, `${path}.deadline`),
    planned_for: nullableDate(row.planned_for, `${path}.planned_for`),
    opportunity_for: nullableDate(row.opportunity_for, `${path}.opportunity_for`),
    project_id: nullableText(row.project_id, `${path}.project_id`),
  };
}

function parseIssueAssignee(value: unknown, path: string): IssueAssignee {
  const row = object(value, path);
  return {
    external_id: text(row.external_id, `${path}.external_id`),
    login: nullableText(row.login, `${path}.login`),
    display_name: nullableText(row.display_name, `${path}.display_name`),
  };
}

function parseIssueProvenance(value: unknown, path: string): IssueProvenance {
  const row = object(value, path);
  const number = text(row.number, `${path}.number`);
  if (!/^[1-9]\d*$/.test(number)) throw new Error(`${path}.number is invalid`);
  const webRoot = text(row.instance_web_root, `${path}.instance_web_root`);
  const parsedRoot = new URL(webRoot);
  if (
    parsedRoot.protocol !== "https:"
    || parsedRoot.username !== ""
    || parsedRoot.password !== ""
    || parsedRoot.search !== ""
    || parsedRoot.hash !== ""
  ) throw new Error(`${path}.instance_web_root is invalid`);
  const assignees = stringArray(row.assignees, parseIssueAssignee, `${path}.assignees`);
  if (new Set(assignees.map((assignee) => assignee.external_id)).size !== assignees.length) {
    throw new Error(`${path}.assignees contains duplicate IDs`);
  }
  return {
    provider: oneOf(row.provider, ["github", "gitlab"] as const, `${path}.provider`),
    instance_id: text(row.instance_id, `${path}.instance_id`),
    instance_web_root: webRoot,
    repository_id: text(row.repository_id, `${path}.repository_id`),
    repository_external_id: text(row.repository_external_id, `${path}.repository_external_id`),
    repository_path: text(row.repository_path, `${path}.repository_path`),
    repository_web_path: text(row.repository_web_path, `${path}.repository_web_path`),
    issue_external_id: text(row.issue_external_id, `${path}.issue_external_id`),
    number,
    source_state: oneOf(row.source_state, ["open", "closed"] as const, `${path}.source_state`),
    workflow_value: nullableText(row.workflow_value, `${path}.workflow_value`),
    assignees,
    assignees_known: boolean(row.assignees_known, `${path}.assignees_known`),
  };
}

export function parseTaskDetailResponse(value: unknown): TaskDetailResponse {
  const row = object(value, "task detail");
  const taskRow = object(row.task, "task detail.task");
  const task = parseTask(taskRow, "task detail.task");
  const issue = row.issue === null
    ? null
    : parseIssueProvenance(row.issue, "task detail.issue");
  if (issue !== null) {
    if (
      task.source.account_id !== null
      || task.source.instance_id !== issue.instance_id
      || task.source.resource_kind !== "task"
      || task.source.namespace !== "issues"
      || task.source.external_id !== issue.issue_external_id
    ) throw new Error("task detail issue provenance does not match its source reference");
  } else if (task.source.account_id === null) {
    throw new Error("instance-owned task detail requires issue provenance");
  }
  const sourceStates = stringArray(
    row.source_states,
    parseSourceState,
    "task detail.source_states",
  );
  if (new Set(sourceStates.map((state) => state.connection_id)).size !== sourceStates.length) {
    throw new Error("task detail.source_states contains duplicate connections");
  }
  if (sourceStates.length === 0 || sourceStates.some((state) => state.capability !== "tasks")) {
    throw new Error("task detail.source_states must contain task coverage");
  }
  if (issue !== null && sourceStates.some((state) => state.scope !== issue.repository_id)) {
    throw new Error("task detail issue coverage does not match its repository");
  }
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
    source_states: sourceStates,
    stale: boolean(row.stale, "task detail.stale"),
    issue,
    reminders_list_name: nullableString(row.reminders_list_name, "task detail.reminders_list_name"),
  };
}

function parseEventSpan(value: unknown, path: string): EventSpan {
  const spanRow = object(value, path);
  if (spanRow.kind === "timed") {
    const start = instant(spanRow.start_at, `${path}.start_at`);
    const end = instant(spanRow.end_at, `${path}.end_at`);
    if (Date.parse(end) <= Date.parse(start)) throw new Error(`${path} must have positive duration`);
    const sourceTimezone = nullableText(spanRow.source_timezone, `${path}.source_timezone`);
    if (sourceTimezone !== null) new Intl.DateTimeFormat("en", { timeZone: sourceTimezone });
    return { kind: "timed", start_at: start, end_at: end, source_timezone: sourceTimezone };
  }
  if (spanRow.kind === "all_day") {
    const start = dateOnly(spanRow.start_date, `${path}.start_date`);
    const end = dateOnly(spanRow.end_date_exclusive, `${path}.end_date_exclusive`);
    if (end <= start) throw new Error(`${path} must have positive duration`);
    return { kind: "all_day", start_date: start, end_date_exclusive: end };
  }
  throw new Error(`${path}.kind is invalid`);
}

function safeHttpsUrl(value: unknown, path: string): string | null {
  const result = nullableString(value, path);
  if (result === null) return null;
  try {
    const parsed = new URL(result);
    if (parsed.protocol !== "https:" || !parsed.hostname || parsed.username || parsed.password) {
      throw new Error(`${path} must be a safe HTTPS URL`);
    }
  } catch {
    throw new Error(`${path} must be a safe HTTPS URL`);
  }
  return result;
}

function parseCalendarVariant(value: unknown, path: string): CalendarEventVariant {
  const row = object(value, path);
  const participationValue = row.participation === null
    ? null
    : oneOf(row.participation, ["accepted", "declined", "tentative", "needs_action"] as const, `${path}.participation`);
  return {
    id: stableId(row.id, `${path}.id`),
    calendar_id: text(row.calendar_id, `${path}.calendar_id`),
    calendar_name: calendarDisplayName(text(row.calendar_name, `${path}.calendar_name`)),
    title: nullableString(row.title, `${path}.title`),
    span: parseEventSpan(row.span, `${path}.span`),
    status: oneOf(row.status, eventStatuses, `${path}.status`),
    busy: row.busy === null ? null : boolean(row.busy, `${path}.busy`),
    participation: participationValue,
    description: nullableString(row.description, `${path}.description`),
    location: nullableString(row.location, `${path}.location`),
    join_url: safeHttpsUrl(row.join_url, `${path}.join_url`),
    source_url: safeHttpsUrl(row.source_url, `${path}.source_url`),
    series_id: nullableString(row.series_id, `${path}.series_id`),
    original_start: row.original_start === null ? null : parseTemporal(row.original_start, `${path}.original_start`),
  };
}

function parseCalendarBlock(value: unknown, path: string): CalendarBlockLink {
  const row = object(value, path);
  return {
    group_id: stableId(row.group_id, `${path}.group_id`),
    title: nullableString(row.title, `${path}.title`),
    calendar_names: stringArray(row.calendar_names, text, `${path}.calendar_names`).map(calendarDisplayName),
    variants: stringArray(row.variants, parseCalendarVariant, `${path}.variants`),
    origin: oneOf(row.origin, ["rule", "manual"] as const, `${path}.origin`),
    warnings: stringArray(row.warnings, text, `${path}.warnings`),
  };
}

function parseAgendaItem(value: unknown, path: string): CalendarAgendaItem {
  const row = object(value, path);
  return {
    id: stableId(row.id, `${path}.id`),
    title: nullableString(row.title, `${path}.title`),
    span: row.span === null ? null : parseEventSpan(row.span, `${path}.span`),
    calendar_names: stringArray(row.calendar_names, text, `${path}.calendar_names`).map(calendarDisplayName),
    variants: stringArray(row.variants, parseCalendarVariant, `${path}.variants`),
    category: oneOf(row.category, ["commitment", "context", "optional", "excluded"] as const, `${path}.category`),
    participation: oneOf(row.participation, ["accepted", "provisional", "declined", "unknown"] as const, `${path}.participation`),
    availability: row.availability === null ? null : boolean(row.availability, `${path}.availability`),
    relevance: row.relevance === null
      ? null
      : oneOf(row.relevance, ["relevant", "irrelevant"] as const, `${path}.relevance`),
    linked_blocks: stringArray(row.linked_blocks, parseCalendarBlock, `${path}.linked_blocks`),
    warnings: stringArray(row.warnings, text, `${path}.warnings`),
    relationship_review: boolean(row.relationship_review, `${path}.relationship_review`),
    is_block: boolean(row.is_block, `${path}.is_block`),
  };
}

function parseCalendarRelationshipDecision(value: unknown, path: string): CalendarRelationshipDecisionView {
  const row = object(value, path);
  return {
    left_id: text(row.left_id, `${path}.left_id`),
    right_id: text(row.right_id, `${path}.right_id`),
    kind: oneOf(row.kind, ["equivalent", "reserves", "separate"] as const, `${path}.kind`),
    scope: oneOf(row.scope, ["occurrence", "series"] as const, `${path}.scope`),
    accepted: boolean(row.accepted, `${path}.accepted`),
  };
}

function parseCalendarConflict(value: unknown, path: string): CalendarConflict {
  const row = object(value, path);
  return {
    id: stableId(row.id, `${path}.id`),
    first_group_id: stableId(row.first_group_id, `${path}.first_group_id`),
    second_group_id: stableId(row.second_group_id, `${path}.second_group_id`),
    certainty: oneOf(row.certainty, ["confirmed", "possible"] as const, `${path}.certainty`),
    reason: text(row.reason, `${path}.reason`),
  };
}

function parseAgenda(value: unknown, path: string): AgendaData {
  const row = object(value, path);
  const integer = (input: unknown, field: string) => {
    if (typeof input !== "number" || !Number.isInteger(input) || input < 0) {
      throw new Error(`${field} must be a non-negative integer`);
    }
    return input;
  };
  return {
    main: stringArray(row.main, parseAgendaItem, `${path}.main`),
    context: stringArray(row.context, parseAgendaItem, `${path}.context`),
    optional: stringArray(row.optional, parseAgendaItem, `${path}.optional`),
    excluded: stringArray(row.excluded, parseAgendaItem, `${path}.excluded`),
    conflicts: stringArray(row.conflicts, parseCalendarConflict, `${path}.conflicts`),
    event_count: integer(row.event_count, `${path}.event_count`),
    contextual_count: integer(row.contextual_count, `${path}.contextual_count`),
    optional_count: integer(row.optional_count, `${path}.optional_count`),
    excluded_count: integer(row.excluded_count, `${path}.excluded_count`),
    count_uncertain: boolean(row.count_uncertain, `${path}.count_uncertain`),
    count_explanation: calendarCountExplanation(row.count_explanation, `${path}.count_explanation`),
  };
}

export function parseCalendarEventDetail(value: unknown): CalendarEventDetail {
  const row = object(value, "calendar detail");
  return {
    item: parseAgendaItem(row.item, "calendar detail.item"),
    source_variants: stringArray(row.source_variants, parseCalendarVariant, "calendar detail.source_variants"),
    relationship_candidates: stringArray(row.relationship_candidates, parseAgendaItem, "calendar detail.relationship_candidates"),
    relationship_decisions: stringArray(row.relationship_decisions, parseCalendarRelationshipDecision, "calendar detail.relationship_decisions"),
    source_states: stringArray(row.source_states, parseSourceState, "calendar detail.source_states"),
    series_available: boolean(row.series_available, "calendar detail.series_available"),
  };
}

function parseCalendarCatalog(value: unknown, path: string): CalendarCatalogItem {
  const row = object(value, path);
  return {
    account_id: accountId(row.account_id, `${path}.account_id`),
    calendar_external_id: text(row.calendar_external_id, `${path}.calendar_external_id`),
    calendar_id: text(row.calendar_id, `${path}.calendar_id`),
    name: calendarDisplayName(text(row.name, `${path}.name`)),
    timezone: nullableString(row.timezone, `${path}.timezone`),
    access_role: nullableString(row.access_role, `${path}.access_role`),
    discovered_at: instant(row.discovered_at, `${path}.discovered_at`),
    selected: boolean(row.selected, `${path}.selected`),
    participating: boolean(row.participating, `${path}.participating`),
  };
}

export function parseCalendarSettings(value: unknown): CalendarSettingsData {
  const row = object(value, "calendar settings");
  const rules = object(row.rules, "calendar settings.rules");
  return {
    csrf_token: text(row.csrf_token, "calendar settings.csrf_token"),
    source_gate_errors: stringArray(row.source_gate_errors, text, "calendar settings.source_gate_errors"),
    accounts: stringArray(row.accounts, (value, path) => {
      const account = object(value, path);
      return {
        id: accountId(account.id, `${path}.id`),
        display_name: text(account.display_name, `${path}.display_name`),
        authorization_status: text(account.authorization_status, `${path}.authorization_status`),
        credential_status: text(account.credential_status, `${path}.credential_status`),
        capabilities: stringArray(account.capabilities, text, `${path}.capabilities`),
        last_error_code: nullableString(account.last_error_code, `${path}.last_error_code`),
      };
    }, "calendar settings.accounts"),
    catalogs: stringArray(row.catalogs, parseCalendarCatalog, "calendar settings.catalogs"),
    source_states: stringArray(row.source_states, parseSourceState, "calendar settings.source_states"),
    selections: stringArray(row.selections, (value, path) => {
      const selection = object(value, path);
      return {
        account_id: accountId(selection.account_id, `${path}.account_id`),
        calendar_external_id: text(selection.calendar_external_id, `${path}.calendar_external_id`),
        selected: boolean(selection.selected, `${path}.selected`),
        participating: boolean(selection.participating, `${path}.participating`),
      };
    }, "calendar settings.selections"),
    rules: {
      busy_rule_enabled: boolean(rules.busy_rule_enabled, "calendar settings.rules.busy_rule_enabled"),
      busy_markers: stringArray(rules.busy_markers, text, "calendar settings.rules.busy_markers"),
      calendar_scope: stringArray(rules.calendar_scope, text, "calendar settings.rules.calendar_scope"),
    },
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
  const timeline = parseSection(row.timeline, parseAgenda, "response.timeline");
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
      events: parseMetric(metricsRow.events, "response.metrics.events"),
      context_events: parseMetric(metricsRow.context_events, "response.metrics.context_events"),
      optional_events: parseMetric(metricsRow.optional_events, "response.metrics.optional_events"),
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
  value: TaskTemporalValue,
  timezone: string | null,
  kind: Extract<Badge["kind"], "deadline" | "planned" | "opportunity">,
): Badge {
  const label = value.kind === "date"
    ? formattedDate(value.value)
    : value.kind === "floating"
      ? `${formattedDate(value.value.slice(0, 10))}, ${value.value.slice(11, 16)}`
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

function spanTime(span: EventSpan, timezone: string | null): string {
  if (span.kind === "all_day") {
    const endDate = previousCalendarDate(span.end_date_exclusive);
    const start = formattedDate(span.start_date);
    const range = span.start_date === endDate ? start : `${start}–${formattedDate(endDate)}`;
    return `${copy.timeline.allDay}: ${range}`;
  }
  if (!timezone) return `${span.start_at}–${span.end_at}`;
  const start = new Date(span.start_at);
  const end = new Date(span.end_at);
  const sameDay = new Intl.DateTimeFormat("en-CA", {
    year: "numeric", month: "2-digit", day: "2-digit", timeZone: timezone,
  }).format(start) === new Intl.DateTimeFormat("en-CA", {
    year: "numeric", month: "2-digit", day: "2-digit", timeZone: timezone,
  }).format(end);
  const startTime = new Intl.DateTimeFormat("pl-PL", {
    timeStyle: "short", timeZone: timezone,
  }).format(start);
  const endTime = new Intl.DateTimeFormat("pl-PL", {
    timeStyle: "short", timeZone: timezone,
  }).format(end);
  return sameDay
    ? `${startTime}–${endTime}`
    : `${formattedInstant(span.start_at, timezone)}–${formattedInstant(span.end_at, timezone)}`;
}

function spanTimeStatus(span: EventSpan, timezone: string | null, now: Date): CalendarAgendaDisplayItem["timeStatus"] {
  if (span.kind === "all_day") {
    if (!timezone) return "all_day";
    const parts = new Intl.DateTimeFormat("en-CA", {
      year: "numeric", month: "2-digit", day: "2-digit", timeZone: timezone,
    }).formatToParts(now);
    const part = (kind: string) => parts.find((item) => item.type === kind)?.value ?? "";
    const today = `${part("year")}-${part("month")}-${part("day")}`;
    if (span.end_date_exclusive <= today) return "past";
    if (span.start_date > today) return "upcoming";
    return "all_day";
  }
  const start = Date.parse(span.start_at);
  const end = Date.parse(span.end_at);
  if (end <= now.getTime()) return "past";
  if (start > now.getTime()) return "upcoming";
  return "current";
}

function agendaTimeStatus(
  item: CalendarAgendaItem,
  timezone: string | null,
  now: Date,
): CalendarAgendaDisplayItem["timeStatus"] {
  const statuses = (item.span ? [item.span] : item.variants.map((variant) => variant.span))
    .map((span) => spanTimeStatus(span, timezone, now));
  if (statuses.includes("current")) return "current";
  if (statuses.includes("upcoming")) return "upcoming";
  if (statuses.includes("all_day")) return "all_day";
  return "past";
}

function agendaTime(
  span: EventSpan | null,
  variants: CalendarEventVariant[],
  timezone: string | null,
): string {
  if (span) return spanTime(span, timezone);
  const times = [...new Set(variants.map((variant) =>
    `${variant.calendar_name}: ${spanTime(variant.span, timezone)}`,
  ))];
  return `${copy.timeline.disagreementTime} ${times.join(" · ")}`;
}

function agendaItemPresentation(
  item: CalendarAgendaItem,
  timezone: string | null,
  now: Date,
): CalendarAgendaDisplayItem {
  return {
    id: item.id,
    title: displayText(item.title, copy.itemFallback.eventTitle),
    time: agendaTime(item.span, item.variants, timezone),
    timeStatus: agendaTimeStatus(item, timezone, now),
    calendarNames: item.calendar_names,
    category: item.category,
    participation: item.participation,
    availability: item.availability,
    linkedBlocks: item.linked_blocks.map((block) => ({
      groupId: block.group_id,
      title: displayText(block.title, copy.itemFallback.eventTitle),
      calendarNames: block.calendar_names,
      time: agendaTime(null, block.variants, timezone),
      origin: block.origin,
      warnings: block.warnings,
    })),
    warnings: item.warnings,
    relationshipReview: item.relationship_review,
  };
}

function agendaPresentation(data: AgendaData, timezone: string | null): AgendaDisplay {
  const now = new Date();
  return {
    main: data.main.map((item) => agendaItemPresentation(item, timezone, now)),
    context: data.context.map((item) => agendaItemPresentation(item, timezone, now)),
    optional: data.optional.map((item) => agendaItemPresentation(item, timezone, now)),
    excluded: data.excluded.map((item) => agendaItemPresentation(item, timezone, now)),
    conflicts: data.conflicts,
    eventCount: data.event_count,
    contextualCount: data.contextual_count,
    optionalCount: data.optional_count,
    excludedCount: data.excluded_count,
    countUncertain: data.count_uncertain,
    countExplanation: data.count_explanation,
  };
}

export function toBriefPresentation(brief: DailyBriefResponse): BriefPresentation {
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
      { id: "events", ...brief.metrics.events },
      { id: "context_events", ...brief.metrics.context_events },
      { id: "optional_events", ...brief.metrics.optional_events },
      { id: "tasks", ...brief.metrics.tasks },
      { id: "important_messages", ...brief.metrics.important_messages },
      { id: "alerts", ...brief.metrics.alerts },
    ],
    timeline: {
      data: agendaPresentation(brief.timeline.data, brief.timezone),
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
      { id: "events", value: null, availability: null, stale: false },
      { id: "context_events", value: null, availability: null, stale: false },
      { id: "optional_events", value: null, availability: null, stale: false },
      { id: "tasks", value: null, availability: null, stale: false },
      { id: "important_messages", value: null, availability: null, stale: false },
      { id: "alerts", value: null, availability: null, stale: false },
    ],
    timeline: unavailable({
      main: [],
      context: [],
      optional: [],
      excluded: [],
      conflicts: [],
      eventCount: 0,
      contextualCount: 0,
      optionalCount: 0,
      excludedCount: 0,
      countUncertain: false,
      countExplanation: null,
    }),
    tasks: unavailable({ today: [], optional: [], future: [], pendingRules: [] }),
    attention: unavailable([]),
    messages: unavailable([]),
    changes: unavailable([]),
  };
}
