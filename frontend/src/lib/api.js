import { parsePdfResponse } from "./downloadFilename.mjs";

const BASE = "/api";

function getToken() {
  return localStorage.getItem("token");
}

function authHeaders() {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function request(method, path, body) {
  const headers = { ...authHeaders() };

  if (method !== "GET" && method !== "DELETE") {
    headers["Content-Type"] = "application/json";
  }

  const res = await fetch(`${BASE}${path}`, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  });

  const text = await res.text();
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    if (!res.ok) {
      throw new Error(`Something went wrong — ${res.status}`);
    }
    throw new Error("Unexpected response from server");
  }

  if (!res.ok) {
    const message = data.detail || data.message || "Request failed";
    const err = new Error(typeof message === "string" ? message : JSON.stringify(message));
    if (typeof data.error === "string") err.code = data.error;
    throw err;
  }

  return data;
}

async function uploadRequest(method, path, formData, options = {}) {
  const headers = {
    ...authHeaders(),
  };
  const attempts = Math.max(1, Number(options.attempts) || 1);
  const retryDelayMs = Math.max(0, Number(options.retryDelayMs) || 400);
  let lastError = null;

  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    try {
      const res = await fetch(`${BASE}${path}`, {
        method,
        headers,
        body: formData,
        keepalive: Boolean(options.keepalive),
      });

      const text = await res.text();
      let data;
      try {
        data = JSON.parse(text);
      } catch {
        if (!res.ok) {
          const err = new Error(`Something went wrong — ${res.status}`);
          err.status = res.status;
          throw err;
        }
        throw new Error("Unexpected response from server");
      }

      if (!res.ok) {
        const message = data.detail || data.message || "Upload failed";
        const err = new Error(typeof message === "string" ? message : JSON.stringify(message));
        err.status = res.status;
        if (typeof data.error === "string") err.code = data.error;
        throw err;
      }

      return data;
    } catch (err) {
      lastError = err;
      const retryable = err?.status === undefined || err.status === 429 || err.status >= 500;
      if (!retryable || attempt >= attempts) throw err;
      await new Promise((resolve) => setTimeout(resolve, retryDelayMs * attempt));
    }
  }

  throw lastError || new Error("Upload failed");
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
  getChatNotes: (chatId) => request("GET", `/chat/${chatId}/notes`),
  updateChatNotes: (chatId, notes) => request("PUT", `/chat/${chatId}/notes`, { notes }),
  chatWsUrl: (chatId, token) => {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${protocol}//${window.location.host}/api/chat/ws/${chatId}?token=${token}`;
  },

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
  signalWsUrl: (sessionId, token) => {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${protocol}//${window.location.host}/api/sessions/ws/${sessionId}/signal?token=${token}`;
  },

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
  getLiveSession: (id) => request("GET", `/live-sessions/${id}`),
  scheduleLiveSession: (body) => request("POST", "/live-sessions", body),
  updateLiveSessionStatus: (id, status) =>
    request("PUT", `/live-sessions/${id}/status`, { status }),
  submitLiveSessionReview: (id, rating, feedback_text) =>
    request("POST", `/live-sessions/${id}/review`, { rating, feedback_text }),
  classroomWsUrl: (liveSessionId, token) => {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${protocol}//${window.location.host}/api/live-sessions/ws/${liveSessionId}/classroom?token=${token}`;
  },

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
  uploadRecordingChunk: (liveSessionId, formData, options) =>
    uploadRequest("POST", `/live-sessions/${liveSessionId}/recording/chunk`, formData, options),
  finalizeRecording: (liveSessionId, formData, options) =>
    uploadRequest("POST", `/live-sessions/${liveSessionId}/recording/finalize`, formData, options),
  updateRecordingAccess: (liveSessionId, sharedWithStudent) =>
    request("PUT", `/live-sessions/${liveSessionId}/recording/access`, {
      shared_with_student: Boolean(sharedWithStudent),
    }),
  fetchRecordingBlob: async (liveSessionId) => {
    const res = await fetch(`${BASE}/live-sessions/${liveSessionId}/recording`, {
      headers: { ...authHeaders() },
    });
    if (!res.ok) {
      let detail;
      try {
        const data = await res.json();
        detail = data.detail || data.message;
      } catch {}
      const err = new Error(detail || `Failed to load recording (${res.status})`);
      err.status = res.status;
      throw err;
    }
    return res.blob();
  },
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
  fetchSnapshotBlob: async (liveSessionId, snapshotId) => {
    const res = await fetch(`${BASE}/live-sessions/${liveSessionId}/snapshots/${snapshotId}`, {
      headers: { ...authHeaders() },
    });
    if (!res.ok) {
      throw new Error(`Failed to load snapshot (${res.status})`);
    }
    return res.blob();
  },

  // Session Notes
  generateSessionNotes: (liveSessionId, force = false) =>
    request(
      "POST",
      `/live-sessions/${liveSessionId}/notes/generate?tz_offset_minutes=${new Date().getTimezoneOffset()}${force ? "&force=true" : ""}`
    ),
  getSessionNotes: (liveSessionId) =>
    request(
      "GET",
      `/live-sessions/${liveSessionId}/notes?tz_offset_minutes=${new Date().getTimezoneOffset()}`
    ),
  updateSessionNotes: (liveSessionId, notes) =>
    request(
      "PUT",
      `/live-sessions/${liveSessionId}/notes?tz_offset_minutes=${new Date().getTimezoneOffset()}`,
      { notes }
    ),
  getSessionNotesStatus: (liveSessionId) =>
    request("GET", `/live-sessions/${liveSessionId}/notes/status`),
  cancelSessionNotes: (liveSessionId) =>
    request("POST", `/live-sessions/${liveSessionId}/notes/cancel`),
  notesPdfUrl: (liveSessionId) => `/api/live-sessions/${liveSessionId}/notes/pdf`,
  downloadSessionNotesPdf: async (liveSessionId) => {
    const res = await fetch(
      `${api.notesPdfUrl(liveSessionId)}?tz_offset_minutes=${new Date().getTimezoneOffset()}`,
      { headers: { ...authHeaders() } }
    );
    return parsePdfResponse(res);
  },

  // Video Notes — compatibility alias for the stored session-notes PDF
  downloadVideoNotesPdf: async (liveSessionId) => {
    const res = await fetch(`${BASE}/live-sessions/${liveSessionId}/video-notes/pdf`, {
      headers: { ...authHeaders() },
    });
    return parsePdfResponse(res);
  },

  // Notifications
  listNotifications: () => request("GET", "/notifications"),
  getUnreadCount: () => request("GET", "/notifications/unread-count"),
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
