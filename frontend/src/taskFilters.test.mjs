import test from "node:test";
import assert from "node:assert/strict";
import { isOverdue, matchesScope, matchesTask, readFilters, timelineRowVisible, toggleFilterOption } from "./taskFilters.ts";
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

test("overdue classification is shared with the date filter", () => {
  const f = { ...readFilters({}), dates: subset("overdue") };
  for (const status of ["backlog", "todo", "in_progress", "done", "canceled", "unknown"]) {
    const item = task({ status, deadline: { kind: "date", value: "2025-01-01" } });
    const expected = ["backlog", "todo", "in_progress"].includes(status);
    assert.equal(isOverdue(status, "2025-01-01", "2026-06-01"), expected);
    assert.equal(matchesTask(item, f, "UTC", "2026-06-01"), expected);
  }
  assert.equal(isOverdue("todo", "2026-06-01", "2026-06-01"), false);
  assert.equal(isOverdue("todo", null, "2026-06-01"), false);
});

test("timeline includes distant overdue tasks only when today is visible", () => {
  const old = task({ deadline: { kind: "date", value: "2024-01-01" } });
  const todayRange = ["2026-06-01", "2026-06-02"];
  assert.equal(timelineRowVisible(old, "UTC", "2026-06-01", todayRange, null), true);
  assert.equal(timelineRowVisible(old, "UTC", "2026-06-01", ["2026-06-08"], null), false);
  assert.equal(timelineRowVisible(old, "UTC", "2026-06-01", ["2024-01-01"], null), true);
  assert.equal(timelineRowVisible(task({ ...old, status: "done" }), "UTC", "2026-06-01", todayRange, null), false);
  assert.equal(timelineRowVisible(task({ planned_for: "2026-06-02" }), "UTC", "2026-06-01", todayRange, null), true);
  assert.equal(timelineRowVisible(task(), "UTC", "2026-06-01", todayRange, { start: "2026-05-31", end: "2026-06-01" }), true);
  assert.equal(timelineRowVisible(old, "UTC", "2026-06-01", [], null), false);
});

test("instant deadlines use app timezone while floating dates retain their date", () => {
  const instant = task({ deadline: { kind: "instant", value: "2026-05-31T23:30:00Z" } });
  const floating = task({ deadline: { kind: "floating", value: "2026-05-31T23:30:00" } });
  assert.equal(timelineRowVisible(instant, "Europe/Warsaw", "2026-06-01", ["2026-06-01"], null), true); // original deadline is today
  assert.equal(matchesTask(instant, { ...readFilters({}), dates: subset("overdue") }, "Europe/Warsaw", "2026-06-01"), false);
  assert.equal(matchesTask(floating, { ...readFilters({}), dates: subset("overdue") }, "Europe/Warsaw", "2026-06-01"), true);
});
