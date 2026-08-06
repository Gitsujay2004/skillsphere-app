import { useState, useEffect } from "react";
import { useParams, Link } from "react-router-dom";
import { api } from "../lib/api.js";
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

function QuizSection({ questions }) {
  const [answers, setAnswers] = useState({});
  const [submitted, setSubmitted] = useState(false);

  function selectOption(idx, optIdx) {
    setAnswers((prev) => ({ ...prev, [idx]: optIdx }));
  }

  function handleSubmit() {
    setSubmitted(true);
  }

  function score() {
    if (!submitted) return null;
    let correct = 0;
    questions.forEach((q, i) => {
      if (answers[i] === q.correct_index) correct++;
    });
    return { correct, total: questions.length, pct: Math.round((correct / questions.length) * 100) };
  }

  const result = score();

  return (
    <div>
      {submitted && result && (
        <div className={`mb-4 p-3 rounded-xl text-sm font-medium ${
          result.pct >= 70
            ? "bg-mint-50 dark:bg-mint-900/20 text-mint-700 dark:text-mint-400 border border-mint-200 dark:border-mint-800"
            : "bg-rose-50 dark:bg-rose-900/20 text-rose-700 dark:text-rose-400 border border-rose-200 dark:border-rose-800"
        }`}>
          Score: {result.correct}/{result.total} ({result.pct}%)
        </div>
      )}
      <div className="space-y-5">
        {questions.map((q, i) => (
          <div key={i} className="space-y-2">
            <p className="text-sm font-medium text-stone-800 dark:text-stone-200">
              <span className="text-brand-500 mr-1.5">Q{i + 1}.</span>
              {q.question}
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {q.options?.map((opt, j) => {
                const selected = answers[i] === j;
                const isCorrect = j === q.correct_index;
                let cls = "border-stone-200 dark:border-stone-600 bg-white dark:bg-stone-700 hover:border-brand-300 dark:hover:border-brand-500 text-stone-700 dark:text-stone-300";
                if (submitted) {
                  if (isCorrect) cls = "border-mint-400 bg-mint-50 dark:bg-mint-900/30 text-mint-700 dark:text-mint-300";
                  else if (selected && !isCorrect) cls = "border-rose-400 bg-rose-50 dark:bg-rose-900/30 text-rose-700 dark:text-rose-300";
                } else if (selected) {
                  cls = "border-brand-400 bg-brand-50 dark:bg-brand-900/30 text-brand-700 dark:text-brand-300";
                }
                return (
                  <button
                    key={j}
                    onClick={() => !submitted && selectOption(i, j)}
                    disabled={submitted}
                    className={`text-left text-xs px-3 py-2 rounded-lg border transition ${cls}`}
                  >
                    <span className="font-semibold mr-1">{String.fromCharCode(65 + j)}.</span> {opt}
                  </button>
                );
              })}
            </div>
            {submitted && q.explanation && (
              <p className="text-xs text-stone-500 dark:text-stone-400 italic mt-1">{q.explanation}</p>
            )}
          </div>
        ))}
      </div>
      {!submitted && Object.keys(answers).length === questions.length && (
        <Button variant="success" size="sm" className="mt-4" onClick={handleSubmit}>
          Submit Quiz
        </Button>
      )}
    </div>
  );
}

