import test from "node:test";
import assert from "node:assert/strict";

import {
  canDownloadNotes,
  getNotesButtonState,
  normalizeNotesStatus,
  notesErrorMessage,
  notesStageLabel,
  shouldPollNotes,
} from "../notesStatus.mjs";

test("normalizes backend notes statuses", () => {
  assert.equal(normalizeNotesStatus("completed"), "done");
  assert.equal(normalizeNotesStatus("pending"), "queued");
  assert.equal(normalizeNotesStatus("running"), "processing");
  assert.equal(normalizeNotesStatus("unknown"), "not_started");
});

test("polls only while queued or processing", () => {
  assert.equal(shouldPollNotes({ status: "queued" }), true);
  assert.equal(shouldPollNotes({ status: "processing" }), true);
  assert.equal(shouldPollNotes({ status: "done" }), false);
  assert.equal(shouldPollNotes({ status: "failed" }), false);
  assert.equal(shouldPollNotes({ status: "not_started" }), false);
});

test("builds preparing button state with stage label", () => {
  const state = getNotesButtonState({ status: "processing", stage: "building_pdf" });
  assert.equal(state.state, "preparing");
  assert.equal(state.disabled, true);
  assert.equal(state.showSpinner, true);
  assert.equal(state.label, "Preparing your notes... (Building PDF)");
});

test("builds done and downloading button states", () => {
  const ready = getNotesButtonState({ status: "done" });
  assert.equal(ready.state, "done");
  assert.equal(ready.disabled, false);
  assert.equal(ready.label, "Download Notes (PDF)");
  assert.equal(canDownloadNotes({ status: "done" }), true);

  const downloading = getNotesButtonState({ status: "done" }, true);
  assert.equal(downloading.disabled, true);
  assert.equal(downloading.label, "Downloading...");
});

test("builds failed state with retry and message", () => {
  const state = getNotesButtonState({ status: "failed", error: "Whisper unavailable" });
  assert.equal(state.state, "failed");
  assert.equal(state.disabled, true);
  assert.equal(state.showRetry, true);
  assert.equal(state.message, "Whisper unavailable");
});

test("maps useful API errors", () => {
  assert.match(notesErrorMessage({ status: 409, message: "Still working" }), /Still working/);
  assert.match(notesErrorMessage({ status: 403 }), /do not have access/i);
  assert.match(notesErrorMessage({ status: 404 }), /not found/i);
});

test("labels known notes stages", () => {
  assert.equal(notesStageLabel("transcribing", "processing"), "Transcribing");
  assert.equal(notesStageLabel("ocr", "processing"), "Reading screen");
  assert.equal(notesStageLabel("summarizing", "processing"), "Summarizing");
  assert.equal(notesStageLabel("rendering", "processing"), "Building PDF");
});
