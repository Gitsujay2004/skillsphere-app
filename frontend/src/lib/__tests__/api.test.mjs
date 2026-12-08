import test from "node:test";
import assert from "node:assert/strict";
import { api, resolveApiUrl } from "../api.js";
import { subscribeToast } from "../toast.js";

const originalFetch = globalThis.fetch;
const originalLocalStorage = globalThis.localStorage;

function jsonResponse(data, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => JSON.stringify(data),
    json: async () => data,
    headers: { get: () => null },
    blob: async () => ({ size: 0 }),
  };
}

function collectToasts() {
  const seen = [];
  const unsub = subscribeToast((toast) => {
    if (toast && !toast.__dismiss) seen.push(toast);
  });
  return { seen, unsub };
}

test.beforeEach(() => {
  globalThis.localStorage = { getItem: () => null, setItem: () => {}, removeItem: () => {} };
});

test.afterEach(() => {
  globalThis.fetch = originalFetch;
  globalThis.localStorage = originalLocalStorage;
});

test("API errors emit a sanitized amber error notification", async () => {
  globalThis.fetch = async () =>
    jsonResponse({ detail: "Traceback mongodb+srv://user:secret@cluster/db api_key=secret" }, 400);
  const { seen, unsub } = collectToasts();

  await assert.rejects(api.login({ email: "learner@example.com" }));
  const toast = seen.at(-1);
  assert.equal(toast.type, "error");
  assert.equal(toast.category, "auth");
  assert.equal(toast.duration, 5000);
  assert.doesNotMatch(toast.message, /Traceback|mongodb|api_key|secret/);
  unsub();
});

test("network failures emit a connection notification", async () => {
  globalThis.fetch = async () => {
    throw new TypeError("Failed to fetch");
  };
  const { seen, unsub } = collectToasts();

  await assert.rejects(api.getSkills(), (err) => err.code === "NETWORK_ERROR");
  assert.match(seen.at(-1)?.message || "", /connection lost/i);
  assert.equal(seen.at(-1)?.category, "network");
  unsub();
});

test("PDF failures emit a PDF notification", async () => {
  globalThis.fetch = async () => jsonResponse({ detail: "Gemini failed api_key=secret" }, 500);
  const { seen, unsub } = collectToasts();

  await assert.rejects(api.downloadSessionNotesPdf("session-1"));
  assert.equal(seen.at(-1)?.type, "error");
  assert.equal(seen.at(-1)?.category, "pdf");
  assert.doesNotMatch(seen.at(-1)?.message || "", /api_key|secret|Gemini/);
  unsub();
});

test("notes generation failures emit a notes notification", async () => {
  globalThis.fetch = async () => jsonResponse({ detail: "Notes generation is temporarily unavailable" }, 500);
  const { seen, unsub } = collectToasts();

  await assert.rejects(api.generateSessionNotes("session-1"));
  assert.equal(seen.at(-1)?.type, "error");
  assert.equal(seen.at(-1)?.category, "notes");
  assert.doesNotMatch(seen.at(-1)?.message || "", /Whisper|connection refused/);
  unsub();
});

test("successful API calls do not emit notifications", async () => {
  globalThis.fetch = async () => jsonResponse({ skills: [] });
  const { seen, unsub } = collectToasts();

  const data = await api.getSkills();
  assert.deepEqual(data, { skills: [] });
  assert.equal(seen.length, 0);
  unsub();
});

test("resolveApiUrl preserves absolute/data URLs and relative paths without VITE_API_ORIGIN", () => {
  assert.equal(resolveApiUrl(""), "");
  assert.equal(resolveApiUrl("https://cdn.example.com/a.png"), "https://cdn.example.com/a.png");
  assert.equal(resolveApiUrl("data:image/png;base64,abc"), "data:image/png;base64,abc");
  assert.equal(resolveApiUrl("/api/uploads/resumes/a.pdf"), "/api/uploads/resumes/a.pdf");
  assert.equal(api.oauthLoginUrl("google"), "/api/oauth/google/login");
});
