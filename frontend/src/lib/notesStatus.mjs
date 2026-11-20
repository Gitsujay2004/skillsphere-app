const STAGE_LABELS = {
  preparing: "Preparing",
  reading_slides: "Reading slides",
  reading_screen: "Reading slides",
  reading_whiteboard: "Reading slides",
  ocr: "Reading slides",
  comparing: "Comparing with plan",
  summarizing: "Summarizing",
  building_pdf: "Building PDF",
  rendering: "Building PDF",
  transcribing: "Transcribing",
};

const STAGE_PROGRESS = {
  queued: 10,
  preparing: 15,
  transcribing: 30,
  reading_slides: 35,
  reading_screen: 35,
  reading_whiteboard: 45,
  ocr: 50,
  comparing: 60,
  summarizing: 75,
  building_pdf: 90,
  rendering: 90,
  done: 100,
};

export const NOTES_RESOLVED_STATUSES = new Set(["done", "failed", "not_available"]);

export function normalizeNotesStatus(value) {
  const status = String(value || "").trim().toLowerCase();
  if (status === "completed" || status === "success") return "done";
  if (status === "in_progress" || status === "running") return "processing";
  if (status === "pending") return "queued";
  if (status === "not_available") return "not_available";
  if (["not_started", "queued", "processing", "done", "failed", "not_available"].includes(status)) {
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

export function notesStageProgress(stage, status) {
  const normalizedStatus = normalizeNotesStatus(status);
  if (normalizedStatus === "done") return 100;
  if (normalizedStatus === "queued") return 10;
  const normalizedStage = String(stage || "").trim().toLowerCase();
  return STAGE_PROGRESS[normalizedStage] || 35;
}

export function shouldPollNotes(statusData) {
  const status = normalizeNotesStatus(statusData?.status);
  return status === "queued" || status === "processing";
}

export function canDownloadNotes(statusData) {
  return (
    normalizeNotesStatus(statusData?.status) === "done" ||
    Boolean(statusData?.has_notes) ||
    Boolean(statusData?.notes_pdf_gridfs_id)
  );
}

export function getNotesButtonState(statusData, downloading = false, elapsedSeconds = 0) {
  const status = normalizeNotesStatus(statusData?.status);
  if (status === "not_available") {
    return {
      state: "not_available",
      status,
      disabled: true,
      showRetry: false,
      showCancel: false,
      showSpinner: false,
      progress: 0,
      label: "No notes available for this class",
      message: "No notes or recordings are available for this session.",
    };
  }
  if (status === "failed") {
    return {
      state: "failed",
      status,
      disabled: true,
      showRetry: true,
      showCancel: false,
      showSpinner: false,
      progress: 0,
      label: "Notes unavailable",
      message: statusData?.error || "Notes generation failed. Retry to try again.",
    };
  }
  if (status === "done") {
    const isPartial = statusData?.quality === "partial";
    return {
      state: "done",
      status,
      disabled: Boolean(downloading),
      showRetry: false,
      showCancel: false,
      showSpinner: Boolean(downloading),
      progress: 100,
      label: downloading ? "Downloading..." : "Download Notes (PDF)",
      message: isPartial ? "Notes generated with partial material (90s deadline)." : "",
    };
  }

  // Progressive availability: early quick PDF ready while full generation continues in background
  if (canDownloadNotes(statusData)) {
    return {
      state: "quick_available",
      status,
      disabled: Boolean(downloading),
      showRetry: false,
      showCancel: false,
      showSpinner: Boolean(downloading),
      progress: notesStageProgress(statusData?.stage, status),
      label: downloading ? "Downloading..." : "Download Notes (PDF)",
      message: "Improving notes in background...",
    };
  }

  if ((status === "queued" || status === "processing") && elapsedSeconds > 120) {
    return {
      state: "delayed",
      status,
      disabled: true,
      showRetry: true,
      showCancel: true,
      showSpinner: true,
      progress: notesStageProgress(statusData?.stage, status),
      label: "Taking longer than expected...",
      message: "Generation is taking longer than usual. You can cancel or retry.",
    };
  }

  const stage = notesStageLabel(statusData?.stage, status);
  const timeStr = elapsedSeconds > 0 ? ` · ${elapsedSeconds}s` : "";
  return {
    state: "preparing",
    status,
    disabled: true,
    showRetry: false,
    showCancel: elapsedSeconds > 30,
    showSpinner: true,
    progress: notesStageProgress(statusData?.stage, status),
    label: stage ? `Preparing your notes... (${stage}${timeStr})` : `Preparing your notes...${timeStr ? ` (${elapsedSeconds}s)` : ""}`,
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
