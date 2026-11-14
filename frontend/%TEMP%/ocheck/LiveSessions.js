import { useState, useEffect, useMemo } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card from "../ui/Card.jsx";
import Avatar from "../ui/Avatar.jsx";
import Badge from "../ui/Badge.jsx";
import Button from "../ui/Button.jsx";
import Spinner from "../ui/Spinner.jsx";
import EmptyState from "../ui/EmptyState.jsx";
export default function LiveSessions() {
  const { user } = useAuth();
  useSetTitle("Live Sessions");
  const [sessions, setSessions] = useState([]);
  const [upcomingSessions, setUpcomingSessions] = useState([]);
  const [liveNowSessions, setLiveNowSessions] = useState([]);
  const [pastSessions, setPastSessions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [selectedSession, setSelectedSession] = useState(null);
  useEffect(() => {
    if (user) {
      loadLiveSessions();
    }
  }, [user]);
  async function loadLiveSessions() {
    setLoading(true);
    try {
      const response = await api.listLiveSessions();
      const allSessions = response.live_sessions || [];
      setSessions(allSessions);
      const now = /* @__PURE__ */ new Date();
      const upcoming = allSessions.filter(
        (s) => new Date(s.scheduled_time) > now && s.status === "scheduled"
      );
      const liveNow = allSessions.filter(
        (s) => new Date(s.scheduled_time) <= now && s.status === "live"
      );
      const past = allSessions.filter(
        (s) => s.status === "completed" || s.status === "cancelled"
      );
      setUpcomingSessions(upcoming);
      setLiveNowSessions(liveNow);
      setPastSessions(past);
    } catch (error) {
      console.error("Failed to load live sessions:", error);
    } finally {
      setLoading(false);
    }
  }
  function formatDateTime(dateString) {
    const date = new Date(dateString);
    return {
      date: date.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" }),
      time: date.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", hour12: true })
    };
  }
  function canJoinSession(session) {
    const now = /* @__PURE__ */ new Date();
    const scheduledTime = new Date(session.scheduled_time);
    const timeDiff = scheduledTime - now;
    const oneHourBefore = 60 * 60 * 1e3;
    return session.status === "scheduled" && timeDiff >= 0 && timeDiff <= oneHourBefore;
  }
  function isLiveNow(session) {
    const now = /* @__PURE__ */ new Date();
    const scheduledTime = new Date(session.scheduled_time);
    return session.status === "live" && now >= scheduledTime;
  }
  return /* @__PURE__ */ React.createElement("div", { className: "space-y-8" }, /* @__PURE__ */ React.createElement("div", { className: "flex items-center justify-between" }, /* @__PURE__ */ React.createElement("div", null, /* @__PURE__ */ React.createElement("h1", { className: "font-display text-3xl font-bold text-stone-900 dark:text-stone-100 mb-2" }, "Live Sessions"), /* @__PURE__ */ React.createElement("p", { className: "text-stone-500 dark:text-stone-400" }, "Your upcoming and past live sessions. To schedule a new session, go to the Hub."))), loading ? /* @__PURE__ */ React.createElement("div", { className: "flex items-center justify-center py-16" }, /* @__PURE__ */ React.createElement(Spinner, { size: "lg", className: "mx-auto" })) : /* @__PURE__ */ React.createElement("div", { className: "space-y-8" }, upcomingSessions.length > 0 && /* @__PURE__ */ React.createElement("section", null, /* @__PURE__ */ React.createElement("h2", { className: "font-display text-xl font-semibold text-stone-900 dark:text-stone-100 mb-4" }, "Upcoming Sessions"), /* @__PURE__ */ React.createElement("div", { className: "grid gap-6 md:grid-cols-2 lg:grid-cols-3" }, upcomingSessions.map((session) => {
    const { date, time } = formatDateTime(session.scheduled_time);
    return /* @__PURE__ */ React.createElement(Card, { key: session.id, className: "p-0 overflow-hidden" }, /* @__PURE__ */ React.createElement("div", { className: "p-5 border-b border-stone-100 dark:border-stone-700" }, /* @__PURE__ */ React.createElement("div", { className: "flex items-start justify-between mb-3" }, /* @__PURE__ */ React.createElement(Avatar, { src: session.other_user?.profile_photo, name: session.other_user?.name, size: "md", color: "mint" }), /* @__PURE__ */ React.createElement(Badge, { variant: "success" }, "Upcoming")), /* @__PURE__ */ React.createElement("h3", { className: "font-semibold text-stone-900 dark:text-stone-100 mb-1" }, session.skill), /* @__PURE__ */ React.createElement("p", { className: "text-sm text-stone-400 dark:text-stone-500 mb-3" }, "with ", session.other_user?.name), /* @__PURE__ */ React.createElement("div", { className: "space-y-1 text-xs text-stone-500 dark:text-stone-400" }, /* @__PURE__ */ React.createElement("div", { className: "flex items-center gap-1.5" }, /* @__PURE__ */ React.createElement("svg", { className: "w-3.5 h-3.5", fill: "none", viewBox: "0 0 24 24", stroke: "currentColor" }, /* @__PURE__ */ React.createElement("path", { strokeLinecap: "round", strokeLinejoin: "round", strokeWidth: "2", d: "M8 7V3m8 4L10 21m2-18l4 16m-2-2L10 3" })), /* @__PURE__ */ React.createElement("span", null, date, " at ", time)), /* @__PURE__ */ React.createElement("div", { className: "flex items-center gap-1.5" }, /* @__PURE__ */ React.createElement("svg", { className: "w-3.5 h-3.5", fill: "none", viewBox: "0 0 24 24", stroke: "currentColor" }, /* @__PURE__ */ React.createElement("path", { strokeLinecap: "round", strokeLinejoin: "round", strokeWidth: "2", d: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z" })), /* @__PURE__ */ React.createElement("span", null, session.duration_minutes, " minutes")))), /* @__PURE__ */ React.createElement("div", { className: "p-4 bg-stone-50 dark:bg-stone-800/50" }, /* @__PURE__ */ React.createElement(
      Button,
      {
        variant: "primary",
        className: "w-full",
        disabled: !canJoinSession(session),
        onClick: () => setSelectedSession(session)
      },
      canJoinSession(session) ? "Join Class" : `Starts ${date} at ${time}`
    )));
  }))), liveNowSessions.length > 0 && /* @__PURE__ */ React.createElement("section", null, /* @__PURE__ */ React.createElement("h2", { className: "font-display text-xl font-semibold text-rose-600 dark:text-rose-400 mb-4" }, "Live Now"), /* @__PURE__ */ React.createElement("div", { className: "grid gap-6 md:grid-cols-2 lg:grid-cols-3" }, liveNowSessions.map((session) => {
    const { date, time } = formatDateTime(session.scheduled_time);
    return /* @__PURE__ */ React.createElement(Card, { key: session.id, className: "p-0 overflow-hidden border-rose-200 dark:border-rose-700" }, /* @__PURE__ */ React.createElement("div", { className: "p-5 border-b border-rose-100 dark:border-rose-800 bg-rose-50/30 dark:bg-rose-900/10" }, /* @__PURE__ */ React.createElement("div", { className: "flex items-start justify-between mb-3" }, /* @__PURE__ */ React.createElement(Avatar, { src: session.other_user?.profile_photo, name: session.other_user?.name, size: "md", color: "coral" }), /* @__PURE__ */ React.createElement(Badge, { variant: "danger" }, "LIVE")), /* @__PURE__ */ React.createElement("h3", { className: "font-semibold text-stone-900 dark:text-stone-100 mb-1" }, session.skill), /* @__PURE__ */ React.createElement("p", { className: "text-sm text-stone-400 dark:text-stone-500 mb-3" }, "with ", session.other_user?.name), /* @__PURE__ */ React.createElement("div", { className: "bg-rose-100 dark:bg-rose-900/20 rounded-lg p-2 text-center" }, /* @__PURE__ */ React.createElement("span", { className: "text-xs font-medium text-rose-600 dark:text-rose-400" }, "Currently streaming"))), /* @__PURE__ */ React.createElement("div", { className: "p-4" }, /* @__PURE__ */ React.createElement(
      Button,
      {
        variant: "danger",
        className: "w-full",
        onClick: () => setSelectedSession(session)
      },
      "Enter Live Classroom"
    )));
  }))), pastSessions.length > 0 && /* @__PURE__ */ React.createElement("section", null, /* @__PURE__ */ React.createElement("h2", { className: "font-display text-xl font-semibold text-stone-900 dark:text-stone-100 mb-4" }, "Past Sessions"), /* @__PURE__ */ React.createElement("div", { className: "grid gap-6 md:grid-cols-2 lg:grid-cols-3" }, pastSessions.map((session) => {
    const { date } = formatDateTime(session.scheduled_time);
    const hasRecording = session.recording_file_id && session.recording_status === "idle";
    const hasNotes = session.ai_notes;
    return /* @__PURE__ */ React.createElement(Card, { key: session.id, className: "p-0 overflow-hidden" }, /* @__PURE__ */ React.createElement("div", { className: "p-5 border-b border-stone-100 dark:border-stone-700" }, /* @__PURE__ */ React.createElement("div", { className: "flex items-start justify-between mb-3" }, /* @__PURE__ */ React.createElement(Avatar, { src: session.other_user?.profile_photo, name: session.other_user?.name, size: "md", color: "brand" }), /* @__PURE__ */ React.createElement(Badge, { variant: "success" }, "Completed")), /* @__PURE__ */ React.createElement("h3", { className: "font-semibold text-stone-900 dark:text-stone-100 mb-1" }, session.skill), /* @__PURE__ */ React.createElement("p", { className: "text-sm text-stone-400 dark:text-stone-500 mb-3" }, "with ", session.other_user?.name, " on ", date)), /* @__PURE__ */ React.createElement("div", { className: "p-4 space-y-3 bg-stone-50 dark:bg-stone-800/50" }, hasRecording && /* @__PURE__ */ React.createElement(
      "a",
      {
        href: api.recordingStreamUrl(session.id),
        className: "block w-full text-center px-4 py-2 bg-brand-50 dark:bg-brand-900/30 text-brand-600 dark:text-brand-400 rounded-lg hover:bg-brand-100 dark:hover:bg-brand-800 transition-colors font-medium text-sm",
        download: true
      },
      "Download Recording"
    ), /* @__PURE__ */ React.createElement(
      Link,
      {
        to: `/classroom/${session.id}/notes`,
        className: "block w-full text-center px-4 py-2 bg-mint-50 dark:bg-mint-900/30 text-mint-600 dark:text-mint-400 rounded-lg hover:bg-mint-100 dark:hover:bg-mint-800 transition-colors font-medium text-sm"
      },
      hasNotes ? "View Session Notes" : "Generate Notes"
    ), /* @__PURE__ */ React.createElement(
      Button,
      {
        variant: "ghost",
        size: "sm",
        className: "w-full text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200",
        onClick: () => setSelectedSession(session)
      },
      "View Details"
    )));
  }))), upcomingSessions.length === 0 && liveNowSessions.length === 0 && pastSessions.length === 0 && !loading && /* @__PURE__ */ React.createElement(
    EmptyState,
    {
      icon: "\u{1F3A5}",
      title: "No live sessions yet",
      description: "Teachers can schedule sessions from the Hub's Teaching tab. Scheduled sessions will appear here for both teacher and student."
    }
  ), selectedSession && /* @__PURE__ */ React.createElement("div", { className: "fixed inset-0 bg-black/50 backdrop-blur-sm flex items-center justify-center z-50 p-4" }, /* @__PURE__ */ React.createElement("div", { className: "bg-white dark:bg-stone-800 rounded-2xl shadow-xl w-full max-w-2xl max-h-[90vh] overflow-y-auto" }, /* @__PURE__ */ React.createElement("div", { className: "p-6 border-b border-stone-200 dark:border-stone-700 sticky top-0 bg-white dark:bg-stone-800 z-10" }, /* @__PURE__ */ React.createElement("div", { className: "flex items-center justify-between" }, /* @__PURE__ */ React.createElement("h2", { className: "font-display text-xl font-bold text-stone-900 dark:text-stone-100" }, selectedSession.skill, " Session"), /* @__PURE__ */ React.createElement(
    "button",
    {
      onClick: () => setSelectedSession(null),
      className: "p-2 hover:bg-stone-100 dark:hover:bg-stone-700 rounded-lg transition-colors"
    },
    /* @__PURE__ */ React.createElement("svg", { className: "w-5 h-5", fill: "none", viewBox: "0 0 24 24", stroke: "currentColor" }, /* @__PURE__ */ React.createElement("path", { strokeLinecap: "round", strokeLinejoin: "round", strokeWidth: "2", d: "M6 18L18 6M6 6l12 12" }))
  )), /* @__PURE__ */ React.createElement("p", { className: "text-sm text-stone-500 dark:text-stone-400 mt-1" }, "with ", selectedSession.other_user?.name)), /* @__PURE__ */ React.createElement("div", { className: "p-6 space-y-6" }, /* @__PURE__ */ React.createElement("div", { className: "grid grid-cols-2 gap-4" }, /* @__PURE__ */ React.createElement("div", null, /* @__PURE__ */ React.createElement("span", { className: "text-xs font-medium text-stone-500 dark:text-stone-400 uppercase tracking-wide" }, "Scheduled Time"), /* @__PURE__ */ React.createElement("p", { className: "text-sm text-stone-900 dark:text-stone-100" }, formatDateTime(selectedSession.scheduled_time).date, " at ", formatDateTime(selectedSession.scheduled_time).time)), /* @__PURE__ */ React.createElement("div", null, /* @__PURE__ */ React.createElement("span", { className: "text-xs font-medium text-stone-500 dark:text-stone-400 uppercase tracking-wide" }, "Duration"), /* @__PURE__ */ React.createElement("p", { className: "text-sm text-stone-900 dark:text-stone-100" }, selectedSession.duration_minutes, " minutes")), /* @__PURE__ */ React.createElement("div", null, /* @__PURE__ */ React.createElement("span", { className: "text-xs font-medium text-stone-500 dark:text-stone-400 uppercase tracking-wide" }, "Status"), /* @__PURE__ */ React.createElement("p", { className: "text-sm" }, /* @__PURE__ */ React.createElement(Badge, { variant: "success" }, selectedSession.status))), /* @__PURE__ */ React.createElement("div", null, /* @__PURE__ */ React.createElement("span", { className: "text-xs font-medium text-stone-500 dark:text-stone-400 uppercase tracking-wide" }, "Role"), /* @__PURE__ */ React.createElement("p", { className: "text-sm text-stone-900 dark:text-stone-100" }, selectedSession.my_role))), /* @__PURE__ */ React.createElement("div", { className: "pt-4 border-t border-stone-200 dark:border-stone-700" }, /* @__PURE__ */ React.createElement("h3", { className: "font-semibold text-stone-900 dark:text-stone-100 mb-3" }, "Session Details"), /* @__PURE__ */ React.createElement("p", { className: "text-sm text-stone-600 dark:text-stone-300" }, "This session involves teaching ", /* @__PURE__ */ React.createElement("span", { className: "font-medium text-stone-900 dark:text-stone-100" }, selectedSession.skill), " to ", selectedSession.other_user?.name, ". The live classroom will include a video feed, whiteboard, real-time chat, and teacher controls for managing the class.")), /* @__PURE__ */ React.createElement("div", { className: "flex gap-3" }, canJoinSession(selectedSession) || isLiveNow(selectedSession) ? /* @__PURE__ */ React.createElement(
    Link,
    {
      to: `/classroom/${selectedSession.id}`,
      className: "flex-1 btn-primary text-center"
    },
    isLiveNow(selectedSession) ? "Enter Live Classroom" : "Join Class"
  ) : /* @__PURE__ */ React.createElement(Button, { variant: "secondary", className: "flex-1", disabled: true }, canJoinSession(selectedSession) ? "Join Class" : `Session at ${formatDateTime(selectedSession.scheduled_time).date}`), /* @__PURE__ */ React.createElement(
    Button,
    {
      variant: "ghost",
      onClick: () => setSelectedSession(null)
    },
    "Close"
  )))))));
}
