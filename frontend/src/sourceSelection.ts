export type SourceSelection = { mode: "all" } | { mode: "subset"; ids: string[] };

export function readSourceSelection(value: unknown, legacy: unknown): SourceSelection {
  if (value && typeof value === "object") {
    const selection = value as { mode?: unknown; ids?: unknown };
    if (selection.mode === "all") return { mode: "all" };
    if (selection.mode === "subset" && Array.isArray(selection.ids) && selection.ids.every((id) => typeof id === "string")) return { mode: "subset", ids: [...new Set(selection.ids)] };
  }
  return typeof legacy === "string" && legacy !== "all" ? { mode: "subset", ids: [legacy] } : { mode: "all" };
}
export function sourceSelected(selection: SourceSelection, id: string): boolean {
  return selection.mode === "all" || selection.ids.includes(id);
}
export function toggleSource(selection: SourceSelection, id: string, availableIds: string[], checked: boolean): SourceSelection {
  const ids = selection.mode === "all" ? availableIds : selection.ids;
  return { mode: "subset", ids: checked ? [...new Set([...ids, id])] : ids.filter((item) => item !== id) };
}
