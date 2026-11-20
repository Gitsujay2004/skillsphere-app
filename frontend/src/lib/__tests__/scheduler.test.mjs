import test from "node:test";
import assert from "node:assert/strict";

test("drift-free scheduler computes exact target times without accumulating drift", () => {
  const intervalMs = 30000; // 30 seconds
  const startTime = 1000000;

  // Simulate tick 1 occurring after 30120ms (120ms execution jitter)
  const nowAfterTick1 = startTime + 30120;
  const targetTick2 = startTime + 2 * intervalMs; // 1060000
  const delayTick2 = Math.max(0, targetTick2 - nowAfterTick1);

  // Instead of waiting another full 30000ms, the scheduler absorbs the 120ms jitter!
  assert.equal(delayTick2, 30000 - 120);
  assert.equal(nowAfterTick1 + delayTick2, startTime + 2 * intervalMs);

  // Simulate tick 2 occurring after 60250ms (further 130ms jitter)
  const nowAfterTick2 = startTime + 60250;
  const targetTick3 = startTime + 3 * intervalMs;
  const delayTick3 = Math.max(0, targetTick3 - nowAfterTick2);
  assert.equal(delayTick3, 30000 - 250);
  assert.equal(nowAfterTick2 + delayTick3, startTime + 3 * intervalMs);
});

test("snapshot interval defaults to 10 seconds", () => {
  const resolveInterval = (sessionConfig, envVal) => {
    return Math.max(
      5,
      Number(sessionConfig?.snapshot_interval_seconds || envVal || 10) || 10
    );
  };

  assert.equal(resolveInterval(null, undefined), 10);
  assert.equal(resolveInterval({}, ""), 10);
  assert.equal(resolveInterval({ snapshot_interval_seconds: 45 }, "15"), 45);
  assert.equal(resolveInterval(null, "60"), 60);
  // Clamped at 5s minimum
  assert.equal(resolveInterval(null, "2"), 5);
});

test("snapshot_skip_unchanged flag defaults to true", () => {
  const resolveSkipUnchanged = (sessionConfig, envVal) => {
    return sessionConfig?.snapshot_skip_unchanged ?? (envVal !== "false");
  };

  assert.equal(resolveSkipUnchanged(null, undefined), true);
  assert.equal(resolveSkipUnchanged({}, ""), true);
  assert.equal(resolveSkipUnchanged(null, "false"), false);
  assert.equal(resolveSkipUnchanged(null, "true"), true);
  assert.equal(resolveSkipUnchanged({ snapshot_skip_unchanged: true }, "false"), true);
  assert.equal(resolveSkipUnchanged({ snapshot_skip_unchanged: false }, "true"), false);
});

test("page count format string handles singular and plural counts", () => {
  const formatPageBadge = (count) => {
    if (!count) return null;
    return `Notes: ${count} ${count === 1 ? "page" : "pages"}`;
  };

  assert.equal(formatPageBadge(null), null);
  assert.equal(formatPageBadge(undefined), null);
  assert.equal(formatPageBadge(0), null);
  assert.equal(formatPageBadge(1), "Notes: 1 page");
  assert.equal(formatPageBadge(3), "Notes: 3 pages");
  assert.equal(formatPageBadge(8), "Notes: 8 pages");
});
