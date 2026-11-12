// Run with: node --experimental-strip-types --test frontend/src/project-colors.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { allocateProjectColorSlots, projectHueForSlot } from "./project-colors.ts";

test("keeps active project slots and reuses the lowest released slot", () => {
  const slots = allocateProjectColorSlots(
    ["atlas", "boreal", "new"],
    { atlas: 0, boreal: 2, removed: 1 },
  );
  assert.deepEqual(slots, { atlas: 0, boreal: 2, new: 1 });
});

test("project hue overflow stays unique beyond the initial palette", () => {
  const hues = Array.from({ length: 128 }, (_, slot) => projectHueForSlot(slot));
  assert.equal(new Set(hues).size, hues.length);
});
