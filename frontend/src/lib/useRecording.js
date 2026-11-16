import { useState, useRef, useCallback, useEffect } from "react";
import { api } from "./api.js";
import { selectSupportedAudioRecordingMimeType } from "./liveClassroomUtils.mjs";

const CHUNK_TIMESLICE_MS = 10000;
const AUDIO_LEVEL_INTERVAL_MS = 250;

function recordingExtension(mimeType) {
  const mime = String(mimeType || "").toLowerCase();
  if (mime.includes("mp4")) return "mp4";
  if (mime.includes("ogg")) return "ogg";
  return "webm";
}

/**
 * useRecording — records the classroom audio as a single mixed track.
 *
 * Local microphone audio plus every remote/screen audio track are routed into
 * one AudioContext destination (`createMediaStreamSource` -> `createMediaStreamDestination`)
 * and the resulting stream is encoded with MediaRecorder.
 *
 * Audio is uploaded in ~10 second chunks so a dropped tab loses at most one
 * chunk. The server concatenates the chunks during finalize and runs ffprobe.
 */
export function useRecording({
  liveSessionId,
  isTeacher,
  localStreamRef,
  remoteCameraStreamRef,
  remoteAudioStreamRef,
  remoteScreenStreamRef,
  screenShareStreamRef,
  onRecordingStateChange,
}) {
  const [isRecording, setIsRecording] = useState(false);
  const [recordingStatus, setRecordingStatus] = useState("idle");
  const [recordingDuration, setRecordingDuration] = useState(0);
  const [recordingError, setRecordingError] = useState(null);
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
  const audioCtxRef = useRef(null);
  const audioDestRef = useRef(null);
  const audioSourcesRef = useRef(new Map());
  const combinedStreamRef = useRef(null);

  const uploadIdRef = useRef(null);
  const chunkIndexRef = useRef(0);
  const chunkQueueRef = useRef(Promise.resolve());
  const chunkUploadErrorRef = useRef(null);
  const chunkMimeRef = useRef("");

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
      try { audioCtxRef.current.close(); } catch {}
      audioCtxRef.current = null;
    }
    setAudioLevels({ mic: 0, tab: 0 });
  }, []);

  const readAudioLevel = useCallback(() => {
    if (audioSourcesRef.current.size === 0) return;
    let mic = 0;
    let tab = 0;
    audioSourcesRef.current.forEach((entry) => {
      try {
        entry.analyser.getByteTimeDomainData(entry.data);
        let sum = 0;
        for (let i = 0; i < entry.data.length; i += 1) {
          const value = (entry.data[i] - 128) / 128;
          sum += value * value;
        }
        const level = Math.min(1, Math.sqrt(sum / entry.data.length) * 4);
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
      if (!uploadId || !blob || blob.size === 0) return;
      const index = chunkIndexRef.current;
      chunkIndexRef.current += 1;
      const mime = chunkMimeRef.current || blob.type || "audio/webm";
      const ext = recordingExtension(mime);
      const fd = new FormData();
      fd.append("file", blob, `recording_chunk_${index}.${ext}`);
      fd.append("upload_id", uploadId);
      fd.append("chunk_index", String(index));
      fd.append("duration_seconds", String(Math.max(0, durationRef.current)));
      fd.append("content_type", mime);

      chunkQueueRef.current = chunkQueueRef.current
        .then(async () => {
          try {
            await api.uploadRecordingChunk(liveSessionId, fd, { keepalive: true });
          } catch (err) {
            chunkUploadErrorRef.current = err;
            console.warn("[Recording] chunk upload failed:", err);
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
    pendingBlobRef.current = null;
    chunksRef.current = [];
    durationRef.current = 0;
    setRecordingDuration(0);
    uploadIdRef.current = null;
    chunkIndexRef.current = 0;
    chunkQueueRef.current = Promise.resolve();
    chunkUploadErrorRef.current = null;

    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) {
        setRecordingError("Audio recording is not supported in this browser.");
        return false;
      }

      const audioCtx = new AudioCtx();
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

      const combinedStream = new MediaStream(audioTracks);
      combinedStreamRef.current = combinedStream;

      const mimeType = selectSupportedAudioRecordingMimeType();
      chunkMimeRef.current = mimeType || "audio/webm";
      let mr;
      try {
        mr = new MediaRecorder(combinedStream, {
          mimeType: mimeType || undefined,
          audioBitsPerSecond: 96000,
        });
      } catch (err) {
        console.warn("[Recording] Preferred audio mime unsupported, using default:", err);
        mr = new MediaRecorder(combinedStream);
        chunkMimeRef.current = mr.mimeType || combinedStream.getAudioTracks()[0]?.type || "audio/webm";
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
          "audio tracks:",
          audioTracks.length
        );
      };

      mr.start(CHUNK_TIMESLICE_MS);
      mediaRecorderRef.current = mr;
      startedAtRef.current = Date.now();
      setStatus("recording");
      console.log(
        "[Recording] capture started (mime=%s, tracks=%d)",
        mimeType || "default",
        audioTracks.length
      );

      audioSyncTimerRef.current = setInterval(syncAudioTracks, 1000);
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
  }, [isTeacher, syncAudioTracks, teardownPipelines, setStatus, enqueueChunk, readAudioLevel]);

  const stopRecording = useCallback(() => {
    if (stopPromiseRef.current) return stopPromiseRef.current;

    const promise = new Promise((resolve) => {
      const mr = mediaRecorderRef.current;
      if (!mr || mr.state === "inactive") {
        teardownPipelines();
        mediaRecorderRef.current = null;
        if (chunksRef.current.length > 0 && !pendingBlobRef.current) {
          pendingBlobRef.current = new Blob(chunksRef.current, { type: chunkMimeRef.current || "audio/webm" });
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

        const mime = mr.mimeType || chunkMimeRef.current || selectSupportedAudioRecordingMimeType() || "audio/webm";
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
  }, [teardownPipelines, setStatus]);

  const uploadRecording = useCallback(
    async (shareWithStudent = true, options = {}) => {
      let blob = pendingBlobRef.current;
      if (!blob && chunksRef.current.length > 0) {
        const mime = chunkMimeRef.current || selectSupportedAudioRecordingMimeType() || "audio/webm";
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
        await chunkQueueRef.current.catch(() => {});
        let result = null;

        if (uploadId && !chunkUploadErrorRef.current) {
          const fd = new FormData();
          fd.append("upload_id", uploadId);
          fd.append("duration_seconds", String(duration));
          fd.append("share_with_student", String(Boolean(shareWithStudent)));
          try {
            result = await api.finalizeRecording(liveSessionId, fd, options);
          } catch (err) {
            console.warn("[Recording] chunk finalize failed; falling back to full upload:", err);
            chunkUploadErrorRef.current = err;
          }
        }

        if (!result || result?.has_recording === false) {
          result = await uploadLegacy();
        }
        if (!result?.has_recording) {
          throw new Error("The server did not confirm the recording.");
        }

        console.log(
          "[Recording] upload complete: has_recording=%s duration=%s",
          result?.has_recording,
          result?.recording_duration_seconds
        );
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
    [liveSessionId, setStatus]
  );

  useEffect(() => {
    const flush = () => {
      if (statusRef.current !== "recording") return;
      try { mediaRecorderRef.current?.requestData?.(); } catch {}
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === "hidden") flush();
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
    recordedBlobUrl,
    audioLevels,
    startRecording,
    stopRecording,
    uploadRecording,
    clearRecordingError: () => setRecordingError(null),
  };
}
