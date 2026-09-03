import { useState, useEffect } from "react";
import { useParams, Link } from "react-router-dom";
import { api } from "../lib/api.js";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card from "../ui/Card.jsx";
import Button from "../ui/Button.jsx";
import { SkillBadge } from "../ui/Badge.jsx";
import EmptyState from "../ui/EmptyState.jsx";
import { AlertTriangle, RefreshCw, Check, X } from "lucide-react";

export default function Quiz() {
  const { skill } = useParams();
  const decodedSkill = decodeURIComponent(skill);
  useSetTitle(`Quiz: ${decodedSkill}`);

  const [questions, setQuestions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [isCached, setIsCached] = useState(false);
  const [regenerating, setRegenerating] = useState(false);

  const [currentQ, setCurrentQ] = useState(0);
  const [answers, setAnswers] = useState({});
  const [submitted, setSubmitted] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState(null);

  useEffect(() => {
    setLoading(true);
    api.generateQuiz(decodedSkill)
      .then((d) => { setQuestions(d.questions || []); setIsCached(!!d.cached); })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [decodedSkill]);

  function selectAnswer(qIdx, optIdx) {
    if (submitted) return;
    setAnswers((prev) => ({ ...prev, [qIdx]: optIdx }));
  }

  async function handleSubmit() {
    if (Object.keys(answers).length < questions.length) {
      setError("Please answer all questions before submitting.");
      return;
    }
    setSubmitting(true); setError("");
    try {
      const answerList = questions.map((_, i) => answers[i] ?? -1);
      const data = await api.submitQuiz(decodedSkill, questions, answerList);
      setResult(data);
      setSubmitted(true);
    } catch (err) { setError(err.message); } finally { setSubmitting(false); }
  }

  function handleRetry() {
    setQuestions([]); setCurrentQ(0); setAnswers({});
    setSubmitted(false); setResult(null); setError(""); setLoading(true);
    api.generateQuiz(decodedSkill, true)
      .then((d) => { setQuestions(d.questions || []); setIsCached(false); })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }

  function handleRegenerate() {
    setRegenerating(true); setError("");
    api.generateQuiz(decodedSkill, true)
      .then((d) => { setQuestions(d.questions || []); setIsCached(false); setCurrentQ(0); setAnswers({}); })
      .catch((err) => setError(err.message))
      .finally(() => setRegenerating(false));
  }

  if (loading) {
    return (
      <div className="space-y-6 max-w-3xl">
        <div className="flex items-center gap-3 mb-2">
          <div className="h-6 w-24 skeleton rounded-full" />
          <div className="h-4 w-32 skeleton" />
        </div>
        <div className="h-1.5 w-full bg-stone-100 dark:bg-stone-800 rounded-full overflow-hidden mb-2">
          <div className="h-full w-1/4 bg-brand-200 dark:bg-brand-800 rounded-full" />
        </div>
        <div className="rounded-3xl bg-white dark:bg-stone-900 p-6 shadow-premium space-y-4">
          <div className="h-4 w-3/4 skeleton" />
          <div className="space-y-2">
            {[0,1,2,3].map((i) => (
              <div key={i} className="h-12 w-full skeleton rounded-xl" />
            ))}
          </div>
        </div>
        <div className="flex justify-between">
          <div className="h-8 w-20 skeleton rounded-lg" />
          <div className="h-8 w-16 skeleton rounded-lg" />
        </div>
        <div className="flex justify-center gap-1.5">
          {[0,1,2,3,4].map((i) => (
            <div key={i} className="w-8 h-8 skeleton rounded-lg" />
          ))}
        </div>
      </div>
    );
  }

  if (error && questions.length === 0) {
    return (
      <EmptyState
        icon={<AlertTriangle size={40} className="text-stone-300 dark:text-stone-600" />}
        title="Couldn't generate quiz"
        description={error}
        action={<div className="flex gap-2 justify-center"><Button variant="secondary" onClick={handleRetry}>Try Again</Button><Link to="/resume-analyser" className="btn-ghost">Back to Analyzer</Link></div>}
      />
    );
  }

  // Results view
  if (submitted && result) {
    const pct = Math.round((result.score / result.total) * 100);
    const correctAnswers = new Set(questions.map((q, i) => i).filter((i) => answers[i] === questions[i].correct_index));

    return (
      <div className="space-y-6 max-w-3xl">
          {/* Score Header */}
          <Card className="p-6 text-center">
            <div className={`w-20 h-20 rounded-full mx-auto mb-4 flex items-center justify-center text-2xl font-bold ${
              pct >= 70 ? "bg-mint-50 dark:bg-mint-900/30 text-mint-600 dark:text-mint-400"
                : pct >= 40 ? "bg-amber-50 dark:bg-amber-900/30 text-amber-600 dark:text-amber-400"
                : "bg-rose-50 dark:bg-rose-900/30 text-rose-600 dark:text-rose-400"
            }`}>
              {pct}%
            </div>
            <h2 className="section-title mb-1">
              {pct >= 70 ? "Great job!" : pct >= 40 ? "Not bad!" : "Keep practicing!"}
            </h2>
            <p className="text-sm text-stone-500 dark:text-stone-400 mb-4">
              You got <span className="font-semibold text-stone-900 dark:text-stone-100">{result.score}</span> out of <span className="font-semibold text-stone-900 dark:text-stone-100">{result.total}</span> questions correct.
            </p>
            <div className="flex gap-2 justify-center">
              <Button variant="primary" size="sm" onClick={handleRetry}>Retake Quiz</Button>
              <Link to="/resume-analyser" className="btn-secondary !text-xs">Back to Analyzer</Link>
            </div>
          </Card>

          {/* Question Review */}
          <h3 className="text-label">Question Review</h3>
          {questions.map((q, qIdx) => {
            const isCorrect = answers[qIdx] === q.correct_index;
            const userAnswer = answers[qIdx];
            return (
              <Card key={qIdx} className={`p-5 border-l-4 ${isCorrect ? "border-l-mint-400" : "border-l-rose-400"}`}>
                <div className="flex items-start gap-3 mb-3">
                  <span className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold shrink-0 ${
                    isCorrect ? "bg-mint-100 dark:bg-mint-900/40 text-mint-600 dark:text-mint-400" : "bg-rose-100 dark:bg-rose-900/40 text-rose-600 dark:text-rose-400"
                  }`}>
                    {isCorrect ? <Check size={14} className="text-mint-500" /> : <X size={14} className="text-rose-500" />}
                  </span>
                  <p className="text-sm font-medium text-stone-900 dark:text-stone-100">{q.question}</p>
                </div>
                <div className="ml-9 space-y-1.5 mb-3">
                  {q.options.map((opt, oIdx) => {
                    let style = "bg-stone-50 dark:bg-stone-800/50 text-stone-600 dark:text-stone-400";
                    if (oIdx === q.correct_index) style = "bg-mint-50 dark:bg-mint-900/30 text-mint-700 dark:text-mint-400 border border-mint-200 dark:border-mint-800";
                    else if (oIdx === userAnswer && !isCorrect) style = "bg-rose-50 dark:bg-rose-900/30 text-rose-700 dark:text-rose-400 border border-rose-200 dark:border-rose-800";
                    return (
                      <div key={oIdx} className={`px-3 py-2 rounded-lg text-sm ${style}`}>
                        {String.fromCharCode(65 + oIdx)}. {opt}
                      </div>
                    );
                  })}
                </div>
                {q.explanation && (
                  <div className="ml-9 p-3 rounded-lg bg-brand-50 dark:bg-brand-900/20 border border-brand-200 dark:border-brand-800">
                    <p className="text-xs font-semibold text-brand-700 dark:text-brand-400 mb-0.5">Explanation</p>
                    <p className="text-xs text-stone-600 dark:text-stone-400">{q.explanation}</p>
                  </div>
                )}
              </Card>
            );
          })}
        </div>
    );
  }

  // Quiz in-progress
  const q = questions[currentQ];
  const answered = answers[currentQ] !== undefined;
  const allAnswered = Object.keys(answers).length === questions.length;

  return (
    <div className="space-y-6 max-w-3xl">
        {/* Progress bar */}
        <div>
          <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
            <div className="flex items-center gap-2">
              <SkillBadge name={decodedSkill} />
              <span className="text-xs text-stone-500 dark:text-stone-400">Question {currentQ + 1} of {questions.length}</span>
            </div>
            <div className="flex items-center gap-3">
              <span className="text-xs text-stone-500 dark:text-stone-400">{Object.keys(answers).length}/{questions.length} answered</span>
              <Button variant="ghost" size="sm" onClick={handleRegenerate} loading={regenerating} disabled={regenerating} className="!text-xs !py-0.5">
                <RefreshCw size={18} />
                Regenerate
              </Button>
            </div>
          </div>
          <div className="w-full h-1.5 bg-stone-100 dark:bg-stone-800 rounded-full overflow-hidden">
            <div className="h-full bg-brand-500 rounded-full transition-all duration-300" style={{ width: `${((currentQ + 1) / questions.length) * 100}%` }} />
          </div>
        </div>

        {error && (
          <div className="bg-rose-50 dark:bg-rose-900/20 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-4 py-3 rounded-xl">{error}</div>
        )}

        {/* Question */}
        <Card className="p-6">
          <p className="text-sm font-medium text-stone-900 dark:text-stone-100 mb-4">{q.question}</p>
          <div className="space-y-2">
            {q.options.map((opt, oIdx) => (
              <button
                key={oIdx}
                onClick={() => selectAnswer(currentQ, oIdx)}
                className={`w-full text-left px-4 py-3 rounded-xl text-sm font-medium border transition-all ${
                  answers[currentQ] === oIdx
                    ? "border-brand-400 bg-brand-50 dark:bg-brand-900/30 text-brand-700 dark:text-brand-300"
                    : "border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-800 text-stone-700 dark:text-stone-300 hover:border-stone-300 dark:hover:border-stone-600"
                }`}
              >
                <span className="mr-2 text-stone-400 dark:text-stone-500">{String.fromCharCode(65 + oIdx)}.</span>
                {opt}
              </button>
            ))}
          </div>
        </Card>

        {/* Navigation */}
        <div className="flex items-center justify-between">
          <Button variant="ghost" size="sm" onClick={() => setCurrentQ((c) => Math.max(0, c - 1))} disabled={currentQ === 0}>
            Previous
          </Button>
          <div className="flex gap-2">
            {currentQ < questions.length - 1 ? (
              <Button variant="primary" size="sm" onClick={() => setCurrentQ((c) => Math.min(questions.length - 1, c + 1))}>
                Next
              </Button>
            ) : (
              <Button variant="success" size="sm" onClick={handleSubmit} loading={submitting} disabled={!allAnswered}>
                {submitting ? "Submitting..." : "Submit Quiz"}
              </Button>
            )}
          </div>
        </div>

        {/* Question dots */}
        <div className="flex flex-wrap gap-1.5 justify-center">
          {questions.map((_, i) => (
            <button
              key={i}
              onClick={() => setCurrentQ(i)}
              className={`w-8 h-8 rounded-lg text-xs font-medium transition-all ${
                i === currentQ ? "bg-brand-500 text-white" : answers[i] !== undefined ? "bg-brand-100 dark:bg-brand-900/30 text-brand-600 dark:text-brand-400" : "bg-stone-100 dark:bg-stone-800 text-stone-500 dark:text-stone-400"
              }`}
            >
              {i + 1}
            </button>
          ))}
        </div>
      </div>
  );
}
