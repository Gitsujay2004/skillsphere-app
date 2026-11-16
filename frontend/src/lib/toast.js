let listeners = [];
let queue = [];
let idSeq = 0;

export function subscribeToast(listener) {
  listeners.push(listener);
  // Flush queued toasts that were emitted before host mounted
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
  const text = typeof message === "string" ? message : String(message ?? "");
  if (!text) return;
  const type = options?.type || "info";
  const duration =
    typeof options?.duration === "number" && options.duration >= 0
      ? options.duration
      : 4000;
  const toast = { id: ++idSeq, message: text, type, duration };
  if (listeners.length === 0) {
    queue.push(toast);
    if (queue.length > 50) queue.shift();
    return;
  }
  for (const l of listeners) l(toast);
}

export function showError(message) {
  const text =
    message instanceof Error ? message.message || "Something went wrong" : String(message ?? "Something went wrong");
  showToast(text, { type: "error", duration: 4500 });
}

export function dismissToast(id) {
  for (const l of listeners) l({ __dismiss: true, id });
}
