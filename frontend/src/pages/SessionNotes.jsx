import { useCallback, useState, useEffect, useRef } from "react";
import { useParams, Link } from "react-router-dom";
import { api } from "../lib/api.js";
import { formatDateTime } from "../lib/dateUtils.js";
import { formatRecordingDuration } from "../lib/liveClassroomUtils.mjs";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import { useNotesDownload } from "../hooks/useNotesDownload.js";
import Card from "../ui/Card.jsx";
import Button from "../ui/Button.jsx";
import Spinner from "../ui/Spinner.jsx";
import { BookOpen, Camera, Download, Lock, PenLine, Sparkles, Trash2, Video, X } from "lucide-react";

function formatDuration(seconds) {
  if (!seconds || seconds < 0) return "0m";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

function linesToArray(value) {
  return String(value || "")
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

function topicsToText(topics) {
  return (Array.isArray(topics) ? topics : [])
    .map((topic) => [topic?.title || "", ...(Array.isArray(topic?.notes) ? topic.notes : []).map((n) => `- ${n}`)].join("\n"))
    .join("\n\n");
}

function textToTopics(value) {
  return String(value || "")
    .split(/\n\s*\n/)
    .map((block) => linesToArray(block))
    .filter((lines) => lines.length > 0)
    .map((lines) => ({
      title: lines[0],
      notes: lines.slice(1).map((line) => line.replace(/^[-*]\s*/, "")),
      code: [],
    }));
}

function engagementColor(score) {
  if (score >= 70) return { bg: "bg-mint-100 dark:bg-mint-900/30", text: "text-mint-700 dark:text-mint-400", ring: "text-mint-500" };
  if (score >= 40) return { bg: "bg-amber-100 dark:bg-amber-900/30", text: "text-amber-700 dark:text-amber-400", ring: "text-amber-500" };
  return { bg: "bg-rose-100 dark:bg-rose-900/30", text: "text-rose-700 dark:text-rose-400", ring: "text-rose-500" };
}

function engagementLabel(score) {
  if (score >= 80) return "Excellent";
  if (score >= 60) return "Good";
  if (score >= 40) return "Moderate";
  if (score > 0) return "Low";
  return "N/A";
}

function HintList({ items, numbered = false }) {
  if (!Array.isArray(items) || items.length === 0) return null;
  return (
    <div className="space-y-3">
      {items.map((item, index) => {
        const question = item?.question || item?.title || item;
        const hint = typeof item === "object" ? item?.hint : "";
        const difficulty = typeof item === "object" ? item?.difficulty : "";
        if (!question) return null;
        return (
          <div key={`${question}-${index}`} className="rounded-xl bg-stone-50 dark:bg-stone-800/60 p-3 space-y-2">
            <div className="flex items-start justify-between gap-3">
              <p className="text-sm font-medium text-stone-800 dark:text-stone-200">
                {numbered ? `${index + 1}. ` : ""}
                {question}
              </p>
              {difficulty && (
                <span className="shrink-0 text-[10px] font-semibold uppercase tracking-wide px-2 py-0.5 rounded-full bg-brand-50 text-brand-700 dark:bg-brand-900/30 dark:text-brand-300">
                  {difficulty}
                </span>
              )}
            </div>
            {hint && (
              <details className="text-xs text-stone-600 dark:text-stone-300">
                <summary className="cursor-pointer font-medium text-brand-600 dark:text-brand-400 select-none">
                  Show hint
                </summary>
                <p className="mt-2 leading-relaxed">{hint}</p>
              </details>
            )}
          </div>
        );
      })}
    </div>
  );
}

function NotesBulletList({ items }) {
  if (!Array.isArray(items) || items.length === 0) return null;
  return (
    <ul className="space-y-2 list-disc list-inside text-sm text-stone-700 dark:text-stone-300">
      {items.map((item, index) => (
        <li key={index} className="leading-relaxed">{item}</li>
      ))}
    </ul>
  );
}

function AttendanceEngagementCard({ session }) {
  const attendance = session.attendance || [];
  const score = session.engagement_score;
  const hasData = attendance.length > 0 || session.chat_count > 0 || session.whiteboard_actions > 0;
  if (!hasData && score === null) return null;

  const ec = score != null ? engagementColor(score) : null;

  return (
    <Card className="p-5">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-label">Session Analytics</h2>
        {score != null && (
          <div className={`flex items-center gap-2 px-3 py-1.5 rounded-full ${ec.bg}`}>
            <div className="relative w-8 h-8">
              <svg className="w-8 h-8 -rotate-90" viewBox="0 0 36 36">
                <circle cx="18" cy="18" r="15" fill="none" stroke="currentColor" strokeWidth="3" className="text-stone-200 dark:text-stone-700" />
                <circle cx="18" cy="18" r="15" fill="none" stroke="currentColor" strokeWidth="3" strokeDasharray="94.25" strokeDashoffset={94.25 - (94.25 * score) / 100} strokeLinecap="round" className={ec.ring} />
              </svg>
              <span className="absolute inset-0 flex items-center justify-center text-[10px] font-bold text-stone-800 dark:text-stone-200">{Math.round(score)}</span>
            </div>
            <span className={`text-xs font-semibold ${ec.text}`}>{engagementLabel(score)}</span>
          </div>
        )}
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        {attendance.map((a, i) => {
          const dur = a.duration_seconds || 0;
          return (
            <div key={i} className="bg-stone-50 dark:bg-stone-700/50 rounded-xl p-3 text-center">
              <p className="text-[10px] font-medium text-stone-400 dark:text-stone-500 uppercase mb-1">Participant {i + 1}</p>
              <p className="text-sm font-bold text-stone-800 dark:text-stone-200">{formatDuration(dur)}</p>
              <p className="text-[10px] text-stone-400 dark:text-stone-500 mt-0.5">
                {a.join_time ? new Date(a.join_time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : ""}
                {a.leave_time ? ` — ${new Date(a.leave_time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : ""}
              </p>
            </div>
          );
        })}

        <div className="bg-stone-50 dark:bg-stone-700/50 rounded-xl p-3 text-center">
          <p className="text-[10px] font-medium text-stone-400 dark:text-stone-500 uppercase mb-1">Chat Messages</p>
          <p className="text-sm font-bold text-stone-800 dark:text-stone-200">{session.chat_count || 0}</p>
        </div>

        <div className="bg-stone-50 dark:bg-stone-700/50 rounded-xl p-3 text-center">
          <p className="text-[10px] font-medium text-stone-400 dark:text-stone-500 uppercase mb-1">Whiteboard Actions</p>
          <p className="text-sm font-bold text-stone-800 dark:text-stone-200">{session.whiteboard_actions || 0}</p>
        </div>
      </div>
    </Card>
  );
}

export default function SessionNotes() {
  const { liveSessionId } = useParams();
  const setTitle = useSetTitle();
  const [session, setSession] = useState(null);
  const [notes, setNotes] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const [snapshotUrls, setSnapshotUrls] = useState({});
  const [previewSnapshot, setPreviewSnapshot] = useState(null);
  const [deletingSnapshotId, setDeletingSnapshotId] = useState(null);
  const [editingNotes, setEditingNotes] = useState(false);
  const [notesDraft, setNotesDraft] = useState(null);
  const [savingNotes, setSavingNotes] = useState(false);
  const [recordingUrl, setRecordingUrl] = useState(null);
  const [loadingRecording, setLoadingRecording] = useState(false);
  const [recordingLoadError, setRecordingLoadError] = useState(null);
  const [updatingAccess, setUpdatingAccess] = useState(false);

  const objectUrlsRef = useRef([]);
  const {
    statusData,
    buttonState,
    downloading,
    retrying,
    errorMessage: notesErrorMessage,
    download,
    retry,
  } = useNotesDownload(liveSessionId, {
    enabled: Boolean(session),
    skill: session?.skill || "",
  });

  const stageLabels = {
    preparing: "Preparing",
    reading_slides: "Reading slides with Gemini AI",
    reading_screen: "Reading screen snapshots with Gemini AI",
    reading_whiteboard: "Reading whiteboard content",
    comparing: "Comparing with the lesson plan",
    summarizing: "Processing with Gemini AI",
    building_pdf: "Generating PDF",
    rendering: "Generating PDF",
  };
  const processingStage = statusData?.stage ? (stageLabels[statusData.stage] || statusData.stage) : null;
  const snapshotCount = session?.screen_snapshots?.length || 0;
  const validation = statusData?.content_validation || notes?.content_validation || {};
  const captureStatus = snapshotCount > 0
    ? `Screen sharing active · ${snapshotCount} snapshot${snapshotCount === 1 ? "" : "s"}`
    : session?.screen_share_used
    ? "Screen sharing active · no snapshots uploaded"
    : "Waiting for screen sharing";

  const loadNotes = useCallback(async () => {
    try {
      const notesData = await api.getSessionNotes(liveSessionId);
      setNotes(notesData.notes);
      setError(null);
    } catch (err) {
      if (err?.status === 409 || err?.status === 404) {
        setNotes(null);
      } else {
        setError(err?.message || "Could not load session notes.");
      }
    }
  }, [liveSessionId]);

  useEffect(() => {
    if (!session) return;
    if (statusData?.status === "done" || statusData?.has_notes) {
      loadNotes();
    } else {
      setNotes(null);
    }
  }, [loadNotes, session, statusData?.status]);

  useEffect(() => {
    loadSession();
    return () => {
      objectUrlsRef.current.forEach((u) => {
        try { URL.revokeObjectURL(u); } catch {}
      });
      objectUrlsRef.current = [];
    };
  }, [liveSessionId]);

  function trackObjectUrl(url) {
    objectUrlsRef.current.push(url);
    return url;
  }

  async function loadSnapshotsAndRecording(sessData) {
    const snaps = sessData?.screen_snapshots || [];
    if (snaps.length > 0) {
      const entries = await Promise.all(
        snaps.map(async (snap) => {
          try {
            const blob = await api.fetchSnapshotBlob(liveSessionId, snap.id);
            return [snap.id, trackObjectUrl(URL.createObjectURL(blob))];
          } catch {
            return [snap.id, null];
          }
        })
      );
      setSnapshotUrls(Object.fromEntries(entries.filter(([, u]) => Boolean(u))));
    } else {
      setSnapshotUrls({});
    }

    if (sessData?.can_view_recording) {
      setRecordingLoadError(null);
      setRecordingUrl(api.recordingStreamUrl(liveSessionId));
    } else {
      setRecordingUrl(null);
    }
  }

  async function loadSession() {
    setLoading(true);
    try {
      const sessData = await api.getLiveSession(liveSessionId);
      setSession(sessData);
      setTitle(`${sessData.title || sessData.skill} — Session Notes`);
      loadSnapshotsAndRecording(sessData);
    } catch {
      setSession(null);
    } finally {
      setLoading(false);
    }
  }

  async function handleRetryNotes() {
    await retry();
  }

  function startEditingNotes() {
    setNotesDraft({
      summary: notes?.summary || notes?.topic_summary || "",
      key_concepts: linesToArray(notes?.key_concepts).join("\n"),
      definitions: linesToArray(notes?.definitions).join("\n"),
      key_points: linesToArray(notes?.key_points || notes?.revision_points).join("\n"),
      topics: topicsToText(notes?.topics),
      formulas_or_code: linesToArray(notes?.formulas_or_code).join("\n"),
    });
    setEditingNotes(true);
  }

  async function handleSaveNotes() {
    if (!notesDraft) return;
    setSavingNotes(true);
    try {
      const result = await api.updateSessionNotes(liveSessionId, {
        summary: notesDraft.summary,
        key_concepts: linesToArray(notesDraft.key_concepts),
        definitions: linesToArray(notesDraft.definitions),
        key_points: linesToArray(notesDraft.key_points),
        topics: textToTopics(notesDraft.topics),
        formulas_or_code: linesToArray(notesDraft.formulas_or_code),
      });
      if (result?.notes) setNotes(result.notes);
      if (typeof result?.page_count === "number") {
        setSession((current) => ({ ...current, notes_page_count: result.page_count }));
      }
      setEditingNotes(false);
      setError(null);
    } catch (err) {
      setError(err?.message || "Could not save the edited notes.");
    } finally {
      setSavingNotes(false);
    }
  }

  async function handleDeleteSnapshot(snap) {
    if (session?.my_role !== "teacher") return;
    setDeletingSnapshotId(snap.id);
    try {
      const result = await api.deleteScreenSnapshot(liveSessionId, snap.id);
      const removedUrl = snapshotUrls[snap.id];
      if (removedUrl) {
        try { URL.revokeObjectURL(removedUrl); } catch {}
        objectUrlsRef.current = objectUrlsRef.current.filter((url) => url !== removedUrl);
      }
      setSnapshotUrls((current) => {
        const next = { ...current };
        delete next[snap.id];
        return next;
      });
      setPreviewSnapshot((current) => (current?.id === snap.id ? null : current));
      setSession((current) => ({
        ...current,
        screen_snapshots: (current?.screen_snapshots || []).filter((s) => s.id !== snap.id),
        snapshot_count: typeof result?.snapshot_count === "number"
          ? result.snapshot_count
          : (current?.screen_snapshots || []).length - 1,
      }));
    } catch (err) {
      setError(err?.message || "Could not delete the snapshot.");
    } finally {
      setDeletingSnapshotId(null);
    }
  }

  async function handleToggleRecordingAccess() {
    if (!session || session.my_role !== "teacher") return;
    setUpdatingAccess(true);
    try {
      const updated = await api.updateRecordingAccess(
        liveSessionId,
        !session.recording_shared_with_student
      );
      setSession(updated);
    } catch (err) {
      setError(err.message || "Could not update recording sharing setting.");
    } finally {
      setUpdatingAccess(false);
    }
  }

  if (loading) {
    return (
      <div className="max-w-4xl mx-auto space-y-6">
        <div className="flex items-center justify-between">
          <div className="space-y-2">
            <div className="h-6 w-36 skeleton" />
            <div className="h-4 w-48 skeleton" />
          </div>
          <div className="h-8 w-28 skeleton rounded-lg" />
        </div>
        <div className="rounded-3xl bg-white dark:bg-stone-900 p-5 shadow-premium">
          <div className="flex items-center justify-between mb-4">
            <div className="h-4 w-28 skeleton" />
            <div className="h-8 w-24 skeleton rounded-full" />
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
            {[0,1,2,3].map((i) => (
              <div key={i} className="bg-stone-50 dark:bg-stone-700/50 rounded-xl p-3 text-center space-y-2">
                <div className="h-3 w-16 skeleton mx-auto" />
                <div className="h-5 w-12 skeleton mx-auto" />
              </div>
            ))}
          </div>
        </div>
        <div className="rounded-3xl bg-white dark:bg-stone-900 p-5 shadow-premium space-y-3">
          <div className="h-4 w-24 skeleton" />
          <div className="space-y-2">
            {[0,1,2].map((i) => (
              <div key={i} className="h-3 w-full skeleton" />
            ))}
          </div>
        </div>
      </div>
    );
  }

  if (!session) {
    return (
      <div className="py-10 text-center">
        <p className="text-sm text-stone-500">Session not found.</p>
        <Link to="/dashboard" className="text-sm text-brand-600 hover:underline mt-2 inline-block">Dashboard</Link>
      </div>
    );
  }

  const isTeacher = session.my_role === "teacher";
  const scheduled = session.scheduled_time ? formatDateTime(session.scheduled_time) : null;
  const snapshots = session.screen_snapshots || notes?.screen_sharing?.snapshots || [];
  const discussionLines = notes?.discussion_content || (session.transcript || []).map((t) => `${t.name || "Participant"}: ${t.message || ""}`).filter(Boolean);
  const teacherName = notes?.teacher || (isTeacher ? "You" : session.other_user?.name) || "—";
  const learnerName = notes?.student || (isTeacher ? session.other_user?.name : "You") || "—";
  const pageCount = session?.notes_page_count || statusData?.page_count || notes?.page_count;

  return (
    <div className="max-w-4xl mx-auto space-y-6">
        {/* Header */}
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-display font-bold text-stone-900 dark:text-stone-100">
              {notes?.title || session.title || "Session Notes"}
            </h1>
            <p className="text-sm text-stone-500 dark:text-stone-400 mt-0.5">
              {session.skill} &middot; with {session.other_user?.name}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {pageCount ? (
              <span
                data-testid="notes-page-count"
                className="inline-flex items-center text-xs font-medium text-stone-600 dark:text-stone-300 bg-stone-100 dark:bg-stone-800 border border-stone-200 dark:border-stone-700 px-2.5 py-1.5 rounded-lg"
              >
                Notes: {pageCount} {pageCount === 1 ? "page" : "pages"}
              </span>
            ) : null}
            {notes && !editingNotes && (
              <button
                type="button"
                onClick={startEditingNotes}
                className="inline-flex items-center gap-1.5 text-xs font-medium text-stone-700 dark:text-stone-200 border border-stone-200 dark:border-stone-700 hover:bg-stone-50 dark:hover:bg-stone-800 px-3 py-1.5 rounded-lg transition-colors"
              >
                <PenLine size={14} />
                Edit Notes
              </button>
            )}
            <button
              type="button"
              onClick={handleRetryNotes}
              disabled={retrying || statusData?.status === "processing" || statusData?.status === "queued"}
              title="Extract slide content and generate notes with Gemini AI"
              className="inline-flex items-center gap-1.5 text-xs font-medium text-brand-700 dark:text-brand-300 border border-brand-200 dark:border-brand-800 hover:bg-brand-50 dark:hover:bg-brand-900/20 px-3 py-1.5 rounded-lg disabled:opacity-60"
            >
              {retrying ? <Spinner size="sm" /> : <Sparkles size={14} />}
              {statusData?.status === "done" || statusData?.has_notes ? "Regenerate AI Notes" : "Generate AI Notes"}
            </button>
            <button
              type="button"
              onClick={download}
              disabled={buttonState.disabled}
              aria-disabled={buttonState.disabled}
              title={buttonState.message || buttonState.label}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-white bg-brand-600 hover:bg-brand-700 px-3.5 py-1.5 rounded-lg disabled:opacity-60 disabled:cursor-not-allowed transition-colors"
            >
              {buttonState.showSpinner ? <Spinner size="sm" /> : <Download size={14} />}
              {buttonState.label}
            </button>
            {buttonState.showRetry && (
              <button
                type="button"
                onClick={handleRetryNotes}
                disabled={retrying}
                className="inline-flex items-center gap-1.5 text-xs font-medium text-rose-700 dark:text-rose-300 border border-rose-200 dark:border-rose-800 hover:bg-rose-50 dark:hover:bg-rose-900/20 px-3 py-1.5 rounded-lg disabled:opacity-60"
              >
                {retrying ? <Spinner size="sm" /> : null}
                Retry
              </button>
            )}
            <Link
              to={`/classroom/${liveSessionId}`}
              className="text-xs text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 font-medium px-2"
            >
              Back to Classroom
            </Link>
          </div>
        </div>

        <div aria-live="polite" className="space-y-1">
          {buttonState.message && (
            <p className="text-xs text-rose-600 dark:text-rose-400">{buttonState.message}</p>
          )}
          {notesErrorMessage && (
            <p className="text-xs text-rose-600 dark:text-rose-400">{notesErrorMessage}</p>
          )}
          {error && !notesErrorMessage && (
            <p className="text-xs text-rose-600 dark:text-rose-400">{error}</p>
          )}
        </div>

        {/* AI Notes Pipeline Status */}
        <Card className="p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Camera size={16} className="text-brand-600 dark:text-brand-400" />
              <h2 className="text-label">AI Notes Sources</h2>
            </div>
            <span data-testid="snapshot-status" className="text-xs font-medium text-stone-500 dark:text-stone-400">
              {captureStatus}
            </span>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
            <div className="rounded-lg bg-stone-50 dark:bg-stone-800 p-2.5">
              <div className="text-stone-500 dark:text-stone-400">Snapshots</div>
              <div className="font-semibold text-stone-800 dark:text-stone-100">{validation.snapshots_captured ?? snapshotCount}</div>
            </div>
            <div className="rounded-lg bg-stone-50 dark:bg-stone-800 p-2.5">
              <div className="text-stone-500 dark:text-stone-400">Uploaded</div>
              <div className="font-semibold text-stone-800 dark:text-stone-100">{validation.snapshots_uploaded ?? snapshotCount}</div>
            </div>
            <div className="rounded-lg bg-stone-50 dark:bg-stone-800 p-2.5">
              <div className="text-stone-500 dark:text-stone-400">Source slides</div>
              <div className="font-semibold text-stone-800 dark:text-stone-100">{validation.source_slides ?? "—"}</div>
            </div>
            <div className="rounded-lg bg-stone-50 dark:bg-stone-800 p-2.5">
              <div className="text-stone-500 dark:text-stone-400">Images analyzed</div>
              <div className="font-semibold text-stone-800 dark:text-stone-100">{validation.images_analyzed ?? "—"}</div>
            </div>
          </div>
          {processingStage && (
            <p className="text-xs text-brand-600 dark:text-brand-400">{processingStage}…</p>
          )}
          {notes?.content_validation?.has_meaningful_text === false && (
            <p className="text-xs text-rose-600 dark:text-rose-400">
              No readable presentation or screen content was extracted. Upload the original PPTX/PDF or capture the shared screen, then generate notes again.
            </p>
          )}
          {snapshotCount > 0 && (
            <div className="flex flex-wrap gap-2">
              {(session?.screen_snapshots || []).slice(0, 4).map((snap) => (
                <div key={snap.id} className="relative">
                  {snapshotUrls[snap.id] ? (
                    <img src={snapshotUrls[snap.id]} alt={snap.label || "Snapshot"} className="h-14 w-20 object-cover rounded-md border border-stone-200 dark:border-stone-700" />
                  ) : null}
                  {session?.my_role === "teacher" && (
                    <button
                      type="button"
                      onClick={() => handleDeleteSnapshot(snap)}
                      title="Delete snapshot"
                      className="absolute -top-1.5 -right-1.5 rounded-full bg-rose-600 text-white p-0.5"
                    >
                      <X size={11} />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>

        {/* Attendance & Engagement */}
        <AttendanceEngagementCard session={session} />

        {/* Session Recording Playback & Access */}
        {session.has_recording && (
          <Card className="p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <Video size={18} className="text-brand-600 dark:text-brand-400" />
                <div>
                  <div className="flex items-center gap-2">
                    <h2 className="text-label">Session Recording</h2>
                    {session.recording_has_video === false && (
                      <span className="inline-flex items-center text-[10px] font-semibold px-2 py-0.5 rounded-full bg-amber-100 dark:bg-amber-900/40 text-amber-800 dark:text-amber-300">
                        Audio only recording
                      </span>
                    )}
                    {session.recording_has_video && (
                      <span className="inline-flex items-center text-[10px] font-semibold px-2 py-0.5 rounded-full bg-mint-100 dark:bg-mint-900/40 text-mint-800 dark:text-mint-300">
                        Video + Audio
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-stone-500 dark:text-stone-400">
                    {session.recording_duration_seconds
                      ? `Duration: ${formatRecordingDuration(session.recording_duration_seconds)}`
                      : "Recorded classroom audio, video & screen share"}
                  </p>
                </div>
              </div>
              {isTeacher && (
                <label className="inline-flex items-center gap-2 text-xs text-stone-600 dark:text-stone-300 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={Boolean(session.recording_shared_with_student)}
                    disabled={updatingAccess}
                    onChange={handleToggleRecordingAccess}
                    className="accent-brand-600 rounded"
                  />
                  Allow learner to view recording
                </label>
              )}
            </div>

            {!session.can_view_recording ? (
              <div className="flex items-center gap-2 rounded-xl bg-stone-50 dark:bg-stone-800/60 p-4 text-xs text-stone-500 dark:text-stone-400">
                <Lock size={15} />
                <span>Recording playback has not been shared with the learner by the teacher.</span>
              </div>
            ) : loadingRecording ? (
              <div className="flex items-center gap-2 text-xs text-stone-500 py-4">
                <Spinner size="sm" />
                <span>Loading recorded video...</span>
              </div>
            ) : recordingLoadError ? (
              <p className="text-xs text-rose-600 dark:text-rose-400">{recordingLoadError}</p>
            ) : recordingUrl ? (
              <div className="space-y-2">
                <video
                  src={recordingUrl}
                  controls
                  playsInline
                  preload="metadata"
                  onError={() => setRecordingLoadError("Failed to play session recording stream.")}
                  className="w-full rounded-xl bg-black max-h-[420px]"
                />
                <div className="flex justify-end">
                  <a
                    href={api.recordingDownloadUrl(liveSessionId)}
                    download={`SkillSphere_${(session.skill || "Session").replace(/[^\w.-]+/g, "_")}_Recording.webm`}
                    className="inline-flex items-center gap-1.5 text-xs font-medium text-brand-600 dark:text-brand-400 hover:underline"
                  >
                    <Download size={13} />
                    Download Recording (.webm)
                  </a>
                </div>
              </div>
            ) : null}
          </Card>
        )}

        {!notes && buttonState.state !== "failed" && (
          <Card className="p-8 text-center">
            <div className="mb-4 flex justify-center">
              {buttonState.state === "preparing" ? (
                <Spinner size="lg" />
              ) : (
                <BookOpen size={40} className="text-stone-300 dark:text-stone-600" />
              )}
            </div>
            <h3 className="card-title mb-1">
              {buttonState.state === "preparing" ? "Preparing your notes" : "Notes are not available yet"}
            </h3>
            <p className="text-xs text-stone-500 dark:text-stone-400 max-w-sm mx-auto">
              {buttonState.state === "preparing"
                ? "The shared screen, whiteboard, and classroom discussion are being analyzed into structured study notes."
                : "Session notes will appear here automatically after the class is processed."}
            </p>
          </Card>
        )}

        {buttonState.state === "failed" && (
          <Card className="p-5 border-rose-200 dark:border-rose-800 bg-rose-50 dark:bg-rose-900/20">
            <p className="text-sm text-rose-700 dark:text-rose-400">{buttonState.message}</p>
            <Button variant="danger" size="sm" className="mt-3" onClick={handleRetryNotes} disabled={retrying}>
              {retrying ? "Retrying..." : "Retry Notes"}
            </Button>
          </Card>
        )}

        {/* Session Details (always visible cleanly) */}
        <Card className="p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-label">Session Overview</h2>
            {/* Sources Used badges */}
            {(() => {
              const src = notes?.sources || statusData?.sources || {};
              const badges = [];
              if (src.screen) badges.push({ label: "Shared Screen", color: "bg-blue-50 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300" });
              if (src.whiteboard) badges.push({ label: "Whiteboard", color: "bg-purple-50 text-purple-700 dark:bg-purple-900/30 dark:text-purple-300" });
              if (src.chat) badges.push({ label: "Class Chat", color: "bg-stone-100 text-stone-700 dark:bg-stone-800 dark:text-stone-300" });
              if (src.audio) {
                badges.push({ label: "Audio Transcript", color: "bg-teal-50 text-teal-700 dark:bg-teal-900/30 dark:text-teal-300" });
              } else {
                badges.push({ label: "Audio Not Used", color: "bg-amber-50 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300" });
              }
              return (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[10px] text-stone-400 dark:text-stone-500 uppercase font-semibold mr-1">Sources:</span>
                  {badges.map((b, i) => (
                    <span key={i} className={`text-[10px] font-medium px-2 py-0.5 rounded-full ${b.color}`}>
                      {b.label}
                    </span>
                  ))}
                </div>
              );
            })()}
          </div>
          <dl className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div>
              <dt className="text-[10px] font-medium text-stone-400 dark:text-stone-500 uppercase mb-1">Date</dt>
              <dd className="text-sm font-semibold text-stone-800 dark:text-stone-200">{scheduled ? scheduled.date : (notes?.date || "—")}</dd>
            </div>
            <div>
              <dt className="text-[10px] font-medium text-stone-400 dark:text-stone-500 uppercase mb-1">Time & Duration</dt>
              <dd className="text-sm font-semibold text-stone-800 dark:text-stone-200">
                {scheduled
                  ? `${scheduled.time} · ${session.duration_minutes}m`
                  : (notes?.time ? `${notes.time} · ${notes.duration || ""}` : (notes?.duration || "—"))}
                {notes?.actual_duration ? ` (Actual: ${notes.actual_duration})` : ""}
              </dd>
            </div>
            <div>
              <dt className="text-[10px] font-medium text-stone-400 dark:text-stone-500 uppercase mb-1">Teacher</dt>
              <dd className="text-sm font-semibold text-stone-800 dark:text-stone-200">{teacherName}</dd>
            </div>
            <div>
              <dt className="text-[10px] font-medium text-stone-400 dark:text-stone-500 uppercase mb-1">Learner</dt>
              <dd className="text-sm font-semibold text-stone-800 dark:text-stone-200">{learnerName}</dd>
            </div>
          </dl>
        </Card>

        {editingNotes && notesDraft && (
          <Card className="p-5 space-y-4 border-brand-200 dark:border-brand-800">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-label">Edit Generated Notes</h2>
              <p className="text-[11px] text-stone-500 dark:text-stone-400">The PDF is regenerated when you save.</p>
            </div>
            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-stone-700 dark:text-stone-300">Summary</span>
              <textarea
                value={notesDraft.summary}
                onChange={(e) => setNotesDraft((d) => ({ ...d, summary: e.target.value }))}
                rows={3}
                className="w-full rounded-xl border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 text-sm text-stone-800 dark:text-stone-100 p-3 focus:outline-none focus:ring-2 focus:ring-brand-200"
              />
            </label>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <label className="block space-y-1.5">
                <span className="text-xs font-medium text-stone-700 dark:text-stone-300">Key Concepts (one per line)</span>
                <textarea
                  value={notesDraft.key_concepts}
                  onChange={(e) => setNotesDraft((d) => ({ ...d, key_concepts: e.target.value }))}
                  rows={5}
                  className="w-full rounded-xl border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 text-sm text-stone-800 dark:text-stone-100 p-3 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </label>
              <label className="block space-y-1.5">
                <span className="text-xs font-medium text-stone-700 dark:text-stone-300">Definitions (one per line)</span>
                <textarea
                  value={notesDraft.definitions}
                  onChange={(e) => setNotesDraft((d) => ({ ...d, definitions: e.target.value }))}
                  rows={5}
                  className="w-full rounded-xl border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 text-sm text-stone-800 dark:text-stone-100 p-3 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </label>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <label className="block space-y-1.5">
                <span className="text-xs font-medium text-stone-700 dark:text-stone-300">Key Points (one per line)</span>
                <textarea
                  value={notesDraft.key_points}
                  onChange={(e) => setNotesDraft((d) => ({ ...d, key_points: e.target.value }))}
                  rows={5}
                  className="w-full rounded-xl border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 text-sm text-stone-800 dark:text-stone-100 p-3 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </label>
              <label className="block space-y-1.5">
                <span className="text-xs font-medium text-stone-700 dark:text-stone-300">Code &amp; Formulas (one per line)</span>
                <textarea
                  value={notesDraft.formulas_or_code}
                  onChange={(e) => setNotesDraft((d) => ({ ...d, formulas_or_code: e.target.value }))}
                  rows={5}
                  className="w-full rounded-xl border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 text-sm text-stone-800 dark:text-stone-100 p-3 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </label>
            </div>
            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-stone-700 dark:text-stone-300">Topic-wise Notes</span>
              <textarea
                value={notesDraft.topics}
                onChange={(e) => setNotesDraft((d) => ({ ...d, topics: e.target.value }))}
                rows={8}
                placeholder={"Algebra Basics\n- Variables and constants\n- Solving linear equations\n\nQuadratic Equations\n- Standard form"}
                className="w-full rounded-xl border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-900 text-sm text-stone-800 dark:text-stone-100 p-3 focus:outline-none focus:ring-2 focus:ring-brand-200"
              />
              <span className="block text-[11px] text-stone-500 dark:text-stone-400">
                Separate topics with a blank line. Start each bullet with &quot;-&quot;.
              </span>
            </label>
            <div className="flex justify-end gap-2">
              <Button variant="secondary" size="sm" onClick={() => setEditingNotes(false)} disabled={savingNotes}>
                Cancel
              </Button>
              <Button variant="primary" size="sm" onClick={handleSaveNotes} loading={savingNotes} disabled={savingNotes}>
                Save Notes
              </Button>
            </div>
          </Card>
        )}

        {notes && (
          <>
            {/* Planned vs Covered Topics Card */}
            {notes.plan_vs_covered?.length > 0 && (
              <Card className="p-5 space-y-4">
                <div className="flex items-center justify-between">
                  <h2 className="text-label">Planned vs Covered Topics</h2>
                  <span className="text-xs text-stone-400">
                    {notes.plan_vs_covered.filter(i => (i.status || "").toLowerCase() === "covered").length} of {notes.plan_vs_covered.length} covered
                  </span>
                </div>
                <div className="space-y-2.5">
                  {notes.plan_vs_covered.map((item, index) => {
                    const status = (item.status || "covered").toLowerCase();
                    const isCovered = status === "covered";
                    const isPartial = status === "partially_covered" || status === "partial";
                    return (
                      <div
                        key={index}
                        className="rounded-xl border border-stone-200/60 dark:border-stone-800 bg-stone-50/80 dark:bg-stone-800/40 p-3 space-y-1.5"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-sm font-medium text-stone-800 dark:text-stone-200">
                            {item.topic}
                          </span>
                          <span
                            className={`text-[10px] font-bold uppercase tracking-wider px-2.5 py-0.5 rounded-full ${
                              isCovered
                                ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-300"
                                : isPartial
                                ? "bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300"
                                : "bg-rose-100 text-rose-800 dark:bg-rose-900/30 dark:text-rose-300"
                            }`}
                          >
                            {isCovered ? "Covered" : isPartial ? "Partially Covered" : "Not Covered"}
                          </span>
                        </div>
                        {item.evidence && (
                          <p className="text-xs text-stone-500 dark:text-stone-400 leading-relaxed">
                            <span className="font-medium text-stone-600 dark:text-stone-300">Evidence: </span>
                            {item.evidence}
                          </p>
                        )}
                      </div>
                    );
                  })}
                </div>
              </Card>
            )}
            {(notes.summary || notes.topic_summary || notes.description || notes.session_agenda) && (
              <Card className="p-5 space-y-3">
                <h2 className="text-label">Summary</h2>
                {notes.session_agenda && (
                  <p className="text-xs text-stone-500 dark:text-stone-400 bg-stone-50 dark:bg-stone-800/60 rounded-xl p-3">
                    <span className="font-semibold">Session Plan:</span> {notes.session_agenda}
                  </p>
                )}
                {(notes.summary || notes.topic_summary || notes.description) && (
                  <p className="text-sm text-stone-700 dark:text-stone-300 leading-relaxed whitespace-pre-line">
                    {notes.summary || notes.topic_summary || notes.description}
                  </p>
                )}
              </Card>
            )}

            {notes.key_concepts?.length > 0 && (
              <Card className="p-5 space-y-3">
                <h2 className="text-label">Key Concepts</h2>
                <NotesBulletList items={notes.key_concepts} />
              </Card>
            )}

            {notes.definitions?.length > 0 && (
              <Card className="p-5 space-y-3">
                <h2 className="text-label">Definitions</h2>
                <NotesBulletList items={notes.definitions} />
              </Card>
            )}

            {notes.key_points?.length > 0 && (
              <Card className="p-5 space-y-3">
                <h2 className="text-label">Key Points</h2>
                <NotesBulletList items={notes.key_points} />
              </Card>
            )}

            {notes.slide_notes?.length > 0 && (
              <Card className="p-5 space-y-4">
                <h2 className="text-label">Slide-by-Slide Notes</h2>
                {notes.slide_notes.map((slide, index) => (
                  <div key={`${slide.title}-${index}`} className="space-y-2">
                    <h3 className="text-sm font-semibold text-stone-800 dark:text-stone-200">
                      {slide.title || `Slide ${index + 1}`}
                      {slide.timestamp ? (
                        <span className="ml-2 text-xs font-normal text-stone-400">{slide.timestamp}</span>
                      ) : null}
                    </h3>
                    <NotesBulletList items={slide.notes || slide.bullets} />
                    {slide.code?.length > 0 && (
                      <pre className="overflow-x-auto rounded-xl bg-stone-900 text-stone-100 p-3 text-xs leading-relaxed">
                        {slide.code.join("\n")}
                      </pre>
                    )}
                  </div>
                ))}
              </Card>
            )}

            {notes.topics?.length > 0 && (
              <Card className="p-5 space-y-4">
                <h2 className="text-label">Topic-wise Notes</h2>
                {notes.topics.map((topic, index) => (
                  <div key={`${topic.title}-${index}`} className="space-y-2">
                    <h3 className="text-sm font-semibold text-stone-800 dark:text-stone-200">
                      {topic.title || `Topic ${index + 1}`}
                      {topic.timestamp ? <span className="ml-2 text-xs font-normal text-stone-400">{topic.timestamp}</span> : null}
                    </h3>
                    <NotesBulletList items={topic.notes} />
                    {topic.code?.length > 0 && (
                      <pre className="overflow-x-auto rounded-xl bg-stone-900 text-stone-100 p-3 text-xs leading-relaxed">
                        {topic.code.join("\n")}
                      </pre>
                    )}
                  </div>
                ))}
              </Card>
            )}

            {notes.formulas_or_code?.length > 0 && (
              <Card className="p-5 space-y-3">
                <h2 className="text-label">Code &amp; Formulas</h2>
                <pre className="overflow-x-auto rounded-xl bg-stone-900 text-stone-100 p-3 text-xs leading-relaxed whitespace-pre-wrap">
                  {notes.formulas_or_code.join("\n")}
                </pre>
              </Card>
            )}

            {notes.hints?.length > 0 && (
              <Card className="p-5 space-y-3">
                <h2 className="text-label">Hints</h2>
                <HintList items={notes.hints} />
              </Card>
            )}

            {notes.common_mistakes?.length > 0 && (
              <Card className="p-5 space-y-3">
                <h2 className="text-label">Common Mistakes</h2>
                <NotesBulletList items={notes.common_mistakes} />
              </Card>
            )}

            {notes.revision_questions?.length > 0 && (
              <Card className="p-5 space-y-3">
                <h2 className="text-label">Revision Questions</h2>
                <HintList items={notes.revision_questions} numbered />
              </Card>
            )}

            {notes.next_steps?.length > 0 && (
              <Card className="p-5 space-y-3">
                <h2 className="text-label">Next Steps</h2>
                <NotesBulletList items={notes.next_steps} />
              </Card>
            )}

            {notes.screen_share_content?.length > 0 && (
              <Card className="p-5 space-y-3">
                <h2 className="text-label">Screen-Sharing Content</h2>
                <NotesBulletList items={notes.screen_share_content} />
              </Card>
            )}

            {notes.whiteboard_content && (
              <Card className="p-5 space-y-3">
                <h2 className="text-label">Whiteboard Content</h2>
                <p className="text-sm text-stone-700 dark:text-stone-300 leading-relaxed whitespace-pre-line">
                  {notes.whiteboard_content}
                </p>
              </Card>
            )}

            {notes.questions_asked?.length > 0 && (
              <Card className="p-5 space-y-3">
                <h2 className="text-label">Questions Asked by the Learner</h2>
                <NotesBulletList items={notes.questions_asked} />
              </Card>
            )}

            {notes.warnings?.length > 0 && (
              <Card className="p-5 space-y-3 border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-900/20">
                <h2 className="text-label text-amber-700 dark:text-amber-300">Notes Warnings</h2>
                <NotesBulletList items={notes.warnings} />
              </Card>
            )}
          </>
        )}

        {/* Discussion transcript */}
        {discussionLines.length > 0 && (
          <Card className="p-5 space-y-3">
            <h2 className="text-label">Classroom Discussion</h2>
            <div className="space-y-1.5 max-h-60 overflow-y-auto text-xs text-stone-700 dark:text-stone-300 bg-stone-50 dark:bg-stone-800/50 rounded-xl p-3">
              {discussionLines.map((line, i) => (
                <p key={i} className="leading-relaxed">{line}</p>
              ))}
            </div>
          </Card>
        )}

        {/* Captured Screen-Share Snapshots */}
        {snapshots.length > 0 && (
          <Card className="p-5 space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Camera size={18} className="text-brand-600 dark:text-brand-400" />
                <h2 className="text-label">Shared Screen Snapshots ({snapshots.length})</h2>
              </div>
              <span className="text-xs text-stone-400">Included automatically in PDF download</span>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {snapshots.map((snap, idx) => {
                const imgSrc = snapshotUrls[snap.id];
                return (
                  <div
                    key={snap.id || idx}
                    className="relative group rounded-xl border border-stone-200 dark:border-stone-700 overflow-hidden bg-stone-50 dark:bg-stone-800/60 hover:border-brand-400 transition"
                  >
                    <button
                      type="button"
                      onClick={() => imgSrc && setPreviewSnapshot({ ...snap, imgSrc })}
                      className="w-full text-left"
                    >
                      <div className="aspect-video bg-stone-900 flex items-center justify-center overflow-hidden">
                        {imgSrc ? (
                          <img
                            src={imgSrc}
                            alt={snap.label || `Snapshot ${snap.sequence || idx + 1}`}
                            className="w-full h-full object-contain group-hover:scale-[1.02] transition-transform"
                          />
                        ) : (
                          <Spinner size="sm" />
                        )}
                      </div>
                      <div className="p-2.5">
                        <p className="text-xs font-medium text-stone-800 dark:text-stone-200 truncate">
                          {snap.label || `Snapshot #${snap.sequence || idx + 1}`}
                        </p>
                        <p className="text-[10px] text-stone-400 dark:text-stone-500 mt-0.5">
                          {(snap.capture_source || snap.source) === "manual" ? "Manual capture" : "Auto capture"}
                        </p>
                      </div>
                    </button>
                    {isTeacher && (
                      <button
                        type="button"
                        onClick={() => handleDeleteSnapshot(snap)}
                        disabled={deletingSnapshotId === snap.id}
                        title="Delete snapshot"
                        aria-label={`Delete snapshot ${snap.sequence || idx + 1}`}
                        className="absolute top-2 right-2 p-1.5 rounded-lg bg-black/60 text-white hover:bg-rose-600 disabled:opacity-60 transition-colors"
                      >
                        {deletingSnapshotId === snap.id ? <Spinner size="sm" /> : <Trash2 size={14} />}
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          </Card>
        )}

        {/* Snapshot lightbox modal */}
        {previewSnapshot && (
          <div
            className="fixed inset-0 bg-black/75 backdrop-blur-sm z-50 flex items-center justify-center p-4"
            onClick={() => setPreviewSnapshot(null)}
          >
            <div
              className="bg-white dark:bg-stone-900 rounded-2xl max-w-4xl w-full overflow-hidden shadow-2xl"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center justify-between px-4 py-3 border-b border-stone-200 dark:border-stone-700">
                <p className="text-sm font-semibold text-stone-900 dark:text-stone-100">
                  {previewSnapshot.label}
                </p>
                <button
                  onClick={() => setPreviewSnapshot(null)}
                  className="p-1 rounded-lg hover:bg-stone-100 dark:hover:bg-stone-800"
                >
                  <X size={18} />
                </button>
              </div>
              <div className="bg-black p-2 flex items-center justify-center max-h-[80vh]">
                <img
                  src={previewSnapshot.imgSrc}
                  alt={previewSnapshot.label}
                  className="max-h-[75vh] w-auto object-contain"
                />
              </div>
            </div>
          </div>
        )}
      </div>
  );
}
