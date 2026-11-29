import test from "node:test";
import assert from "node:assert/strict";
import { readSourceSelection, sourceSelected, toggleSource } from "./sourceSelection.ts";

test("migrates old choices without broadening missing sources", () => {
  assert.deepEqual(readSourceSelection(undefined, "all"), { mode: "all" });
  const selection = readSourceSelection(undefined, "missing");
  assert.equal(sourceSelected(selection, "new"), false);
  assert.equal(sourceSelected(selection, "missing"), true);
  assert.deepEqual(readSourceSelection(JSON.parse(JSON.stringify(selection))), selection);
});
test("all follows new sources, subset and empty do not", () => {
  const all = { mode: "all" };
  assert.equal(sourceSelected(all, "new"), true);
  let subset = toggleSource(all, "third", ["first", "second", "third"], false);
  assert.equal(sourceSelected(subset, "first"), true);
  assert.equal(sourceSelected(subset, "second"), true);
  assert.equal(sourceSelected(subset, "third"), false);
  assert.equal(sourceSelected(subset, "new"), false);
  subset = toggleSource(subset, "first", [], false);
  subset = toggleSource(subset, "second", [], false);
  assert.deepEqual(subset, { mode: "subset", ids: [] });
  assert.equal(sourceSelected(subset, "new"), false);
});
