import { useState, useEffect, useCallback } from "react";
import { Link, useLocation } from "react-router-dom";
import { Play, Video, X, BookOpen, GraduationCap, Users, Search, Star } from "lucide-react";
import { useAuth } from "../context/AuthContext.jsx";
import { api, resolveApiUrl } from "../lib/api.js";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import NotesDownloadButton from "../components/NotesDownloadButton.jsx";
import RateSessionModal from "../components/RateSessionModal.jsx";
import Tabs from "../ui/Tabs.jsx";
import Card from "../ui/Card.jsx";
import Avatar from "../ui/Avatar.jsx";
import Badge, { StatusBadge, SkillBadge, skillColor } from "../ui/Badge.jsx";
import Button from "../ui/Button.jsx";
import { SkeletonCard, SkeletonList } from "../ui/Spinner.jsx";
import EmptyState from "../ui/EmptyState.jsx";
import {
  formatDateTime,
  getTimeUntilSession,
  isWithinSessionWindow,
} from "../lib/dateUtils.js";

const DAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];

// Group live sessions by the other participant, splitting past vs the single next upcoming.
// `seedConnections` (optional) ensures a card appears for every connection even when
// there are no sessions yet — e.g. so a teacher can schedule the first session.
function groupByConnection(liveSessions, seedConnections = []) {
  const groups = new Map();

  for (const c of seedConnections) {
    const key = c.id || c.name || "unknown";
    if (!groups.has(key)) {
      groups.set(key, {
        other: { id: c.id, name: c.name, profile_photo: c.photo },
        skill: c.skill,
        past: [],
        upcoming: null,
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

    // Use backend effective_status for reliable categorization.
    // A teacher-started session is live even if it is outside its scheduled
    // window (early start / running long).
    const eff = s.status === "live" ? "live" : s.effective_status;

    if (s.status === "live" || eff === "live") {
      // Show the nearest upcoming/live session per connection
      const st = new Date(s.scheduled_time.endsWith("Z") ? s.scheduled_time : s.scheduled_time + "Z").getTime();
      if (!g.upcoming || st < new Date(g.upcoming.scheduled_time).getTime()) g.upcoming = s;
    } else if (eff === "completed" || eff === "cancelled" || eff === "expired") {
      g.past.push(s);
    } else if (eff === "upcoming") {
      // Show the nearest upcoming/live session per connection
      const st = new Date(s.scheduled_time.endsWith("Z") ? s.scheduled_time : s.scheduled_time + "Z").getTime();
      if (!g.upcoming || st < new Date(g.upcoming.scheduled_time).getTime()) g.upcoming = s;
    } else {
      g.past.push(s);
    }
  }
  for (const g of groups.values()) {
    g.past.sort((a, b) => new Date(b.scheduled_time).getTime() - new Date(a.scheduled_time).getTime());
  }
  return Array.from(groups.values());
}

function SessionNotesActions({ session }) {
  const canShowNotes = session.has_notes || session.effective_status === "completed";
  if (!canShowNotes) {
    return (
      <span className="text-xs text-stone-400 dark:text-stone-500 italic">
        Notes are being prepared
      </span>
    );
  }
  return (
    <NotesDownloadButton
      liveSessionId={session.id}
      skill={session.skill}
      variant="ghost"
      size="sm"
      className="!px-0 !py-0 text-xs justify-start"
      showMessage
    />
  );
}


function ConnectionCard({ group, role, onRateSession }) {
  const { other, skill, past, upcoming } = group;
  const isTeacher = role === "teacher";
  const color = skillColor(skill);
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 30000);
    return () => clearInterval(id);
  }, []);

  const upcomingTime = upcoming?.scheduled_time;
  const timeUntil = upcomingTime ? getTimeUntilSession(upcomingTime) : null;
  const sessionActive = upcoming
    ? upcoming.status === "live" ||
      upcoming.effective_status === "live" ||
      isWithinSessionWindow(upcoming.scheduled_time, upcoming.duration_minutes)
    : false;
  const status = upcoming?.effective_status;

  return (
    <Card className="p-4 flex flex-col shadow-premium hover:shadow-premium-hover transition-all duration-300">
      <div className="flex items-center gap-3">
        <Avatar src={other?.profile_photo} name={other?.name} size="md" color={isTeacher ? "brand" : "mint"} />
        <div className="min-w-0 flex-1">
          <p className="font-medium text-stone-900 dark:text-stone-100 truncate">{other?.name || "Unknown"}</p>
          <span className={`badge ${color.bg} ${color.text} font-medium mt-1`}>{skill}</span>
        </div>
      </div>

      {past.length > 0 && (
        <div className="mt-3 pt-3 border-t border-stone-100 dark:border-stone-700 space-y-1.5">
          <p className="text-xs font-medium text-stone-500 dark:text-stone-400">Past sessions</p>
          {past.slice(0, 3).map((s) => {
            const hasNotes = s.has_notes;
            const canShowNotes = hasNotes || (s.effective_status === "completed" || s.effective_status === "expired");
            return (
              <div key={s.id} className="rounded-lg bg-stone-50 dark:bg-stone-700/30 px-2.5 py-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-stone-600 dark:text-stone-300">{formatDateTime(s.scheduled_time).full}</span>
                  <StatusBadge status={s.effective_status} />
                </div>
                {canShowNotes && (
                  <div className="mt-1.5">
                    <SessionNotesActions session={s} role={role} />
                  </div>
                )}
                {role === "student" && s.effective_status === "completed" && !s.has_reviewed && (
                  <button
                    onClick={() => onRateSession && onRateSession(s)}
                    className="mt-1.5 w-full text-center text-xs font-medium text-amber-600 dark:text-amber-400 hover:text-amber-700 dark:hover:text-amber-300 border border-amber-200 dark:border-amber-800 rounded-lg px-3 py-1.5 transition-colors"
                  >
                    <Star size={14} className="inline mr-1 text-amber-400 fill-amber-400" />
                    Rate this session
                  </button>
                )}
              </div>
            );
          })}
          {past.length > 3 && (
            <Link to="/live-sessions" className="text-xs text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium block">
              View all {past.length}
            </Link>
          )}
        </div>
      )}

      <div className="mt-3 pt-3 border-t border-stone-100 dark:border-stone-700">
        {upcoming ? (
          <div className="rounded-xl bg-brand-50 dark:bg-brand-900/20 px-3 py-2.5">
            <p className="text-xs text-brand-700 dark:text-brand-300 font-medium">Upcoming</p>
            <p className="text-sm text-stone-900 dark:text-stone-100 mt-0.5">{formatDateTime(upcoming.scheduled_time).full}</p>
            <div className="mt-2">
              {sessionActive ? (
                <Button variant="success" size="sm" as={Link} to={`/classroom/${upcoming.id}`} className="w-full">
                  {isTeacher ? "Start Class" : "Join Class"}
                </Button>
              ) : (
                <Button variant="success" size="sm" disabled className="w-full">
                  <span className="blur-[1px]">
                    {timeUntil
                      ? `Starts in ${timeUntil}`
                      : `Starts at ${formatDateTime(upcoming.scheduled_time).time}`}
                  </span>
                </Button>
              )}
            </div>
          </div>
        ) : isTeacher ? (
          <p className="text-center text-xs text-stone-400 dark:text-stone-500 py-1.5">
            Waiting for you to schedule
          </p>
        ) : (
          <p className="text-center text-xs text-stone-400 dark:text-stone-500 py-1.5">
            Waiting for {other?.name || "teacher"} to schedule
          </p>
        )}
      </div>
    </Card>
  );
}

