import { useState, useEffect } from "react";
import { useParams, Link } from "react-router-dom";
import { api } from "../lib/api.js";
import { formatDateTime } from "../lib/dateUtils.js";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card from "../ui/Card.jsx";
import Button from "../ui/Button.jsx";
import Spinner from "../ui/Spinner.jsx";
import { BookOpen } from "lucide-react";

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
  const [generating, setGenerating] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    loadSession();
  }, [liveSessionId]);

  async function loadSession() {
    setLoading(true);
    try {
      const sessData = await api.getLiveSession(liveSessionId);
      setSession(sessData);
      setTitle(`${sessData.skill} — Session Notes`);
      if (sessData.ai_notes) {
        setNotes(sessData.ai_notes);
      } else {
        try {
          const notesData = await api.getSessionNotes(liveSessionId);
          setNotes(notesData.notes);
        } catch {
          setNotes(null);
        }
      }
    } catch {
      setSession(null);
    } finally {
      setLoading(false);
    }
  }

  async function handleGenerate() {
    setGenerating(true);
    setError(null);
    setDownloadError(null);
    try {
      const res = await api.generateSessionNotes(liveSessionId);
      setNotes(res.notes);
    } catch (err) {
      setError(err.message || "Failed to generate notes");
    } finally {
      setGenerating(false);
    }
  }

  async function handleDownloadPdf() {
    setDownloading(true);
    setDownloadError(null);
    try {
      const blob = await api.downloadSessionNotesPdf(liveSessionId);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "session_notes.pdf";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setDownloadError(err.message || "Failed to download PDF");
    } finally {
      setDownloading(false);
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

  return (
    <div className="max-w-4xl mx-auto space-y-6">
        {/* Header */}
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-display font-bold text-stone-900 dark:text-stone-100">
              Session Notes
            </h1>
            <p className="text-sm text-stone-500 dark:text-stone-400 mt-0.5">
              {session.skill} &middot; with {session.other_user?.name}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={handleDownloadPdf}
              disabled={downloading}
              className="text-xs font-medium text-brand-600 dark:text-brand-400 hover:text-brand-700 dark:hover:text-brand-300 px-3 py-1.5 rounded-lg border border-brand-200 dark:border-brand-700 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              {downloading ? "Downloading..." : "Download PDF"}
            </button>
            <Link
              to={`/classroom/${liveSessionId}`}
              className="text-xs text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 font-medium"
            >
              Back to Classroom
            </Link>
          </div>
        </div>

        {downloadError && (
          <p className="text-xs text-rose-600 dark:text-rose-400">
            {downloadError}
          </p>
        )}

        {/* Attendance & Engagement */}
        <AttendanceEngagementCard session={session} />

        {/* No notes yet → generate (visible to both teacher and student) */}
        {!notes && !generating && (
          <Card className="p-8 text-center">
            <div className="mb-4">
              <BookOpen size={40} className="text-stone-300 dark:text-stone-600" />
            </div>
            <h3 className="card-title mb-1">No notes yet</h3>
            <p className="text-xs text-stone-500 dark:text-stone-400 mb-4 max-w-sm mx-auto">
              Generate a printable session summary PDF — no recording required.
            </p>
            <Button variant="primary" onClick={handleGenerate}>
              Generate Notes
            </Button>
          </Card>
        )}

        {/* Generating state */}
        {generating && (
          <Card className="p-8 text-center">
            <Spinner size="lg" className="mx-auto mb-4" />
            <h3 className="card-title mb-1">Generating Notes</h3>
            <p className="text-xs text-stone-500 dark:text-stone-400">
              Generating your session notes...
            </p>
          </Card>
        )}

        {/* Error */}
        {error && (
          <Card className="p-5 border-rose-200 dark:border-rose-800 bg-rose-50 dark:bg-rose-900/20">
            <p className="text-sm text-rose-700 dark:text-rose-400">{error}</p>
            <Button variant="danger" size="sm" className="mt-3" onClick={handleGenerate}>
              Retry
            </Button>
          </Card>
        )}

        {/* Notes display */}
        {notes && (
          <>
            {/* Description */}
            {notes.description && (
              <Card className="p-5">
                <p className="text-sm text-stone-700 dark:text-stone-300 leading-relaxed whitespace-pre-line">{notes.description}</p>
              </Card>
            )}

            {/* Session details */}
            <Card className="p-5">
              <h2 className="text-label mb-3">Session Details</h2>
              <dl className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                <div>
                  <dt className="text-[10px] font-medium text-stone-400 dark:text-stone-500 uppercase mb-1">Date</dt>
                  <dd className="text-sm font-semibold text-stone-800 dark:text-stone-200">{scheduled ? scheduled.date : (notes.date || "—")}</dd>
                </div>
                <div>
                  <dt className="text-[10px] font-medium text-stone-400 dark:text-stone-500 uppercase mb-1">Time</dt>
                  <dd className="text-sm font-semibold text-stone-800 dark:text-stone-200">
                    {scheduled ? `${scheduled.time} · ${session.duration_minutes} minutes` : (notes.time ? `${notes.time} · ${notes.duration || ""}` : (notes.duration || "—"))}
                  </dd>
                </div>
                <div>
                  <dt className="text-[10px] font-medium text-stone-400 dark:text-stone-500 uppercase mb-1">Teacher</dt>
                  <dd className="text-sm font-semibold text-stone-800 dark:text-stone-200">{notes.teacher || "—"}</dd>
                </div>
              </dl>
            </Card>
          </>
        )}
      </div>
  );
}