export default function SessionNotes() {
  const { liveSessionId } = useParams();
  const setTitle = useSetTitle();
  const [session, setSession] = useState(null);
  const [notes, setNotes] = useState(null);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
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
    try {
      const res = await api.generateSessionNotes(liveSessionId);
      setNotes(res.notes);
    } catch (err) {
      setError(err.message || "Failed to generate notes");
    } finally {
      setGenerating(false);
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

  return (
    <div className="max-w-4xl mx-auto space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-xl font-display font-bold text-stone-900 dark:text-stone-100">
              Session Notes
            </h1>
            <p className="text-sm text-stone-500 dark:text-stone-400 mt-0.5">
              {session.skill} &middot; with {session.other_user?.name}
            </p>
          </div>
          <div className="flex items-center gap-2">
            {notes && (
              <a
                href={api.notesPdfUrl(liveSessionId)}
                className="text-xs font-medium text-brand-600 dark:text-brand-400 hover:text-brand-700 dark:hover:text-brand-300 px-3 py-1.5 rounded-lg border border-brand-200 dark:border-brand-700"
                download
              >
                Download PDF
              </a>
            )}
            <Link
              to={`/classroom/${liveSessionId}`}
              className="text-xs text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 font-medium"
            >
              Back to Classroom
            </Link>
          </div>
        </div>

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
              Generate AI-powered notes from the session recording. Includes transcript, key points, concepts, and a quiz.
            </p>
            {session.has_recording ? (
              <Button variant="primary" onClick={handleGenerate}>
                Generate Notes
              </Button>
            ) : (
              <p className="text-xs text-stone-400 dark:text-stone-500">Recording not yet available.</p>
            )}
          </Card>
        )}

        {/* Generating state */}
        {generating && (
          <Card className="p-8 text-center">
            <Spinner size="lg" className="mx-auto mb-4" />
            <h3 className="card-title mb-1">Generating Notes</h3>
            <p className="text-xs text-stone-500 dark:text-stone-400">
              Transcribing audio and analyzing the session... This may take a minute.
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
            {/* Summary */}
            {notes.summary && (
              <Card className="p-5">
                <h2 className="text-label mb-2">Summary</h2>
                <p className="text-sm text-stone-700 dark:text-stone-300 leading-relaxed">{notes.summary}</p>
              </Card>
            )}

            {/* Key Points */}
            {notes.key_points?.length > 0 && (
              <Card className="p-5">
                <h2 className="text-label mb-3">Key Points</h2>
                <ol className="space-y-2">
                  {notes.key_points.map((point, i) => (
                    <li key={i} className="flex items-start gap-2 text-sm text-stone-700 dark:text-stone-300">
                      <span className="mt-0.5 flex-shrink-0 w-5 h-5 rounded-full bg-brand-100 dark:bg-brand-900/40 text-brand-600 dark:text-brand-400 text-xs font-bold flex items-center justify-center">
                        {i + 1}
                      </span>
                      <span>{point}</span>
                    </li>
                  ))}
                </ol>
              </Card>
            )}

            {/* Important Concepts */}
            {notes.important_concepts?.length > 0 && (
              <Card className="p-5">
                <h2 className="text-label mb-3">Important Concepts</h2>
                <div className="space-y-3">
                  {notes.important_concepts.map((c, i) => (
                    <div key={i} className="border-l-2 border-brand-400 dark:border-brand-500 pl-3">
                      <p className="text-sm font-semibold text-stone-800 dark:text-stone-200">{c.concept || c.name || "Concept"}</p>
                      <p className="text-xs text-stone-600 dark:text-stone-400 mt-0.5">{c.explanation || c.description || ""}</p>
                    </div>
                  ))}
                </div>
              </Card>
            )}

            {/* Code Snippets */}
            {notes.code_snippets?.length > 0 && (
              <Card className="p-5">
                <h2 className="text-label mb-3">Code Snippets</h2>
                <div className="space-y-4">
                  {notes.code_snippets.map((s, i) => (
                    <div key={i}>
                      <p className="text-xs font-medium text-stone-600 dark:text-stone-400 mb-1.5">{s.description}</p>
                      <pre className="bg-stone-50 dark:bg-stone-900 border border-stone-200 dark:border-stone-700 rounded-xl p-3 overflow-x-auto text-xs text-stone-800 dark:text-stone-200 font-mono">
                        {s.code}
                      </pre>
                    </div>
                  ))}
                </div>
              </Card>
            )}

            {/* Quiz */}
            {notes.quiz_questions?.length > 0 && (
              <Card className="p-5">
                <h2 className="text-label mb-4">Quiz Yourself</h2>
                <QuizSection questions={notes.quiz_questions} />
              </Card>
            )}

            {/* Timestamped Sections */}
            {notes.timestamped_sections?.length > 0 && (
              <Card className="p-5">
                <h2 className="text-label mb-3">Timeline</h2>
                <div className="space-y-3">
                  {notes.timestamped_sections.map((sec, i) => (
                    <div key={i} className="flex gap-3">
                      <span className="flex-shrink-0 text-xs font-mono font-medium text-brand-600 dark:text-brand-400 bg-brand-50 dark:bg-brand-900/30 px-2 py-1 rounded-lg mt-0.5">
                        {sec.timestamp}
                      </span>
                      <div>
                        <p className="text-sm font-medium text-stone-800 dark:text-stone-200">{sec.topic || sec.title}</p>
                        {sec.summary && <p className="text-xs text-stone-600 dark:text-stone-400 mt-0.5">{sec.summary}</p>}
                      </div>
                    </div>
                  ))}
                </div>
              </Card>
            )}
          </>
        )}
      </div>
  );
}