function TeachingTab({ refreshKey = 0 }) {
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
    api
      .getRequests("incoming")
      .then((data) => setRequests(data.requests || []))
      .catch(() => setRequests([]))
      .finally(() => setRequestsLoading(false));
    loadLive();
  }, [loadLive, refreshKey]);

  // Keep the Join/Start state in sync when the other participant starts the
  // class without a page reload.
  useEffect(() => {
    const id = setInterval(loadLive, 15000);
    return () => clearInterval(id);
  }, [loadLive, refreshKey]);

  // Every accepted student connection gets a card, even before any session exists.
  const studentSeeds = [];
  const seenStudents = new Set();
  requests
    .filter((r) => r.status === "accepted" && r.to_user_id === user?.id && r.from_user_id !== user?.id)
    .forEach((r) => {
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
  requests
    .filter((r) => r.status === "pending" && r.from_user_id !== user?.id)
    .forEach((r) => {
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
    } catch {} finally {
      setAvailSaving(false);
    }
  };

  return (
    <div className="space-y-8">
      {/* My Students — grouped live sessions */}
      <section>
        <div className="flex items-center justify-between mb-4">
          <h2 className="section-title">My Students</h2>
          <Link to="/live-sessions" className="text-sm text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium">View all sessions</Link>
        </div>
        {liveLoading ? (
          <SkeletonList count={3} />
        ) : teachingGroups.length === 0 ? (
          <EmptyState
            icon={<BookOpen size={40} className="text-stone-300 dark:text-stone-600" />}
            title="No students yet"
            description="Accept learning requests to connect with students. Scheduled sessions will appear here."
          />
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {teachingGroups.map((g) => (
              <ConnectionCard key={g.other?.id || g.other?.name} group={g} role="teacher" />
            ))}
          </div>
        )}
      </section>

      {/* My Teaching Listings */}
      <section>
        <div className="flex items-center justify-between mb-4">
          <h2 className="section-title">My Teaching Listings</h2>
          <Link to="/skills" className="text-sm text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium">+ Add skill</Link>
        </div>

        {listings.length === 0 ? (
          <EmptyState
            icon={<GraduationCap size={40} className="text-stone-300 dark:text-stone-600" />}
            title="No teaching skills yet"
            description="Add skills you can teach to start receiving learning requests."
            action={<Button variant="primary" as={Link} to="/skills">Add your first skill</Button>}
          />
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {listings.map((s) => {
              const pending = pendingBySkill[s.skill_name] || [];
              return (
                <Card key={s.skill_name} className="overflow-hidden shadow-premium hover:shadow-premium-hover transition-all duration-300">
                  {/* Video thumbnail */}
                  {s.demo_video_url ? (
                    <div className="relative bg-stone-900 h-36 flex items-center justify-center">
                      <video src={resolveApiUrl(s.demo_video_url)} className="w-full h-full object-cover" preload="metadata" />
                      <div className="absolute inset-0 bg-black/30 flex items-center justify-center">
                        <Play size={18} />
                      </div>
                    </div>
                  ) : (
                    <div className="h-36 bg-stone-100 dark:bg-stone-700 flex items-center justify-center text-stone-300 dark:text-stone-500">
                      <Video size={18} />
                    </div>
                  )}

                  <div className="p-4">
                    <div className="flex items-start justify-between">
                      <div>
                        <h3 className="font-semibold text-stone-900 dark:text-stone-100">{s.skill_name}</h3>
                        <div className="flex items-center gap-2 mt-1">
                          {s.rating_avg != null ? (
                            <span className="flex items-center gap-1 text-sm text-amber-500 font-medium">
                              <Star size={14} className="text-amber-400 fill-amber-400" /> {s.rating_avg.toFixed(1)}
                            </span>
                          ) : (
                            <span className="text-sm text-stone-400 dark:text-stone-500">No ratings</span>
                          )}
                          <span className="text-xs text-stone-400 dark:text-stone-500">
                            {s.sessions_taught} session{s.sessions_taught !== 1 ? "s" : ""}
                          </span>
                        </div>
                      </div>
                      {s.certificates?.length > 0 && (
                        <a
                          href={resolveApiUrl(s.certificates[0].url)}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="badge badge-success text-[11px]"
                        >
                          {s.certificates.length} Cert{s.certificates.length !== 1 ? "s" : ""}
                        </a>
                      )}
                    </div>

                    {/* Incoming requests for this skill */}
                    {pending.length > 0 && (
                      <div className="mt-3 pt-3 border-t border-stone-100 dark:border-stone-700">
                        <p className="text-xs font-medium text-stone-500 dark:text-stone-400 mb-2">
                          {pending.length} pending request{pending.length !== 1 ? "s" : ""}
                        </p>
                        <div className="space-y-2">
                          {pending.slice(0, 3).map((r) => (
                            <div key={r.id} className="flex items-center justify-between">
                              <div className="flex items-center gap-2 min-w-0">
                                <Avatar
                                  src={r.from_user_photo}
                                  name={r.from_user_name}
                                  size="xs"
                                  color="brand"
                                />
                                <span className="text-xs text-stone-700 dark:text-stone-300 truncate">{r.from_user_name}</span>
                              </div>
                              <Link to="/requests" className="text-xs text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium flex-shrink-0">
                                Review
                              </Link>
                            </div>
                          ))}
                          {pending.length > 3 && (
                            <Link to="/requests" className="text-xs text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium block">
                              View all {pending.length} requests
                            </Link>
                          )}
                        </div>
                      </div>
                    )}

                    <div className="mt-3 pt-3 border-t border-stone-100 dark:border-stone-700 flex items-center gap-3">
                      <Link to="/skills" className="text-xs text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 font-medium">Edit listing</Link>
                    </div>
                  </div>
                </Card>
              );
            })}
          </div>
        )}
      </section>

      {/* Manage Availability */}
      <section>
        <div className="flex items-center justify-between mb-4">
          <h2 className="section-title">Manage Availability</h2>
          {!availEditing ? (
            <Button variant="ghost" size="sm" onClick={startAvailEdit}>
              {availability.length > 0 ? "Edit schedule" : "Set schedule"}
            </Button>
          ) : (
            <div className="flex items-center gap-2">
              <Button variant="ghost" size="sm" onClick={() => setAvailEditing(false)}>Cancel</Button>
              <Button variant="primary" size="sm" onClick={saveAvail} loading={availSaving}>Save</Button>
            </div>
          )}
        </div>

        {!availEditing ? (
          <Card className="p-5">
            {availability.length === 0 ? (
              <p className="text-sm text-stone-400 dark:text-stone-500 text-center py-4">No availability set. Let learners know when you're free.</p>
            ) : (
              <div className="grid gap-2 sm:grid-cols-2">
                {availability.map((slot, i) => (
                  <div key={i} className="flex items-center gap-3 bg-stone-50 dark:bg-stone-700/50 rounded-xl px-3 py-2">
                    <span className="text-sm font-medium text-stone-900 dark:text-stone-100 w-24">{slot.day}</span>
                    <span className="text-sm text-stone-600 dark:text-stone-300">{slot.start_time} &ndash; {slot.end_time}</span>
                  </div>
                ))}
              </div>
            )}
          </Card>
        ) : (
          <Card className="p-5">
            <div className="space-y-3">
              {availDraft.map((slot, idx) => (
                <div key={idx} className="flex flex-wrap items-center gap-2 sm:gap-3">
                  <select
                    value={slot.day}
                    onChange={(e) => updateAvailSlot(idx, "day", e.target.value)}
                    className="input-base px-3 py-1.5 w-full sm:w-auto"
                  >
                    {DAYS.map((d) => <option key={d} value={d}>{d}</option>)}
                  </select>
                  <div className="flex items-center gap-2 sm:gap-3 w-full sm:w-auto">
                    <input
                      type="time"
                      value={slot.start_time}
                      onChange={(e) => updateAvailSlot(idx, "start_time", e.target.value)}
                      className="input-base px-3 py-1.5 flex-1 sm:flex-none"
                    />
                    <span className="text-stone-400">&ndash;</span>
                    <input
                      type="time"
                      value={slot.end_time}
                      onChange={(e) => updateAvailSlot(idx, "end_time", e.target.value)}
                      className="input-base px-3 py-1.5 flex-1 sm:flex-none"
                    />
                    <button onClick={() => removeAvailSlot(idx)} className="text-rose-500 hover:text-rose-600 p-1 flex-shrink-0" aria-label="Remove slot">
                      <X size={18} />
                    </button>
                  </div>
                </div>
              ))}
            </div>
            <Button variant="ghost" size="sm" onClick={addAvailSlot} className="mt-3">
              + Add time slot
            </Button>
          </Card>
        )}
      </section>
    </div>
  );
}


function LearningTab({ refreshKey = 0, onRateSession }) {
  const { user } = useAuth();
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

  const fetchBrowse = useCallback(async (page = 1, skill = "") => {
    setBrowseLoading(true);
    try {
      const params = { page, limit: 6 };
      if (skill) params.learn = skill;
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
    loadLive();
  }, [loadLive, refreshKey]);

  // Keep the Join/Start state in sync when the other participant starts the
  // class without a page reload.
  useEffect(() => {
    const id = setInterval(loadLive, 15000);
    return () => clearInterval(id);
  }, [loadLive, refreshKey]);

  const learningGroups = groupByConnection(liveSessions.filter((s) => s.my_role === "student"));

  const handleSearch = (e) => { e.preventDefault(); fetchBrowse(1, skillFilter); };
  const handlePageChange = (page) => { fetchBrowse(page, skillFilter); };

  const handleSendRequest = async (userId, skill, teacherName) => {
    if (userId === user?.id) {
      setRequestError("You cannot send a request to yourself");
      setTimeout(() => setRequestError(""), 4000);
      return;
    }
    const key = `${userId}-${skill}`;
    setRequestingSkill(key);
    setRequestError(""); setRequestSuccess("");
    try {
      await api.sendRequest(userId, skill);
      setRequestSent((prev) => ({ ...prev, [key]: true }));
      setRequestSuccess(`Request sent to ${teacherName} for ${skill}`);
      setTimeout(() => setRequestSuccess(""), 4000);
    } catch (err) {
      setRequestError(err.message || "Failed to send request");
      setTimeout(() => setRequestError(""), 4000);
    } finally { setRequestingSkill(null); }
  };

  const handleCancelRequest = async (requestId, key) => {
    setCancellingId(key);
    setRequestError(""); setRequestSuccess("");
    try {
      await api.cancelRequest(requestId);
      setRequestSent((prev) => { const next = { ...prev }; delete next[key]; return next; });
      setConfirmCancelId(null);
      setRequestSuccess("Request cancelled");
      setTimeout(() => setRequestSuccess(""), 4000);
    } catch (err) {
      setRequestError(err.message || "Failed to cancel request");
      setTimeout(() => setRequestError(""), 4000);
    } finally { setCancellingId(null); }
  };

  return (
    <div className="space-y-8">
      {/* My Teachers — grouped live sessions */}
      <section>
        <div className="flex items-center justify-between mb-4">
          <h2 className="section-title">My Teachers</h2>
          <Link to="/live-sessions" className="text-sm text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium">View all sessions</Link>
        </div>

        {liveLoading ? (
          <SkeletonList count={3} />
        ) : learningGroups.length === 0 ? (
          <EmptyState
            icon={<Users size={40} className="text-stone-300 dark:text-stone-600" />}
            title="No sessions yet"
            description="Browse listings below to find a teacher and request a session."
          />
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {learningGroups.map((g) => (
              <ConnectionCard key={g.other?.id || g.other?.name} group={g} role="student" onRateSession={onRateSession} />
            ))}
          </div>
        )}
      </section>

      {/* Browse Listings */}
      <section>
        <div className="flex items-center justify-between mb-4">
          <h2 className="section-title">Browse Listings</h2>
          <span className="text-sm text-stone-400 dark:text-stone-500">{browseTotal} teachers</span>
        </div>

        <form onSubmit={handleSearch} className="flex gap-2 mb-4">
          <input
            type="text"
            value={skillFilter}
            onChange={(e) => setSkillFilter(e.target.value)}
            placeholder="Filter by skill..."
            className="input-base flex-1"
          />
          <Button variant="primary" type="submit">Search</Button>
        </form>

        {browseLoading ? (
          <SkeletonList count={4} />
        ) : browseResults.length === 0 ? (
          <EmptyState icon={<Search size={40} className="text-stone-300 dark:text-stone-600" />} title="No teachers found" description="Try a different skill filter." />
        ) : (
          <>
            {requestError && (
              <div className="mb-4 bg-rose-50 dark:bg-rose-900/20 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-4 py-3 rounded-xl">{requestError}</div>
            )}
            {requestSuccess && (
              <div className="mb-4 bg-mint-50 dark:bg-mint-900/20 border border-mint-200 dark:border-mint-800 text-mint-700 dark:text-mint-400 text-sm px-4 py-3 rounded-xl">{requestSuccess}</div>
            )}
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {browseResults.map((teacher) => {
                const bestSkill = teacher.skills_teaching?.[0];
                const requestKey = `${teacher.id}-${bestSkill?.skill_name || ""}`;
                const sent = requestSent[requestKey];
                const isPending = teacher.request_status === "pending";
                const showPending = isPending || sent;
                const requestId = teacher.request_id || null;
                return (
                  <Card key={teacher.id} className="p-4 shadow-premium hover:shadow-premium-hover transition-all duration-300">
                    <div className="flex items-start gap-3">
                      <Link to={`/profile/${teacher.id}`} className="flex-shrink-0">
                        <Avatar src={teacher.profile_photo} name={teacher.name} size="md" color="brand" />
                      </Link>
                      <div className="min-w-0 flex-1">
                        <Link to={`/profile/${teacher.id}`} className="font-medium text-stone-900 dark:text-stone-100 hover:text-brand-600 dark:hover:text-brand-400 truncate block">
                          {teacher.name}
                        </Link>
                        <p className="text-xs text-stone-500 dark:text-stone-400 truncate">{teacher.location}</p>
                      </div>
                      <Badge variant="info" className="flex-shrink-0">{teacher.experience_level}</Badge>
                    </div>

                    {bestSkill && (
                      <div className="mt-3 flex items-center gap-2">
                        <span className="text-sm font-medium text-stone-900 dark:text-stone-100">{bestSkill.skill_name}</span>
                        {bestSkill.rating_avg != null && (
                          <span className="flex items-center gap-0.5 text-xs text-amber-500 font-medium">
                            <Star size={14} className="text-amber-400 fill-amber-400" /> {bestSkill.rating_avg.toFixed(1)}
                          </span>
                        )}
                      </div>
                    )}

                    {teacher.skills_teaching?.length > 1 && (
                      <div className="mt-2 flex flex-wrap gap-1">
                        {teacher.skills_teaching.slice(1, 4).map((sk) => (
                          <SkillBadge key={sk.skill_name} name={sk.skill_name} />
                        ))}
                        {teacher.skills_teaching.length > 4 && (
                          <span className="text-xs text-stone-400 dark:text-stone-500">+{teacher.skills_teaching.length - 4}</span>
                        )}
                      </div>
                    )}

                    <div className="mt-3 pt-3 border-t border-stone-100 dark:border-stone-700 flex items-center gap-2">
                      {showPending ? (
                        confirmCancelId === requestKey ? (
                          <div className="flex items-center gap-1.5">
                            <span className="text-xs text-stone-500 dark:text-stone-400">Cancel this request?</span>
                            <button
                              onClick={() => handleCancelRequest(requestId, requestKey)}
                              disabled={cancellingId === requestKey}
                              className="text-xs font-medium text-rose-600 dark:text-rose-400 hover:text-rose-700 dark:hover:text-rose-300 disabled:opacity-50"
                            >
                              {cancellingId === requestKey ? "Cancelling..." : "Yes"}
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
                            onClick={() => setConfirmCancelId(requestKey)}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-stone-200 dark:border-stone-700 text-stone-500 dark:text-stone-400 hover:border-rose-300 hover:text-rose-600 dark:hover:border-rose-700 dark:hover:text-rose-400 transition-colors"
                          >
                            <X size={18} />
                            Cancel Request
                          </button>
                        )
                      ) : bestSkill ? (
                        <Button
                          variant="primary"
                          size="sm"
                          onClick={() => handleSendRequest(teacher.id, bestSkill.skill_name, teacher.name)}
                          loading={requestingSkill === requestKey}
                        >
                          Send request
                        </Button>
                      ) : null}
                      <Link to={`/profile/${teacher.id}`} className="text-xs text-brand-600 dark:text-brand-400 hover:text-brand-700 font-medium ml-auto">
                        View profile
                      </Link>
                    </div>
                  </Card>
                );
              })}
            </div>

            {browsePages > 1 && (
              <div className="flex items-center justify-center gap-4 mt-8">
                <Button variant="secondary" size="sm" onClick={() => handlePageChange(browsePage - 1)} disabled={browsePage <= 1}>Previous</Button>
                <span className="text-sm text-stone-500 dark:text-stone-400 font-medium">Page {browsePage} of {browsePages}</span>
                <Button variant="secondary" size="sm" onClick={() => handlePageChange(browsePage + 1)} disabled={browsePage >= browsePages}>Next</Button>
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
}


export default function Hub() {
  const { user } = useAuth();
  useSetTitle("Hub");
  const location = useLocation();
  const [notice, setNotice] = useState(location.state?.endedMessage || null);
  const [rateSession, setRateSession] = useState(location.state?.rateSession || null);
  const [refreshKey, setRefreshKey] = useState(0);
  const hasTeaching = user?.skills_teaching?.length > 0;
  const hasLearning = user?.skills_learning?.length > 0;
  const [activeTab, setActiveTab] = useState(() => {
    if (location.state?.tab === "teaching" || location.state?.tab === "learning") return location.state.tab;
    if (hasTeaching && !hasLearning) return "teaching";
    if (hasLearning && !hasTeaching) return "learning";
    return "teaching";
  });

  const tabs = [
    {
      id: "teaching",
      label: hasTeaching ? `Teaching (${user.skills_teaching.length})` : "Teaching",
    },
    {
      id: "learning",
      label: hasLearning ? `Learning (${user.skills_learning.length})` : "Learning",
    },
  ];

  return (
    <div className="space-y-6">
      {notice && (
        <div className="flex items-center justify-between gap-3 rounded-xl border border-brand-200 dark:border-brand-800 bg-brand-50 dark:bg-brand-900/20 px-4 py-3">
          <p className="text-sm font-medium text-brand-700 dark:text-brand-300">{notice}</p>
          <button
            onClick={() => { setNotice(null); window.history.replaceState({}, ""); }}
            className="text-brand-600 dark:text-brand-400 hover:text-brand-800 dark:hover:text-brand-200"
            aria-label="Dismiss"
          >
            <X size={18} />
          </button>
        </div>
      )}

      <div>
        <h1 className="page-title mb-2">Hub</h1>
        <p className="page-subtitle">Manage your teaching listings and find learning opportunities.</p>
      </div>

      <Tabs tabs={tabs} active={activeTab} onChange={setActiveTab} />

      {activeTab === "teaching" ? (
        <TeachingTab refreshKey={refreshKey} />
      ) : (
        <LearningTab refreshKey={refreshKey} onRateSession={setRateSession} />
      )}

      {rateSession && (
        <RateSessionModal
          session={rateSession}
          onClose={() => setRateSession(null)}
          onRated={() => setRefreshKey((k) => k + 1)}
        />
      )}
    </div>
  );
}
