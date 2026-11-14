import { useState, useEffect } from "react";
import { useNavigate, Link, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import {
  mergeConnectedStudents,
  resolveTeachingSkill,
  buildSkillOptions,
  validateScheduleForm,
} from "../lib/scheduleSessionUtils.mjs";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card from "../ui/Card.jsx";
import Avatar from "../ui/Avatar.jsx";
import Button from "../ui/Button.jsx";
import { Check, CircleCheck } from "lucide-react";

export default function ScheduleSession() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const preselectedSkill = searchParams.get("skill") || "";
  const preselectedStudent = searchParams.get("student") || "";
  useSetTitle("Schedule Live Session");

  const [connections, setConnections] = useState([]);
  const [connectionsLoading, setConnectionsLoading] = useState(true);
  const [selectedStudent, setSelectedStudent] = useState(null);
  const [selectedSkill, setSelectedSkill] = useState(preselectedSkill);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [date, setDate] = useState("");
  const [time, setTime] = useState("");
  const [duration, setDuration] = useState(60);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState(false);

  const teachingSkills = user?.skills_teaching || [];

  useEffect(() => {
    if (!user?.id) return;
    let active = true;
    setConnectionsLoading(true);

    Promise.allSettled([
      api.getRequests("all"),
      api.listSessions(),
      api.listLiveSessions(),
    ])
      .then(([reqRes, sessRes, liveRes]) => {
        if (!active) return;

        const unique = mergeConnectedStudents({
          myId: user.id,
          requests: reqRes.status === "fulfilled" ? reqRes.value?.requests || [] : [],
          sessions: sessRes.status === "fulfilled" ? sessRes.value?.sessions || [] : [],
          liveSessions: liveRes.status === "fulfilled" ? liveRes.value?.live_sessions || [] : [],
        });

        setConnections(unique);
        if (preselectedStudent) {
          const match = unique.find((u) => u.id === String(preselectedStudent));
          if (match) {
            setSelectedStudent(match);
            setSelectedSkill(
              preselectedSkill
                ? resolveTeachingSkill([preselectedSkill, ...match.skills], teachingSkills)
                : resolveTeachingSkill(match.skills, teachingSkills)
            );
          }
        } else if (preselectedSkill) {
          setSelectedSkill(resolveTeachingSkill([preselectedSkill], teachingSkills));
        }
      })
      .catch(() => {
        if (active) setConnections([]);
      })
      .finally(() => {
        if (active) setConnectionsLoading(false);
      });

    return () => {
      active = false;
    };
  }, [user?.id, preselectedStudent, preselectedSkill]);

  const skillOptions = buildSkillOptions(teachingSkills, selectedStudent, selectedSkill);

  const handleSubmit = async (e) => {
    e.preventDefault();
    const validationError = validateScheduleForm({
      selectedStudent,
      selectedSkill,
      date,
      time,
    });
    if (validationError) {
      setError(validationError);
      return;
    }

    setSubmitting(true);
    setError("");

    try {
      const scheduledTime = new Date(`${date}T${time}`).toISOString();
      const payload = {
        student_id: selectedStudent.id,
        skill: selectedSkill,
        scheduled_time: scheduledTime,
        duration_minutes: duration,
      };
      if (title.trim()) payload.title = title.trim();
      if (description.trim()) payload.description = description.trim();

      await api.scheduleLiveSession(payload);
      setSuccess(true);
      setTimeout(() => navigate("/live-sessions"), 1500);
    } catch (err) {
      setError(err.message || "Failed to schedule session");
    } finally {
      setSubmitting(false);
    }
  };

  const now = new Date();
  const minDate = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;

  return (
    <div className="max-w-2xl mx-auto space-y-6">
        <p className="text-sm text-stone-500 dark:text-stone-400">
          Schedule a live teaching session with one of your connected students. Only skills you teach can be scheduled.
        </p>

        {success ? (
          <Card className="p-8 text-center">
            <div className="w-16 h-16 rounded-full bg-mint-100 dark:bg-mint-900/30 flex items-center justify-center mx-auto mb-4">
              <Check size={24} className="text-mint-500" />
            </div>
            <h2 className="font-display text-xl font-bold text-stone-900 dark:text-stone-100 mb-2">Session Scheduled!</h2>
            <p className="text-sm text-stone-500 dark:text-stone-400">The student will be notified. Redirecting...</p>
          </Card>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-6">
            {error && (
              <div className="bg-rose-50 dark:bg-rose-900/20 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-4 py-3 rounded-xl">
                {error}
              </div>
            )}

            {/* Student selection */}
            <Card className="p-5">
              <h3 className="card-title mb-3">Select Student</h3>
              {connectionsLoading ? (
                <div className="space-y-2 py-2">
                  {[0,1,2].map((i) => (
                    <div key={i} className="flex items-center gap-3 p-3 rounded-xl border border-stone-200 dark:border-stone-700">
                      <div className="w-9 h-9 rounded-full skeleton flex-shrink-0" />
                      <div className="space-y-1.5 flex-1">
                        <div className="h-4 w-28 skeleton" />
                        <div className="h-3 w-20 skeleton" />
                      </div>
                    </div>
                  ))}
                </div>
              ) : connections.length === 0 ? (
                <p className="text-sm text-stone-400 dark:text-stone-500 text-center py-4">
                  No connected students yet. Accept learning requests from people who want to learn your skills, then schedule a session here.
                </p>
              ) : (
                <div className="space-y-2">
                  {connections.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => {
                        setSelectedStudent(c);
                        setSelectedSkill(resolveTeachingSkill(c.skills, teachingSkills));
                        setError("");
                      }}
                      className={`w-full flex items-center gap-3 p-3 rounded-xl border transition-colors ${
                        selectedStudent?.id === c.id
                          ? "border-brand-400 dark:border-brand-600 bg-brand-50 dark:bg-brand-900/20"
                          : "border-stone-200 dark:border-stone-700 hover:border-stone-300 dark:hover:border-stone-600"
                      }`}
                    >
                      <Avatar src={c.photo} name={c.name} size="sm" color="brand" />
                      <div className="text-left min-w-0 flex-1">
                        <p className="text-sm font-medium text-stone-900 dark:text-stone-100 truncate">{c.name}</p>
                        <p className="text-xs text-stone-500 dark:text-stone-400 truncate">
                          {c.skills.join(", ") || "Connected student"}
                        </p>
                      </div>
                      {selectedStudent?.id === c.id && (
                        <CircleCheck size={18} className="text-brand-500 ml-auto flex-shrink-0" />
                      )}
                    </button>
                  ))}
                </div>
              )}
            </Card>

            {/* Skill selection */}
            <Card className="p-5">
              <h3 className="card-title mb-3">Skill</h3>
              <select
                value={selectedSkill}
                onChange={(e) => setSelectedSkill(e.target.value)}
                className="input-base w-full"
              >
                <option value="">Select a skill...</option>
                {skillOptions.map((skillName) => (
                  <option key={skillName} value={skillName}>{skillName}</option>
                ))}
              </select>
              {selectedStudent?.skills?.length > 0 && (
                <p className="mt-2 text-xs text-stone-500 dark:text-stone-400">
                  Connected skill{selectedStudent.skills.length > 1 ? "s" : ""} for {selectedStudent.name}:{" "}
                  <span className="font-medium text-stone-700 dark:text-stone-300">
                    {selectedStudent.skills.join(", ")}
                  </span>
                </p>
              )}
            </Card>

            {/* Session details */}
            <Card className="p-5 space-y-4">
              <h3 className="card-title">Session Details <span className="text-xs font-normal text-stone-400">(optional)</span></h3>
              <div>
                <label className="text-xs font-medium text-stone-500 dark:text-stone-400 mb-1 block">Session Title</label>
                <input
                  type="text"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  maxLength={120}
                  placeholder="e.g. Python Functions & Decorators"
                  className="input-base w-full"
                />
              </div>
              <div>
                <label className="text-xs font-medium text-stone-500 dark:text-stone-400 mb-1 block">Description</label>
                <textarea
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  rows={2}
                  maxLength={500}
                  placeholder="Topics or goals to cover in this session..."
                  className="input-base w-full resize-none"
                />
              </div>
            </Card>

            {/* Date & Time */}
            <Card className="p-5">
              <h3 className="card-title mb-3">Date & Time</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="text-xs font-medium text-stone-500 dark:text-stone-400 mb-1 block">Date</label>
                  <input
                    type="date"
                    value={date}
                    onChange={(e) => setDate(e.target.value)}
                    min={minDate}
                    className="input-base w-full"
                    required
                  />
                </div>
                <div>
                  <label className="text-xs font-medium text-stone-500 dark:text-stone-400 mb-1 block">Time</label>
                  <input
                    type="time"
                    value={time}
                    onChange={(e) => setTime(e.target.value)}
                    className="input-base w-full"
                    required
                  />
                </div>
              </div>
              <div className="mt-4">
                <label className="text-xs font-medium text-stone-500 dark:text-stone-400 mb-1 block">Duration (minutes)</label>
                <select value={duration} onChange={(e) => setDuration(Number(e.target.value))} className="input-base w-full">
                  <option value={30}>30 minutes</option>
                  <option value={45}>45 minutes</option>
                  <option value={60}>1 hour</option>
                  <option value={90}>1.5 hours</option>
                  <option value={120}>2 hours</option>
                </select>
              </div>
            </Card>

            {/* Submit */}
            <div className="flex items-center justify-between">
              <Link to="/hub" className="text-sm text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 font-medium">
                Cancel
              </Link>
              <Button
                variant="primary"
                type="submit"
                disabled={!selectedStudent || !selectedSkill || !date || !time}
                loading={submitting}
              >
                Schedule Session
              </Button>
            </div>
          </form>
        )}
      </div>
  );
}
