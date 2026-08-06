import { useState, useEffect, useCallback } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Tabs from "../ui/Tabs.jsx";
import Card from "../ui/Card.jsx";
import Avatar from "../ui/Avatar.jsx";
import Badge, { StatusBadge, SkillBadge, skillColor } from "../ui/Badge.jsx";
import Button from "../ui/Button.jsx";
import Spinner from "../ui/Spinner.jsx";
import EmptyState from "../ui/EmptyState.jsx";
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const JOIN_WINDOW_MS = 15 * 60 * 1e3;
function fmtDateTime(iso) {
  const d = new Date(iso);
  return d.toLocaleString(void 0, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}
function isJoinable(iso) {
  const t = new Date(iso).getTime();
  return Date.now() >= t - JOIN_WINDOW_MS;
}
function groupByConnection(liveSessions, seedConnections = []) {
  const groups = /* @__PURE__ */ new Map();
  for (const c of seedConnections) {
    const key = c.id || c.name || "unknown";
    if (!groups.has(key)) {
      groups.set(key, {
        other: { id: c.id, name: c.name, profile_photo: c.photo },
        skill: c.skill,
        past: [],
        upcoming: null
      });
    }
  }
  for (const s of liveSessions) {
    const key = s.other_user?.id || s.other_user?.name || "unknown";
    if (!groups.has(key)) {
      groups.set(key, { other: s.other_user, skill: s.skill, past: [], upcoming: null });
    }
    const g = groups.get(key);
    if (s.other_user) g.other = s.other_user;
    if (s.skill) g.skill = s.skill;
    const isUpcoming = (s.status === "scheduled" || s.status === "live") && new Date(s.scheduled_time).getTime() >= Date.now() - JOIN_WINDOW_MS;
    if (isUpcoming) {
      if (!g.upcoming || new Date(s.scheduled_time) < new Date(g.upcoming.scheduled_time)) g.upcoming = s;
    } else {
      g.past.push(s);
    }
  }
  for (const g of groups.values()) {
    g.past.sort((a, b) => new Date(b.scheduled_time) - new Date(a.scheduled_time));
  }
  return Array.from(groups.values());
}
function ScheduleModal({ student, skill, onClose, onScheduled }) {
  const [date, setDate] = useState("");
  const [time, setTime] = useState("");
  const [duration, setDuration] = useState(60);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const minDate = (/* @__PURE__ */ new Date()).toISOString().split("T")[0];
  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!date || !time) {
      setError("Please choose a date and time");
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      const scheduledTime = (/* @__PURE__ */ new Date(`${date}T${time}`)).toISOString();
      await api.scheduleLiveSession({
        student_id: student.id,
        skill,
        scheduled_time: scheduledTime,
        duration_minutes: duration
      });
      await onScheduled();
      onClose();
    } catch (err) {
      setError(err.message || "Failed to schedule session");
    } finally {
      setSubmitting(false);
    }
  };
  return /* @__PURE__ */ React.createElement("div", { className: "fixed inset-0 bg-black/50 backdrop-blur-sm flex items-center justify-center z-50 p-4", onClick: onClose }, /* @__PURE__ */ React.createElement("div", { className: "bg-white dark:bg-stone-800 rounded-2xl shadow-xl w-full max-w-md", onClick: (e) => e.stopPropagation() }, /* @__PURE__ */ React.createElement("div", { className: "p-5 border-b border-stone-200 dark:border-stone-700 flex items-center justify-between" }, /* @__PURE__ */ React.createElement("div", null, /* @__PURE__ */ React.createElement("h2", { className: "font-display text-lg font-bold text-stone-900 dark:text-stone-100" }, "Schedule Live Session"), /* @__PURE__ */ React.createElement("p", { className: "text-xs text-stone-500 dark:text-stone-400 mt-0.5" }, skill, " with ", student.name)), /* @__PURE__ */ React.createElement("button", { onClick: onClose, className: "p-2 hover:bg-stone-100 dark:hover:bg-stone-700 rounded-lg transition-colors" }, /* @__PURE__ */ React.createElement("svg", { className: "w-5 h-5", fill: "none", viewBox: "0 0 24 24", stroke: "currentColor" }, /* @__PURE__ */ React.createElement("path", { strokeLinecap: "round", strokeLinejoin: "round", strokeWidth: "2", d: "M6 18L18 6M6 6l12 12" })))), /* @__PURE__ */ React.createElement("form", { onSubmit: handleSubmit, className: "p-5 space-y-4" }, error && /* @__PURE__ */ React.createElement("div", { className: "bg-rose-50 dark:bg-rose-900/20 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-3 py-2 rounded-lg" }, error), /* @__PURE__ */ React.createElement("div", { className: "grid grid-cols-2 gap-3" }, /* @__PURE__ */ React.createElement("div", null, /* @__PURE__ */ React.createElement("label", { className: "text-xs font-medium text-stone-500 dark:text-stone-400 mb-1 block" }, "Date"), /* @__PURE__ */ React.createElement("input", { type: "date", value: date, min: minDate, onChange: (e) => setDate(e.target.value), className: "input-base w-full", required: true })), /* @__PURE__ */ React.createElement("div", null, /* @__PURE__ */ React.createElement("label", { className: "text-xs font-medium text-stone-500 dark:text-stone-400 mb-1 block" }, "Time"), /* @__PURE__ */ React.createElement("input", { type: "time", value: time, onChange: (e) => setTime(e.target.value), className: "input-base w-full", required: true }))), /* @__PURE__ */ React.createElement("div", null, /* @__PURE__ */ React.createElement("label", { className: "text-xs font-medium text-stone-500 dark:text-stone-400 mb-1 block" }, "Duration"), /* @__PURE__ */ React.createElement("select", { value: duration, onChange: (e) => setDuration(Number(e.target.value)), className: "input-base w-full" }, /* @__PURE__ */ React.createElement("option", { value: 30 }, "30 minutes"), /* @__PURE__ */ React.createElement("option", { value: 45 }, "45 minutes"), /* @__PURE__ */ React.createElement("option", { value: 60 }, "1 hour"), /* @__PURE__ */ React.createElement("option", { value: 90 }, "1.5 hours"), /* @__PURE__ */ React.createElement("option", { value: 120 }, "2 hours"))), /* @__PURE__ */ React.createElement("div", { className: "flex items-center justify-end gap-2 pt-1" }, /* @__PURE__ */ React.createElement(Button, { variant: "ghost", type: "button", onClick: onClose }, "Cancel"), /* @__PURE__ */ React.createElement(Button, { variant: "primary", type: "submit", loading: submitting, disabled: !date || !time }, "Schedule")))));
}
function ConnectionCard({ group, role, onScheduled }) {
  const { other, skill, past, upcoming } = group;
  const isTeacher = role === "teacher";
  const color = skillColor(skill);
  const [scheduling, setScheduling] = useState(false);
  return /* @__PURE__ */ React.createElement(Card, { className: "p-4 flex flex-col" }, /* @__PURE__ */ React.createElement("div", { className: "flex items-center gap-3" }, /* @__PURE__ */ React.createElement(Avatar, { src: other?.profile_photo, name: other?.name, size: "md", color: isTeacher ? "brand" : "mint" }), /* @__PURE__ */ React.createElement("div", { className: "min-w-0 flex-1" }, /* @__PURE__ */ React.createElement("p", { className: "font-medium text-stone-900 dark:text-stone-100 truncate" }, other?.name || "Unknown"), /* @__PURE__ */ React.createElement("span", { className: `badge ${color.bg} ${color.text} font-medium mt-1` }, skill))), past.length > 0 && /* @__PURE__ */ React.createElement("div", { className: "mt-3 pt-3 border-t border-stone-100 dark:border-stone-700 space-y-1.5" }, /* @__PURE__ */ React.createElement("p", { className: "text-xs font-medium text-stone-500 dark:text-stone-400" }, "Past sessions"), past.slice(0, 4).map((s) => /* @__PURE__ */ React.createElement("div", { key: s.id, className: "flex items-center justify-between text-xs" }, /* @__PURE__ */ React.createElement("span", { className: "text-stone-600 dark:text-stone-300" }, fmtDateTime(s.scheduled_time)), /* @__PURE__ */ React.createElement(StatusBadge, { status: s.status }))), past.length > 4 && /* @__PURE__ */ React.createElement(Link, { to: "/live-sessions", className: "text-xs text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium block" }, "View all ", past.length)), /* @__PURE__ */ React.createElement("div", { className: "mt-3 pt-3 border-t border-stone-100 dark:border-stone-700" }, upcoming ? /* @__PURE__ */ React.createElement("div", { className: "rounded-xl bg-brand-50 dark:bg-brand-900/20 px-3 py-2.5" }, /* @__PURE__ */ React.createElement("p", { className: "text-xs text-brand-700 dark:text-brand-300 font-medium" }, "Upcoming"), /* @__PURE__ */ React.createElement("p", { className: "text-sm text-stone-900 dark:text-stone-100 mt-0.5" }, fmtDateTime(upcoming.scheduled_time)), /* @__PURE__ */ React.createElement("div", { className: "mt-2" }, isJoinable(upcoming.scheduled_time) ? /* @__PURE__ */ React.createElement(Button, { variant: "success", size: "sm", as: Link, to: `/classroom/${upcoming.id}`, className: "w-full" }, isTeacher ? "Start Class" : "Join Session") : /* @__PURE__ */ React.createElement(Button, { variant: "success", size: "sm", disabled: true, className: "w-full" }, isTeacher ? "Starts " + fmtDateTime(upcoming.scheduled_time) : "Waiting to start"))) : isTeacher ? /* @__PURE__ */ React.createElement(
    "button",
    {
      type: "button",
      onClick: () => setScheduling(true),
      className: "block w-full text-center text-sm text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium py-1.5"
    },
    "Schedule Live Session"
  ) : /* @__PURE__ */ React.createElement("p", { className: "text-center text-xs text-stone-400 dark:text-stone-500 py-1.5" }, "Waiting for ", other?.name || "teacher", " to schedule")), scheduling && /* @__PURE__ */ React.createElement(
    ScheduleModal,
    {
      student: other,
      skill,
      onClose: () => setScheduling(false),
      onScheduled
    }
  ));
}
function TeachingTab() {
  const { user, refreshUser } = useAuth();
  const listings = user?.skills_teaching || [];
  const [requests, setRequests] = useState([]);
  const [requestsLoading, setRequestsLoading] = useState(true);
  const [availability, setAvailability] = useState(user?.availability || []);
  const [availEditing, setAvailEditing] = useState(false);
  const [availSaving, setAvailSaving] = useState(false);
  const [availDraft, setAvailDraft] = useState([]);
  const [liveSessions, setLiveSessions] = useState([]);
  const [liveLoading, setLiveLoading] = useState(true);
  const loadLive = useCallback(async () => {
    try {
      const data = await api.listLiveSessions();
      setLiveSessions(data.live_sessions || []);
    } catch {
      setLiveSessions([]);
    } finally {
      setLiveLoading(false);
    }
  }, []);
  useEffect(() => {
    api.getRequests("incoming").then((data) => setRequests(data.requests || [])).catch(() => setRequests([])).finally(() => setRequestsLoading(false));
    loadLive();
  }, [loadLive]);
  const studentSeeds = [];
  const seenStudents = /* @__PURE__ */ new Set();
  requests.filter((r) => r.status === "accepted" && r.to_user_id === user?.id).forEach((r) => {
    if (seenStudents.has(r.from_user_id)) return;
    seenStudents.add(r.from_user_id);
    studentSeeds.push({ id: r.from_user_id, name: r.from_user_name, photo: r.from_user_photo, skill: r.skill });
  });
  const teachingGroups = groupByConnection(
    liveSessions.filter((s) => s.my_role === "teacher"),
    studentSeeds
  );
  useEffect(() => {
    setAvailability(user?.availability || []);
  }, [user?.availability]);
  const pendingBySkill = {};
  requests.filter((r) => r.status === "pending").forEach((r) => {
    if (!pendingBySkill[r.skill]) pendingBySkill[r.skill] = [];
    pendingBySkill[r.skill].push(r);
  });
  const startAvailEdit = () => {
    setAvailDraft(availability.map((s) => ({ ...s })));
    setAvailEditing(true);
  };
  const addAvailSlot = () => {
    setAvailDraft([...availDraft, { day: "Monday", start_time: "09:00", end_time: "10:00" }]);
  };
  const updateAvailSlot = (idx, field, value) => {
    const next = [...availDraft];
    next[idx] = { ...next[idx], [field]: value };
    setAvailDraft(next);
  };
  const removeAvailSlot = (idx) => {
    setAvailDraft(availDraft.filter((_, i) => i !== idx));
  };
  const saveAvail = async () => {
    setAvailSaving(true);
    try {
      const data = await api.updateAvailability(availDraft);
      setAvailability(data.availability);
      await refreshUser();
      setAvailEditing(false);
    } catch {
    } finally {
      setAvailSaving(false);
    }
  };
  return /* @__PURE__ */ React.createElement("div", { className: "space-y-8" }, /* @__PURE__ */ React.createElement("section", null, /* @__PURE__ */ React.createElement("div", { className: "flex items-center justify-between mb-4" }, /* @__PURE__ */ React.createElement("h2", { className: "section-title" }, "My Students"), /* @__PURE__ */ React.createElement(Link, { to: "/live-sessions", className: "text-sm text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium" }, "View all sessions")), liveLoading ? /* @__PURE__ */ React.createElement(Card, { className: "p-6 text-center" }, /* @__PURE__ */ React.createElement(Spinner, { size: "sm", className: "mx-auto" })) : teachingGroups.length === 0 ? /* @__PURE__ */ React.createElement(
    EmptyState,
    {
      icon: "\u{1F4DA}",
      title: "No students yet",
      description: "Accept learning requests to connect with students, then schedule live sessions here."
    }
  ) : /* @__PURE__ */ React.createElement("div", { className: "grid gap-4 sm:grid-cols-2 lg:grid-cols-3" }, teachingGroups.map((g) => /* @__PURE__ */ React.createElement(ConnectionCard, { key: g.other?.id || g.other?.name, group: g, role: "teacher", onScheduled: loadLive })))), /* @__PURE__ */ React.createElement("section", null, /* @__PURE__ */ React.createElement("div", { className: "flex items-center justify-between mb-4" }, /* @__PURE__ */ React.createElement("h2", { className: "section-title" }, "My Teaching Listings"), /* @__PURE__ */ React.createElement(Link, { to: "/skills", className: "text-sm text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium" }, "+ Add skill")), listings.length === 0 ? /* @__PURE__ */ React.createElement(
    EmptyState,
    {
      icon: "\\uD83C\\uDF93",
      title: "No teaching skills yet",
      description: "Add skills you can teach to start receiving learning requests.",
      action: /* @__PURE__ */ React.createElement(Button, { variant: "primary", as: Link, to: "/skills" }, "Add your first skill")
    }
  ) : /* @__PURE__ */ React.createElement("div", { className: "grid gap-4 sm:grid-cols-2 lg:grid-cols-3" }, listings.map((s) => {
    const pending = pendingBySkill[s.skill_name] || [];
    return /* @__PURE__ */ React.createElement(Card, { key: s.skill_name, className: "overflow-hidden" }, s.demo_video_url ? /* @__PURE__ */ React.createElement("div", { className: "relative bg-stone-900 h-36 flex items-center justify-center" }, /* @__PURE__ */ React.createElement("video", { src: s.demo_video_url, className: "w-full h-full object-cover", preload: "metadata" }), /* @__PURE__ */ React.createElement("div", { className: "absolute inset-0 bg-black/30 flex items-center justify-center" }, /* @__PURE__ */ React.createElement("svg", { className: "w-10 h-10 text-white/80", fill: "currentColor", viewBox: "0 0 24 24" }, /* @__PURE__ */ React.createElement("path", { d: "M8 5v14l11-7z" })))) : /* @__PURE__ */ React.createElement("div", { className: "h-36 bg-stone-100 dark:bg-stone-700 flex items-center justify-center text-stone-300 dark:text-stone-500" }, /* @__PURE__ */ React.createElement("svg", { className: "w-10 h-10", fill: "none", stroke: "currentColor", viewBox: "0 0 24 24" }, /* @__PURE__ */ React.createElement("path", { strokeLinecap: "round", strokeLinejoin: "round", strokeWidth: "1.5", d: "M15.75 10.5l4.72-4.72a.75.75 0 011.28.53v11.38a.75.75 0 01-1.28.53l-4.72-4.72M4.5 18.75h9a2.25 2.25 0 002.25-2.25v-9a2.25 2.25 0 00-2.25-2.25h-9A2.25 2.25 0 002.25 7.5v9a2.25 2.25 0 002.25 2.25z" }))), /* @__PURE__ */ React.createElement("div", { className: "p-4" }, /* @__PURE__ */ React.createElement("div", { className: "flex items-start justify-between" }, /* @__PURE__ */ React.createElement("div", null, /* @__PURE__ */ React.createElement("h3", { className: "font-semibold text-stone-900 dark:text-stone-100" }, s.skill_name), /* @__PURE__ */ React.createElement("div", { className: "flex items-center gap-2 mt-1" }, s.rating_avg != null ? /* @__PURE__ */ React.createElement("span", { className: "flex items-center gap-1 text-sm text-amber-500 font-medium" }, "\u2605 ", s.rating_avg.toFixed(1)) : /* @__PURE__ */ React.createElement("span", { className: "text-sm text-stone-400 dark:text-stone-500" }, "No ratings"), /* @__PURE__ */ React.createElement("span", { className: "text-xs text-stone-400 dark:text-stone-500" }, s.sessions_taught, " session", s.sessions_taught !== 1 ? "s" : ""))), s.certificates?.length > 0 && /* @__PURE__ */ React.createElement(
      "a",
      {
        href: s.certificates[0].url,
        target: "_blank",
        rel: "noopener noreferrer",
        className: "badge badge-success text-[11px]"
      },
      s.certificates.length,
      " Cert",
      s.certificates.length !== 1 ? "s" : ""
    )), pending.length > 0 && /* @__PURE__ */ React.createElement("div", { className: "mt-3 pt-3 border-t border-stone-100 dark:border-stone-700" }, /* @__PURE__ */ React.createElement("p", { className: "text-xs font-medium text-stone-500 dark:text-stone-400 mb-2" }, pending.length, " pending request", pending.length !== 1 ? "s" : ""), /* @__PURE__ */ React.createElement("div", { className: "space-y-2" }, pending.slice(0, 3).map((r) => /* @__PURE__ */ React.createElement("div", { key: r.id, className: "flex items-center justify-between" }, /* @__PURE__ */ React.createElement("div", { className: "flex items-center gap-2 min-w-0" }, /* @__PURE__ */ React.createElement(
      Avatar,
      {
        src: r.from_user_photo,
        name: r.from_user_name,
        size: "xs",
        color: "brand"
      }
    ), /* @__PURE__ */ React.createElement("span", { className: "text-xs text-stone-700 dark:text-stone-300 truncate" }, r.from_user_name)), /* @__PURE__ */ React.createElement(Link, { to: "/requests", className: "text-xs text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium flex-shrink-0" }, "Review"))), pending.length > 3 && /* @__PURE__ */ React.createElement(Link, { to: "/requests", className: "text-xs text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium block" }, "View all ", pending.length, " requests"))), /* @__PURE__ */ React.createElement("div", { className: "mt-3 pt-3 border-t border-stone-100 dark:border-stone-700 flex items-center gap-3" }, /* @__PURE__ */ React.createElement(Link, { to: "/skills", className: "text-xs text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 font-medium" }, "Edit listing"), /* @__PURE__ */ React.createElement(
      Link,
      {
        to: `/schedule-session?skill=${encodeURIComponent(s.skill_name)}`,
        className: "text-xs text-brand-600 dark:text-brand-400 hover:text-brand-700 dark:hover:text-brand-300 font-medium ml-auto"
      },
      "Schedule Live Session"
    ))));
  }))), /* @__PURE__ */ React.createElement("section", null, /* @__PURE__ */ React.createElement("div", { className: "flex items-center justify-between mb-4" }, /* @__PURE__ */ React.createElement("h2", { className: "section-title" }, "Manage Availability"), !availEditing ? /* @__PURE__ */ React.createElement(Button, { variant: "ghost", size: "sm", onClick: startAvailEdit }, availability.length > 0 ? "Edit schedule" : "Set schedule") : /* @__PURE__ */ React.createElement("div", { className: "flex items-center gap-2" }, /* @__PURE__ */ React.createElement(Button, { variant: "ghost", size: "sm", onClick: () => setAvailEditing(false) }, "Cancel"), /* @__PURE__ */ React.createElement(Button, { variant: "primary", size: "sm", onClick: saveAvail, loading: availSaving }, "Save"))), !availEditing ? /* @__PURE__ */ React.createElement(Card, { className: "p-5" }, availability.length === 0 ? /* @__PURE__ */ React.createElement("p", { className: "text-sm text-stone-400 dark:text-stone-500 text-center py-4" }, "No availability set. Let learners know when you're free.") : /* @__PURE__ */ React.createElement("div", { className: "grid gap-2 sm:grid-cols-2" }, availability.map((slot, i) => /* @__PURE__ */ React.createElement("div", { key: i, className: "flex items-center gap-3 bg-stone-50 dark:bg-stone-700/50 rounded-xl px-3 py-2" }, /* @__PURE__ */ React.createElement("span", { className: "text-sm font-medium text-stone-900 dark:text-stone-100 w-24" }, slot.day), /* @__PURE__ */ React.createElement("span", { className: "text-sm text-stone-600 dark:text-stone-300" }, slot.start_time, " \u2013 ", slot.end_time))))) : /* @__PURE__ */ React.createElement(Card, { className: "p-5" }, /* @__PURE__ */ React.createElement("div", { className: "space-y-3" }, availDraft.map((slot, idx) => /* @__PURE__ */ React.createElement("div", { key: idx, className: "flex items-center gap-3" }, /* @__PURE__ */ React.createElement(
    "select",
    {
      value: slot.day,
      onChange: (e) => updateAvailSlot(idx, "day", e.target.value),
      className: "input-base px-3 py-1.5"
    },
    DAYS.map((d) => /* @__PURE__ */ React.createElement("option", { key: d, value: d }, d))
  ), /* @__PURE__ */ React.createElement(
    "input",
    {
      type: "time",
      value: slot.start_time,
      onChange: (e) => updateAvailSlot(idx, "start_time", e.target.value),
      className: "input-base px-3 py-1.5"
    }
  ), /* @__PURE__ */ React.createElement("span", { className: "text-stone-400" }, "\u2013"), /* @__PURE__ */ React.createElement(
    "input",
    {
      type: "time",
      value: slot.end_time,
      onChange: (e) => updateAvailSlot(idx, "end_time", e.target.value),
      className: "input-base px-3 py-1.5"
    }
  ), /* @__PURE__ */ React.createElement("button", { onClick: () => removeAvailSlot(idx), className: "text-rose-500 hover:text-rose-600 p-1" }, /* @__PURE__ */ React.createElement("svg", { className: "w-4 h-4", fill: "none", stroke: "currentColor", viewBox: "0 0 24 24" }, /* @__PURE__ */ React.createElement("path", { strokeLinecap: "round", strokeLinejoin: "round", strokeWidth: "2", d: "M6 18L18 6M6 6l12 12" })))))), /* @__PURE__ */ React.createElement(Button, { variant: "ghost", size: "sm", onClick: addAvailSlot, className: "mt-3" }, "+ Add time slot"))));
}
function LearningTab() {
  const [browseResults, setBrowseResults] = useState([]);
  const [browseLoading, setBrowseLoading] = useState(true);
  const [browsePage, setBrowsePage] = useState(1);
  const [browsePages, setBrowsePages] = useState(1);
  const [browseTotal, setBrowseTotal] = useState(0);
  const [skillFilter, setSkillFilter] = useState("");
  const [liveSessions, setLiveSessions] = useState([]);
  const [liveLoading, setLiveLoading] = useState(true);
  const [requestingSkill, setRequestingSkill] = useState(null);
  const [requestSent, setRequestSent] = useState({});
  const [requestError, setRequestError] = useState("");
  const [requestSuccess, setRequestSuccess] = useState("");
  const [cancellingId, setCancellingId] = useState(null);
  const [confirmCancelId, setConfirmCancelId] = useState(null);
  const fetchBrowse = useCallback(async (page = 1, skill = "") => {
    setBrowseLoading(true);
    try {
      const params = { page, limit: 6 };
      if (skill) params.skill = skill;
      const data = await api.browseUsers(params);
      setBrowseResults(data.users || []);
      setBrowsePages(data.pages || 1);
      setBrowseTotal(data.total || 0);
      setBrowsePage(data.page || 1);
    } catch {
      setBrowseResults([]);
    } finally {
      setBrowseLoading(false);
    }
  }, []);
  useEffect(() => {
    fetchBrowse(1, skillFilter);
    api.listLiveSessions().then((data) => setLiveSessions(data.live_sessions || [])).catch(() => setLiveSessions([])).finally(() => setLiveLoading(false));
  }, []);
  const learningGroups = groupByConnection(liveSessions.filter((s) => s.my_role === "student"));
  const handleSearch = (e) => {
    e.preventDefault();
    fetchBrowse(1, skillFilter);
  };
  const handlePageChange = (page) => {
    fetchBrowse(page, skillFilter);
  };
  const handleSendRequest = async (userId, skill, teacherName) => {
    const key = `${userId}-${skill}`;
    setRequestingSkill(key);
    setRequestError("");
    setRequestSuccess("");
    try {
      await api.sendRequest(userId, skill);
      setRequestSent((prev) => ({ ...prev, [key]: true }));
      setRequestSuccess(`Request sent to ${teacherName} for ${skill}`);
      setTimeout(() => setRequestSuccess(""), 4e3);
    } catch (err) {
      setRequestError(err.message || "Failed to send request");
      setTimeout(() => setRequestError(""), 4e3);
    } finally {
      setRequestingSkill(null);
    }
  };
  const handleCancelRequest = async (requestId, key) => {
    setCancellingId(key);
    setRequestError("");
    setRequestSuccess("");
    try {
      await api.cancelRequest(requestId);
      setRequestSent((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
      setConfirmCancelId(null);
      setRequestSuccess("Request cancelled");
      setTimeout(() => setRequestSuccess(""), 4e3);
    } catch (err) {
      setRequestError(err.message || "Failed to cancel request");
      setTimeout(() => setRequestError(""), 4e3);
    } finally {
      setCancellingId(null);
    }
  };
  return /* @__PURE__ */ React.createElement("div", { className: "space-y-8" }, /* @__PURE__ */ React.createElement("section", null, /* @__PURE__ */ React.createElement("div", { className: "flex items-center justify-between mb-4" }, /* @__PURE__ */ React.createElement("h2", { className: "section-title" }, "My Teachers"), /* @__PURE__ */ React.createElement(Link, { to: "/live-sessions", className: "text-sm text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium" }, "View all sessions")), liveLoading ? /* @__PURE__ */ React.createElement(Card, { className: "p-6 text-center" }, /* @__PURE__ */ React.createElement(Spinner, { size: "sm", className: "mx-auto" })) : learningGroups.length === 0 ? /* @__PURE__ */ React.createElement(
    EmptyState,
    {
      icon: "\u{1F91D}",
      title: "No sessions yet",
      description: "Browse listings below to find a teacher and request a session."
    }
  ) : /* @__PURE__ */ React.createElement("div", { className: "grid gap-4 sm:grid-cols-2 lg:grid-cols-3" }, learningGroups.map((g) => /* @__PURE__ */ React.createElement(ConnectionCard, { key: g.other?.id || g.other?.name, group: g, role: "student" })))), /* @__PURE__ */ React.createElement("section", null, /* @__PURE__ */ React.createElement("div", { className: "flex items-center justify-between mb-4" }, /* @__PURE__ */ React.createElement("h2", { className: "section-title" }, "Browse Listings"), /* @__PURE__ */ React.createElement("span", { className: "text-sm text-stone-400 dark:text-stone-500" }, browseTotal, " teachers")), /* @__PURE__ */ React.createElement("form", { onSubmit: handleSearch, className: "flex gap-2 mb-4" }, /* @__PURE__ */ React.createElement(
    "input",
    {
      type: "text",
      value: skillFilter,
      onChange: (e) => setSkillFilter(e.target.value),
      placeholder: "Filter by skill...",
      className: "input-base flex-1"
    }
  ), /* @__PURE__ */ React.createElement(Button, { variant: "primary", type: "submit" }, "Search")), browseLoading ? /* @__PURE__ */ React.createElement(Card, { className: "p-6 text-center" }, /* @__PURE__ */ React.createElement(Spinner, { size: "md", className: "mx-auto" })) : browseResults.length === 0 ? /* @__PURE__ */ React.createElement(EmptyState, { icon: "\\uD83D\\uDD0D", title: "No teachers found", description: "Try a different skill filter." }) : /* @__PURE__ */ React.createElement(React.Fragment, null, requestError && /* @__PURE__ */ React.createElement("div", { className: "mb-4 bg-rose-50 dark:bg-rose-900/20 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-4 py-3 rounded-xl" }, requestError), requestSuccess && /* @__PURE__ */ React.createElement("div", { className: "mb-4 bg-mint-50 dark:bg-mint-900/20 border border-mint-200 dark:border-mint-800 text-mint-700 dark:text-mint-400 text-sm px-4 py-3 rounded-xl" }, requestSuccess), /* @__PURE__ */ React.createElement("div", { className: "grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4" }, browseResults.map((teacher) => {
    const bestSkill = teacher.skills_teaching?.[0];
    const requestKey = `${teacher.id}-${bestSkill?.skill_name || ""}`;
    const sent = requestSent[requestKey];
    const isPending = teacher.request_status === "pending";
    const showPending = isPending || sent;
    const requestId = teacher.request_id || null;
    return /* @__PURE__ */ React.createElement(Card, { key: teacher.id, className: "p-4 card-interactive" }, /* @__PURE__ */ React.createElement("div", { className: "flex items-start gap-3" }, /* @__PURE__ */ React.createElement(Link, { to: `/profile/${teacher.id}`, className: "flex-shrink-0" }, /* @__PURE__ */ React.createElement(Avatar, { src: teacher.profile_photo, name: teacher.name, size: "md", color: "brand" })), /* @__PURE__ */ React.createElement("div", { className: "min-w-0 flex-1" }, /* @__PURE__ */ React.createElement(Link, { to: `/profile/${teacher.id}`, className: "font-medium text-stone-900 dark:text-stone-100 hover:text-brand-600 dark:hover:text-brand-400 truncate block" }, teacher.name), /* @__PURE__ */ React.createElement("p", { className: "text-xs text-stone-500 dark:text-stone-400 truncate" }, teacher.location)), /* @__PURE__ */ React.createElement(Badge, { variant: "info", className: "flex-shrink-0" }, teacher.experience_level)), bestSkill && /* @__PURE__ */ React.createElement("div", { className: "mt-3 flex items-center gap-2" }, /* @__PURE__ */ React.createElement("span", { className: "text-sm font-medium text-stone-900 dark:text-stone-100" }, bestSkill.skill_name), bestSkill.rating_avg != null && /* @__PURE__ */ React.createElement("span", { className: "flex items-center gap-0.5 text-xs text-amber-500 font-medium" }, "\u2605 ", bestSkill.rating_avg.toFixed(1))), teacher.skills_teaching?.length > 1 && /* @__PURE__ */ React.createElement("div", { className: "mt-2 flex flex-wrap gap-1" }, teacher.skills_teaching.slice(1, 4).map((sk) => /* @__PURE__ */ React.createElement(SkillBadge, { key: sk.skill_name, name: sk.skill_name })), teacher.skills_teaching.length > 4 && /* @__PURE__ */ React.createElement("span", { className: "text-xs text-stone-400 dark:text-stone-500" }, "+", teacher.skills_teaching.length - 4)), /* @__PURE__ */ React.createElement("div", { className: "mt-3 pt-3 border-t border-stone-100 dark:border-stone-700 flex items-center gap-2" }, showPending ? confirmCancelId === requestKey ? /* @__PURE__ */ React.createElement("div", { className: "flex items-center gap-1.5" }, /* @__PURE__ */ React.createElement("span", { className: "text-xs text-stone-500 dark:text-stone-400" }, "Cancel this request?"), /* @__PURE__ */ React.createElement(
      "button",
      {
        onClick: () => handleCancelRequest(requestId, requestKey),
        disabled: cancellingId === requestKey,
        className: "text-xs font-medium text-rose-600 dark:text-rose-400 hover:text-rose-700 dark:hover:text-rose-300 disabled:opacity-50"
      },
      cancellingId === requestKey ? "Cancelling..." : "Yes"
    ), /* @__PURE__ */ React.createElement(
      "button",
      {
        onClick: () => setConfirmCancelId(null),
        className: "text-xs font-medium text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200"
      },
      "No"
    )) : /* @__PURE__ */ React.createElement(
      "button",
      {
        onClick: () => setConfirmCancelId(requestKey),
        className: "inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-stone-200 dark:border-stone-700 text-stone-500 dark:text-stone-400 hover:border-rose-300 hover:text-rose-600 dark:hover:border-rose-700 dark:hover:text-rose-400 transition-colors"
      },
      /* @__PURE__ */ React.createElement("svg", { className: "w-3 h-3", fill: "none", stroke: "currentColor", viewBox: "0 0 24 24" }, /* @__PURE__ */ React.createElement("path", { strokeLinecap: "round", strokeLinejoin: "round", strokeWidth: "2", d: "M6 18L18 6M6 6l12 12" })),
      "Cancel Request"
    ) : bestSkill ? /* @__PURE__ */ React.createElement(
      Button,
      {
        variant: "primary",
        size: "sm",
        onClick: () => handleSendRequest(teacher.id, bestSkill.skill_name, teacher.name),
        loading: requestingSkill === requestKey
      },
      "Send request"
    ) : null, /* @__PURE__ */ React.createElement(Link, { to: `/profile/${teacher.id}`, className: "text-xs text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium ml-auto" }, "View profile")));
  })), browsePages > 1 && /* @__PURE__ */ React.createElement("div", { className: "flex items-center justify-center gap-3 mt-6" }, /* @__PURE__ */ React.createElement(Button, { variant: "secondary", size: "sm", onClick: () => handlePageChange(browsePage - 1), disabled: browsePage <= 1 }, "Previous"), /* @__PURE__ */ React.createElement("span", { className: "text-sm text-stone-500 dark:text-stone-400" }, "Page ", browsePage, " of ", browsePages), /* @__PURE__ */ React.createElement(Button, { variant: "secondary", size: "sm", onClick: () => handlePageChange(browsePage + 1), disabled: browsePage >= browsePages }, "Next")))));
}
export default function Hub() {
  const { user } = useAuth();
  useSetTitle("Hub");
  const hasTeaching = user?.skills_teaching?.length > 0;
  const hasLearning = user?.skills_learning?.length > 0;
  const [activeTab, setActiveTab] = useState(() => {
    if (hasTeaching && !hasLearning) return "teaching";
    if (hasLearning && !hasTeaching) return "learning";
    return "teaching";
  });
  const tabs = [
    {
      id: "teaching",
      label: hasTeaching ? `Teaching (${user.skills_teaching.length})` : "Teaching"
    },
    {
      id: "learning",
      label: hasLearning ? `Learning (${user.skills_learning.length})` : "Learning"
    }
  ];
  return /* @__PURE__ */ React.createElement("div", { className: "space-y-6" }, /* @__PURE__ */ React.createElement("div", null, /* @__PURE__ */ React.createElement("p", { className: "text-stone-500 dark:text-stone-400 text-sm mt-1" }, "Manage your teaching listings and find learning opportunities.")), /* @__PURE__ */ React.createElement(Tabs, { tabs, active: activeTab, onChange: setActiveTab }), activeTab === "teaching" ? /* @__PURE__ */ React.createElement(TeachingTab, null) : /* @__PURE__ */ React.createElement(LearningTab, null));
}
