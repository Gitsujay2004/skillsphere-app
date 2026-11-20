/**
 * Pure utilities for SkillSphere Live Classroom WebRTC routing, recording,
 * snapshot composition, and PDF filename handling.
 */

const DEFAULT_STUN_URL = "stun:stun.l.google.com:19302";

function splitIceUrls(value) {
  return String(value || "")
    .split(",")
    .map((url) => url.trim())
    .filter(Boolean);
}

/**
 * Build the RTCPeerConnection ICE configuration. STUN is always present so
 * same-network sessions still work; TURN credentials come from Vite env vars
 * and are only added when a TURN URL is configured.
 */
export function buildIceServers(env = {}) {
  const stunUrls = splitIceUrls(env.VITE_STUN_URL || DEFAULT_STUN_URL);
  const iceServers = stunUrls.length
    ? [{ urls: stunUrls.length === 1 ? stunUrls[0] : stunUrls }]
    : [];

  const turnUrls = splitIceUrls(env.VITE_TURN_URL);
  if (turnUrls.length) {
    const turnServer = { urls: turnUrls.length === 1 ? turnUrls[0] : turnUrls };
    if (env.VITE_TURN_USER) turnServer.username = env.VITE_TURN_USER;
    if (env.VITE_TURN_PASS) turnServer.credential = env.VITE_TURN_PASS;
    iceServers.push(turnServer);
  }

  return { iceServers };
}

export const PREFERRED_RECORDING_MIME_TYPES = [
  "video/webm;codecs=vp9,opus",
  "video/webm;codecs=vp8,opus",
  "video/webm;codecs=h264,opus",
  "video/webm;codecs=vp9",
  "video/webm;codecs=vp8",
  "video/webm",
  "video/mp4",
];

export const PREFERRED_AUDIO_RECORDING_MIME_TYPES = [
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/ogg;codecs=opus",
  "audio/ogg",
  "audio/mp4",
];

/**
 * Select the highest-priority MIME type supported by MediaRecorder.
 */
export function selectSupportedRecordingMimeType(mediaRecorderClass = typeof MediaRecorder !== "undefined" ? MediaRecorder : undefined) {
  if (!mediaRecorderClass || typeof mediaRecorderClass.isTypeSupported !== "function") {
    return "";
  }
  for (const mime of PREFERRED_RECORDING_MIME_TYPES) {
    try {
      if (mediaRecorderClass.isTypeSupported(mime)) {
        return mime;
      }
    } catch {
      // ignore invalid codec query errors
    }
  }
  return "";
}

/**
 * Select the highest-priority audio-only MIME type supported by MediaRecorder.
 * Audio-only recordings are dramatically smaller than video and avoid upload
 * timeouts for long classroom sessions.
 */
export function selectSupportedAudioRecordingMimeType(mediaRecorderClass = typeof MediaRecorder !== "undefined" ? MediaRecorder : undefined) {
  if (!mediaRecorderClass || typeof mediaRecorderClass.isTypeSupported !== "function") {
    return "";
  }
  for (const mime of PREFERRED_AUDIO_RECORDING_MIME_TYPES) {
    try {
      if (mediaRecorderClass.isTypeSupported(mime)) {
        return mime;
      }
    } catch {
      // ignore invalid codec query errors
    }
  }
  return "";
}

/**
 * Reduce an RGBA pixel buffer to a small luminance signature used for cheap
 * near-duplicate frame detection.
 */
export function computeFrameSignature(rgba, sampleSize = 64) {
  if (!rgba || rgba.length < 4) return null;
  const pixelCount = Math.floor(rgba.length / 4);
  const stride = Math.max(1, Math.floor(pixelCount / Math.max(1, sampleSize)));
  const signature = [];
  for (let pixel = 0; pixel < pixelCount; pixel += stride) {
    const offset = pixel * 4;
    signature.push(Math.round((rgba[offset] + rgba[offset + 1] + rgba[offset + 2]) / 3));
  }
  return signature;
}

/**
 * Return true when two luminance signatures are effectively identical, so a
 * snapshot can be skipped to avoid storing duplicate frames.
 */
export function framesAreNearlyIdentical(previous, next, threshold = 4) {
  if (!previous || !next || previous.length === 0 || previous.length !== next.length) {
    return false;
  }
  let totalDiff = 0;
  for (let i = 0; i < previous.length; i += 1) {
    totalDiff += Math.abs(previous[i] - next[i]);
  }
  return totalDiff / previous.length <= threshold;
}

