import { useState, useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { createResumeAnalysisRequestGuard, resumeIdentity, sameResumeIdentity } from "../lib/resumeAnalysisRequest.mjs";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card from "../ui/Card.jsx";
import Button from "../ui/Button.jsx";
import Spinner, { SkeletonList } from "../ui/Spinner.jsx";
import { SkillBadge } from "../ui/Badge.jsx";
import { FileText, ClipboardList, AlertTriangle, Zap, Check, List, Lightbulb, Menu, Upload, ChevronDown, ChevronUp, ArrowRight, TrendingDown } from "lucide-react";

const SECTION_LINKS = [
  { id: "skills-detected", label: "Skills Detected", icon: <FileText size={16} /> },
  { id: "skill-gaps", label: "Skill Gaps", icon: <AlertTriangle size={16} /> },
  { id: "recommended-skills", label: "Recommended Skills", icon: <Zap size={16} /> },
  { id: "resume-feedback", label: "Resume Feedback", icon: <ClipboardList size={16} /> },
  { id: "quiz-results", label: "Quiz Results", icon: <List size={16} /> },
];

function scrollToSection(id) {
  document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
}

function formatBytes(bytes) {
  if (bytes == null) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function SectionHeading({ icon, title, subtitle }) {
  return (
    <div className="flex items-start gap-3 mb-4">
      <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-brand-50 to-indigo-100 dark:from-brand-900/40 dark:to-indigo-900/40 text-brand-500 dark:text-brand-400 flex items-center justify-center shrink-0 ring-1 ring-brand-100 dark:ring-brand-800/50 shadow-soft">
        {icon}
      </div>
      <div className="min-w-0 pt-0.5">
        <h3 className="font-display text-base font-bold text-stone-900 dark:text-stone-100">{title}</h3>
        {subtitle && <p className="text-xs text-stone-500 dark:text-stone-400 mt-0.5">{subtitle}</p>}
      </div>
    </div>
  );
}

const FEEDBACK_TONES = {
  mint: { circle: "bg-mint-100 dark:bg-mint-900/40 text-mint-600 dark:text-mint-400", label: "text-mint-700 dark:text-mint-400" },
  amber: { circle: "bg-amber-100 dark:bg-amber-900/40 text-amber-600 dark:text-amber-400", label: "text-amber-700 dark:text-amber-400" },
  sky: { circle: "bg-sky-100 dark:bg-sky-900/40 text-sky-600 dark:text-sky-400", label: "text-sky-700 dark:text-sky-400" },
  coral: { circle: "bg-coral-100 dark:bg-coral-900/40 text-coral-600 dark:text-coral-400", label: "text-coral-700 dark:text-coral-400" },
};

function FeedbackSection({ tone, icon, title, items }) {
  const t = FEEDBACK_TONES[tone];
  return (
    <div className="mb-5 last:mb-0">
      <h4 className={`text-sm font-semibold flex items-center gap-2 mb-2.5 ${t.label}`}>
        <span className={`w-6 h-6 rounded-full flex items-center justify-center ${t.circle}`}>{icon}</span>
        {title}
      </h4>
      <ul className="space-y-2">
        {items.map((item, i) => (
          <li key={i} className="text-sm text-stone-700 dark:text-stone-300 flex items-start gap-2.5">
            <span className={`w-5 h-5 rounded-full flex items-center justify-center shrink-0 mt-0.5 ${t.circle}`}>{icon}</span>
            <span className="leading-relaxed">{item}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function ResumeAnalyser() {
  const { user, refreshUser } = useAuth();
  useSetTitle("Resume Analyzer");
  const [analysis, setAnalysis] = useState(null);
  const [analyzedAt, setAnalyzedAt] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [quizResults, setQuizResults] = useState([]);
  const [quizLoading, setQuizLoading] = useState(true);
  const [resumeUploading, setResumeUploading] = useState(false);
  const [resumeError, setResumeError] = useState("");
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [uploadedFile, setUploadedFile] = useState(null);
  const fileInputRef = useRef(null);
  const analysisRequestRef = useRef(null);
  const resumeIdentityRef = useRef(resumeIdentity(null));
  if (!analysisRequestRef.current) analysisRequestRef.current = createResumeAnalysisRequestGuard();

  useEffect(() => {
    const identity = resumeIdentity(user);
    if (!sameResumeIdentity(identity, resumeIdentityRef.current)) {
      resumeIdentityRef.current = identity;
      analysisRequestRef.current.invalidate();
      setAnalysis(user?.resume_analysis ?? null);
      setAnalyzedAt(user?.resume_analysis_updated_at ?? null);
      setUploadedFile(user?.resume_filename ? { name: user.resume_filename } : null);
    }
    api.getQuizResults().then((d) => setQuizResults(d.results || [])).catch(() => {}).finally(() => setQuizLoading(false));
  }, [user]);

  async function runAnalysis(force = false) {
    const isCurrent = analysisRequestRef.current.start();
    setLoading(true); setError("");
    try {
      const data = await api.analyzeResume(force);
      if (!isCurrent()) return;
      setAnalysis(data.analysis);
      setAnalyzedAt(data.analyzed_at);
      const freshUser = await refreshUser();
      if (!isCurrent()) return;
      resumeIdentityRef.current = resumeIdentity(freshUser);
    } catch (err) { if (isCurrent()) setError(err.message); } finally { if (isCurrent()) setLoading(false); }
  }

  async function handleResumeUpload(file) {
    if (!file) return;
    const allowed = ["application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/msword"];
    if (!allowed.includes(file.type)) { setResumeError("Only PDF and DOCX files are accepted"); return; }
    if (file.size > 5 * 1024 * 1024) { setResumeError("Resume must be under 5 MB"); return; }
    analysisRequestRef.current.invalidate();
    setResumeUploading(true); setResumeError("");
    setUploadedFile(null); setAnalysis(null); setAnalyzedAt(null);
    try {
      const fd = new FormData();
      fd.append("resume", file);
      await api.uploadResume(fd);
      analysisRequestRef.current.invalidate();
      const freshUser = await refreshUser();
      resumeIdentityRef.current = resumeIdentity(freshUser);
      setUploadedFile({ name: file.name, size: file.size });
    } catch (err) { setResumeError(err.message); } finally { setResumeUploading(false); }
  }

  async function handleResumeRemove() {
    if (!confirm("Remove your uploaded resume?")) return;
    analysisRequestRef.current.invalidate();
    setResumeUploading(true); setResumeError("");
    setUploadedFile(null); setAnalysis(null); setAnalyzedAt(null);
    try {
      await api.removeResume();
      analysisRequestRef.current.invalidate();
      const freshUser = await refreshUser();
      resumeIdentityRef.current = resumeIdentity(freshUser);
    } catch (err) { setResumeError(err.message); } finally { setResumeUploading(false); }
  }

  if (!user?.resume_url && !uploadedFile) {
    return (
      <div className="space-y-6 max-w-6xl">
        {/* Page Header */}
        <div className="animate-slide-up">
          <h1 className="page-title mb-2">Resume Analyzer</h1>
          <p className="page-subtitle">AI-powered analysis of your resume to identify skills, gaps, and improvement opportunities.</p>
        </div>

        <Card className="p-6 max-w-xl shadow-premium">
          <h3 className="text-label mb-3 flex items-center gap-1.5">
            <Upload size={15} />
            Upload Resume
          </h3>

          <input
            ref={fileInputRef}
            type="file"
            accept=".pdf,.docx,application/pdf,application/msword,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            className="hidden"
            onChange={(e) => { handleResumeUpload(e.target.files?.[0]); e.target.value = ""; }}
          />

          <div
            onClick={() => fileInputRef.current?.click()}
            onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(e) => { e.preventDefault(); setDragOver(false); handleResumeUpload(e.dataTransfer.files?.[0]); }}
            className={`cursor-pointer transition-all duration-200 rounded-2xl border-2 border-dashed p-8 text-center ${
              dragOver
                ? "border-brand-500 bg-brand-50 dark:bg-brand-900/20"
                : "border-stone-300 dark:border-stone-600 hover:border-brand-400 hover:bg-brand-50/50 dark:hover:bg-brand-900/10"
            }`}
          >
            {resumeUploading ? (
              <div className="flex items-center justify-center gap-2 text-sm font-medium text-stone-600 dark:text-stone-300">
                <Spinner size="sm" />
                Uploading...
              </div>
            ) : (
              <>
                <div className="w-10 h-10 mx-auto mb-2 rounded-xl bg-gradient-to-br from-brand-500 to-indigo-500 text-white flex items-center justify-center shadow-sm">
                  <Upload size={18} />
                </div>
                <p className="text-sm font-medium text-stone-700 dark:text-stone-200">Drag and drop or click to upload</p>
                <p className="text-xs text-stone-400 dark:text-stone-500 mt-1">PDF or DOCX, up to 5 MB</p>
              </>
            )}
          </div>

          {resumeError && <p className="text-xs text-rose-600 dark:text-rose-400 mt-2">{resumeError}</p>}
          <p className="text-xs text-stone-400 dark:text-stone-500 mt-3">Upload your resume to test your knowledge. Analysis, gap detection, and quiz buttons unlock after upload — quizzes are only available for skills detected in your resume.</p>
        </Card>
      </div>
    );
  }

  const resumeName = user.resume_url.split("/").filter(Boolean).pop() || "Resume";
  const displayName = uploadedFile?.name || resumeName;
  // Skills available for quizzes = ONLY the skills extracted from THIS user's
  // current resume analysis (no hardcoded/default/global skill lists).
  const detectedSkills = (() => {
    const raw = analysis?.resume_skills;
    if (!Array.isArray(raw)) return [];
    const cleaned = raw.filter((s) => typeof s === "string" && s.trim().length > 0).map((s) => s.trim());
    return [...new Set(cleaned)];
  })();
  const skillsDetected = detectedSkills.length;
  const quizzesTaken = quizResults.length;
  const lastAnalysis = analyzedAt ? new Date(analyzedAt).toLocaleDateString() : "Not analysed yet";

  return (
    <div className="space-y-6 max-w-6xl">
        {/* Page Header */}
        <div className="animate-slide-up">
          <h1 className="page-title mb-2">Resume Analyzer</h1>
          <p className="page-subtitle">AI-powered analysis of your resume to identify skills, gaps, and improvement opportunities.</p>
        </div>

        {/* Header */}
        <div className="flex items-start justify-between">
          <div>
          <p className="text-sm text-stone-500 dark:text-stone-400">
            {analysis
              ? `Analyzed ${analyzedAt ? new Date(analyzedAt).toLocaleDateString() : "recently"}. Skills and gaps are based on your resume content and current market trends.`
              : "Upload detected. Run an analysis to see your skill profile and market gaps."}
          </p>
          </div>
          <Button variant="secondary" size="sm" onClick={() => runAnalysis(true)} loading={loading}>
            {analysis ? "Re-analyze Resume" : "Analyze Resume"}
          </Button>
        </div>

        {error && (
          <div className="bg-rose-50 dark:bg-rose-900/20 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-4 py-3 rounded-xl">{error}</div>
        )}

        {loading && (
          <div className="space-y-4">
            <div className="flex items-center gap-2 text-sm text-stone-500 dark:text-stone-400">
              <Spinner size="sm" />
              {analysis ? "Re-analysing your resume with Gemini AI..." : "Analysing your resume with Gemini AI..."}
            </div>
            <SkeletonList count={4} />
          </div>
        )}

        <div className="grid gap-6 lg:grid-cols-[280px_1fr] items-start">
          {/* ── Left sidebar ─────────────────────────────────────────── */}
          <aside className="hidden lg:block space-y-6 lg:sticky lg:top-24 lg:self-start">
            {/* Upload Resume */}
            <Card className="p-5">
              <h3 className="text-label mb-3 flex items-center gap-1.5">
                <Upload size={15} />
                Upload Resume
              </h3>

              {/* Current resume file card */}
              <div className="flex items-center gap-3 p-3 rounded-xl border border-stone-200/80 dark:border-stone-700/60 bg-stone-50 dark:bg-stone-800/40">
                <div className="w-9 h-9 rounded-lg bg-gradient-to-br from-coral-500 to-coral-600 text-white flex items-center justify-center shrink-0 shadow-sm">
                  <FileText size={17} />
                </div>
                <div className="flex-1 min-w-0">
                  <p className="text-sm font-medium text-stone-800 dark:text-stone-200 truncate" title={displayName}>{displayName}</p>
                  <p className="text-xs text-stone-400 dark:text-stone-500">{uploadedFile ? formatBytes(uploadedFile.size) : "PDF / DOCX"}</p>
                </div>
              </div>

              <div className="flex gap-2 mt-3">
                <Button
                  variant="secondary"
                  size="sm"
                  className="flex-1"
                  loading={resumeUploading}
                  onClick={() => fileInputRef.current?.click()}
                >
                  <Upload size={14} />
                  Replace
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="text-rose-500 hover:bg-rose-50 dark:hover:bg-rose-900/20"
                  disabled={resumeUploading}
                  onClick={handleResumeRemove}
                >
                  Remove
                </Button>
              </div>

              {resumeError && <p className="text-xs text-rose-600 dark:text-rose-400 mt-2">{resumeError}</p>}

              <input
                ref={fileInputRef}
                type="file"
                accept=".pdf,.docx,application/pdf,application/msword,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                className="hidden"
                onChange={(e) => { handleResumeUpload(e.target.files?.[0]); e.target.value = ""; }}
              />
            </Card>

            {/* Quick stats */}
            <Card className="p-5">
              <h3 className="text-label mb-3">Snapshot</h3>
              <dl className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <dt className="text-sm text-stone-500 dark:text-stone-400">Skills detected</dt>
                  <dd className="text-sm font-semibold text-stone-900 dark:text-stone-100">{skillsDetected}</dd>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <dt className="text-sm text-stone-500 dark:text-stone-400">Quizzes taken</dt>
                  <dd className="text-sm font-semibold text-stone-900 dark:text-stone-100">{quizzesTaken}</dd>
                </div>
                <div className="pt-3 border-t border-stone-100 dark:border-stone-700">
                  <dt className="text-xs text-stone-500 dark:text-stone-400 mb-0.5">Last analysis</dt>
                  <dd className="text-sm font-semibold text-stone-900 dark:text-stone-100">{lastAnalysis}</dd>
                </div>
              </dl>
            </Card>

            {/* Quick navigation */}
            <Card className="p-5">
              <h3 className="text-label mb-3">On this page</h3>
              <nav className="space-y-1">
                {SECTION_LINKS.map((link) => (
                  <button
                    key={link.id}
                    onClick={() => scrollToSection(link.id)}
                    className="w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm font-medium text-stone-600 dark:text-stone-300 hover:text-brand-600 dark:hover:text-brand-400 hover:bg-brand-50 dark:hover:bg-brand-900/20 transition-colors duration-200"
                  >
                    <span className="text-stone-400 dark:text-stone-500">{link.icon}</span>
                    {link.label}
                  </button>
                ))}
              </nav>
            </Card>
          </aside>

          {/* ── Main content ─────────────────────────────────────────── */}
          <main className="min-w-0 space-y-8">
            {/* Mobile: collapsed sidebar → hamburger toggle + scrollable tab bar */}
            <Card className="lg:hidden p-3">
              <div className="flex items-center justify-between gap-2 mb-2">
                <button
                  onClick={() => setMobileMenuOpen((o) => !o)}
                  className="flex items-center gap-2 text-sm font-medium text-stone-700 dark:text-stone-200"
                >
                  <Menu size={16} />
                  Resume tools
                  {mobileMenuOpen ? (
                    <ChevronUp size={16} className="text-stone-400" />
                  ) : (
                    <ChevronDown size={16} className="text-stone-400" />
                  )}
                </button>
                <span className="text-xs text-stone-400 dark:text-stone-500 truncate max-w-[45%]" title={displayName}>
                  {displayName}
                </span>
              </div>

              {mobileMenuOpen && (
                <div className="grid sm:grid-cols-2 gap-3 mb-3">
                  <div className="p-3 rounded-xl bg-stone-50 dark:bg-stone-800/50">
                    <p className="text-xs text-stone-500 dark:text-stone-400 mb-1.5">Upload / Replace resume</p>
                    <p className="text-xs font-medium text-stone-600 dark:text-stone-300 truncate mb-1.5" title={displayName}>{displayName}</p>
                    <Button
                      variant="secondary"
                      size="sm"
                      className="w-full"
                      loading={resumeUploading}
                      onClick={() => fileInputRef.current?.click()}
                    >
                      <Upload size={14} />
                      Choose file
                    </Button>
                    {resumeError && <p className="text-xs text-rose-600 dark:text-rose-400 mt-1.5">{resumeError}</p>}
                  </div>
                  <div className="p-3 rounded-xl bg-stone-50 dark:bg-stone-800/50">
                    <dl className="space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <dt className="text-xs text-stone-500 dark:text-stone-400">Skills detected</dt>
                        <dd className="text-sm font-semibold text-stone-900 dark:text-stone-100">{skillsDetected}</dd>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <dt className="text-xs text-stone-500 dark:text-stone-400">Quizzes taken</dt>
                        <dd className="text-sm font-semibold text-stone-900 dark:text-stone-100">{quizzesTaken}</dd>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <dt className="text-xs text-stone-500 dark:text-stone-400">Last analysis</dt>
                        <dd className="text-sm font-semibold text-stone-900 dark:text-stone-100">{lastAnalysis}</dd>
                      </div>
                    </dl>
                  </div>
                </div>
              )}

              <nav className="flex gap-1.5 overflow-x-auto -mx-1 px-1 pb-1">
                {SECTION_LINKS.map((link) => (
                  <button
                    key={link.id}
                    onClick={() => scrollToSection(link.id)}
                    className="shrink-0 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-stone-100 dark:bg-stone-800 text-stone-600 dark:text-stone-300 hover:text-brand-600 dark:hover:text-brand-400 hover:bg-brand-50 dark:hover:bg-brand-900/30 transition-colors duration-200"
                  >
                    {link.icon}
                    {link.label}
                  </button>
                ))}
              </nav>
            </Card>

            {analysis && !loading && (
              <>
                {/* Summary */}
                {analysis.summary && (
                  <Card className="p-5 shadow-premium">
                    <SectionHeading icon={<FileText size={18} />} title="Summary" />
                    <p className="text-sm text-stone-700 dark:text-stone-300 leading-relaxed">{analysis.summary}</p>
                  </Card>
                )}

                {/* Skills Detected — badges and quiz buttons come only from
                    the skills extracted from this user's current resume */}
                <section id="skills-detected" className="scroll-mt-28">
                  <Card className="p-5 shadow-premium">
                    <SectionHeading
                      icon={<FileText size={18} />}
                      title="Skills Detected"
                      subtitle={skillsDetected > 0 ? `${skillsDetected} skills identified from your resume` : "No skills detected from this resume"}
                    />
                    {skillsDetected > 0 ? (
                      <>
                        <div className="flex flex-wrap gap-2">
                          {detectedSkills.map((skill) => (
                            <SkillBadge key={skill} name={skill} />
                          ))}
                        </div>
                        <div className="mt-5 pt-5 border-t border-stone-100 dark:border-stone-700">
                          <p className="text-label mb-3">Test Your Knowledge</p>
                          <div className="flex flex-wrap gap-2">
                            {detectedSkills.map((skill) => (
                              <Link
                                key={skill}
                                to={`/quiz/${encodeURIComponent(skill)}`}
                                className="inline-flex items-center gap-1.5 btn-primary !py-1.5 !px-3.5 !text-xs font-semibold shadow-sm"
                              >
                                <ClipboardList size={15} />
                                Take Quiz: {skill}
                              </Link>
                            ))}
                          </div>
                        </div>
                      </>
                    ) : (
                      <p className="text-sm text-stone-500 dark:text-stone-400">
                        No skills detected from this resume. Re-analyse your resume to extract skills and unlock quizzes.
                      </p>
                    )}
                  </Card>
                </section>

                {/* Skill Gaps */}
                {analysis.skill_gaps?.length > 0 && (
                  <section id="skill-gaps" className="scroll-mt-28">
                    <Card className="p-5 shadow-premium">
                      <SectionHeading
                        icon={<AlertTriangle size={18} />}
                        title="Skill Gaps"
                        subtitle="In-demand skills missing from your resume"
                      />
                      <div className="flex flex-wrap gap-2">
                        {analysis.skill_gaps.map((gap) => (
                          <span key={gap} className="inline-flex items-center gap-1.5 badge bg-amber-50 dark:bg-amber-900/30 text-amber-700 dark:text-amber-400 border border-amber-200 dark:border-amber-800">
                            <AlertTriangle size={15} />
                            {gap}
                          </span>
                        ))}
                      </div>
                    </Card>
                  </section>
                )}

                {/* Recommended Skills */}
                {analysis.recommended_skills_to_learn?.length > 0 && (
                  <section id="recommended-skills" className="scroll-mt-28">
                    <Card className="p-5 shadow-premium">
                      <SectionHeading
                        icon={<Zap size={18} />}
                        title="Recommended Skills"
                        subtitle="Prioritised by market relevance"
                      />
                      <div className="space-y-3">
                        {analysis.recommended_skills_to_learn.map((rec) => (
                          <div
                            key={rec.skill}
                            className="p-4 rounded-2xl border border-stone-100 dark:border-stone-700/60 bg-stone-50/50 dark:bg-stone-800/30 hover:border-brand-200 dark:hover:border-brand-800 hover:shadow-elevated transition-all duration-200"
                          >
                            <div className="flex items-center justify-between gap-3">
                              <div className="flex items-center gap-2.5 min-w-0">
                                <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-brand-500 to-indigo-500 text-white flex items-center justify-center shrink-0 shadow-sm">
                                  <Zap size={16} />
                                </div>
                                <SkillBadge name={rec.skill} />
                              </div>
                              <Link
                                to={`/discover?skill=${encodeURIComponent(rec.skill)}`}
                                className="shrink-0 inline-flex items-center gap-1.5 rounded-lg bg-gradient-to-r from-brand-600 via-brand-500 to-indigo-500 text-white text-xs font-semibold px-3 py-1.5 shadow-sm hover:shadow-md transition-all duration-200"
                              >
                                Find a Teacher
                                <ArrowRight size={13} />
                              </Link>
                            </div>
                            <p className="text-xs text-stone-500 dark:text-stone-400 mt-2.5 leading-relaxed">{rec.reason}</p>
                          </div>
                        ))}
                      </div>
                    </Card>
                  </section>
                )}

                {/* Resume Feedback */}
                {analysis.resume_feedback && (
                  <section id="resume-feedback" className="scroll-mt-28">
                    <Card className="p-5 shadow-premium">
                      <SectionHeading icon={<ClipboardList size={18} />} title="Resume Feedback" />

                      {analysis.resume_feedback.strengths?.length > 0 && (
                        <FeedbackSection tone="mint" icon={<Check size={13} />} title="Strengths" items={analysis.resume_feedback.strengths} />
                      )}
                      {analysis.resume_feedback.weaknesses?.length > 0 && (
                        <FeedbackSection tone="amber" icon={<TrendingDown size={13} />} title="Areas to Improve" items={analysis.resume_feedback.weaknesses} />
                      )}
                      {analysis.resume_feedback.formatting_suggestions?.length > 0 && (
                        <FeedbackSection tone="sky" icon={<List size={13} />} title="Formatting Suggestions" items={analysis.resume_feedback.formatting_suggestions} />
                      )}
                      {analysis.resume_feedback.missing_sections?.length > 0 && (
                        <FeedbackSection tone="coral" icon={<AlertTriangle size={13} />} title="Missing Sections" items={analysis.resume_feedback.missing_sections} />
                      )}
                      {analysis.resume_feedback.improvement_tips?.length > 0 && (
                        <FeedbackSection tone="amber" icon={<Lightbulb size={13} />} title="Improvement Tips" items={analysis.resume_feedback.improvement_tips} />
                      )}
                    </Card>
                  </section>
                )}
              </>
            )}

            {/* Quiz Results */}
            {!quizLoading && !loading && quizResults.length > 0 && (
              <section id="quiz-results" className="scroll-mt-28">
                <Card className="p-5">
                  <SectionHeading
                    icon={<List size={18} />}
                    title="Quiz Results"
                    subtitle={`${quizResults.length} quiz${quizResults.length === 1 ? "" : "zes"} taken`}
                  />
                  <div className="overflow-hidden rounded-xl border border-stone-100 dark:border-stone-700/60">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="text-left text-xs uppercase tracking-wide text-stone-400 dark:text-stone-500 bg-stone-50 dark:bg-stone-800/60">
                          <th className="px-4 py-2.5 font-medium">Skill</th>
                          <th className="px-4 py-2.5 font-medium">Score</th>
                          <th className="px-4 py-2.5 font-medium hidden sm:table-cell">Date</th>
                          <th className="px-4 py-2.5 font-medium text-right">Action</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-stone-100 dark:divide-stone-700/60">
                        {quizResults.map((r) => {
                          const pct = Math.round((r.score / r.total) * 100);
                          return (
                            <tr key={r.id} className="hover:bg-stone-50 dark:hover:bg-stone-800/40 transition-colors">
                              <td className="px-4 py-3 font-medium text-stone-800 dark:text-stone-200">{r.skill}</td>
                              <td className="px-4 py-3">
                                <span className={`inline-flex items-center gap-1 text-xs font-bold px-2.5 py-1 rounded-full ${
                                  pct >= 70
                                    ? "bg-mint-100 dark:bg-mint-900/40 text-mint-700 dark:text-mint-400"
                                    : pct >= 40
                                    ? "bg-amber-100 dark:bg-amber-900/40 text-amber-700 dark:text-amber-400"
                                    : "bg-rose-100 dark:bg-rose-900/40 text-rose-700 dark:text-rose-400"
                                }`}>
                                  {pct}% ({r.score}/{r.total})
                                </span>
                              </td>
                              <td className="px-4 py-3 text-xs text-stone-500 dark:text-stone-400 hidden sm:table-cell">
                                {new Date(r.created_at).toLocaleDateString()}
                              </td>
                              <td className="px-4 py-3 text-right">
                                <Link to={`/quiz/${encodeURIComponent(r.skill)}`} className="btn-secondary !py-1 !px-2.5 !text-xs">Retake</Link>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </Card>
              </section>
            )}
          </main>
        </div>
      </div>
  );
}
