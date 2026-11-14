export const JOIN_WINDOW_MS = 15 * 60 * 1000;

export function parseUTCDate(isoString) {
  if (!isoString) return new Date(0);
  const str = isoString.endsWith("Z") ? isoString : isoString + "Z";
  return new Date(str);
}

export function formatDateTime(isoString) {
  const date = parseUTCDate(isoString);
  const full = date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
  const datePart = date.toLocaleDateString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
  });
  const timePart = date.toLocaleTimeString(undefined, {
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  });
  return { full, date: datePart, time: timePart };
}

export function formatDate(isoString) {
  const date = parseUTCDate(isoString);
  return date.toLocaleDateString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
  });
}

export function formatTime(isoString) {
  const date = parseUTCDate(isoString);
  return date.toLocaleTimeString(undefined, {
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  });
}

export function isSessionJoinable(isoString) {
  const scheduled = parseUTCDate(isoString).getTime();
  return Date.now() >= scheduled - JOIN_WINDOW_MS;
}

export function getTimeUntilSession(isoString) {
  const scheduled = parseUTCDate(isoString).getTime();
  const diff = scheduled - Date.now();
  if (diff <= 0) return null;

  const minutes = Math.floor(diff / 60000);
  const hours = Math.floor(minutes / 60);
  const days = Math.floor(hours / 24);

  if (days > 0) return `${days}d ${hours % 24}h`;
  if (hours > 0) return `${hours}h ${minutes % 60}m`;
  return `${minutes}m`;
}

export function formatTimeUntil(ms) {
  if (ms <= 0) return "Starting now";
  const hours = Math.floor(ms / (1000 * 60 * 60));
  const minutes = Math.floor((ms % (1000 * 60 * 60)) / (1000 * 60));
  if (hours > 0) return `${hours}h ${minutes}m`;
  return `${minutes}m`;
}

export function isSessionLive(isoString) {
  const scheduled = parseUTCDate(isoString).getTime();
  return Date.now() >= scheduled;
}

export function isWithinSessionWindow(scheduledTime, durationMinutes) {
  const scheduled = parseUTCDate(scheduledTime).getTime();
  const now = Date.now();
  const windowEnd = scheduled + durationMinutes * 60 * 1000;
  return now >= scheduled && now <= windowEnd;
}

export function isSessionExpired(scheduledTime, durationMinutes) {
  const scheduled = parseUTCDate(scheduledTime).getTime();
  const now = Date.now();
  const windowEnd = scheduled + durationMinutes * 60 * 1000;
  return now > windowEnd;
}