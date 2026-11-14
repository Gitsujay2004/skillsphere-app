import { useState, useEffect } from "react";
import { useNavigate, Link, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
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
  const [date, setDate] = useState("");
  const [time, setTime] = useState("");
  const [duration, setDuration] = useState(60);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState(false);

  const teachingSkills = user?.skills_teaching || [];

  useEffect(() => {
    api.getRequests("all")
      .then((data) => {
        const reqs = data.requests || [];
        const accepted = reqs.filter((r) => r.status === "accepted");
        const seen = new Set();
        const unique = [];
        accepted.forEach((r) => {
          // Only list connections where the current user is the TEACHER
          // (to_user_id teaches the skill; from_user_id is the learner/student).
          if (r.to_user_id !== user?.id || r.from_user_id === r.to_user_id) return;
          const studentId = r.from_user_id;
          if (!seen.has(studentId)) {
            seen.add(studentId);
            unique.push({
              id: studentId,
              name: r.from_user_name,
              photo: r.from_user_photo,
              skill: r.skill,
            });
          }
        });
        setConnections(unique);
        if (preselectedStudent) {
          const match = unique.find((u) => u.id === preselectedStudent);
          if (match) setSelectedStudent(match);
        }
      })
      .catch(() => setConnections([]))
      .finally(() => setConnectionsLoading(false));
  }, [user?.id, preselectedStudent]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!selectedStudent || !selectedSkill || !date || !time) {
      setError("Please fill in all fields");
      return;
    }

    setSubmitting(true);
    setError("");

    try {
      const scheduledTime = new Date(`${date}T${time}`).toISOString();
      await api.scheduleLiveSession({
        student_id: selectedStudent.id,
        skill: selectedSkill,
        scheduled_time: scheduledTime,
        duration_minutes: duration,
      });
      setSuccess(true);
      setTimeout(() => navigate("/live-sessions"), 1500);
    } catch (err) {
      setError(err.message || "Failed to schedule session");
    } finally {
      setSubmitting(false);
    }
  };

  const minDate = new Date().toISOString().split("T")[0];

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
                      onClick={() => { setSelectedStudent(c); setSelectedSkill(c.skill); }}
                      className={`w-full flex items-center gap-3 p-3 rounded-xl border transition-colors ${
                        selectedStudent?.id === c.id
                          ? "border-brand-400 dark:border-brand-600 bg-brand-50 dark:bg-brand-900/20"
                          : "border-stone-200 dark:border-stone-700 hover:border-stone-300 dark:hover:border-stone-600"
                      }`}
                    >
                      <Avatar src={c.photo} name={c.name} size="sm" color="brand" />
                      <div className="text-left min-w-0">
                        <p className="text-sm font-medium text-stone-900 dark:text-stone-100">{c.name}</p>
                        <p className="text-xs text-stone-500 dark:text-stone-400">{c.skill}</p>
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
                {teachingSkills.map((s) => (
                  <option key={s.skill_name} value={s.skill_name}>{s.skill_name}</option>
                ))}
              </select>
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