/**
 * Classify an incoming WebRTC remote track deterministically as "audio",
 * "screen", or "camera" using signaled stream/track IDs first, falling back
 * to track/stream state when signaling metadata is incomplete.
 */
export function classifyRemoteTrack({
  trackKind,
  trackId,
  streamId,
  remoteCameraStreamId,
  remoteScreenStreamId,
  remoteScreenTrackId,
  remoteScreenActive,
  existingCameraVideoCount = 0,
}) {
  if (trackKind === "audio") {
    return "audio";
  }

  if (remoteScreenTrackId && trackId && trackId === remoteScreenTrackId) {
    return "screen";
  }

  if (remoteScreenStreamId && streamId && streamId === remoteScreenStreamId) {
    return "screen";
  }

  if (remoteCameraStreamId && streamId && streamId === remoteCameraStreamId) {
    return "camera";
  }

  // If the peer signaled a known camera stream ID and this video belongs to a
  // different stream while screen sharing is active (or camera already exists),
  // route it to screen share.
  if (remoteCameraStreamId && streamId && streamId !== remoteCameraStreamId && remoteScreenActive) {
    return "screen";
  }

  if (remoteScreenActive && existingCameraVideoCount > 0) {
    return "screen";
  }

  if (existingCameraVideoCount === 0) {
    return "camera";
  }

  return "screen";
}

/**
 * Compute an aspect-ratio-preserving destination rectangle (contain mode) for
 * drawing a video feed inside a canvas region without clipping or stretching.
 */
export function computeAspectFitRect(srcWidth, srcHeight, dstX, dstY, dstWidth, dstHeight) {
  if (!srcWidth || !srcHeight || srcWidth <= 0 || srcHeight <= 0 || dstWidth <= 0 || dstHeight <= 0) {
    return { x: dstX, y: dstY, width: Math.max(0, dstWidth), height: Math.max(0, dstHeight) };
  }
  const srcRatio = srcWidth / srcHeight;
  const dstRatio = dstWidth / dstHeight;
  let width = dstWidth;
  let height = dstHeight;

  if (srcRatio > dstRatio) {
    height = dstWidth / srcRatio;
  } else {
    width = dstHeight * srcRatio;
  }

  return {
    x: dstX + (dstWidth - width) / 2,
    y: dstY + (dstHeight - height) / 2,
    width,
    height,
  };
}

/**
 * Compute the destination rectangle for a picture-in-picture overlay in the corner.
 * Defaults to bottom-right with standard margins and clamps cleanly to canvas bounds.
 */
export function computePipRect(
  canvasWidth,
  canvasHeight,
  pipWidth = 280,
  pipHeight = 158,
  margin = 20,
  position = "bottom-right"
) {
  const cw = Math.max(1, canvasWidth || 1280);
  const ch = Math.max(1, canvasHeight || 720);
  const w = Math.min(pipWidth, Math.max(1, cw - margin * 2));
  const h = Math.min(pipHeight, Math.max(1, ch - margin * 2));

  let x = cw - w - margin;
  let y = ch - h - margin;

  if (position === "bottom-left") {
    x = margin;
    y = ch - h - margin;
  } else if (position === "top-right") {
    x = cw - w - margin;
    y = margin;
  } else if (position === "top-left") {
    x = margin;
    y = margin;
  }

  return { x: Math.max(0, x), y: Math.max(0, y), width: w, height: h };
}

/**
 * Estimate the recording data rate in MB per minute given video and audio bitrates.
 */
export function estimateRecordingBitrate(videoBps = 800000, audioBps = 64000) {
  const totalBps = (Number(videoBps) || 0) + (Number(audioBps) || 0);
  const bytesPerSecond = totalBps / 8;
  const mbPerMinute = (bytesPerSecond * 60) / (1024 * 1024);
  return {
    totalBps,
    bytesPerSecond,
    mbPerMinute: Number(mbPerMinute.toFixed(2)),
  };
}

/**
 * Format elapsed recording seconds cleanly as MM:SS or HH:MM:SS.
 */
