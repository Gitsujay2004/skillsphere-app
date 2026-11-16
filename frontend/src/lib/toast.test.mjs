import test from "node:test";
import assert from "node:assert/strict";
import { subscribeToast, showToast, showError } from "./toast.js";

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
    if (t && !t.__dismiss) seen.push({ m: t.message, type: t.type });
  });
  showError(new Error("boom"));
  assert.equal(seen.at(-1)?.type, "error");
  assert.match(seen.at(-1)?.m || "", /boom/);
  unsub();
});
