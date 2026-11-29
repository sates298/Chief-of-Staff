import test from "node:test";
import assert from "node:assert/strict";
import { matchesScope, matchesTask, readFilters, toggleFilterOption } from "./taskFilters.ts";
const subset = (...ids) => ({ mode: "subset", ids });
const task = (overrides = {}) => ({ status: "in_progress", project_id: "p1", source_id: "s1", deadline: null, planned_for: null, work_window: null, ...overrides });

test("migrates single filters, source subsets, and custom bounds", () => {
  const filters = readFilters({ date: "custom", status: "todo", project: "missing", sources: subset("s1", "s2"), from: "2026-01-01", to: "2026-01-31" });
  assert.deepEqual(filters, { dates: subset("custom"), statuses: subset("todo"), projects: subset("missing"), sources: subset("s1", "s2"), from: "2026-01-01", to: "2026-01-31" });
  assert.deepEqual(readFilters(JSON.parse(JSON.stringify(filters))), filters);
  assert.equal(matchesScope(task(), filters), false);
  assert.equal(matchesScope(task({ project_id: "missing", source_id: "s2" }), filters), true);
  assert.deepEqual(readFilters({ date: "all", status: "all", project: "all", source: "all" }).dates, { mode: "all" });
});

test("OR within dimensions and AND across dimensions, including empty and missing", () => {
  const f = { ...readFilters({}), dates: subset("undated", "overdue"), statuses: subset("todo", "in_progress"), projects: subset("p1", "none"), sources: subset("s1", "s2") };
  assert.equal(matchesTask(task(), f, "UTC", "2026-06-01"), true);
  assert.equal(matchesTask(task({ status: "todo", project_id: null, source_id: "s2", deadline: { kind: "date", value: "2026-05-01" } }), f, "UTC", "2026-06-01"), true);
  assert.equal(matchesTask(task({ source_id: "s3" }), f, "UTC", "2026-06-01"), false);
  assert.equal(matchesTask(task({ status: "backlog" }), f, "UTC", "2026-06-01"), false);
  assert.equal(matchesTask(task(), { ...f, projects: subset("missing") }, "UTC", "2026-06-01"), false);
  assert.equal(matchesTask(task(), { ...f, statuses: subset() }, "UTC", "2026-06-01"), false);
  assert.equal(matchesTask(task(), { ...f, dates: subset() }, "UTC", "2026-06-01"), false);
});

test("custom range ORs with presets, respects work windows and timezone availability", () => {
  const f = { ...readFilters({}), dates: subset("undated", "custom"), from: "2026-06-10", to: "2026-06-15" };
  assert.equal(matchesTask(task(), f, "UTC", "2026-06-01"), true);
  assert.equal(matchesTask(task({ work_window: { start_date: "2026-06-01", end_date: "2026-06-10" } }), f, "UTC", "2026-06-01"), true);
  assert.equal(matchesTask(task({ planned_for: "2026-07-01" }), f, "UTC", "2026-06-01"), false);
  assert.equal(matchesTask(task(), f, null, null), false);
  assert.equal(matchesTask(task({ planned_for: "2026-07-01" }), { ...f, dates: { mode: "all" } }, null, null), true);
});

test("custom selected from all starts a custom-only filter; subsets retain OR", () => {
  const presets = ["dated", "undated", "overdue", "upcoming"];
  assert.deepEqual(toggleFilterOption({ mode: "all" }, "custom", presets, true, true), subset("custom"));
  assert.deepEqual(toggleFilterOption(subset("overdue"), "custom", presets, true, true), subset("overdue", "custom"));
  assert.deepEqual(toggleFilterOption({ mode: "all" }, "overdue", presets, false, true), subset("dated", "undated", "upcoming"));
});