export function formatRecordingDuration(totalSeconds) {
  const safe = Math.max(0, Math.floor(Number(totalSeconds) || 0));
  const hours = Math.floor(safe / 3600);
  const mins = Math.floor((safe % 3600) / 60);
  const secs = safe % 60;
  const mm = String(mins).padStart(2, "0");
  const ss = String(secs).padStart(2, "0");
  if (hours > 0) {
    return `${String(hours).padStart(2, "0")}:${mm}:${ss}`;
  }
  return `${mm}:${ss}`;
}

/**
 * Build a safe, meaningful SkillSphere session notes PDF filename.
 */
export function resolveSessionNotesPdfFilename(skill, headerFilename) {
  if (headerFilename && typeof headerFilename === "string" && headerFilename.trim()) {
    return headerFilename.trim();
  }
  const cleaned = String(skill || "")
    .replace(/[^a-zA-Z0-9 _-]+/g, "")
    .trim()
    .replace(/\s+/g, "_");
  return cleaned ? `SkillSphere_${cleaned}_Session_Notes.pdf` : "SkillSphere_Session_Notes.pdf";
}

/**
 * Detect whether the current browser can capture the screen (getDisplayMedia).
 * Desktop browsers support this; most mobile browsers do not.
 */
export function isScreenShareSupported(nav = typeof navigator !== "undefined" ? navigator : undefined) {
  return Boolean(
    nav && nav.mediaDevices && typeof nav.mediaDevices.getDisplayMedia === "function"
  );
}

/**
 * Clamp a zoom scale into [min, max], rounding to two decimals to avoid drift.
 */
export function clampZoom(value, min = 1, max = 4) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return min;
  return Math.min(max, Math.max(min, Math.round(numeric * 100) / 100));
}

/**
 * Pick the next zoom level when zooming in/out by a fixed step.
 */
export function stepZoom(current, direction, step = 0.75, min = 1, max = 4) {
  const base = Number.isFinite(Number(current)) ? Number(current) : min;
  return clampZoom(base + (direction >= 0 ? step : -step), min, max);
}

/**
 * Calculate the root-mean-square (RMS) level from a time-domain byte buffer
 * (Uint8Array values 0-255 centered around 128) scaled into [0, 1].
 */
export function computeRmsLevel(dataArray, scale = 4.0) {
  if (!dataArray || dataArray.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < dataArray.length; i += 1) {
    const v = (dataArray[i] - 128) / 128;
    sum += v * v;
  }
  const rms = Math.sqrt(sum / dataArray.length);
  return Math.min(1, Math.max(0, rms * scale));
}

/**
 * Map browser DOMException error names and messages from getUserMedia / getDisplayMedia
 * to clear, actionable guidance for learners and teachers.
 */
export function mapMediaErrorToMessage(err) {
  if (!err) return "Unknown media error.";
  const name = typeof err === "string" ? err : err.name || "";
  const msg = typeof err === "object" ? err.message || "" : "";

  if (name === "NotAllowedError" || name === "PermissionDeniedError") {
    return "Microphone/camera access was denied. Please allow microphone access in your browser address bar.";
  }
  if (name === "NotFoundError" || name === "DevicesNotFoundError") {
    return "No microphone or camera was detected. Please connect an audio input device.";
  }
  if (name === "NotReadableError" || name === "TrackStartError") {
    return "Microphone is in use by another application or browser tab (e.g., ChatGPT voice, Zoom, or another browser window).";
  }
  if (name === "OverconstrainedError") {
    return "The selected audio device does not support the requested audio settings.";
  }
  if (name === "AbortError") {
    return "Media device request was aborted.";
  }
  if (name === "SecurityError") {
    return "Media capture requires a secure context (HTTPS or localhost).";
  }
  return msg || `Could not access media devices (${name || "Unknown error"}).`;
}

/**
 * Check whether an RTCPeerConnection has an active, live audio sender.
 */
export function hasAudioSender(pc) {
  if (!pc || typeof pc.getSenders !== "function") return false;
  try {
    const senders = pc.getSenders();
    return senders.some(
      (s) => s.track && s.track.kind === "audio" && s.track.readyState === "live"
    );
  } catch {
    return false;
  }
}

/**
 * Pure helper to safely attach a track to a MediaStream without duplicate tracks.
 * Returns true if track was added, false if already present or invalid.
 */
export function mergeRemoteStreams(stream, newTrack) {
  if (!stream || !newTrack) return false;
  const existingTracks = newTrack.kind === "audio" ? stream.getAudioTracks() : stream.getVideoTracks();
  if (existingTracks.some((t) => t.id === newTrack.id)) {
    return false;
  }
  stream.addTrack(newTrack);
  return true;
}

