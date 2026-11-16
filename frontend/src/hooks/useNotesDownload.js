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
  const [error, setError] = useState(null);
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
      const data = await api.generateSessionNotes(liveSessionId);
      if (mountedRef.current) setStatusData(data);
      return true;
    } catch (err) {
      if (mountedRef.current) setError(err);
      return false;
    } finally {
      if (mountedRef.current) setRetrying(false);
    }
  }, [liveSessionId, retrying]);

  const buttonState = useMemo(
    () => getNotesButtonState(statusData || { status: "not_started" }, downloading || retrying),
    [statusData, downloading, retrying]
  );

  return {
    statusData,
    status: statusData?.status || "not_started",
    buttonState,
    downloading,
    retrying,
    error,
    errorMessage: error ? notesErrorMessage(error) : "",
    refreshStatus,
    download,
    retry,
  };
}
