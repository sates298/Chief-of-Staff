import { readSourceSelection, sourceSelected, toggleSource, type SourceSelection } from "./sourceSelection.ts";

export type Filters = { dates: SourceSelection; statuses: SourceSelection; projects: SourceSelection; sources: SourceSelection; from: string; to: string };
export type FilterTask = { status: string; project_id: string | null; source_id: string; deadline: { kind: "date" | "instant" | "floating"; value: string } | null; planned_for: string | null; work_window?: { start_date: string; end_date: string } | null };
export function readFilters(value: unknown): Filters {
  const saved = value && typeof value === "object" ? value as Record<string, unknown> : {};
  return {
    dates: readSourceSelection(saved.dates, saved.date), statuses: readSourceSelection(saved.statuses, saved.status),
    projects: readSourceSelection(saved.projects, saved.project), sources: readSourceSelection(saved.sources, saved.source),
    from: typeof saved.from === "string" ? saved.from : "", to: typeof saved.to === "string" ? saved.to : "",
  };
}
export function matchesScope(task: FilterTask, filters: Filters): boolean {
  return sourceSelected(filters.projects, task.project_id ?? "none") && sourceSelected(filters.sources, task.source_id);
}
export function matchesTask(task: FilterTask, filters: Filters, timezone: string | null | undefined, today: string | null): boolean {
  if (!matchesScope(task, filters) || !sourceSelected(filters.statuses, task.status)) return false;
  if (filters.dates.mode === "all") return true;
  if (!timezone || !today) return false;
  const dates = taskDates(task, timezone), deadline = dates.deadline;
  const values = [deadline, dates.planned].filter((value): value is string => value !== null);
  const window = task.work_window;
  return filters.dates.ids.some((date) => {
    switch (date) {
      case "dated": return values.length > 0 || !!window;
      case "undated": return values.length === 0 && !window;
      case "overdue": return isOverdue(task.status, deadline, today);
      case "upcoming": return values.some((value) => value > today) || !!window && window.end_date > today;
      case "custom": return values.some((value) => (!filters.from || value >= filters.from) && (!filters.to || value <= filters.to)) || !!window && (!filters.to || window.start_date <= filters.to) && (!filters.from || window.end_date >= filters.from);
      default: return false;
    }
  });
}
export function localDay(value: string, timezone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: timezone, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date(value));
  const part = (type: string) => parts.find((item) => item.type === type)?.value;
  return `${part("year")}-${part("month")}-${part("day")}`;
}

export function taskDates(task: FilterTask, timezone: string): { deadline: string | null; planned: string | null } {
  const deadline = task.deadline;
  return { deadline: deadline ? deadline.kind === "instant" ? localDay(deadline.value, timezone) : deadline.value.slice(0, 10) : null, planned: task.planned_for };
}
export function toggleFilterOption(selection: SourceSelection, id: string, availableIds: string[], checked: boolean, customDate: boolean): SourceSelection {
  if (customDate && id === "custom" && checked && selection.mode === "all") return { mode: "subset", ids: ["custom"] };
  return toggleSource(selection, id, availableIds, checked);
}

export function isOverdue(status: string, deadline: string | null, today: string): boolean {
  return deadline !== null && deadline < today && ["backlog", "todo", "in_progress"].includes(status);
}
export function timelineRowVisible(task: FilterTask, timezone: string, today: string, visibleDays: string[], range: { start: string; end: string } | null): boolean {
  if (visibleDays.length === 0) return false;
  const dates = taskDates(task, timezone);
  return visibleDays.some((day) => day === dates.deadline || day === dates.planned)
    || !!range && range.start <= visibleDays[visibleDays.length - 1] && range.end >= visibleDays[0]
    || visibleDays.includes(today) && isOverdue(task.status, dates.deadline, today);
}
