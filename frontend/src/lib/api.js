import { parsePdfResponse } from "./downloadFilename.mjs";
import { showError } from "./toast.js";
import { friendlyNotification } from "./notification.mjs";

const API_ORIGIN = (
  (typeof import.meta !== "undefined" && import.meta.env && import.meta.env.VITE_API_ORIGIN) ||
  ""
).replace(/\/+$/, "");

const BASE = `${API_ORIGIN}/api`;

function wsBase() {
  if (API_ORIGIN) {
    const parsed = new URL(API_ORIGIN);
    const protocol = parsed.protocol === "https:" ? "wss:" : "ws:";
    return `${protocol}//${parsed.host}/api`;
  }
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/api`;
}

export function resolveApiUrl(path) {
  if (!path) return "";
  if (/^https?:\/\//i.test(path) || path.startsWith("data:") || path.startsWith("blob:")) {
    return path;
  }
  if (!API_ORIGIN) return path;
  return `${API_ORIGIN}${path.startsWith("/") ? "" : "/"}${path}`;
}

function getToken() {
  return localStorage.getItem("token");
}

function authHeaders() {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

function toMessage(value) {
  if (typeof value === "string") return value;
  if (value === undefined || value === null) return "";
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function markNetworkError(err, path) {
  const notification = friendlyNotification(err, { status: 0, path, category: "network" });
  err.status = 0;
  err.code = "NETWORK_ERROR";
  err.category = notification.category;
  err.friendlyMessage = notification.message;
  err.message = notification.message;
  return err;
}

function createApiError(rawMessage, { path, status, data = {} }) {
  const notification = friendlyNotification(rawMessage, {
    status,
    path,
    code: data?.error,
  });
  const err = new Error(notification.message);
  err.status = status ?? null;
  err.category = notification.category;
  err.friendlyMessage = notification.message;
  if (typeof data?.error === "string") err.code = data.error;
  return err;
}

function normalizeKnownError(err, path, category) {
  const normalized = err instanceof Error ? err : new Error(toMessage(err));
  const notification = friendlyNotification(normalized, {
    path,
    status: normalized.status,
    code: normalized.code,
    category: normalized.category || category,
  });
  normalized.message = notification.message;
  normalized.friendlyMessage = notification.message;
  normalized.category = notification.category;
  return normalized;
}

function notifyApiError(err, path, options = {}) {
  if (options.silent || err?.silent || err?.__apiNotificationHandled) return;
  showError(err, {
    path,
    status: err?.status,
    code: err?.code,
    category: err?.category,
  });
  err.__apiNotificationHandled = true;
}

async function request(method, path, body, options = {}) {
  const headers = { ...authHeaders() };

  if (method !== "GET" && method !== "DELETE") {
    headers["Content-Type"] = "application/json";
  }

  try {
    let res;
    try {
      res = await fetch(`${BASE}${path}`, {
        method,
        headers,
        body: body ? JSON.stringify(body) : undefined,
      });
    } catch (err) {
      throw markNetworkError(err, path);
    }

    const text = await res.text();
    let data;
    try {
      data = JSON.parse(text);
    } catch {
      if (!res.ok) throw createApiError(`Request failed (${res.status})`, { path, status: res.status });
      throw createApiError("Unexpected response from server", { path, status: res.status });
    }

    if (!res.ok) {
      const message = data?.detail || data?.message || "Request failed";
      throw createApiError(toMessage(message), { path, status: res.status, data });
    }

    return data;
  } catch (err) {
    notifyApiError(err, path, options);
    throw err;
  }
}

async function uploadRequest(method, path, formData, options = {}) {
  const headers = {
    ...authHeaders(),
  };
  const attempts = Math.max(1, Number(options.attempts) || 1);
  const retryDelayMs = Math.max(0, Number(options.retryDelayMs) || 400);
  let lastError = null;

  try {
    for (let attempt = 1; attempt <= attempts; attempt += 1) {
      try {
        let res;
        try {
          res = await fetch(`${BASE}${path}`, {
            method,
            headers,
            body: formData,
            keepalive: Boolean(options.keepalive),
          });
        } catch (err) {
          throw markNetworkError(err, path);
        }

        const text = await res.text();
        let data;
        try {
          data = JSON.parse(text);
        } catch {
          if (!res.ok) throw createApiError(`Request failed (${res.status})`, { path, status: res.status });
          throw createApiError("Unexpected response from server", { path, status: res.status });
        }

        if (!res.ok) {
          const message = data?.detail || data?.message || "Upload failed";
          throw createApiError(toMessage(message), { path, status: res.status, data });
        }

        return data;
      } catch (err) {
        lastError = err;
        const retryable = err?.status === 0 || err?.status === 429 || err?.status >= 500;
        if (!retryable || attempt >= attempts) throw err;
        await new Promise((resolve) => setTimeout(resolve, retryDelayMs * attempt));
      }
    }

    throw lastError || createApiError("Upload failed", { path });
  } catch (err) {
    notifyApiError(err, path, options);
    throw err;
  }
}

async function binaryRequest(path, { category, status } = {}) {
  try {
    let res;
    try {
      res = await fetch(`${BASE}${path}`, { headers: { ...authHeaders() } });
    } catch (err) {
      throw markNetworkError(err, path);
    }
    return await parsePdfResponse(res);
  } catch (err) {
    const normalized = normalizeKnownError(err, path, category);
    if (status && normalized.status === undefined) normalized.status = status;
    notifyApiError(normalized, path);
    throw normalized;
  }
}

async function blobRequest(path, category) {
  try {
    let res;
    try {
      res = await fetch(`${BASE}${path}`, { headers: { ...authHeaders() } });
    } catch (err) {
      throw markNetworkError(err, path);
    }
    if (!res.ok) {
      let data;
      try {
        data = await res.json();
      } catch {}
      const message = data?.detail || data?.message || `Request failed (${res.status})`;
      throw createApiError(toMessage(message), { path, status: res.status, data });
    }
    return res.blob();
  } catch (err) {
    const normalized = normalizeKnownError(err, path, category);
    notifyApiError(normalized, path);
    throw normalized;
  }
}

export const api = {
  // Auth
  register: (body) => request("POST", "/auth/register", body),
  login: (body) => request("POST", "/auth/login", body),
  verifyOtp: (email, otp) => request("POST", "/auth/verify-otp", { email, otp }),
  resendOtp: (email) => request("POST", "/auth/resend-otp", { email }),
  forgotPassword: (email) => request("POST", "/auth/forgot-password", { email }),
  verifyResetOtp: (email, otp) => request("POST", "/auth/verify-reset-otp", { email, otp }),
  resetPassword: (email, verificationToken, newPassword) =>
    request("POST", "/auth/reset-password", {
      email,
      verification_token: verificationToken,
      new_password: newPassword,
    }),
  resendResetOtp: (email) => request("POST", "/auth/resend-reset-otp", { email }),
  getProfile: () => request("GET", "/auth/me"),
  updateProfile: (body) => request("PUT", "/auth/me", body),

  // Skills — teaching
  getSkills: () => request("GET", "/skills"),
  addTeachingSkill: (formData) => uploadRequest("POST", "/skills/teach", formData),
  updateTeachingSkill: (skillName, formData) =>
    uploadRequest("PUT", `/skills/teach/${encodeURIComponent(skillName)}`, formData),
  removeTeachingSkill: (skillName) =>
    request("DELETE", `/skills/teach/${encodeURIComponent(skillName)}`),

  // Skills — learning
  addLearningSkill: (skillName) => {
    const fd = new FormData();
    fd.append("skill_name", skillName);
    return uploadRequest("POST", "/skills/learn", fd);
  },
  removeLearningSkill: (skillName) =>
    request("DELETE", `/skills/learn?skill_name=${encodeURIComponent(skillName)}`),
  cancelLearningSkill: (skillName, reason) =>
    request("POST", "/skills/learn/cancel", { skill_name: skillName, reason }),
  acquireLearningSkill: (skillName) =>
    request("POST", `/skills/learn/${encodeURIComponent(skillName)}/acquire`),

  // Match
  findMatches: (limit = 20, force = false) =>
    request("GET", `/match?limit=${limit}${force ? "&force=true" : ""}`),
  sendRequest: (toUserId, skill) =>
    request("POST", "/match/request", { to_user_id: toUserId, skill }),
  getRequests: (status = "all") =>
    request("GET", `/match/requests?status=${status}`),
  acceptRequest: (requestId) =>
    request("PUT", `/match/requests/${requestId}/accept`),
  rejectRequest: (requestId) =>
    request("PUT", `/match/requests/${requestId}/reject`),
  cancelRequest: (requestId) =>
    request("DELETE", `/match/requests/${requestId}`),

  // Users
  getUserProfile: (userId) => request("GET", `/users/${userId}`),
  globalSearch: (q) => request("GET", `/search?q=${encodeURIComponent(q)}`),
  browseUsers: (params = {}) => {
    const qs = new URLSearchParams();
    if (params.learn) qs.set("learn", params.learn);
    if (params.teach) qs.set("teach", params.teach);
    if (params.experience) qs.set("experience", params.experience);
    if (params.page) qs.set("page", params.page);
    if (params.limit) qs.set("limit", params.limit);
    const query = qs.toString();
    return request("GET", `/users/browse${query ? "?" + query : ""}`);
  },

  // Chat
  listChats: () => request("GET", "/chat"),
  getChatMessages: (chatId, limit = 50, before) => {
    const params = new URLSearchParams({ limit });
    if (before) params.set("before", before);
    return request("GET", `/chat/${chatId}?${params}`);
  },
  createChat: (sessionId) => request("POST", "/chat", { session_id: sessionId }),
  markChatRead: (chatId) => request("PUT", `/chat/${chatId}/read`),
  uploadChatFile: (chatId, formData) => uploadRequest("POST", `/chat/${chatId}/upload`, formData),
  getChatNotes: (chatId) => request("GET", `/chat/${chatId}/notes`, undefined, { silent: true }),
  updateChatNotes: (chatId, notes) => request("PUT", `/chat/${chatId}/notes`, { notes }),
  oauthLoginUrl: (provider) => resolveApiUrl(`/api/oauth/${provider}/login`),

  chatWsUrl: (chatId, token) =>
    `${wsBase()}/chat/ws/${chatId}?token=${token}`,

  // Sessions
  listSessions: () => request("GET", "/sessions"),
  getSession: (sessionId) => request("GET", `/sessions/${sessionId}`),
  updateSessionStatus: (sessionId, status, reason) =>
    request("PUT", `/sessions/${sessionId}/status`, { status, reason }),
  setPracticeTask: (sessionId, practice_task) =>
    request("PUT", `/sessions/${sessionId}/practice-task`, { practice_task }),
  submitPractice: (sessionId, practice_submission) =>
    request("PUT", `/sessions/${sessionId}/practice-submit`, { practice_submission }),
  reviewPractice: (sessionId, practice_feedback, practice_reviewed = true) =>
    request("PUT", `/sessions/${sessionId}/practice-review`, { practice_feedback, practice_reviewed }),
  submitReview: (sessionId, rating, feedback_text) =>
    request("POST", `/sessions/${sessionId}/review`, { rating, feedback_text }),
  signalWsUrl: (sessionId, token) =>
    `${wsBase()}/sessions/ws/${sessionId}/signal?token=${token}`,

  // Availability
  updateAvailability: (availability) =>
    request("PUT", "/auth/me/availability", { availability }),

  // Account
  changePassword: (current_password, new_password) =>
    request("PUT", "/auth/me/password", { current_password, new_password }),

  // Settings
  updateSettings: (settings) => request("PUT", "/auth/me/settings", settings),

  // Resume
  uploadResume: (formData) => uploadRequest("POST", "/resume/upload", formData),
  removeResume: () => request("DELETE", "/resume"),
  analyzeResume: (force = false) => request("POST", `/resume/analyze${force ? "?force=true" : ""}`),

  // Quiz
  generateQuiz: (skill, regenerate = false) =>
    request("POST", `/resume/quiz${regenerate ? "?regenerate=true" : ""}`, { skill }),
  submitQuiz: (skill, questions, answers) =>
    request("POST", "/resume/quiz/submit", { skill, questions, answers }),
  getQuizResults: () => request("GET", "/resume/quiz/results"),

  // Progress
  getSessionStats: () => request("GET", "/sessions/stats"),
  getHistory: (params = {}) => {
    const qs = new URLSearchParams();
    if (params.skill) qs.set("skill", params.skill);
    if (params.role) qs.set("role", params.role);
    const query = qs.toString();
    return request("GET", `/sessions/history${query ? "?" + query : ""}`);
  },
  getRecommendations: () => request("GET", "/sessions/progress/recommendations"),
  refreshRecommendations: () => request("POST", "/sessions/progress/recommendations"),

  // Live Sessions
  listLiveSessions: () => request("GET", "/live-sessions"),
  getUpcomingLiveSessions: () => request("GET", "/live-sessions/upcoming"),
  getLiveSession: (id) => request("GET", `/live-sessions/${id}`, undefined, { silent: true }),
  scheduleLiveSession: (body) => request("POST", "/live-sessions", body),
  updateLiveSessionStatus: (id, status) =>
    request("PUT", `/live-sessions/${id}/status`, { status }),
  submitLiveSessionReview: (id, rating, feedback_text) =>
    request("POST", `/live-sessions/${id}/review`, { rating, feedback_text }),
  classroomWsUrl: (liveSessionId, token) =>
    `${wsBase()}/live-sessions/ws/${liveSessionId}/classroom?token=${token}`,

  // Recording & Snapshots (GridFS, participant-authorized)
  recordingStreamUrl: (liveSessionId) => {
    const token = getToken();
    const query = token ? `?token=${encodeURIComponent(token)}` : "";
    return `${BASE}/live-sessions/${liveSessionId}/recording${query}`;
  },
  recordingDownloadUrl: (liveSessionId) => {
    const token = getToken();
    const query = token ? `?download=true&token=${encodeURIComponent(token)}` : "?download=true";
    return `${BASE}/live-sessions/${liveSessionId}/recording${query}`;
  },
  uploadRecording: (liveSessionId, formData, options) =>
    uploadRequest("POST", `/live-sessions/${liveSessionId}/recording/upload`, formData, options),
  uploadRecordingChunk: (liveSessionId, formData, options = {}) =>
    uploadRequest("POST", `/live-sessions/${liveSessionId}/recording/chunk`, formData, {
      silent: true,
      ...options,
    }),
  finalizeRecording: (liveSessionId, formData, options = {}) =>
    uploadRequest("POST", `/live-sessions/${liveSessionId}/recording/finalize`, formData, {
      silent: true,
      ...options,
    }),
  updateRecordingAccess: (liveSessionId, sharedWithStudent) =>
    request("PUT", `/live-sessions/${liveSessionId}/recording/access`, {
      shared_with_student: Boolean(sharedWithStudent),
    }),
  fetchRecordingBlob: async (liveSessionId) =>
    blobRequest(`/live-sessions/${liveSessionId}/recording`, "recording"),
  uploadScreenSnapshot: (liveSessionId, formData) =>
    uploadRequest("POST", `/live-sessions/${liveSessionId}/snapshots`, formData, {
      attempts: 3,
      retryDelayMs: 500,
    }),
  uploadPresentation: (liveSessionId, formData) =>
    uploadRequest("POST", `/live-sessions/${liveSessionId}/presentation`, formData, {
      attempts: 2,
      retryDelayMs: 700,
    }),
  getSessionPresentation: (liveSessionId) =>
    request("GET", `/live-sessions/${liveSessionId}/presentation`),
  listScreenSnapshots: (liveSessionId) =>
    request("GET", `/live-sessions/${liveSessionId}/snapshots`),
  deleteScreenSnapshot: (liveSessionId, snapshotId) =>
    request("DELETE", `/live-sessions/${liveSessionId}/snapshots/${snapshotId}`),
  fetchSnapshotBlob: async (liveSessionId, snapshotId) =>
    blobRequest(`/live-sessions/${liveSessionId}/snapshots/${snapshotId}`, "upload"),

  // Session Notes
  generateSessionNotes: (liveSessionId, force = false) =>
    request(
      "POST",
      `/live-sessions/${liveSessionId}/notes/generate?tz_offset_minutes=${new Date().getTimezoneOffset()}${force ? "&force=true" : ""}`
    ),
  getSessionNotes: (liveSessionId) =>
    request(
      "GET",
      `/live-sessions/${liveSessionId}/notes?tz_offset_minutes=${new Date().getTimezoneOffset()}`,
      undefined,
      { silent: true }
    ),
  updateSessionNotes: (liveSessionId, notes) =>
    request(
      "PUT",
      `/live-sessions/${liveSessionId}/notes?tz_offset_minutes=${new Date().getTimezoneOffset()}`,
      { notes }
    ),
  getSessionNotesStatus: (liveSessionId) =>
    request("GET", `/live-sessions/${liveSessionId}/notes/status`, undefined, { silent: true }),
  cancelSessionNotes: (liveSessionId) =>
    request("POST", `/live-sessions/${liveSessionId}/notes/cancel`),
  notesPdfUrl: (liveSessionId) => resolveApiUrl(`/api/live-sessions/${liveSessionId}/notes/pdf`),
  downloadSessionNotesPdf: async (liveSessionId) =>
    binaryRequest(
      `/live-sessions/${liveSessionId}/notes/pdf?tz_offset_minutes=${new Date().getTimezoneOffset()}`,
      { category: "pdf" }
    ),

  // Video Notes — compatibility alias for the stored session-notes PDF
  downloadVideoNotesPdf: async (liveSessionId) =>
    binaryRequest(`/live-sessions/${liveSessionId}/video-notes/pdf`, { category: "pdf" }),

  // Notifications
  listNotifications: () => request("GET", "/notifications"),
  getUnreadCount: () => request("GET", "/notifications/unread-count", undefined, { silent: true }),
  markNotificationRead: (id) => request("PUT", "/notifications/read", { notification_id: id }),
  markAllNotificationsRead: () => request("PUT", "/notifications/read-all"),

  // Activity (Recent Activity feed — merged across sessions, live sessions,
  // match requests, messages and resume analysis)
  getActivity: (limit = 30) => request("GET", `/activity?limit=${limit}`),
};

export function saveToken(token) {
  localStorage.setItem("token", token);
}

export function clearToken() {
  localStorage.removeItem("token");
}

export function isLoggedIn() {
  return !!getToken();
}
