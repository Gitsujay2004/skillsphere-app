import test from "node:test";
import assert from "node:assert/strict";
import {
  friendlyNotification,
  inferNotificationCategory,
  notificationDuration,
  sanitizeNotificationText,
} from "../notification.mjs";

test("sanitizeNotificationText removes raw technical details", () => {
  const text = sanitizeNotificationText(
    "Traceback (most recent call last):\n  File \"app.py\", line 10\nBad credentials"
  );
  assert.equal(text, "Bad credentials");
  assert.equal(sanitizeNotificationText("mongodb+srv://user:pass@cluster/db failed"), "");
  assert.equal(sanitizeNotificationText("api_key=sk_live_12345"), "");
});

test("friendlyNotification replaces generic server failures", () => {
  const notification = friendlyNotification(new Error("Internal Server Error"), { status: 500 });
  assert.equal(notification.type, "error");
  assert.equal(notification.duration, 5000);
  assert.match(notification.message, /temporarily unavailable/i);
});

test("friendlyNotification categorizes network, auth, and pdf failures", () => {
  assert.equal(
    inferNotificationCategory(new Error("Failed to fetch"), { status: 0 }),
    "network"
  );
  assert.equal(
    inferNotificationCategory(new Error("Invalid email or password"), { path: "/auth/login" }),
    "auth"
  );
  assert.equal(
    inferNotificationCategory(new Error("PDF generation failed"), { path: "/notes/pdf" }),
    "pdf"
  );
  assert.equal(
    inferNotificationCategory(new Error("WebSocket closed unexpectedly"), { category: "websocket" }),
    "websocket"
  );
  assert.equal(
    friendlyNotification(new Error("Failed to fetch"), { status: 0 }).message,
    "Connection lost. Check your internet and try again."
  );
});

test("notificationDuration preserves success and explicit durations", () => {
  assert.equal(notificationDuration("success"), 3500);
  assert.equal(notificationDuration("error"), 5000);
  assert.equal(notificationDuration("error", 0), 0);
});
