const DEFAULT_DURATIONS = Object.freeze({
  error: 5000,
  warning: 5000,
  success: 3500,
  info: 4000,
});

const SENSITIVE_PATTERN =
  /(?:traceback|stack\s*trace|\bfile\s+"|\bat\s+[\w$.]+\s*\(|node_modules|(?:^|[\s"'])[a-z]:\\[\\/]?|mongodb(?:\+srv)?:\/\/|postgres(?:ql)?:\/\/|mysql:\/\/|redis:\/\/|(?:api[_-]?key|secret[_-]?key|private[_-]?key|password|passwd|token)\s*[:=]\s*\S+|begin\s+(?:rsa|ec|openssh\s+)?private\s+key|\beyj[A-Za-z0-9_-]{10,}\b)/i;

const TECHNICAL_PATTERN =
  /\b(?:ECONNRESET|ECONNREFUSED|EHOSTUNREACH|ENOTFOUND|ETIMEDOUT|SQLAlchemy|PyMongo|psycopg|mongoose|prisma|traceback|connection refused|connection reset|socket hang up|failed to fetch)\b/i;

const GENERIC_PATTERN =
  /^(?:error|failed|failure|internal server error|server error|request failed|unauthorized|forbidden|not found|bad request|unexpected error|something went wrong)(?:\s*[:\-—–]\s*\d*)?$/i;

const NETWORK_MESSAGE = "Connection lost. Check your internet and try again.";

function rawText(value) {
  if (typeof value === "string") return value;
  if (!value || typeof value !== "object") return "";
  const candidate =
    value.friendlyMessage || value.detail || value.message || value.error || value.reason || "";
  return typeof candidate === "string" ? candidate : "";
}

export function normalizeNotificationType(type) {
  const value = String(type || "info").toLowerCase();
  if (["danger", "fatal", "critical", "failed", "failure"].includes(value)) return "error";
  if (["warn", "caution"].includes(value)) return "warning";
  if (["ok", "done", "completed"].includes(value)) return "success";
  if (["error", "warning", "success", "info"].includes(value)) return value;
  return "info";
}

export function sanitizeNotificationText(value) {
  const text = rawText(value);
  if (!text) return "";
  const lines = text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
  const safeLine = lines.find((line) => line.length <= 240 && !SENSITIVE_PATTERN.test(line));
  if (!safeLine) return "";
  return safeLine
    .replace(/`/g, "")
    .replace(/^[\s•*-]+/, "")
    .trim()
    .slice(0, 180);
}

function normalizedStatus(value, options) {
  const raw = options.status ?? value?.status ?? value?.response?.status;
  if (raw === undefined || raw === null || raw === "") return null;
  const numeric = Number(raw);
  return Number.isFinite(numeric) ? numeric : null;
}

export function inferNotificationCategory(value = {}, options = {}) {
  if (options.category) return String(options.category).toLowerCase();
  const status = normalizedStatus(value, options);
  const code = String(options.code ?? value?.code ?? "").toLowerCase();
  const text = [rawText(value), options.path || ""].join(" ").toLowerCase();
  const source = `${code} ${text} ${status}`;

  if (status === 0 || /network|offline|failed to fetch|econn|enotfound|ehostunreach|socket hang up/.test(source)) return "network";
  if (/auth|login|sign[- ]?in|password|otp|token|unauthoriz|forbidden|403|401/.test(source)) return "auth";
  if (/websocket|\bws\b|socket|reconnect|live connection/.test(source)) return "websocket";
  if (/pdf/.test(source)) return "pdf";
  if (/gemini|\bai\b|llm|openai|prompt/.test(source)) return "ai";
  if (/notes|transcri|whisper|generate/.test(source)) return "notes";
  if (/recording|record|chunk|finalize/.test(source)) return "recording";
  if (/upload|file|attachment|413|415/.test(source)) return "upload";
  if (/timeout|timed out|deadline|408|504/.test(source)) return "timeout";
  if (/validation|invalid|required|400|422/.test(source)) return "validation";
  return "general";
}

function fallbackMessage({ type, status, category }) {
  if (type === "success") return "Operation completed successfully.";
  if (type === "info") return "Heads up — something needs your attention.";

  if (status === 401) return "Your session has expired. Please sign in again.";
  if (status === 403) return "You don’t have permission to do that.";
  if (status === 404) {
    return category === "notes" ? "Notes are not available yet." : "We couldn’t find what you were looking for.";
  }
  if (status === 408 || status === 504) return "That took too long. Please try again.";
  if (status === 409) return "That request is already in progress. Please try again in a moment.";
  if (status === 413) return "That file is too large. Please choose a smaller one.";
  if (status === 415) return "That file type isn’t supported.";
  if (status === 429) return "Too many attempts. Please wait a moment and try again.";
  if (status >= 500) return "The service is temporarily unavailable. Please try again shortly.";

  const categoryMessages = {
    network: NETWORK_MESSAGE,
    auth: "We couldn’t complete that request. Please try again.",
    websocket: "The live connection was interrupted. Trying to reconnect…",
    pdf: "We couldn’t generate the PDF. Please try again.",
    ai: "The AI service is unavailable right now. Please try again.",
    notes: "We couldn’t prepare the notes right now. Please try again.",
    recording: "The recording couldn’t be saved. A local backup may be available.",
    upload: "The upload didn’t complete. Please try again.",
    timeout: "That took too long. Please try again.",
    validation: "Please check the details and try again.",
  };
  return categoryMessages[category] || "Something went wrong. Please try again.";
}

export function friendlyNotification(value, options = {}) {
  const status = normalizedStatus(value, options);
  const inferredType = status === 0 || (status !== null && status >= 400) ? "error" : "info";
  const type = normalizeNotificationType(options.type ?? inferredType);
  const code = options.code ?? value?.code ?? "";
  const category = inferNotificationCategory(value, { ...options, status, code });
  const safe = sanitizeNotificationText(value);
  const unsafe = Boolean(rawText(value)) && !safe;
  const technical = TECHNICAL_PATTERN.test(`${rawText(value)} ${code}`);

  let message = safe;
  if (status === 0 || category === "network" || technical || unsafe || GENERIC_PATTERN.test(safe)) {
    message = fallbackMessage({ type, status, category });
  }
  if (!message) message = fallbackMessage({ type, status, category });

  return {
    message,
    type,
    category,
    duration: notificationDuration(type, options.duration),
  };
}

export function notificationDuration(type, duration) {
  if (typeof duration === "number" && duration >= 0) return duration;
  return DEFAULT_DURATIONS[normalizeNotificationType(type)];
}

export function notificationKey(notification = {}) {
  const type = normalizeNotificationType(notification.type);
  const message = sanitizeNotificationText(notification.message || notification);
  return `${type}|${message.toLowerCase()}`;
}
