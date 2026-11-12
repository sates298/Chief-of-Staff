export type ProjectColorSlots = Record<string, number>;

const projectHues = [216, 36, 288, 180, 324, 72, 0, 144, 252, 108] as const;
const goldenAngle = 137.50776405003785;

export function allocateProjectColorSlots(
  activeProjectIds: readonly string[],
  savedSlots: unknown,
): ProjectColorSlots {
  const saved = typeof savedSlots === "object" && savedSlots !== null && !Array.isArray(savedSlots)
    ? savedSlots as Record<string, unknown>
    : {};
  const assigned = new Map<string, number>();
  const usedSlots = new Set<number>();

  for (const projectId of activeProjectIds) {
    const slot = saved[projectId];
    if (Number.isSafeInteger(slot) && (slot as number) >= 0 && !usedSlots.has(slot as number)) {
      assigned.set(projectId, slot as number);
      usedSlots.add(slot as number);
    }
  }
  for (const projectId of activeProjectIds) {
    if (assigned.has(projectId)) continue;
    let slot = 0;
    while (usedSlots.has(slot)) slot += 1;
    assigned.set(projectId, slot);
    usedSlots.add(slot);
  }
  return Object.fromEntries(assigned);
}

export function projectHueForSlot(slot: number): number {
  if (!Number.isSafeInteger(slot) || slot < 0) throw new RangeError("Project color slot must be a nonnegative integer");
  if (slot < projectHues.length) return projectHues[slot];
  const hue = ((slot - projectHues.length) * goldenAngle + 18) % 360;
  return projectHues.some((paletteHue) => Math.abs(paletteHue - hue) < 0.000001)
    ? (hue + 0.000001) % 360
    : hue;
}
