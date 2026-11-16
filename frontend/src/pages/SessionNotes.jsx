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
import { BookOpen, Camera, Download, Lock, Video, X } from "lucide-react";

function formatDuration(seconds) {
  if (!seconds || seconds < 0) return "0m";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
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
    if (statusData?.status === "done") {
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
      setLoadingRecording(true);
      setRecordingLoadError(null);
      try {
        const blob = await api.fetchRecordingBlob(liveSessionId);
        setRecordingUrl(trackObjectUrl(URL.createObjectURL(blob)));
      } catch (err) {
        setRecordingLoadError(err.message || "Could not load session recording.");
      } finally {
        setLoadingRecording(false);
      }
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

        {/* Attendance & Engagement */}
        <AttendanceEngagementCard session={session} />

        {/* Session Recording Playback & Access */}
        {session.has_recording && (
          <Card className="p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <Video size={18} className="text-brand-600 dark:text-brand-400" />
                <div>
                  <h2 className="text-label">Session Recording</h2>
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
                  className="w-full rounded-xl bg-black max-h-[420px]"
                />
                <div className="flex justify-end">
                  <a
                    href={recordingUrl}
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
                ? "The class audio, screen, whiteboard and chat are being turned into study notes. This can take a few minutes."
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
        <Card className="p-5">
          <h2 className="text-label mb-3">Session Overview</h2>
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

        {notes && (
          <>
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
                  <button
                    key={snap.id || idx}
                    type="button"
                    onClick={() => imgSrc && setPreviewSnapshot({ ...snap, imgSrc })}
                    className="group text-left rounded-xl border border-stone-200 dark:border-stone-700 overflow-hidden bg-stone-50 dark:bg-stone-800/60 hover:border-brand-400 transition"
                  >
                    <div className="aspect-video bg-stone-900 flex items-center justify-center overflow-hidden">
                      {imgSrc ? (
                        <img
                          src={imgSrc}
                          alt={snap.label || `Snapshot ${idx + 1}`}
                          className="w-full h-full object-contain group-hover:scale-[1.02] transition-transform"
                        />
                      ) : (
                        <Spinner size="sm" />
                      )}
                    </div>
                    <div className="p-2.5">
                      <p className="text-xs font-medium text-stone-800 dark:text-stone-200 truncate">
                        {snap.label || `Snapshot #${idx + 1}`}
                      </p>
                      <p className="text-[10px] text-stone-400 dark:text-stone-500 mt-0.5">
                        {(snap.capture_source || snap.source) === "manual" ? "Manual capture" : "Auto capture"}
                      </p>
                    </div>
                  </button>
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
