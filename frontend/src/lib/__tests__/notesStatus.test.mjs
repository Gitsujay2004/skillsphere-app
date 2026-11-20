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
  assert.equal(notesStageLabel("preparing", "processing"), "Preparing");
  assert.equal(notesStageLabel("reading_slides", "processing"), "Reading slides");
  assert.equal(notesStageLabel("transcribing", "processing"), "Transcribing");
  assert.equal(notesStageLabel("ocr", "processing"), "Reading slides");
  assert.equal(notesStageLabel("reading_screen", "processing"), "Reading slides");
  assert.equal(notesStageLabel("reading_whiteboard", "processing"), "Reading slides");
  assert.equal(notesStageLabel("comparing", "processing"), "Comparing with plan");
  assert.equal(notesStageLabel("summarizing", "processing"), "Summarizing");
  assert.equal(notesStageLabel("rendering", "processing"), "Building PDF");
  assert.equal(notesStageLabel("building_pdf", "processing"), "Building PDF");
});

test("handles not_available status correctly", () => {
  const state = getNotesButtonState({ status: "not_available" });
  assert.equal(state.state, "not_available");
  assert.equal(state.disabled, true);
  assert.equal(state.showSpinner, false);
  assert.equal(state.label, "No notes available for this class");
  assert.equal(shouldPollNotes({ status: "not_available" }), false);
});

test("supports progressive quick notes download while processing", () => {
  const quickState = getNotesButtonState({
    status: "processing",
    stage: "summarizing",
    has_notes: true,
    quality: "quick",
  });
  assert.equal(quickState.state, "quick_available");
  assert.equal(quickState.disabled, false);
  assert.equal(quickState.showSpinner, false);
  assert.equal(quickState.label, "Download Notes (PDF)");
  assert.equal(quickState.message, "Improving notes in background...");
  assert.equal(canDownloadNotes({ status: "processing", has_notes: true }), true);
});

test("estimates progress percentage per stage", () => {
  const transcribing = getNotesButtonState({ status: "processing", stage: "transcribing" });
  assert.equal(transcribing.progress, 30);

  const ocr = getNotesButtonState({ status: "processing", stage: "ocr" });
  assert.equal(ocr.progress, 50);

  const summarizing = getNotesButtonState({ status: "processing", stage: "summarizing" });
  assert.equal(summarizing.progress, 75);

  const done = getNotesButtonState({ status: "done" });
  assert.equal(done.progress, 100);
});
