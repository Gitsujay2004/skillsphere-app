import test from "node:test";
import assert from "node:assert/strict";
import { subscribeToast, showToast, showError, showSuccess } from "../toast.js";

test("toast subscribe receives queued then live messages", () => {
  // queue before subscribe
  showToast("queued", { type: "info", duration: 0 });
  const seen = [];
  const unsub = subscribeToast((t) => {
    if (t && !t.__dismiss) seen.push(t.message);
  });
  assert.ok(seen.includes("queued"));
  showToast("live", { type: "success", duration: 0 });
  assert.equal(seen.filter((m) => m === "live").length, 1);
  unsub();
});

test("toast unsubscribe stops delivery", () => {
  const seen = [];
  const unsub = subscribeToast((t) => {
    if (t && !t.__dismiss) seen.push(t.message);
  });
  unsub();
  const before = seen.length;
  showToast("after-unsub", { duration: 0 });
  assert.equal(seen.length, before);
});

test("showError stringifies Error", () => {
  const seen = [];
  const unsub = subscribeToast((t) => {
    if (t && !t.__dismiss) seen.push({ m: t.message, type: t.type, duration: t.duration });
  });
  showError(new Error("boom"));
  assert.equal(seen.at(-1)?.type, "error");
  assert.equal(seen.at(-1)?.duration, 5000);
  assert.match(seen.at(-1)?.m || "", /boom/);
  unsub();
});

test("toast store sanitizes errors and suppresses duplicates", () => {
  const seen = [];
  const unsub = subscribeToast((t) => {
    if (t && !t.__dismiss) seen.push({ m: t.message, category: t.category, type: t.type });
  });
  showError("api_key=sk_live_12345 failed", { path: "/match" });
  showError("api_key=sk_live_12345 failed", { path: "/match" });
  assert.equal(seen.filter((t) => t.type === "error").length, 1);
  assert.doesNotMatch(seen.at(-1)?.m || "", /api_key|sk_live/);
  unsub();
});

test("success notifications keep green success type", () => {
  const seen = [];
  const unsub = subscribeToast((t) => {
    if (t && !t.__dismiss) seen.push(t);
  });
  showSuccess("Notes are ready");
  assert.equal(seen.at(-1)?.type, "success");
  assert.equal(seen.at(-1)?.duration, 3500);
  unsub();
});
