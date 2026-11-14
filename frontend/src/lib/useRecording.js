import { useState, useRef, useCallback, useEffect } from "react";
import { api } from "./api.js";
import { selectSupportedAudioRecordingMimeType } from "./liveClassroomUtils.mjs";

/**
 * useRecording — records the classroom audio as a single mixed track.
 *
 * Local microphone audio plus every remote/screen audio track are routed into
 * one AudioContext destination (`createMediaStreamSource` -> `createMediaStreamDestination`)
 * and the resulting stream is encoded with MediaRecorder.
 *
 * Audio-only (Opus) keeps long sessions small and reliable to upload. The raw
 * recording is only ever sent to the backend notes pipeline — never served back
 * to a normal frontend user.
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
  const audioCtxRef = useRef(null);
  const audioDestRef = useRef(null);
  const audioSourcesRef = useRef(new Map());
  const combinedStreamRef = useRef(null);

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
    if (combinedStreamRef.current) {
      combinedStreamRef.current.getTracks().forEach((t) => {
        try { t.stop(); } catch {}
      });
      combinedStreamRef.current = null;
    }
    audioSourcesRef.current.forEach((node) => {
      try { node.disconnect(); } catch {}
    });
    audioSourcesRef.current.clear();
    audioDestRef.current = null;
    if (audioCtxRef.current) {
      try { audioCtxRef.current.close(); } catch {}
      audioCtxRef.current = null;
    }
  }, []);

  const syncAudioTracks = useCallback(() => {
    const ctx = audioCtxRef.current;
    const dest = audioDestRef.current;
    if (!ctx || !dest || ctx.state === "closed") return;
    if (ctx.state === "suspended") {
      try { ctx.resume(); } catch {}
    }

    const candidateTracks = [
      ...(localStreamRef?.current?.getAudioTracks?.() || []),
      ...(remoteAudioStreamRef?.current?.getAudioTracks?.() || []),
      ...(remoteCameraStreamRef?.current?.getAudioTracks?.() || []),
      ...(remoteScreenStreamRef?.current?.getAudioTracks?.() || []),
      ...(screenShareStreamRef?.current?.getAudioTracks?.() || []),
    ];

    const seen = new Set();
    for (const track of candidateTracks) {
      if (!track || track.readyState !== "live") continue;
      if (seen.has(track.id)) continue;
      seen.add(track.id);
      if (audioSourcesRef.current.has(track.id)) continue;
      try {
        const singleStream = new MediaStream([track]);
        const srcNode = ctx.createMediaStreamSource(singleStream);
        srcNode.connect(dest);
        audioSourcesRef.current.set(track.id, srcNode);
        console.log("[Recording] mixed audio track:", track.kind, track.id, track.label || "");
      } catch (err) {
        console.warn("[Recording] Could not attach audio track:", err);
      }
    }
  }, [localStreamRef, remoteCameraStreamRef, remoteAudioStreamRef, remoteScreenStreamRef, screenShareStreamRef]);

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

      // Continuous silent carrier keeps the encoder timeline alive even when
      // both microphones are momentarily silent.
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
      let mr;
      try {
        mr = new MediaRecorder(combinedStream, {
          mimeType: mimeType || undefined,
          audioBitsPerSecond: 96000,
        });
      } catch (err) {
        console.warn("[Recording] Preferred audio mime unsupported, using default:", err);
        mr = new MediaRecorder(combinedStream);
      }

      mr.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) {
          chunksRef.current.push(e.data);
          const total = chunksRef.current.reduce((sum, c) => sum + c.size, 0);
          console.log("[Recording] chunk:", e.data.size, "bytes (total:", total, ")");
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

      mr.start(1000);
      mediaRecorderRef.current = mr;
      startedAtRef.current = Date.now();
      setStatus("recording");
      console.log(
        "[Recording] capture started (mime=%s, tracks=%d)",
        mimeType || "default",
        audioTracks.length
      );

      audioSyncTimerRef.current = setInterval(syncAudioTracks, 1000);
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
  }, [isTeacher, syncAudioTracks, teardownPipelines, setStatus]);

  const stopRecording = useCallback(() => {
    if (stopPromiseRef.current) return stopPromiseRef.current;

    const promise = new Promise((resolve) => {
      const mr = mediaRecorderRef.current;
      if (!mr || mr.state === "inactive") {
        teardownPipelines();
        mediaRecorderRef.current = null;
        if (chunksRef.current.length > 0 && !pendingBlobRef.current) {
          pendingBlobRef.current = new Blob(chunksRef.current, { type: "audio/webm" });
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

        const mime = mr.mimeType || selectSupportedAudioRecordingMimeType() || "audio/webm";
        const blob = chunksRef.current.length > 0 ? new Blob(chunksRef.current, { type: mime }) : pendingBlobRef.current;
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
        const mime = mediaRecorderRef.current?.mimeType || selectSupportedAudioRecordingMimeType() || "audio/webm";
        blob = new Blob(chunksRef.current, { type: mime });
      }
      if (!blob || blob.size < 500) {
        console.warn("[Recording] nothing to upload (blob size:", blob?.size || 0, ")");
        chunksRef.current = [];
        pendingBlobRef.current = null;
        return null;
      }

      setStatus("uploading");
      const fd = new FormData();
      const ext = blob.type.includes("mp4") ? "mp4" : blob.type.includes("ogg") ? "ogg" : "webm";
      fd.append("file", blob, `recording.${ext}`);
      fd.append("duration_seconds", String(Math.max(1, durationRef.current || 1)));
      fd.append("share_with_student", String(Boolean(shareWithStudent)));

      console.log(
        "[Recording] uploading: session=%s size=%d type=%s duration=%ss",
        liveSessionId,
        blob.size,
        blob.type,
        durationRef.current
      );

      try {
        const result = await api.uploadRecording(liveSessionId, fd, options);
        console.log(
          "[Recording] upload complete: has_recording=%s duration=%s",
          result?.has_recording,
          result?.recording_duration_seconds
        );
        chunksRef.current = [];
        pendingBlobRef.current = null;
        if (blobUrlRef.current) {
          URL.revokeObjectURL(blobUrlRef.current);
          blobUrlRef.current = null;
        }
        setRecordedBlobUrl(null);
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
    startRecording,
    stopRecording,
    uploadRecording,
    clearRecordingError: () => setRecordingError(null),
  };
}
