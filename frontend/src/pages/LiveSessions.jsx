
import { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { triggerDownload } from "../lib/downloadFilename.mjs";
import { resolveSessionNotesPdfFilename } from "../lib/liveClassroomUtils.mjs";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import RateSessionModal from "../components/RateSessionModal.jsx";
import Card from "../ui/Card.jsx";
import Avatar from "../ui/Avatar.jsx";
import Badge from "../ui/Badge.jsx";
import Button from "../ui/Button.jsx";
import Spinner, { SkeletonList } from "../ui/Spinner.jsx";
import EmptyState from "../ui/EmptyState.jsx";
import { Calendar, Clock, FileText, MonitorPlay, Star, X } from "lucide-react";
import {
  formatDateTime,
  getTimeUntilSession,
  isWithinSessionWindow,
} from "../lib/dateUtils.js";

export default function LiveSessions() {
  const { user } = useAuth();
  useSetTitle("Live Sessions");
  const [sessions, setSessions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [selectedSession, setSelectedSession] = useState(null);
  const [now, setNow] = useState(Date.now());
  const [cancellingId, setCancellingId] = useState(null);
  const [confirmCancelId, setConfirmCancelId] = useState(null);
  const [rateSession, setRateSession] = useState(null);
  const [videoPdfId, setVideoPdfId] = useState(null);
  const [notesPdfId, setNotesPdfId] = useState(null);
  const [videoPdfNotice, setVideoPdfNotice] = useState(null);

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 30000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    if (user) {
      loadLiveSessions();
    }
  }, [user]);

  // Refresh from the server so a session started by the teacher flips to
  // "Join" without the student having to reload the page.
  useEffect(() => {
    if (!user) return;
    const id = setInterval(loadLiveSessions, 15000);
    return () => clearInterval(id);
  }, [user]);

  async function loadLiveSessions() {
    setLoading(true);
    try {
      const response = await api.listLiveSessions();
      setSessions(response.live_sessions || []);
    } catch (error) {
      console.error("Failed to load live sessions:", error);
    } finally {
      setLoading(false);
    }
  }

  // Re-derive session buckets every render using effective_status + live time checks.
  // `now` ticks every 30s so categories update in real time.
  const upcomingSessions = sessions.filter(
    (s) => s.status !== "live" && s.effective_status === "upcoming"
  );
  const liveNowSessions = sessions.filter(
    (s) =>
      s.status === "live" ||
      s.effective_status === "live" ||
      (s.effective_status === "upcoming" && isWithinSessionWindow(s.scheduled_time, s.duration_minutes))
  );
  const expiredSessions = sessions.filter(
    (s) => s.status !== "live" && s.effective_status === "expired"
  );
  const pastSessions = sessions.filter(
    (s) =>
      s.status !== "live" &&
      (s.effective_status === "completed" || s.effective_status === "cancelled")
  );

  function canJoinSession(session) {
    return (
      session.status === "live" ||
      session.effective_status === "live" ||
      isWithinSessionWindow(session.scheduled_time, session.duration_minutes)
    );
  }

  async function handleCancelSession(sessionId) {
    setCancellingId(sessionId);
    try {
      await api.updateLiveSessionStatus(sessionId, "cancelled");
      setConfirmCancelId(null);
      await loadLiveSessions();
    } catch (err) {
      console.error("Failed to cancel session:", err);
    } finally {
      setCancellingId(null);
    }
  }

  async function handleGenerateVideoPdf(session) {
    if (videoPdfId) return; // one generation at a time — ignore duplicate clicks
    setVideoPdfId(session.id);
    setVideoPdfNotice(null);
    try {
      const { blob, filename } = await api.downloadVideoNotesPdf(session.id);
      const fallbackName = `${(session.skill || "session").replace(/[^\w.-]+/g, "_")}_video_notes.pdf`;
      triggerDownload(blob, filename || fallbackName);
      setVideoPdfNotice({ type: "success", sessionId: session.id, message: "PDF download started." });
    } catch (err) {
      setVideoPdfNotice({
        type: "error",
        sessionId: session.id,
        message: err.message || "Failed to generate the PDF. Please try again.",
      });
    } finally {
      setVideoPdfId(null);
    }
  }

  async function handleDownloadNotesPdf(session) {
    if (notesPdfId) return;
    setNotesPdfId(session.id);
    setVideoPdfNotice(null);
    try {
      const { blob, filename } = await api.downloadSessionNotesPdf(session.id);
      triggerDownload(blob, resolveSessionNotesPdfFilename(session.skill, filename));
      setVideoPdfNotice({ type: "success", sessionId: session.id, message: "Session Notes PDF download started." });
    } catch (err) {
      setVideoPdfNotice({
        type: "error",
        sessionId: session.id,
        message: err.message || "Failed to download the PDF. Please try again.",
      });
    } finally {
      setNotesPdfId(null);
    }
  }

  return (
      <div className="space-y-8">
        <div className="flex items-center justify-between gap-4 flex-wrap">
          <div>
            <h1 className="page-title mb-2">
              Live Sessions
            </h1>
            <p className="page-subtitle">
              Your upcoming and past live sessions. Teachers can schedule a new session from here.
            </p>
          </div>
          {(user?.skills_teaching?.length > 0) && (
            <Link
              to="/schedule-session"
              className="btn-primary whitespace-nowrap"
            >
              Schedule Live Session
            </Link>
          )}
        </div>

        {loading ? (
          <div className="py-16">
            <SkeletonList count={3} />
          </div>
        ) : (
          <div className="space-y-8">
            {upcomingSessions.length > 0 && (
              <section>
                <h2 className="animate-slide-up section-title mb-4">
                  Upcoming Sessions
                </h2>
                <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-3">
                  {upcomingSessions.map((session) => {
                    const { date, time } = formatDateTime(session.scheduled_time);
                    const timeUntil = getTimeUntilSession(session.scheduled_time);
                    return (
                      <Card key={session.id} className="p-0 overflow-hidden shadow-premium hover:shadow-premium-hover transition-all duration-200">
                        <div className="p-5 border-b border-stone-100 dark:border-stone-700">
                          <div className="flex items-start justify-between mb-3">
                            <Avatar src={session.other_user?.profile_photo} name={session.other_user?.name} size="md" color="mint" />
                            <Badge variant="success">Upcoming</Badge>
                          </div>
                          <h3 className="card-title mb-1">
                            {session.title || session.skill}
                          </h3>
                          {session.title && (
                            <p className="text-xs font-medium text-brand-600 dark:text-brand-400 mb-0.5">
                              {session.skill}
                            </p>
                          )}
                          <p className="text-sm text-stone-400 dark:text-stone-500 mb-3">
                            with {session.other_user?.name}
                          </p>
                          <div className="space-y-1 text-xs text-stone-500 dark:text-stone-400">
                            <div className="flex items-center gap-1.5">
                              <Calendar size={14} />
                              <span>{date} at {time}</span>
                            </div>
                            <div className="flex items-center gap-1.5">
                              <Clock size={14} />
                              <span>{session.duration_minutes} minutes</span>
                            </div>
                          </div>
                        </div>
                        <div className="p-4 bg-stone-50 dark:bg-stone-800/50 space-y-2">
                          <Button
                            variant="primary"
                            className="w-full"
                            disabled={!canJoinSession(session)}
                            onClick={() => setSelectedSession(session)}
                          >
                            {canJoinSession(session) ? "Join Class" : `Starts in ${timeUntil}`}
                          </Button>

                          {session.my_role === "teacher" && (
                            <div className="text-center">
                              {confirmCancelId === session.id ? (
                                <div className="flex items-center justify-center gap-2 text-xs">
                                  <span className="text-stone-500 dark:text-stone-400">Cancel this session?</span>
                                  <button
                                    onClick={() => handleCancelSession(session.id)}
                                    disabled={cancellingId === session.id}
                                    className="font-medium text-rose-600 dark:text-rose-400 hover:text-rose-700 dark:hover:text-rose-300 disabled:opacity-50"
                                  >
                                    {cancellingId === session.id ? "Cancelling..." : "Yes, cancel"}
                                  </button>
                                  <button
                                    onClick={() => setConfirmCancelId(null)}
                                    className="font-medium text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200"
                                  >
                                    No
                                  </button>
                                </div>
                              ) : (
                                <button
                                  onClick={() => setConfirmCancelId(session.id)}
                                  className="text-xs text-stone-400 dark:text-stone-500 hover:text-rose-500 dark:hover:text-rose-400 transition-colors"
                                >
                                  Cancel session
                                </button>
                              )}
                            </div>
                          )}
                        </div>
                      </Card>
                    );
                  })}
                </div>
              </section>
            )}

            {liveNowSessions.length > 0 && (
              <section>
                <h2 className="animate-slide-up font-display text-xl font-semibold text-rose-600 dark:text-rose-400 mb-4">
                  Live Now
                </h2>
                <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-3">
                  {liveNowSessions.map((session) => {
                    const { date, time } = formatDateTime(session.scheduled_time);
                    return (
                      <Card key={session.id} className="p-0 overflow-hidden shadow-premium hover:shadow-premium-hover transition-all duration-200 border-rose-200 dark:border-rose-700">
                        <div className="p-5 border-b border-rose-100 dark:border-rose-800 bg-rose-50/30 dark:bg-rose-900/10">
                          <div className="flex items-start justify-between mb-3">
                            <Avatar src={session.other_user?.profile_photo} name={session.other_user?.name} size="md" color="coral" />
                            <Badge variant="danger">LIVE</Badge>
                          </div>
                          <h3 className="card-title mb-1">
                            {session.title || session.skill}
                          </h3>
                          {session.title && (
                            <p className="text-xs font-medium text-brand-600 dark:text-brand-400 mb-0.5">
                              {session.skill}
                            </p>
                          )}
                          <p className="text-sm text-stone-400 dark:text-stone-500 mb-3">
                            with {session.other_user?.name}
                          </p>
                          <div className="bg-rose-100 dark:bg-rose-900/20 rounded-lg p-2 text-center">
                            <span className="text-xs font-medium text-rose-600 dark:text-rose-400">Currently streaming</span>
                          </div>
                        </div>
                        <div className="p-4">
                          <Button
                            variant="danger"
                            className="w-full"
                            onClick={() => setSelectedSession(session)}
                          >
                            Enter Live Classroom
                          </Button>
                        </div>
                      </Card>
                    );
                  })}
                </div>
              </section>
            )}

            {pastSessions.length > 0 && (
              <section>
                <h2 className="animate-slide-up section-title mb-4">
                  Past Sessions
                </h2>
                <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-3">
                  {pastSessions.map((session) => {
                    const { date } = formatDateTime(session.scheduled_time);
                    const hasNotes = Boolean(session.has_notes || session.ai_notes);

                    return (
                      <Card key={session.id} className="p-0 overflow-hidden shadow-premium hover:shadow-premium-hover transition-all duration-200">
                        <div className="p-5 border-b border-stone-100 dark:border-stone-700">
                          <div className="flex items-start justify-between mb-3">
                            <Avatar src={session.other_user?.profile_photo} name={session.other_user?.name} size="md" color="brand" />
                            <Badge variant="success">Completed</Badge>
                          </div>
                          <h3 className="card-title mb-1">
                            {session.title || session.skill}
                          </h3>
                          {session.title && (
                            <p className="text-xs font-medium text-brand-600 dark:text-brand-400 mb-0.5">
                              {session.skill}
                            </p>
                          )}
                          <p className="text-sm text-stone-400 dark:text-stone-500 mb-3">
                            with {session.other_user?.name} on {date}
                          </p>
                        </div>
                        <div className="p-4 space-y-3 bg-stone-50 dark:bg-stone-800/50">
                          <Link
                            to={`/classroom/${session.id}/notes`}
                            className="block w-full text-center px-4 py-2 bg-mint-50 dark:bg-mint-900/30 text-mint-600 dark:text-mint-400 rounded-lg hover:bg-mint-100 dark:hover:bg-mint-800 transition-colors font-medium text-sm"
                          >
                            {hasNotes ? "View Notes & Recording" : "Notes, Recording & PDF"}
                          </Link>

                          <Button
                            variant="secondary"
                            size="sm"
                            className="w-full"
                            loading={notesPdfId === session.id}
                            disabled={notesPdfId !== null && notesPdfId !== session.id}
                            onClick={() => handleDownloadNotesPdf(session)}
                          >
                            <FileText size={14} />
                            {notesPdfId === session.id ? "Preparing PDF..." : "Download Session PDF"}
                          </Button>

                          {(session.can_view_recording ?? session.has_recording) && (
                            <Button
                              variant="secondary"
                              size="sm"
                              className="w-full"
                              loading={videoPdfId === session.id}
                              disabled={videoPdfId !== null && videoPdfId !== session.id}
                              onClick={() => handleGenerateVideoPdf(session)}
                            >
                              {videoPdfId === session.id ? (
                                "Generating PDF…"
                              ) : (
                                <>
                                  <FileText size={14} />
                                  Video to PDF
                                </>
                              )}
                            </Button>
                          )}

                          {videoPdfNotice?.sessionId === session.id && (
                            <p
                              className={`text-xs text-center ${
                                videoPdfNotice.type === "success"
                                  ? "text-mint-600 dark:text-mint-400"
                                  : "text-rose-600 dark:text-rose-400"
                              }`}
                            >
                              {videoPdfNotice.message}
                            </p>
                          )}

                          {session.my_role === "student" && session.effective_status === "completed" && !session.has_reviewed && (
                            <button
                              onClick={() => setRateSession(session)}
                              className="block w-full text-center px-4 py-2 bg-amber-50 dark:bg-amber-900/20 text-amber-600 dark:text-amber-400 rounded-lg hover:bg-amber-100 dark:hover:bg-amber-800 transition-colors font-medium text-sm"
                            >
                              <Star size={14} className="inline mr-1 text-amber-400 fill-amber-400" />
                              Rate this session
                            </button>
                          )}

                          <Button
                            variant="ghost"
                            size="sm"
                            className="w-full text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200"
                            onClick={() => setSelectedSession(session)}
                          >
                            View Details
                          </Button>
                        </div>
                      </Card>
                    );
                  })}
                </div>
              </section>
            )}

            {expiredSessions.length > 0 && (
              <section>
                <h2 className="animate-slide-up section-title text-stone-500 dark:text-stone-400 mb-4">
                  Missed Sessions
                </h2>
                <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-3">
                  {expiredSessions.map((session) => {
                    const { date, time } = formatDateTime(session.scheduled_time);
                    return (
                      <Card key={session.id} className="p-0 overflow-hidden shadow-premium hover:shadow-premium-hover transition-all duration-200 opacity-75">
                        <div className="p-5 border-b border-stone-100 dark:border-stone-700">
                          <div className="flex items-start justify-between mb-3">
                            <Avatar src={session.other_user?.profile_photo} name={session.other_user?.name} size="md" color="brand" />
                            <Badge variant="info">Expired</Badge>
                          </div>
                          <h3 className="card-title mb-1">
                            {session.title || session.skill}
                          </h3>
                          {session.title && (
                            <p className="text-xs font-medium text-brand-600 dark:text-brand-400 mb-0.5">
                              {session.skill}
                            </p>
                          )}
                          <p className="text-sm text-stone-400 dark:text-stone-500 mb-3">
                            with {session.other_user?.name}
                          </p>
                          <div className="space-y-1 text-xs text-stone-500 dark:text-stone-400">
                            <div className="flex items-center gap-1.5">
                              <Calendar size={14} />
                              <span>{date} at {time}</span>
                            </div>
                          </div>
                        </div>
                        <div className="p-4 bg-stone-50 dark:bg-stone-800/50">
                          <p className="text-xs text-stone-400 dark:text-stone-500 text-center">
                            This session was not started and has expired.
                          </p>
                        </div>
                      </Card>
                    );
                  })}
                </div>
              </section>
            )}

            {upcomingSessions.length === 0 && liveNowSessions.length === 0 && pastSessions.length === 0 && expiredSessions.length === 0 && !loading && (
              <EmptyState
                icon={<MonitorPlay size={40} className="text-stone-300 dark:text-stone-600" />}
                title="No live sessions yet"
                description="Teachers can schedule a session using the button above. Scheduled sessions will appear here for both teacher and student."
              />
            )}

            {selectedSession && (
              <div className="fixed inset-0 bg-black/50 backdrop-blur-sm flex items-center justify-center z-50 p-4">
                <div className="bg-white dark:bg-stone-800 rounded-3xl shadow-card-active animate-scale-in w-full max-w-2xl max-h-[90vh] overflow-y-auto">
                  <div className="p-6 border-b border-stone-200 dark:border-stone-700 sticky top-0 bg-white dark:bg-stone-800 z-10">
                    <div className="flex items-center justify-between">
                      <h2 className="font-display text-xl font-bold text-stone-900 dark:text-stone-100">
                        {selectedSession.title || `${selectedSession.skill} Session`}
                      </h2>
                      <button
                        onClick={() => setSelectedSession(null)}
                        className="p-2 hover:bg-stone-100 dark:hover:bg-stone-700 rounded-lg transition-colors"
                      >
                        <X size={18} />
                      </button>
                    </div>
                    <p className="text-sm text-stone-500 dark:text-stone-400 mt-1">
                      with {selectedSession.other_user?.name}
                    </p>
                  </div>

                  <div className="p-6 space-y-6">
                    <div className="grid grid-cols-2 gap-4">
                      <div>
                        <span className="text-xs font-medium text-stone-500 dark:text-stone-400 uppercase tracking-wide">
                          Scheduled Time
                        </span>
                        <p className="text-sm text-stone-900 dark:text-stone-100">
                          {formatDateTime(selectedSession.scheduled_time).date} at {formatDateTime(selectedSession.scheduled_time).time}
                        </p>
                      </div>
                      <div>
                        <span className="text-xs font-medium text-stone-500 dark:text-stone-400 uppercase tracking-wide">
                          Duration
                        </span>
                        <p className="text-sm text-stone-900 dark:text-stone-100">
                          {selectedSession.duration_minutes} minutes
                        </p>
                      </div>
                      <div>
                        <span className="text-xs font-medium text-stone-500 dark:text-stone-400 uppercase tracking-wide">
                          Status
                        </span>
                        <p className="text-sm">
                          <Badge variant={selectedSession.effective_status === "expired" ? "info" : "success"}>
                            {selectedSession.effective_status}
                          </Badge>
                        </p>
                      </div>
                      <div>
                        <span className="text-xs font-medium text-stone-500 dark:text-stone-400 uppercase tracking-wide">
                          Role
                        </span>
                        <p className="text-sm text-stone-900 dark:text-stone-100">
                          {selectedSession.my_role}
                        </p>
                      </div>
                    </div>

                    <div className="pt-4 border-t border-stone-200 dark:border-stone-700">
                      <h3 className="card-title mb-3">
                        Session Details
                      </h3>
                      {selectedSession.description && (
                        <p className="text-sm text-stone-700 dark:text-stone-200 mb-2">
                          {selectedSession.description}
                        </p>
                      )}
                      <p className="text-sm text-stone-600 dark:text-stone-300">
                        This session involves teaching <span className="font-medium text-stone-900 dark:text-stone-100">{selectedSession.skill}</span> to {selectedSession.other_user?.name}. The live classroom will include a video feed, whiteboard, real-time chat, and teacher controls for managing the class.
                      </p>
                    </div>

<div className="flex flex-wrap gap-3">
                      {canJoinSession(selectedSession) ? (
                        <Link
                          to={`/classroom/${selectedSession.id}`}
                          className="flex-1 btn-primary text-center"
                        >
                          Enter Live Classroom
                        </Link>
                      ) : (
                        <Button variant="secondary" className="flex-1" disabled>
                          {selectedSession.effective_status === "expired"
                            ? "Session expired"
                            : selectedSession.effective_status === "completed"
                            ? "Session completed"
                            : `Starts ${formatDateTime(selectedSession.scheduled_time).full}`}
                        </Button>
                      )}

                      {selectedSession.my_role === "teacher" && selectedSession.effective_status === "upcoming" && (
                        confirmCancelId === selectedSession.id ? (
                          <div className="flex items-center gap-2">
                            <span className="text-xs text-stone-500 dark:text-stone-400">Cancel this session?</span>
                            <button
                              onClick={() => handleCancelSession(selectedSession.id)}
                              disabled={cancellingId === selectedSession.id}
                              className="text-xs font-medium text-rose-600 dark:text-rose-400 hover:text-rose-700 disabled:opacity-50"
                            >
                              {cancellingId === selectedSession.id ? "Cancelling..." : "Yes"}
                            </button>
                            <button
                              onClick={() => setConfirmCancelId(null)}
                              className="text-xs font-medium text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200"
                            >
                              No
                            </button>
                          </div>
                        ) : (
                          <button
                            onClick={() => setConfirmCancelId(selectedSession.id)}
                            className="text-xs text-stone-400 dark:text-stone-500 hover:text-rose-500 dark:hover:text-rose-400 transition-colors px-3"
                          >
                            Cancel
                          </button>
                        )
                      )}

                      <Button
                        variant="ghost"
                        onClick={() => { setSelectedSession(null); setConfirmCancelId(null); }}
                      >
                        Close
                      </Button>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {rateSession && (
              <RateSessionModal
                session={rateSession}
                onClose={() => setRateSession(null)}
                onRated={loadLiveSessions}
              />
            )}
          </div>
        )}
      </div>
  );
}
