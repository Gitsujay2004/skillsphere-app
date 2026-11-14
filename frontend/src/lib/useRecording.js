import { useRef, useCallback, useEffect } from "react";
import { api } from "./api.js";

/**
 * useRecording — manages MediaRecorder for live classroom recording.
 *
 * Records the remote video stream (student's view of the teacher) combined
 * with the local audio track (teacher's microphone), producing a single
 * video+audio WebM file suitable for session review.
 *
 * Usage:
 *   const { isRecording, recordingStatus, startRecording, stopRecording, uploadRecording } = useRecording(liveSessionId, remoteVideoRef, localStreamRef, isTeacher);
 *
 * startRecording() begins capturing when the teacher starts the class.
 * stopRecording() + uploadRecording() are called when the class ends.
 */
export function useRecording(liveSessionId, remoteVideoRef, localStreamRef, isTeacher) {
  const mediaRecorderRef = useRef(null);
  const chunksRef = useRef([]);
  const blobUrlRef = useRef(null);
  const statusRef = useRef("idle");

  const getSupportedMimeType = useCallback(() => {
    const types = [
      "video/webm;codecs=vp9,opus",
      "video/webm;codecs=vp8,opus",
      "video/webm;codecs=vp9",
      "video/webm;codecs=vp8",
      "video/webm",
    ];
    for (const type of types) {
      if (typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported(type)) {
        return type;
      }
    }
    return "";
  }, []);

  const startRecording = useCallback(() => {
    if (!isTeacher || statusRef.current === "recording") return;

    const remoteVideo = remoteVideoRef?.current;
    if (!remoteVideo?.srcObject) return;

    const remoteStream = remoteVideo.srcObject;
    const tracks = [...remoteStream.getVideoTracks()];

    // mix local audio into the recording so both voices are captured
    const localStream = localStreamRef?.current;
    if (localStream) {
      tracks.push(...localStream.getAudioTracks());
    }

    if (tracks.length === 0) return;

    const combinedStream = new MediaStream(tracks);
    const mimeType = getSupportedMimeType();

    try {
      const mr = new MediaRecorder(combinedStream, {
        mimeType: mimeType || undefined,
        videoBitsPerSecond: 2500000,
      });

      chunksRef.current = [];
      mr.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) {
          chunksRef.current.push(e.data);
        }
      };

      mr.onerror = (e) => {
        console.error("[Recording] MediaRecorder error:", e.error);
      };

      mr.start(1000); // collect in 1-second chunks
      mediaRecorderRef.current = mr;
      statusRef.current = "recording";
    } catch (err) {
      console.error("[Recording] Failed to start:", err);
    }
  }, [isTeacher, remoteVideoRef, localStreamRef, getSupportedMimeType]);

  const stopRecording = useCallback(() => {
    return new Promise((resolve) => {
      const mr = mediaRecorderRef.current;
      if (!mr || mr.state === "inactive") {
        statusRef.current = "idle";
        resolve();
        return;
      }
      const onStop = () => {
        mr.removeEventListener("stop", onStop);
        statusRef.current = "idle";
        resolve();
      };
      mr.addEventListener("stop", onStop);
      try {
        mr.stop();
      } catch (err) {
        mr.removeEventListener("stop", onStop);
        console.error("[Recording] Failed to stop:", err);
        statusRef.current = "idle";
        resolve();
      }
    });
  }, []);

  const uploadRecording = useCallback(async () => {
    if (chunksRef.current.length === 0) return null;

    const blob = new Blob(chunksRef.current, { type: mediaRecorderRef.current?.mimeType || "video/webm" });
    chunksRef.current = [];

    if (blob.size < 1000) return null; // too small to be meaningful

    const fd = new FormData();
    fd.append("file", blob, "recording.webm");

    try {
      const result = await api.uploadRecording(liveSessionId, fd);
      if (blobUrlRef.current) URL.revokeObjectURL(blobUrlRef.current);
      blobUrlRef.current = null;
      return result;
    } catch (err) {
      console.error("[Recording] Upload failed:", err);
      // save blob URL as fallback so teacher can still download
      blobUrlRef.current = URL.createObjectURL(blob);
      return null;
    }
  }, [liveSessionId]);

  // cleanup on unmount
  useEffect(() => {
    return () => {
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
        try { mediaRecorderRef.current.stop(); } catch {}
      }
      if (blobUrlRef.current) URL.revokeObjectURL(blobUrlRef.current);
    };
  }, []);

  return {
    isRecording: statusRef.current === "recording",
    recordingStatus: statusRef.current,
    startRecording,
    stopRecording,
    uploadRecording,
    blobUrl: blobUrlRef,
  };
}
