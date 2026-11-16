const STAGE_LABELS = {
  transcribing: "Transcribing",
  reading_screen: "Reading screen",
  ocr: "Reading screen",
  summarizing: "Summarizing",
  rendering: "Building PDF",
  building_pdf: "Building PDF",
};

export const NOTES_RESOLVED_STATUSES = new Set(["done", "failed"]);

export function normalizeNotesStatus(value) {
  const status = String(value || "").trim().toLowerCase();
  if (status === "completed" || status === "success") return "done";
  if (status === "in_progress" || status === "running") return "processing";
  if (status === "pending") return "queued";
  if (["not_started", "queued", "processing", "done", "failed"].includes(status)) {
    return status;
  }
  return "not_started";
}

export function notesStageLabel(stage, status) {
  const normalizedStage = String(stage || "").trim().toLowerCase();
  if (STAGE_LABELS[normalizedStage]) return STAGE_LABELS[normalizedStage];
  if (status === "queued") return "Queued";
  if (status === "processing") return "Processing";
  return "";
}

export function shouldPollNotes(statusData) {
  const status = normalizeNotesStatus(statusData?.status);
  return status === "queued" || status === "processing";
}

export function canDownloadNotes(statusData) {
  return normalizeNotesStatus(statusData?.status) === "done";
}

export function getNotesButtonState(statusData, downloading = false) {
  const status = normalizeNotesStatus(statusData?.status);
  if (status === "failed") {
    return {
      state: "failed",
      status,
      disabled: true,
      showRetry: true,
      showSpinner: false,
      label: "Notes unavailable",
      message: statusData?.error || "Notes generation failed. Retry to try again.",
    };
  }
  if (status === "done") {
    return {
      state: "done",
      status,
      disabled: Boolean(downloading),
      showRetry: false,
      showSpinner: Boolean(downloading),
      label: downloading ? "Downloading..." : "Download Notes (PDF)",
      message: "",
    };
  }
  const stage = notesStageLabel(statusData?.stage, status);
  return {
    state: "preparing",
    status,
    disabled: true,
    showRetry: false,
    showSpinner: true,
    label: stage ? `Preparing your notes... (${stage})` : "Preparing your notes...",
    message: "",
  };
}

export function notesErrorMessage(error, fallback = "Could not download session notes.") {
  const statusCode = Number(error?.status);
  if (statusCode === 409) return error?.message || "Notes are still being prepared. Please try again shortly.";
  if (statusCode === 403) return "You do not have access to these session notes.";
  if (statusCode === 404) return "This live session was not found.";
  return error?.message || fallback;
}