/**
 * Construct standard audio and video constraints with echo cancellation,
 * noise suppression, auto-gain control, and optional device selection.
 */
export function buildMediaConstraints({
  audioDeviceId,
  videoDeviceId,
  audioOnly = false,
  videoOnly = false,
} = {}) {
  const audio = videoOnly
    ? false
    : {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        ...(audioDeviceId ? { deviceId: { exact: audioDeviceId } } : {}),
      };
  const video = audioOnly
    ? false
    : {
        width: { ideal: 640 },
        height: { ideal: 480 },
        ...(videoDeviceId ? { deviceId: { exact: videoDeviceId } } : {}),
      };
  return { audio, video };
}

/**
 * Multi-stage media stream acquisition helper:
 * 1. Tries audio + video with high-quality audio processing constraints.
 * 2. If camera fails (NotFoundError, NotReadableError, OverconstrainedError), falls back to audio-only.
 * 3. If audio fails with contention (NotReadableError e.g. ChatGPT tab), falls back to video-only with warning.
 * Returns { stream, audioTrack, videoTrack, stage, error, warning }.
 */
export async function acquireMediaStream({
  mediaDevices = typeof navigator !== "undefined" ? navigator.mediaDevices : null,
  audioDeviceId,
  videoDeviceId,
  audioOnly = false,
  videoOnly = false,
} = {}) {
  if (!mediaDevices || typeof mediaDevices.getUserMedia !== "function") {
    return {
      stream: null,
      audioTrack: null,
      videoTrack: null,
      stage: "unsupported",
      error: new Error("getUserMedia is not supported in this browser or context."),
      warning: "Media devices unavailable in this browser context (requires HTTPS or localhost).",
    };
  }

  const initialConstraints = buildMediaConstraints({
    audioDeviceId,
    videoDeviceId,
    audioOnly,
    videoOnly,
  });

  try {
    const stream = await mediaDevices.getUserMedia(initialConstraints);
    return {
      stream,
      audioTrack: stream.getAudioTracks()[0] || null,
      videoTrack: stream.getVideoTracks()[0] || null,
      stage: audioOnly ? "audio-only" : videoOnly ? "video-only" : "full",
      error: null,
      warning: null,
    };
  } catch (firstErr) {
    if (audioOnly || videoOnly) {
      return {
        stream: null,
        audioTrack: null,
        videoTrack: null,
        stage: "failed",
        error: firstErr,
        warning: mapMediaErrorToMessage(firstErr),
      };
    }

    // Stage 2: Camera missing/busy -> fallback to audio-only
    if (
      firstErr.name === "NotFoundError" ||
      firstErr.name === "OverconstrainedError" ||
      firstErr.name === "NotReadableError"
    ) {
      try {
        const audioOnlyConstraints = buildMediaConstraints({ audioDeviceId, audioOnly: true });
        const audioStream = await mediaDevices.getUserMedia(audioOnlyConstraints);
        return {
          stream: audioStream,
          audioTrack: audioStream.getAudioTracks()[0] || null,
          videoTrack: null,
          stage: "audio-only",
          error: null,
          warning: "No camera detected — connected with microphone audio only.",
        };
      } catch (audioErr) {
        // Stage 3: Audio contention (NotReadableError) -> fallback to video-only
        if (audioErr.name === "NotReadableError" || firstErr.name === "NotReadableError") {
          try {
            const videoOnlyConstraints = buildMediaConstraints({ videoDeviceId, videoOnly: true });
            const videoStream = await mediaDevices.getUserMedia(videoOnlyConstraints);
            return {
              stream: videoStream,
              audioTrack: null,
              videoTrack: videoStream.getVideoTracks()[0] || null,
              stage: "video-only",
              error: audioErr,
              warning: "Microphone is in use by another tab or app (e.g. ChatGPT voice) — connected with camera only.",
            };
          } catch {}
        }
        return {
          stream: null,
          audioTrack: null,
          videoTrack: null,
          stage: "failed",
          error: audioErr,
          warning: mapMediaErrorToMessage(audioErr),
        };
      }
    }

    return {
      stream: null,
      audioTrack: null,
      videoTrack: null,
      stage: "failed",
      error: firstErr,
      warning: mapMediaErrorToMessage(firstErr),
    };
  }
}

