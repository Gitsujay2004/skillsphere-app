import { useState, useRef, useCallback, useEffect } from "react";
import { api } from "./api.js";
import {
  selectSupportedRecordingMimeType,
  selectSupportedAudioRecordingMimeType,
  computeAspectFitRect,
  computePipRect,
  computeRmsLevel,
} from "./liveClassroomUtils.mjs";

const CHUNK_TIMESLICE_MS = 10000;
const AUDIO_LEVEL_INTERVAL_MS = 250;

const RECORDING_WIDTH = Number(import.meta.env?.VITE_RECORDING_WIDTH) || 1280;
const RECORDING_HEIGHT = Number(import.meta.env?.VITE_RECORDING_HEIGHT) || 720;
const RECORDING_FPS = Number(import.meta.env?.VITE_RECORDING_FPS) || 15;
const RECORDING_VIDEO_BPS = Number(import.meta.env?.VITE_RECORDING_VIDEO_BPS) || 800000;
const RECORDING_AUDIO_BPS = 64000;
const RECORDING_PIP = String(import.meta.env?.VITE_RECORDING_PIP ?? "true").toLowerCase() !== "false";

function recordingExtension(mimeType) {
  const mime = String(mimeType || "").toLowerCase();
  if (mime.includes("mp4")) return "mp4";
  if (mime.includes("ogg")) return "ogg";
  return "webm";
}

/**
 * useRecording — records the classroom video (screen/camera/whiteboard) and audio (mic + tab)
 * as a single synchronized video stream.
 *
 * Video:
 * - Hidden <canvas> compositor runs at RECORDING_WIDTH x RECORDING_HEIGHT @ RECORDING_FPS.
 * - Dynamic layout switches seamlessly between Screen Share (+ Camera PiP), Camera, and Whiteboard
 *   WITHOUT restarting MediaRecorder or dropping tracks.
 * - Drift-compensated frame loop keeps encoding alive even when the tab is running in the background.
 * - Fallback to audio-only if canvas.captureStream is unsupported or fails.
 *
 * Audio:
 * - Microphone + tab/screen audio mixed via AudioContext destination.
 *
 * Chunks:
 * - 10-second slices uploaded via resumable endpoint. Stops uploading gracefully on 413 payload limit.
 */
