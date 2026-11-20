import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../lib/api.js";
import { triggerDownload } from "../lib/downloadFilename.mjs";
import { resolveSessionNotesPdfFilename } from "../lib/liveClassroomUtils.mjs";
import {
  getNotesButtonState,
  notesErrorMessage,
  shouldPollNotes,
} from "../lib/notesStatus.mjs";

const POLL_INTERVAL_MS = 4000;

export function useNotesDownload(liveSessionId, { enabled = true, skill = "" } = {}) {
  const [statusData, setStatusData] = useState(null);
  const [downloading, setDownloading] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState(null);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const startTimeRef = useRef(null);
  const mountedRef = useRef(true);

  const refreshStatus = useCallback(async () => {
    if (!liveSessionId) return null;
    try {
      const data = await api.getSessionNotesStatus(liveSessionId);
      if (mountedRef.current) {
        setStatusData(data);
        setError((current) => (current?.status === 409 ? null : current));
      }
      return data;
    } catch (err) {
      if (mountedRef.current) setError(err);
      return null;
    }
  }, [liveSessionId]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!enabled || !liveSessionId) return;
    refreshStatus();
  }, [enabled, liveSessionId, refreshStatus]);

  useEffect(() => {
    const isWorking = statusData?.status === "queued" || statusData?.status === "processing";
    if (isWorking) {
      if (!startTimeRef.current) {
        startTimeRef.current = Date.now();
      }
      const interval = setInterval(() => {
        if (startTimeRef.current && mountedRef.current) {
          setElapsedSeconds(Math.floor((Date.now() - startTimeRef.current) / 1000));
        }
      }, 1000);
      return () => clearInterval(interval);
    } else {
      startTimeRef.current = null;
      setElapsedSeconds(0);
    }
  }, [statusData?.status]);

  useEffect(() => {
    if (!enabled || !liveSessionId || !shouldPollNotes(statusData)) return undefined;
    const interval = setInterval(() => {
      refreshStatus();
    }, POLL_INTERVAL_MS);
    return () => clearInterval(interval);
  }, [enabled, liveSessionId, refreshStatus, statusData?.status]);

  const download = useCallback(async () => {
    if (!liveSessionId) return false;
    setDownloading(true);
    setError(null);
    try {
      const { blob, filename } = await api.downloadSessionNotesPdf(liveSessionId);
      triggerDownload(blob, resolveSessionNotesPdfFilename(skill, filename));
      return true;
    } catch (err) {
      if (mountedRef.current) {
        setError(err);
        if (Number(err?.status) === 409) refreshStatus();
      }
      return false;
    } finally {
      if (mountedRef.current) setDownloading(false);
    }
  }, [liveSessionId, refreshStatus, skill]);

  const retry = useCallback(async () => {
    if (!liveSessionId || retrying) return false;
    setRetrying(true);
    setError(null);
    try {
      const data = await api.generateSessionNotes(liveSessionId, true);
      if (mountedRef.current) setStatusData(data);
      return true;
    } catch (err) {
      if (mountedRef.current) setError(err);
      return false;
    } finally {
      if (mountedRef.current) setRetrying(false);
    }
  }, [liveSessionId, retrying]);

  const cancel = useCallback(async () => {
    if (!liveSessionId || cancelling) return false;
    setCancelling(true);
    setError(null);
    try {
      await api.cancelSessionNotes(liveSessionId);
      await refreshStatus();
      return true;
    } catch (err) {
      if (mountedRef.current) setError(err);
      return false;
    } finally {
      if (mountedRef.current) setCancelling(false);
    }
  }, [liveSessionId, cancelling, refreshStatus]);

  const buttonState = useMemo(
    () => getNotesButtonState(statusData || { status: "not_started" }, downloading || retrying, elapsedSeconds),
    [statusData, downloading, retrying, elapsedSeconds]
  );

  return {
    statusData,
    status: statusData?.status || "not_started",
    buttonState,
    downloading,
    retrying,
    cancelling,
    elapsedSeconds,
    error,
    errorMessage: error ? notesErrorMessage(error) : "",
    refreshStatus,
    download,
    retry,
    cancel,
  };
}
