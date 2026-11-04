export type Project = "Atlas" | "Boreal" | "Osobiste";
export type TaskGroup = "today" | "optional" | "future";
export type TaskKind = "deadline" | "planned" | "suggestion" | "optional";
export type Task = {
  title: string;
  project: Project;
  status: string;
  source: string;
  kind: TaskKind;
  timing: string;
  reason?: string;
  group: TaskGroup;
};
export type BriefItem = {
  title: string;
  detail: string;
  project?: Project;
  label?: string;
  time?: string;
  kind?: TaskKind;
};
export type Brief = {
  summary: string;
  metrics: string[];
  tasks: Task[];
  timeline: BriefItem[];
  attention: BriefItem[];
  messages: BriefItem[];
  changes: BriefItem[];
};
