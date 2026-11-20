import { friendlyNotification, notificationKey } from "./notification.mjs";

let listeners = [];
let queue = [];
let idSeq = 0;
const recent = new Map();
const DEDUPE_WINDOW_MS = 1500;

function pruneRecent(now) {
  for (const [key, timestamp] of recent.entries()) {
    if (now - timestamp > DEDUPE_WINDOW_MS) recent.delete(key);
  }
}

function isDuplicate(key, now) {
  const last = recent.get(key);
  return typeof last === "number" && now - last <= DEDUPE_WINDOW_MS;
}

export function subscribeToast(listener) {
  listeners.push(listener);
  if (queue.length > 0) {
    const pending = queue.slice();
    queue = [];
    for (const t of pending) listener(t);
  }
  return () => {
    listeners = listeners.filter((l) => l !== listener);
  };
}

export function showToast(message, options = {}) {
  const notification = friendlyNotification(message, options);
  if (!notification.message) return;

  const now = Date.now();
  const key = notificationKey(notification);
  pruneRecent(now);
  if (isDuplicate(key, now)) return;
  recent.set(key, now);

  const toast = { ...notification, id: ++idSeq };
  if (listeners.length === 0) {
    queue.push(toast);
    if (queue.length > 50) queue.shift();
    return;
  }
  for (const l of listeners) l(toast);
}

export function showError(message, options = {}) {
  showToast(message, { ...options, type: "error" });
}

export function showWarning(message, options = {}) {
  showToast(message, { ...options, type: "warning" });
}

export function showSuccess(message, options = {}) {
  showToast(message, { ...options, type: "success" });
}

export function showInfo(message, options = {}) {
  showToast(message, { ...options, type: "info" });
}

export function dismissToast(id) {
  for (const l of listeners) l({ __dismiss: true, id });
}