export function useRecording({
  liveSessionId,
  isTeacher,
  localStreamRef,
  remoteCameraStreamRef,
  remoteAudioStreamRef,
  remoteScreenStreamRef,
  screenShareStreamRef,
  sharedAudioCtxRef,
  onRecordingStateChange,
  mainTab = "screen",
  whiteboardRef,
}) {
  const [isRecording, setIsRecording] = useState(false);
  const [recordingStatus, setRecordingStatus] = useState("idle");
  const [recordingDuration, setRecordingDuration] = useState(0);
  const [recordingError, setRecordingError] = useState(null);
  const [recordingWarning, setRecordingWarning] = useState(null);
  const [recordingMode, setRecordingMode] = useState("video_audio");
  const [isTabHidden, setIsTabHidden] = useState(
    typeof document !== "undefined" ? document.visibilityState === "hidden" : false
  );
  const [recordedBlobUrl, setRecordedBlobUrl] = useState(null);
  const [audioLevels, setAudioLevels] = useState({ mic: 0, tab: 0 });

  const mediaRecorderRef = useRef(null);
  const chunksRef = useRef([]);
  const pendingBlobRef = useRef(null);
  const blobUrlRef = useRef(null);
  const statusRef = useRef("idle");
  const durationRef = useRef(0);
  const startedAtRef = useRef(null);
  const stopPromiseRef = useRef(null);

  const durationTimerRef = useRef(null);
  const audioSyncTimerRef = useRef(null);
  const audioLevelTimerRef = useRef(null);
  const compositorTimerRef = useRef(null);

  const audioCtxRef = useRef(null);
  const audioDestRef = useRef(null);
  const audioSourcesRef = useRef(new Map());
  const combinedStreamRef = useRef(null);

  // Hidden offscreen canvas & video elements
  const canvasRef = useRef(null);
  const cameraVideoRef = useRef(null);
  const screenVideoRef = useRef(null);

  const mainTabRef = useRef(mainTab);
  mainTabRef.current = mainTab;

  const uploadIdRef = useRef(null);
  const chunkIndexRef = useRef(0);
  const chunkQueueRef = useRef(Promise.resolve());
  const chunkUploadErrorRef = useRef(null);
  const chunkMimeRef = useRef("");
  const uploadStoppedRef = useRef(false);

  const setStatus = useCallback(
    (nextStatus) => {
      statusRef.current = nextStatus;
      setRecordingStatus(nextStatus);
      setIsRecording(nextStatus === "recording");
      if (onRecordingStateChange) {
        onRecordingStateChange(nextStatus, durationRef.current);
      }
    },
    [onRecordingStateChange]
  );

  const syncVideoFeeds = useCallback(() => {
    const cameraStream = localStreamRef?.current || remoteCameraStreamRef?.current;
    const screenStream = screenShareStreamRef?.current || remoteScreenStreamRef?.current;

    if (cameraVideoRef.current) {
      const hasCamTracks = Boolean(cameraStream && cameraStream.getVideoTracks().length > 0);
      if (hasCamTracks) {
        if (cameraVideoRef.current.srcObject !== cameraStream) {
          cameraVideoRef.current.srcObject = cameraStream;
          cameraVideoRef.current.play().catch(() => {});
        }
      } else {
        cameraVideoRef.current.srcObject = null;
      }
    }

    if (screenVideoRef.current) {
      const hasScreenTracks = Boolean(screenStream && screenStream.getVideoTracks().length > 0);
      if (hasScreenTracks) {
        if (screenVideoRef.current.srcObject !== screenStream) {
          screenVideoRef.current.srcObject = screenStream;
          screenVideoRef.current.play().catch(() => {});
        }
      } else {
        screenVideoRef.current.srcObject = null;
      }
    }
  }, [localStreamRef, remoteCameraStreamRef, screenShareStreamRef, remoteScreenStreamRef]);

  const drawCompositorFrame = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d", { alpha: false });
    if (!ctx) return;

    const width = RECORDING_WIDTH;
    const height = RECORDING_HEIGHT;

    // Fill base canvas with dark branding tone
    ctx.fillStyle = "#0f172a";
    ctx.fillRect(0, 0, width, height);

    const isWbTab = mainTabRef.current === "wb";
    const wbCanvas = whiteboardRef?.current?.getCanvas?.();
    const wbHasStrokes = Boolean(whiteboardRef?.current?.hasStrokes?.());

    const screenVideo = screenVideoRef.current;
    const screenStream = screenShareStreamRef?.current || remoteScreenStreamRef?.current;
    const hasScreen = Boolean(
      screenStream &&
      screenStream.getVideoTracks().some((t) => t.readyState === "live") &&
      screenVideo &&
      screenVideo.readyState >= 2
    );

    const cameraVideo = cameraVideoRef.current;
    const cameraStream = localStreamRef?.current || remoteCameraStreamRef?.current;
    const hasCamera = Boolean(
      cameraStream &&
      cameraStream.getVideoTracks().some((t) => t.readyState === "live") &&
      cameraVideo &&
      cameraVideo.readyState >= 2
    );

    // Layout priority:
    // 1. If whiteboard tab active and has strokes (or canvas is ready), draw whiteboard
    // 2. Else if screen sharing is active, draw screen share (+ optional camera PiP)
    // 3. Else if camera is active, draw camera letterboxed
    // 4. Else draw SkillSphere branded "Class in progress" placeholder
    if (isWbTab && wbCanvas && (wbHasStrokes || wbCanvas.width > 0)) {
      const rect = computeAspectFitRect(wbCanvas.width || width, wbCanvas.height || height, 0, 0, width, height);
      ctx.drawImage(wbCanvas, rect.x, rect.y, rect.width, rect.height);
    } else if (hasScreen) {
      const sw = screenVideo.videoWidth || width;
      const sh = screenVideo.videoHeight || height;
      const rect = computeAspectFitRect(sw, sh, 0, 0, width, height);
      ctx.drawImage(screenVideo, rect.x, rect.y, rect.width, rect.height);

      if (RECORDING_PIP && hasCamera) {
        const pip = computePipRect(width, height, 280, 158, 20, "bottom-right");
        ctx.save();
        ctx.beginPath();
        if (typeof ctx.roundRect === "function") {
          ctx.roundRect(pip.x, pip.y, pip.width, pip.height, 8);
        } else {
          ctx.rect(pip.x, pip.y, pip.width, pip.height);
        }
        ctx.clip();
        const cw = cameraVideo.videoWidth || 280;
        const ch = cameraVideo.videoHeight || 158;
        const cRect = computeAspectFitRect(cw, ch, pip.x, pip.y, pip.width, pip.height);
        ctx.fillStyle = "#1e293b";
        ctx.fillRect(pip.x, pip.y, pip.width, pip.height);
        ctx.drawImage(cameraVideo, cRect.x, cRect.y, cRect.width, cRect.height);
        ctx.restore();

        ctx.strokeStyle = "#475569";
        ctx.lineWidth = 2;
        if (typeof ctx.roundRect === "function") {
          ctx.beginPath();
          ctx.roundRect(pip.x, pip.y, pip.width, pip.height, 8);
          ctx.stroke();
        } else {
          ctx.strokeRect(pip.x, pip.y, pip.width, pip.height);
        }
      }
    } else if (hasCamera) {
      const cw = cameraVideo.videoWidth || width;
      const ch = cameraVideo.videoHeight || height;
      const rect = computeAspectFitRect(cw, ch, 0, 0, width, height);
      ctx.drawImage(cameraVideo, rect.x, rect.y, rect.width, rect.height);
    } else {
      // Branded placeholder frame
      ctx.fillStyle = "#1e293b";
      ctx.fillRect(width * 0.2, height * 0.25, width * 0.6, height * 0.5);

      ctx.fillStyle = "#6366f1";
      ctx.beginPath();
      ctx.arc(width / 2, height / 2 - 25, 34, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = "#ffffff";
      ctx.font = "bold 24px Inter, system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("SkillSphere", width / 2, height / 2 + 35);

      ctx.fillStyle = "#94a3b8";
      ctx.font = "15px Inter, system-ui, sans-serif";
      ctx.fillText("Class in progress • Recording active", width / 2, height / 2 + 65);
    }
  }, [whiteboardRef]);

  const teardownPipelines = useCallback(() => {
    if (durationTimerRef.current) {
      clearInterval(durationTimerRef.current);
      durationTimerRef.current = null;
    }
    if (audioSyncTimerRef.current) {
      clearInterval(audioSyncTimerRef.current);
      audioSyncTimerRef.current = null;
    }
    if (audioLevelTimerRef.current) {
      clearInterval(audioLevelTimerRef.current);
      audioLevelTimerRef.current = null;
    }
    if (compositorTimerRef.current) {
      clearInterval(compositorTimerRef.current);
      compositorTimerRef.current = null;
    }
    if (combinedStreamRef.current) {
      combinedStreamRef.current.getTracks().forEach((t) => {
        try { t.stop(); } catch {}
      });
      combinedStreamRef.current = null;
    }
    audioSourcesRef.current.forEach((entry) => {
      try { entry.node.disconnect(); } catch {}
      try { entry.analyser?.disconnect(); } catch {}
    });
    audioSourcesRef.current.clear();
    audioDestRef.current = null;
    if (audioCtxRef.current) {
      if (sharedAudioCtxRef?.current !== audioCtxRef.current) {
        try { audioCtxRef.current.close(); } catch {}
      }
      audioCtxRef.current = null;
    }
    if (cameraVideoRef.current) {
      cameraVideoRef.current.srcObject = null;
    }
    if (screenVideoRef.current) {
      screenVideoRef.current.srcObject = null;
    }
    setAudioLevels({ mic: 0, tab: 0 });
  }, [sharedAudioCtxRef]);

  const readAudioLevel = useCallback(() => {
    if (audioSourcesRef.current.size === 0) return;
    let mic = 0;
    let tab = 0;
    audioSourcesRef.current.forEach((entry) => {
      try {
        entry.analyser.getByteTimeDomainData(entry.data);
        const level = computeRmsLevel(entry.data, 4);
        if (entry.kind === "mic") mic = Math.max(mic, level);
        else tab = Math.max(tab, level);
      } catch {}
    });
    setAudioLevels((prev) => {
      if (Math.abs(prev.mic - mic) < 0.02 && Math.abs(prev.tab - tab) < 0.02) return prev;
      return { mic, tab };
    });
  }, []);

  const syncAudioTracks = useCallback(() => {
    const ctx = audioCtxRef.current;
    const dest = audioDestRef.current;
    if (!ctx || !dest || ctx.state === "closed") return;
    if (ctx.state === "suspended") {
      try { ctx.resume(); } catch {}
    }

    const candidates = [];
    const addTracks = (stream, kind) => {
      (stream?.getAudioTracks?.() || []).forEach((track) => candidates.push({ track, kind }));
    };
    addTracks(localStreamRef?.current, "mic");
    addTracks(remoteAudioStreamRef?.current, "tab");
    addTracks(remoteCameraStreamRef?.current, "tab");
    addTracks(remoteScreenStreamRef?.current, "tab");
    addTracks(screenShareStreamRef?.current, "tab");

    const liveIds = new Set();
    for (const { track, kind } of candidates) {
      if (!track || track.readyState !== "live") continue;
      liveIds.add(track.id);
      if (audioSourcesRef.current.has(track.id)) continue;
      try {
        const srcNode = ctx.createMediaStreamSource(new MediaStream([track]));
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 256;
        srcNode.connect(dest);
        srcNode.connect(analyser);
        audioSourcesRef.current.set(track.id, {
          node: srcNode,
          analyser,
          data: new Uint8Array(analyser.fftSize),
          kind,
        });
        console.log("[Recording] mixed audio track:", kind, track.id, track.label || "");
      } catch (err) {
        console.warn("[Recording] Could not attach audio track:", err);
      }
    }

    for (const [trackId, entry] of audioSourcesRef.current.entries()) {
      if (liveIds.has(trackId)) continue;
      try { entry.node.disconnect(); } catch {}
      try { entry.analyser?.disconnect(); } catch {}
      audioSourcesRef.current.delete(trackId);
    }
  }, [localStreamRef, remoteCameraStreamRef, remoteAudioStreamRef, remoteScreenStreamRef, screenShareStreamRef]);

  const enqueueChunk = useCallback(
    (blob) => {
      const uploadId = uploadIdRef.current;
      if (!uploadId || !blob || blob.size === 0 || uploadStoppedRef.current) return;
      const index = chunkIndexRef.current;
      chunkIndexRef.current += 1;
      const mime = chunkMimeRef.current || blob.type || "video/webm";
      const ext = recordingExtension(mime);
      const fd = new FormData();
      fd.append("file", blob, `recording_chunk_${index}.${ext}`);
      fd.append("upload_id", uploadId);
      fd.append("chunk_index", String(index));
      fd.append("duration_seconds", String(Math.max(0, durationRef.current)));
      fd.append("content_type", mime);

      chunkQueueRef.current = chunkQueueRef.current
        .then(async () => {
          if (uploadStoppedRef.current) return;
          try {
            await api.uploadRecordingChunk(liveSessionId, fd, { silent: true });
          } catch (err) {
            chunkUploadErrorRef.current = err;
            console.warn("[Recording] chunk upload failed:", err);
            const status = err?.status || err?.response?.status;
            if (status === 413) {
              uploadStoppedRef.current = true;
              setRecordingWarning("Session recording reached the maximum size cap (1 GB). Further upload stopped to protect server limits, classroom continues.");
            }
          }
        })
        .catch(() => {});
    },
    [liveSessionId]
  );

  const startRecording = useCallback(async () => {
    if (!isTeacher) return false;
    if (statusRef.current === "recording") return true;
    if (statusRef.current === "uploading") return false;
    if (typeof MediaRecorder === "undefined") {
      setRecordingError("Recording is not supported in this browser.");
      return false;
    }

    setRecordingError(null);
    setRecordingWarning(null);
    pendingBlobRef.current = null;
    chunksRef.current = [];
    durationRef.current = 0;
    setRecordingDuration(0);
    uploadIdRef.current = null;
    chunkIndexRef.current = 0;
    chunkQueueRef.current = Promise.resolve();
    chunkUploadErrorRef.current = null;
    uploadStoppedRef.current = false;

    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) {
        setRecordingError("Audio recording is not supported in this browser.");
        return false;
      }

      let audioCtx = sharedAudioCtxRef?.current;
      if (!audioCtx || audioCtx.state === "closed") {
        audioCtx = new AudioCtx();
        if (sharedAudioCtxRef) sharedAudioCtxRef.current = audioCtx;
      }
      if (audioCtx.state === "suspended") {
        try { await audioCtx.resume(); } catch {}
      }
      const dest = audioCtx.createMediaStreamDestination();

      try {
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        gain.gain.value = 0;
        osc.connect(gain);
        gain.connect(dest);
        osc.start();
      } catch {}

      audioCtxRef.current = audioCtx;
      audioDestRef.current = dest;
      syncAudioTracks();

      const audioTracks = dest.stream.getAudioTracks();
      if (audioTracks.length === 0) {
        teardownPipelines();
        setRecordingError("No audio stream available to record.");
        return false;
      }

      // Initialize hidden canvas & video elements if not present
      if (!canvasRef.current && typeof document !== "undefined") {
        const c = document.createElement("canvas");
        c.width = RECORDING_WIDTH;
        c.height = RECORDING_HEIGHT;
        canvasRef.current = c;
      }
      if (!cameraVideoRef.current && typeof document !== "undefined") {
        const v = document.createElement("video");
        v.muted = true;
        v.playsInline = true;
        v.autoplay = true;
        cameraVideoRef.current = v;
      }
      if (!screenVideoRef.current && typeof document !== "undefined") {
        const v = document.createElement("video");
        v.muted = true;
        v.playsInline = true;
        v.autoplay = true;
        screenVideoRef.current = v;
      }

      syncVideoFeeds();

      // Start drift-compensated compositor frame loop
      drawCompositorFrame();
      const intervalMs = Math.round(1000 / RECORDING_FPS);
      compositorTimerRef.current = setInterval(() => {
        drawCompositorFrame();
      }, intervalMs);

      // Attempt to capture video track from canvas
      let videoTrack = null;
      let activeMode = "video_audio";
      const canvas = canvasRef.current;
      if (canvas && typeof canvas.captureStream === "function") {
        try {
          const canvasStream = canvas.captureStream(RECORDING_FPS);
          videoTrack = canvasStream?.getVideoTracks?.()[0] || null;
        } catch (err) {
          console.warn("[Recording] canvas.captureStream failed:", err);
        }
      }

      const tracksToRecord = [];
      if (videoTrack) {
        tracksToRecord.push(videoTrack);
        tracksToRecord.push(...audioTracks);
        activeMode = "video_audio";
      } else {
        // Fallback to audio only
        tracksToRecord.push(...audioTracks);
        activeMode = "audio_fallback";
        setRecordingWarning("Video compositing is not supported in this browser; recording audio only.");
      }
      setRecordingMode(activeMode);

      const combinedStream = new MediaStream(tracksToRecord);
      combinedStreamRef.current = combinedStream;

      const mimeType = activeMode === "video_audio"
        ? selectSupportedRecordingMimeType()
        : selectSupportedAudioRecordingMimeType();

      chunkMimeRef.current = mimeType || (activeMode === "video_audio" ? "video/webm" : "audio/webm");

      let mr;
      const mrOptions = {
        mimeType: mimeType || undefined,
        audioBitsPerSecond: RECORDING_AUDIO_BPS,
      };
      if (activeMode === "video_audio") {
        mrOptions.videoBitsPerSecond = RECORDING_VIDEO_BPS;
      }

      try {
        mr = new MediaRecorder(combinedStream, mrOptions);
      } catch (err) {
        console.warn("[Recording] Preferred MIME unsupported, falling back to default MediaRecorder:", err);
        mr = new MediaRecorder(combinedStream);
        chunkMimeRef.current = mr.mimeType || (activeMode === "video_audio" ? "video/webm" : "audio/webm");
      }

      uploadIdRef.current = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;

      mr.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) {
          chunksRef.current.push(e.data);
          enqueueChunk(e.data);
          console.log("[Recording] chunk:", e.data.size, "bytes");
        }
      };

      mr.onerror = (e) => {
        console.error("[Recording] MediaRecorder error:", e.error || e);
        setRecordingError("Recording encountered a media encoder error.");
      };

      mr.onstart = () => {
        console.log(
          "[Recording] MediaRecorder started:",
          mr.mimeType || mimeType || "default",
          "tracks:",
          tracksToRecord.length,
          "mode:",
          activeMode
        );
      };

      mr.start(CHUNK_TIMESLICE_MS);
      mediaRecorderRef.current = mr;
      startedAtRef.current = Date.now();
      setStatus("recording");

      audioSyncTimerRef.current = setInterval(() => {
        syncAudioTracks();
        syncVideoFeeds();
      }, 1000);
      audioLevelTimerRef.current = setInterval(readAudioLevel, AUDIO_LEVEL_INTERVAL_MS);
      durationTimerRef.current = setInterval(() => {
        if (!startedAtRef.current) return;
        const secs = Math.floor((Date.now() - startedAtRef.current) / 1000);
        durationRef.current = secs;
        setRecordingDuration(secs);
      }, 1000);

      return true;
    } catch (err) {
      console.error("[Recording] Failed to start:", err);
      teardownPipelines();
      setRecordingError(err.message || "Could not start recording.");
      setStatus("error");
      return false;
    }
  }, [
    isTeacher,
    syncAudioTracks,
    syncVideoFeeds,
    drawCompositorFrame,
    teardownPipelines,
    setStatus,
    enqueueChunk,
    readAudioLevel,
    sharedAudioCtxRef,
  ]);

  const stopRecording = useCallback(() => {
    if (stopPromiseRef.current) return stopPromiseRef.current;

    const promise = new Promise((resolve) => {
      const mr = mediaRecorderRef.current;
      if (!mr || mr.state === "inactive") {
        teardownPipelines();
        mediaRecorderRef.current = null;
        if (chunksRef.current.length > 0 && !pendingBlobRef.current) {
          pendingBlobRef.current = new Blob(chunksRef.current, {
            type: chunkMimeRef.current || (recordingMode === "video_audio" ? "video/webm" : "audio/webm"),
          });
        }
        if (statusRef.current === "recording") setStatus("idle");
        stopPromiseRef.current = null;
        resolve(pendingBlobRef.current);
        return;
      }

      setStatus("stopping");
      if (startedAtRef.current) {
        const secs = Math.max(durationRef.current, Math.floor((Date.now() - startedAtRef.current) / 1000));
        durationRef.current = secs;
        setRecordingDuration(secs);
      }

      let finished = false;
      const finalize = () => {
        if (finished) return;
        finished = true;
        mr.removeEventListener("stop", finalize);
        clearTimeout(timeoutId);

        const mime = mr.mimeType || chunkMimeRef.current || (recordingMode === "video_audio" ? "video/webm" : "audio/webm");
        const blob = chunksRef.current.length > 0
          ? new Blob(chunksRef.current, { type: mime })
          : pendingBlobRef.current;
        pendingBlobRef.current = blob || null;
        console.log(
          "[Recording] stopped: chunks=%d, blob=%s bytes, duration=%ss, mime=%s",
          chunksRef.current.length,
          blob?.size || 0,
          durationRef.current,
          mime
        );
        mediaRecorderRef.current = null;
        teardownPipelines();
        setStatus("idle");
        stopPromiseRef.current = null;
        resolve(pendingBlobRef.current);
      };

      const timeoutId = setTimeout(finalize, 4000);
      mr.addEventListener("stop", finalize);

      try {
        if (mr.state === "recording" && typeof mr.requestData === "function") {
          try { mr.requestData(); } catch {}
        }
        mr.stop();
      } catch (err) {
        console.error("[Recording] Failed to stop:", err);
        finalize();
      }
    });

    stopPromiseRef.current = promise;
    return promise;
  }, [teardownPipelines, setStatus, recordingMode]);

  const uploadRecording = useCallback(
    async (shareWithStudent = true, options = {}) => {
      let blob = pendingBlobRef.current;
      if (!blob && chunksRef.current.length > 0) {
        const mime = chunkMimeRef.current || (recordingMode === "video_audio" ? "video/webm" : "audio/webm");
        blob = new Blob(chunksRef.current, { type: mime });
      }
      if (!blob || blob.size < 500) {
        console.warn("[Recording] nothing to upload (blob size:", blob?.size || 0, ")");
        chunksRef.current = [];
        pendingBlobRef.current = null;
        return null;
      }

      setStatus("uploading");
      const uploadId = uploadIdRef.current;
      const duration = Math.max(1, durationRef.current || 1);
      const ext = recordingExtension(blob.type || chunkMimeRef.current);

      const clearPending = () => {
        chunksRef.current = [];
        pendingBlobRef.current = null;
        uploadIdRef.current = null;
        chunkIndexRef.current = 0;
        chunkUploadErrorRef.current = null;
        chunkQueueRef.current = Promise.resolve();
        uploadStoppedRef.current = false;
        if (blobUrlRef.current) {
          URL.revokeObjectURL(blobUrlRef.current);
          blobUrlRef.current = null;
        }
        setRecordedBlobUrl(null);
      };

      const uploadLegacy = async () => {
        const fd = new FormData();
        fd.append("file", blob, `recording.${ext}`);
        fd.append("duration_seconds", String(duration));
        fd.append("share_with_student", String(Boolean(shareWithStudent)));
        if (uploadId) fd.append("upload_id", uploadId);
        console.log(
          "[Recording] uploading full fallback: session=%s size=%d type=%s duration=%ss",
          liveSessionId,
          blob.size,
          blob.type,
          duration
        );
        return api.uploadRecording(liveSessionId, fd, options);
      };

      try {
        await Promise.race([
          chunkQueueRef.current,
          new Promise((_, reject) => setTimeout(() => reject(new Error("Chunk queue flush timed out")), 15000)),
        ]).catch((err) => {
          console.warn("[Recording] chunk queue flush error (continuing finalize):", err);
        });

        let result = null;
        if (uploadId && chunkIndexRef.current > 0) {
          try {
            const fd = new FormData();
            fd.append("upload_id", uploadId);
            fd.append("duration_seconds", String(duration));
            fd.append("share_with_student", String(Boolean(shareWithStudent)));
            if (uploadStoppedRef.current) {
              fd.append("partial", "true");
            }
            console.log(
              "[Recording] finalizing chunked recording: session=%s upload_id=%s chunks=%d duration=%ss",
              liveSessionId,
              uploadId,
              chunkIndexRef.current,
              duration
            );
            result = await api.finalizeRecording(liveSessionId, fd, { ...options, silent: true });
          } catch (finalizeErr) {
            console.warn("[Recording] finalize failed, falling back to full upload:", finalizeErr);
            result = await uploadLegacy();
          }
        } else {
          result = await uploadLegacy();
        }

        clearPending();
        setRecordingError(null);
        setStatus("saved");
        return result;
      } catch (err) {
        console.error("[Recording] Upload failed:", err);
        const fallbackUrl = URL.createObjectURL(blob);
        if (blobUrlRef.current) URL.revokeObjectURL(blobUrlRef.current);
        blobUrlRef.current = fallbackUrl;
        setRecordedBlobUrl(fallbackUrl);
        setRecordingError(err.message || "Recording upload failed; local backup ready to download.");
        setStatus("error");
        return null;
      }
    },
    [liveSessionId, setStatus, recordingMode]
  );

  useEffect(() => {
    const flush = () => {
      if (statusRef.current !== "recording") return;
      try { mediaRecorderRef.current?.requestData?.(); } catch {}
    };
    const onVisibilityChange = () => {
      const hidden = document.visibilityState === "hidden";
      setIsTabHidden(hidden);
      if (hidden) flush();
    };
    window.addEventListener("pagehide", flush);
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      window.removeEventListener("pagehide", flush);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, []);

  useEffect(() => {
    return () => {
      const mr = mediaRecorderRef.current;
      if (mr && mr.state !== "inactive") {
        try { mr.stop(); } catch {}
      }
      teardownPipelines();
      if (blobUrlRef.current) {
        URL.revokeObjectURL(blobUrlRef.current);
        blobUrlRef.current = null;
      }
    };
  }, [teardownPipelines]);

  return {
    isRecording,
    recordingStatus,
    recordingDuration,
    recordingError,
    recordingWarning,
    recordingMode,
    isTabHidden,
    recordedBlobUrl,
    audioLevels,
    startRecording,
    stopRecording,
    uploadRecording,
    clearRecordingError: () => setRecordingError(null),
    clearRecordingWarning: () => setRecordingWarning(null),
  };
}
