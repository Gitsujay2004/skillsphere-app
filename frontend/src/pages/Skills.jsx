import { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api, resolveApiUrl } from "../lib/api.js";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card, { CardBody } from "../ui/Card.jsx";
import Button from "../ui/Button.jsx";
import Input from "../ui/Input.jsx";
import { FileInput } from "../ui/Input.jsx";
import Badge, { SkillBadge } from "../ui/Badge.jsx";
import EmptyState from "../ui/EmptyState.jsx";
import { FileText, GraduationCap, Star, BookOpen, CheckCircle2 } from "lucide-react";

const ALLOWED_VIDEO = ["video/mp4", "video/webm", "video/ogg", "video/quicktime"];
const ALLOWED_CERT = ["application/pdf", "image/png", "image/jpeg", "image/webp"];

const CANCEL_REASONS = ["Found a different teacher", "No longer interested", "Schedule conflict", "Other"];

const COMMON_SKILLS = [
  "Python", "JavaScript", "TypeScript", "Java", "C++", "C#", "Go", "Rust", "Ruby", "PHP", "Swift", "Kotlin",
  "SQL", "HTML/CSS", "React", "Angular", "Vue.js", "Node.js", "Django", "Flask", "Spring Boot",
  "Machine Learning", "Data Science", "Deep Learning", "NLP", "Gen AI", "Cloud", "AWS", "Azure", "GCP",
  "Docker", "Kubernetes", "DevOps", "CI/CD", "Git",
  "UI/UX Design", "Graphic Design", "Figma", "Photoshop", "Illustrator", "Web Design",
  "Digital Marketing", "SEO", "Social Media Marketing", "Content Writing", "Copywriting",
  "Project Management", "Data Analysis", "Excel", "Tableau", "Power BI",
  "Spanish", "French", "German", "Mandarin", "Japanese", "Korean", "Arabic", "Hindi",
  "Guitar", "Piano", "Drums", "Violin", "Singing", "Music Production",
  "Drawing", "Painting", "Photography", "Video Editing", "Animation", "3D Modeling",
  "Italian Cooking", "Baking", "Indian Cooking", "Chinese Cooking",
  "Yoga", "Meditation", "Weight Training", "Swimming", "Martial Arts",
  "Mathematics", "Physics", "Chemistry", "Biology", "Economics",
  "Public Speaking", "Leadership", "Communication", "Time Management", "Financial Planning",
];

function CertificateList({ certs, label }) {
  if (!certs || certs.length === 0) return null;
  return (
    <div className="mt-1">
      <p className="text-xs text-stone-400 dark:text-stone-500 mb-1">{label}:</p>
      <div className="flex flex-wrap gap-2">
        {certs.map((c, i) => (
          <a key={i} href={resolveApiUrl(c.url)} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs bg-brand-50 dark:bg-brand-900/30 text-brand-600 dark:text-brand-400 px-2 py-1 rounded-lg hover:bg-brand-100 dark:hover:bg-brand-900/50 transition">
            <FileText size={18} />
            {c.title || `Certificate ${i + 1}`}
          </a>
        ))}
      </div>
    </div>
  );
}

export default function Skills() {
  const { refreshUser } = useAuth();
  useSetTitle("My Skills");
  const [teachSkills, setTeachSkills] = useState([]);
  const [learnSkills, setLearnSkills] = useState([]);
  const [progress, setProgress] = useState([]);
  const [startedSkills, setStartedSkills] = useState([]);
  const [connections, setConnections] = useState([]);
  const [loading, setLoading] = useState(true);

  // Add skill form state
  const [tName, setTName] = useState("");
  const [tVideo, setTVideo] = useState(null);
  const [tCerts, setTCerts] = useState([]);
  const [tExpCerts, setTExpCerts] = useState([]);
  const [tError, setTError] = useState("");
  const [tSaving, setTSaving] = useState(false);

  // Add another skill form visibility
  const [showAddForm, setShowAddForm] = useState(true);

  const [lName, setLName] = useState("");
  const [lError, setLError] = useState("");
  const [lSaving, setLSaving] = useState(false);

  // Edit modal state
  const [editing, setEditing] = useState(null);
  const [editVideo, setEditVideo] = useState(null);
  const [editNewCerts, setEditNewCerts] = useState([]);
  const [editNewExpCerts, setEditNewExpCerts] = useState([]);
  const [editRemoveCerts, setEditRemoveCerts] = useState([]);
  const [editRemoveExpCerts, setEditRemoveExpCerts] = useState([]);
  const [editSaving, setEditSaving] = useState(false);
  const [editError, setEditError] = useState("");

  // Mark-as-acquired confirm state
  const [acquireTarget, setAcquireTarget] = useState(null);
  const [acquiring, setAcquiring] = useState(false);

  // Cancel-learning confirm state
  const [cancelTarget, setCancelTarget] = useState(null);
  const [cancelTeacher, setCancelTeacher] = useState("");
  const [cancelReason, setCancelReason] = useState("");
  const [cancelOtherReason, setCancelOtherReason] = useState("");
  const [cancelError, setCancelError] = useState("");
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => { loadSkills(); }, []);

  async function loadSkills() {
    try {
      const data = await api.getSkills();
      setTeachSkills(data.skills_teaching);
      setLearnSkills(data.skills_learning);
      setProgress(data.skill_progress || []);
      setStartedSkills(data.learning_started_skills || []);
      setConnections(data.learning_connections || []);
    } catch {} finally { setLoading(false); }
  }

  function resetAddForm() {
    setTName(""); setTVideo(null); setTCerts([]); setTExpCerts([]);
    document.getElementById("t-video-input").value = "";
    document.getElementById("t-certs-input").value = "";
    document.getElementById("t-exp-certs-input").value = "";
  }

  async function handleAddTeach(e) {
    e.preventDefault();
    setTError("");
    if (!tName.trim()) { setTError("Skill name is required"); return; }
    if (tVideo && !ALLOWED_VIDEO.includes(tVideo.type)) { setTError("Demo video must be MP4, WebM, or OGG"); return; }
    if (tVideo && tVideo.size > 50 * 1024 * 1024) { setTError("Demo video must be under 50 MB"); return; }
    for (const f of tCerts) {
      if (!ALLOWED_CERT.includes(f.type)) { setTError(`Certificate "${f.name}" must be PDF, PNG, JPG, or WebP`); return; }
      if (f.size > 10 * 1024 * 1024) { setTError(`Certificate "${f.name}" must be under 10 MB`); return; }
    }
    for (const f of tExpCerts) {
      if (!ALLOWED_CERT.includes(f.type)) { setTError(`Experience certificate "${f.name}" must be PDF, PNG, JPG, or WebP`); return; }
      if (f.size > 10 * 1024 * 1024) { setTError(`Experience certificate "${f.name}" must be under 10 MB`); return; }
    }
    setTSaving(true);
    try {
      const fd = new FormData();
      fd.append("skill_name", tName.trim());
      if (tVideo) fd.append("demo_video", tVideo);
      for (const f of tCerts) fd.append("certificates", f);
      for (const f of tExpCerts) fd.append("experience_certificates", f);
      const skill = await api.addTeachingSkill(fd);
      setTeachSkills((prev) => [...prev, skill]);
      resetAddForm();
      await refreshUser();
    } catch (err) { setTError(err.message); } finally { setTSaving(false); }
  }

  async function handleRemoveTeach(skillName) {
    try { await api.removeTeachingSkill(skillName); setTeachSkills((prev) => prev.filter((s) => s.skill_name !== skillName)); await refreshUser(); } catch (err) { alert(err.message); }
  }

  async function handleAddLearn(e) {
    e.preventDefault();
    setLError("");
    if (!lName.trim()) { setLError("Skill name is required"); return; }
    if (learnSkills.some((s) => s.toLowerCase() === lName.trim().toLowerCase())) { setLError("Already in your learning list"); return; }
    setLSaving(true);
    try { const data = await api.addLearningSkill(lName.trim()); setLearnSkills(data.skills_learning); setProgress(data.skill_progress || progress); setLName(""); await refreshUser(); } catch (err) { setLError(err.message); } finally { setLSaving(false); }
  }

  async function handleRemoveLearn(skillName) {
    if (!window.confirm(`Are you sure you want to remove "${skillName}" from your learning list?`)) return;
    try { const data = await api.removeLearningSkill(skillName); setLearnSkills(data.skills_learning); setProgress(data.skill_progress || progress); await refreshUser(); } catch (err) { alert(err.message); }
  }

  function openCancel(skillName, teacherName) {
    setCancelTarget(skillName);
    setCancelTeacher(teacherName || "");
    setCancelReason("");
    setCancelOtherReason("");
    setCancelError("");
  }

  async function handleCancel() {
    if (!cancelTarget) return;
    const reason = cancelReason === "Other" ? cancelOtherReason.trim() : cancelReason;
    if (!reason) return;
    setCancelling(true); setCancelError("");
    try {
      await api.cancelLearningSkill(cancelTarget, reason);
      setCancelTarget(null); setCancelReason(""); setCancelOtherReason("");
      await loadSkills();
      await refreshUser();
    } catch (err) { setCancelError(err.message); } finally { setCancelling(false); }
  }

  async function handleAcquire() {
    if (!acquireTarget) return;
    setAcquiring(true);
    try {
      const data = await api.acquireLearningSkill(acquireTarget);
      setLearnSkills(data.skills_learning);
      setProgress(data.skill_progress || progress);
      setAcquireTarget(null);
      await refreshUser();
    } catch (err) { alert(err.message); } finally { setAcquiring(false); }
  }

  function getProgressFor(name) {
    return progress.find((p) => p.skill_name.toLowerCase() === name.toLowerCase());
  }

  const acquiredSkills = progress.filter((p) => p.status === "completed");

  function openEdit(skill) {
    setEditing(skill);
    setEditVideo(null);
    setEditNewCerts([]);
    setEditNewExpCerts([]);
    setEditRemoveCerts([]);
    setEditRemoveExpCerts([]);
    setEditError("");
  }

  function toggleRemoveCert(idx) {
    setEditRemoveCerts((prev) => prev.includes(idx) ? prev.filter((i) => i !== idx) : [...prev, idx]);
  }

  function toggleRemoveExpCert(idx) {
    setEditRemoveExpCerts((prev) => prev.includes(idx) ? prev.filter((i) => i !== idx) : [...prev, idx]);
  }

  async function handleSaveEdit(e) {
    e.preventDefault();
    if (!editing) return;
    setEditError("");
    if (editVideo && !ALLOWED_VIDEO.includes(editVideo.type)) { setEditError("Demo video must be MP4, WebM, or OGG"); return; }
    if (editVideo && editVideo.size > 50 * 1024 * 1024) { setEditError("Demo video must be under 50 MB"); return; }
    for (const f of editNewCerts) {
      if (!ALLOWED_CERT.includes(f.type)) { setEditError(`Certificate "${f.name}" must be PDF, PNG, JPG, or WebP`); return; }
      if (f.size > 10 * 1024 * 1024) { setEditError(`Certificate "${f.name}" must be under 10 MB`); return; }
    }
    for (const f of editNewExpCerts) {
      if (!ALLOWED_CERT.includes(f.type)) { setEditError(`Experience certificate "${f.name}" must be PDF, PNG, JPG, or WebP`); return; }
      if (f.size > 10 * 1024 * 1024) { setEditError(`Experience certificate "${f.name}" must be under 10 MB`); return; }
    }
    setEditSaving(true);
    try {
      const fd = new FormData();
      if (editVideo) fd.append("demo_video", editVideo);
      for (const f of editNewCerts) fd.append("certificates", f);
      for (const f of editNewExpCerts) fd.append("experience_certificates", f);
      fd.append("remove_certificates", editRemoveCerts.join(","));
      fd.append("remove_experience_certificates", editRemoveExpCerts.join(","));
      const updated = await api.updateTeachingSkill(editing.skill_name, fd);
      setTeachSkills((prev) => prev.map((s) => s.skill_name === editing.skill_name ? updated : s));
      setEditing(null); await refreshUser();
    } catch (err) { setEditError(err.message); } finally { setEditSaving(false); }
  }

  if (loading) return (
    <div className="space-y-8">
      <div className="space-y-2">
        <div className="h-8 w-32 skeleton" />
        <div className="h-4 w-64 skeleton" />
      </div>
      <div className="space-y-4">
        <div className="flex items-center gap-2.5 mb-4">
          <div className="w-8 h-8 skeleton rounded-lg" />
          <div className="h-5 w-32 skeleton" />
        </div>
        {[0,1].map((i) => (
          <div key={i} className="rounded-3xl bg-white dark:bg-stone-900 p-4 shadow-premium relative overflow-hidden">
            <div className="absolute top-0 left-0 w-1 h-full skeleton" />
            <div className="pl-2 space-y-3">
              <div className="flex items-start justify-between">
                <div className="h-6 w-24 skeleton rounded-full" />
                <div className="flex gap-2">
                  <div className="h-7 w-12 skeleton rounded-lg" />
                  <div className="h-7 w-14 skeleton rounded-lg" />
                </div>
              </div>
              <div className="space-y-1.5">
                <div className="h-3 w-48 skeleton" />
                <div className="h-3 w-32 skeleton" />
              </div>
            </div>
          </div>
        ))}
      </div>
      <div className="space-y-4">
        <div className="flex items-center gap-2.5 mb-4">
          <div className="w-8 h-8 skeleton rounded-lg" />
          <div className="h-5 w-40 skeleton" />
        </div>
        <div className="flex flex-wrap gap-2">
          {[0,1,2,3].map((i) => (
            <div key={i} className="h-8 w-24 skeleton rounded-full" />
          ))}
        </div>
      </div>
    </div>
  );

  return (
    <div className="space-y-8">
      {/* Page Header */}
      <div className="animate-slide-up">
        <h1 className="page-title mb-2">My Skills</h1>
        <p className="page-subtitle">Manage the skills you teach and the ones you want to learn.</p>
      </div>

      {/* Teaching */}
      <section className="animate-slide-up">
        <h2 className="section-title flex items-center gap-2.5 mb-4">
          <span className="w-8 h-8 rounded-lg bg-coral-100 dark:bg-coral-900/30 flex items-center justify-center">
            <GraduationCap size={18} className="text-coral-500 dark:text-coral-400" />
          </span>
          Skills I Can Teach
        </h2>

        {teachSkills.length > 0 && (
          <div className="space-y-4 mb-6">
            {teachSkills.map((s) => (
              <Card key={s.skill_name} className="p-4 relative overflow-hidden shadow-premium hover:shadow-premium-hover transition-all duration-300">
                <div className="absolute top-0 left-0 w-1 h-full bg-gradient-to-b from-coral-400 to-coral-500" />
                <div className="pl-2">
                  <div className="flex flex-wrap items-start justify-between mb-2">
                    <SkillBadge name={s.skill_name} />
                    <div className="flex gap-2">
                      <Button variant="ghost" size="sm" onClick={() => openEdit(s)}>Edit</Button>
                      <Button variant="ghost" size="sm" onClick={() => handleRemoveTeach(s.skill_name)} className="!text-rose-500 hover:!bg-rose-50">Remove</Button>
                    </div>
                  </div>
                  <div className="text-xs text-stone-500 dark:text-stone-400 space-y-1">
                    <p>Demo: {s.demo_video_url ? <a href={resolveApiUrl(s.demo_video_url)} target="_blank" rel="noreferrer" className="text-brand-600 dark:text-brand-400 hover:underline">View video</a> : <span className="text-stone-400 dark:text-stone-500">Not uploaded (optional)</span>}</p>
                    <CertificateList certs={s.certificates} label="Certificates" />
                    <CertificateList certs={s.experience_certificates} label="Experience Certificates" />
                    {(!s.certificates || s.certificates.length === 0) && <p>Certificates: <span className="text-stone-400 dark:text-stone-500">None</span></p>}
                    {(!s.experience_certificates || s.experience_certificates.length === 0) && <p>Experience Certs: <span className="text-stone-400 dark:text-stone-500">None</span></p>}
                    <p>Rating: {s.rating_avg != null ? <span className="text-amber-600 dark:text-amber-400 font-medium flex items-center gap-1"><Star size={14} className="text-amber-400 fill-amber-400" /> {s.rating_avg}/5</span> : "No ratings"}</p>
                    <p>Sessions taught: {s.sessions_taught}</p>
                  </div>
                </div>
              </Card>
            ))}
          </div>
        )}

        {teachSkills.length === 0 && !showAddForm && (
          <Card className="p-6 mb-4">
            <EmptyState
              icon={<Star size={40} className="text-stone-300 dark:text-stone-600" />}
              title="No teaching skills yet"
              description="Add one below to start sharing your knowledge."
            />
          </Card>
        )}

        {showAddForm && (
          <Card className="p-5 shadow-premium">
            <h3 className="card-title mb-3">Add a teaching skill</h3>
            {tError && <div className="bg-rose-50 dark:bg-rose-900/30 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-3 py-2 rounded-xl mb-3">{tError}</div>}
            <form onSubmit={handleAddTeach} className="space-y-3">
              <div>
                <label className="block text-sm font-medium text-stone-700 dark:text-stone-300 mb-1.5">Skill name</label>
                <input
                  type="text"
                  value={tName}
                  onChange={(e) => setTName(e.target.value)}
                  placeholder="e.g. Guitar, Python, Cooking"
                  list="teach-skills-list"
                  className="input-base"
                />
                <datalist id="teach-skills-list">
                  {COMMON_SKILLS.map((s) => <option key={s} value={s} />)}
                </datalist>
                <p className="text-xs text-stone-400 dark:text-stone-500 mt-1">Select from common skills or type your own</p>
              </div>
              <FileInput id="t-video-input" label="Demo Video (Optional)" accept="video/*" hint="Recommended for better AI matching. MP4, WebM, or OGG. Max 50 MB." onChange={(e) => setTVideo(e.target.files?.[0] || null)} />
              <FileInput id="t-certs-input" label="Certificates (optional)" accept=".pdf,image/*" hint="PDF, PNG, JPG, or WebP. Max 10 MB each. Select multiple files." multiple onChange={(e) => setTCerts(Array.from(e.target.files || []))} />
              <FileInput id="t-exp-certs-input" label="Experience Certificates (optional)" accept=".pdf,image/*" hint="Proof of work experience. Select multiple files." multiple onChange={(e) => setTExpCerts(Array.from(e.target.files || []))} />
              <div className="flex gap-3">
                <Button type="submit" variant="coral" loading={tSaving}>{tSaving ? "Uploading..." : "Add Skill"}</Button>
                {teachSkills.length > 0 && <Button type="button" variant="ghost" onClick={() => setShowAddForm(false)}>Cancel</Button>}
              </div>
            </form>
          </Card>
        )}

        {!showAddForm && (
          <Button variant="coral" onClick={() => { setShowAddForm(true); resetAddForm(); }}>
            + Add another skill
          </Button>
        )}
      </section>

      {/* Learning */}
      <section className="animate-slide-up">
        <h2 className="section-title flex items-center gap-2.5 mb-4">
          <span className="w-8 h-8 rounded-lg bg-mint-100 dark:bg-mint-900/30 flex items-center justify-center">
            <BookOpen size={18} className="text-mint-500 dark:text-mint-400" />
          </span>
          Skills I Want to Learn
        </h2>

        {learnSkills.length > 0 && (
          <div className="space-y-4 mb-6">
            {learnSkills.map((name) => {
              const p = getProgressFor(name);
              const started = startedSkills.includes(name);
              const conn = connections.find((c) => c.skill === name);
              const sessions = p?.sessions_completed_for_this_skill || 0;
              return (
                <Card key={name} className="p-4 relative overflow-hidden shadow-premium">
                  <div className="absolute top-0 left-0 w-1 h-full bg-gradient-to-b from-mint-400 to-mint-500" />
                  <div className="pl-2">
                    <div className="flex flex-wrap items-start justify-between mb-2 gap-3">
                      <SkillBadge name={name} />
                      <div className="flex gap-2 shrink-0">
                        {started && (
                          <Button variant="success" size="sm" onClick={() => setAcquireTarget(name)}>Mark as acquired</Button>
                        )}
                        {started && conn ? (
                          <Button variant="ghost" size="sm" onClick={() => openCancel(name, conn.teacher_name)} className="!text-rose-500 hover:!bg-rose-50">Cancel</Button>
                        ) : (
                          <Button variant="ghost" size="sm" onClick={() => handleRemoveLearn(name)} className="!text-rose-500 hover:!bg-rose-50">Remove</Button>
                        )}
                      </div>
                    </div>
                    {started ? (
                      <div className="text-xs text-stone-500 dark:text-stone-400 space-y-1.5">
                        <div className="flex items-center gap-1.5">
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-mint-100 dark:bg-mint-900/30 text-mint-700 dark:text-mint-400 font-medium">
                            <GraduationCap size={12} />
                            {sessions} session{sessions !== 1 ? "s" : ""} completed
                          </span>
                        </div>
                        <p className="text-[11px] text-stone-400 dark:text-stone-500">
                          Mark as acquired whenever you feel ready — there's no fixed target.
                        </p>
                      </div>
                    ) : (
                      <div className="text-xs text-stone-500 dark:text-stone-400">
                        <p className="mb-1">Not started yet — find a teacher</p>
                        <Link
                          to={`/discover?q=${encodeURIComponent(name)}`}
                          className="inline-flex items-center font-medium text-brand-600 dark:text-brand-400 hover:underline"
                        >
                          Find a teacher
                        </Link>
                      </div>
                    )}
                  </div>
                </Card>
              );
            })}
          </div>
        )}

        {learnSkills.length === 0 && <p className="text-sm text-stone-400 dark:text-stone-500 mb-4">No learning skills yet.</p>}

        <div className="flex gap-3">
          <div className="flex-1">
            <input
              type="text"
              value={lName}
              onChange={(e) => setLName(e.target.value)}
              placeholder="Add a skill you want to learn..."
              list="learn-skills-list"
              className="input-base"
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); handleAddLearn(e); } }}
            />
            <datalist id="learn-skills-list">
              {COMMON_SKILLS.filter((s) => !learnSkills.some((l) => l.toLowerCase() === s.toLowerCase())).map((s) => <option key={s} value={s} />)}
            </datalist>
          </div>
          <Button variant="success" onClick={handleAddLearn} loading={lSaving}>{lSaving ? "Adding..." : "Add"}</Button>
        </div>
        {lError && <p className="text-sm text-rose-600 dark:text-rose-400 mt-2">{lError}</p>}
      </section>

      {/* Acquired */}
      {acquiredSkills.length > 0 && (
        <section className="animate-slide-up">
          <h2 className="section-title flex items-center gap-2.5 mb-4">
            <span className="w-8 h-8 rounded-lg bg-emerald-100 dark:bg-emerald-900/30 flex items-center justify-center">
              <CheckCircle2 size={18} className="text-emerald-500 dark:text-emerald-400" />
            </span>
            Skills I've Acquired
          </h2>
          <div className="flex flex-wrap gap-2">
            {acquiredSkills.map((p) => (
              <span key={p.skill_name} className="inline-flex items-center gap-1.5 bg-emerald-50 dark:bg-emerald-900/30 text-emerald-700 dark:text-emerald-400 text-sm font-medium px-3 py-1.5 rounded-full">
                <CheckCircle2 size={14} />
                {p.skill_name}
                {p.completed_at && (
                  <span className="text-[10px] text-emerald-500/70 font-normal">
                    {new Date(p.completed_at).toLocaleDateString()}
                  </span>
                )}
              </span>
            ))}
          </div>
        </section>
      )}

      {/* Edit Modal */}
      {editing && (
        <div className="fixed inset-0 bg-black/40 backdrop-blur-sm flex items-center justify-center z-50 px-4">
          <div className="bg-white dark:bg-stone-800 rounded-3xl shadow-card-active w-full max-w-lg p-6 space-y-4 animate-scale-in max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between">
              <h3 className="section-title">Edit: {editing.skill_name}</h3>
              <button onClick={() => setEditing(null)} className="text-stone-400 dark:text-stone-500 hover:text-stone-600 dark:hover:text-stone-300 text-xl transition-colors">&times;</button>
            </div>
            {editError && <div className="bg-rose-50 dark:bg-rose-900/30 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-3 py-2 rounded-xl">{editError}</div>}

            {/* Demo video */}
            <div>
              <FileInput label="Replace demo video (Optional)" accept="video/*" hint="Recommended for better AI matching. MP4, WebM, or OGG. Max 50 MB." onChange={(e) => setEditVideo(e.target.files?.[0] || null)} />
              {editing.demo_video_url && !editVideo && <p className="text-xs text-stone-400 dark:text-stone-500 mt-1">Current: <a href={resolveApiUrl(editing.demo_video_url)} target="_blank" rel="noreferrer" className="text-brand-600 dark:text-brand-400 hover:underline">View video</a></p>}
            </div>

            {/* Existing certificates */}
            {editing.certificates?.length > 0 && (
              <div>
                <label className="block text-sm font-medium text-stone-700 dark:text-stone-300 mb-1.5">Existing Certificates</label>
                <div className="space-y-1.5">
                  {editing.certificates.map((c, i) => (
                    <div key={i} className="flex items-center gap-2 text-xs">
                      <label className="inline-flex items-center gap-1.5 cursor-pointer">
                        <input type="checkbox" checked={editRemoveCerts.includes(i)} onChange={() => toggleRemoveCert(i)} className="rounded border-stone-300 dark:border-stone-600 dark:bg-stone-700" />
                        <a href={resolveApiUrl(c.url)} target="_blank" rel="noreferrer" className="text-brand-600 dark:text-brand-400 hover:underline">{c.title || `Certificate ${i + 1}`}</a>
                      </label>
                    </div>
                  ))}
                </div>
                {editRemoveCerts.length > 0 && <p className="text-xs text-rose-500 mt-1">{editRemoveCerts.length} selected for removal</p>}
              </div>
            )}

            {/* Add new certificates */}
            <FileInput label="Add more certificates" accept=".pdf,image/*" hint="Select multiple files" multiple onChange={(e) => setEditNewCerts(Array.from(e.target.files || []))} />

            {/* Existing experience certificates */}
            {editing.experience_certificates?.length > 0 && (
              <div>
                <label className="block text-sm font-medium text-stone-700 dark:text-stone-300 mb-1.5">Existing Experience Certificates</label>
                <div className="space-y-1.5">
                  {editing.experience_certificates.map((c, i) => (
                    <div key={i} className="flex items-center gap-2 text-xs">
                      <label className="inline-flex items-center gap-1.5 cursor-pointer">
                        <input type="checkbox" checked={editRemoveExpCerts.includes(i)} onChange={() => toggleRemoveExpCert(i)} className="rounded border-stone-300 dark:border-stone-600 dark:bg-stone-700" />
                        <a href={resolveApiUrl(c.url)} target="_blank" rel="noreferrer" className="text-brand-600 dark:text-brand-400 hover:underline">{c.title || `Experience Cert ${i + 1}`}</a>
                      </label>
                    </div>
                  ))}
                </div>
                {editRemoveExpCerts.length > 0 && <p className="text-xs text-rose-500 mt-1">{editRemoveExpCerts.length} selected for removal</p>}
              </div>
            )}

            {/* Add new experience certificates */}
            <FileInput label="Add experience certificates" accept=".pdf,image/*" hint="Proof of work experience. Select multiple files." multiple onChange={(e) => setEditNewExpCerts(Array.from(e.target.files || []))} />

            <div className="flex gap-3 pt-2">
              <Button variant="secondary" className="flex-1" onClick={() => setEditing(null)}>Cancel</Button>
              <Button variant="primary" className="flex-1" onClick={handleSaveEdit} loading={editSaving}>{editSaving ? "Saving..." : "Save Changes"}</Button>
            </div>
          </div>
        </div>
      )}

      {/* Mark-as-acquired confirm modal */}
      {acquireTarget && (
        <div className="fixed inset-0 bg-black/40 backdrop-blur-sm flex items-center justify-center z-50 px-4">
          <div className="bg-white dark:bg-stone-800 rounded-3xl shadow-card-active w-full max-w-sm p-6 space-y-4 animate-scale-in">
            <h3 className="section-title">Mark as acquired?</h3>
            <p className="text-sm text-stone-500 dark:text-stone-400">
              Have you fully learned <span className="font-medium text-stone-700 dark:text-stone-200">{acquireTarget}</span>? It will move out of your learning list and be added to your acquired skills.
            </p>
            <div className="flex gap-3 pt-1">
              <Button variant="secondary" className="flex-1" onClick={() => setAcquireTarget(null)}>Cancel</Button>
              <Button variant="success" className="flex-1" onClick={handleAcquire} loading={acquiring}>{acquiring ? "Saving..." : "Confirm"}</Button>
            </div>
          </div>
        </div>
      )}

      {/* Cancel-learning confirm modal */}
      {cancelTarget && (
        <div className="fixed inset-0 bg-black/40 backdrop-blur-sm flex items-center justify-center z-50 px-4">
          <div className="bg-white dark:bg-stone-800 rounded-3xl shadow-card-active w-full max-w-md p-6 space-y-4 animate-scale-in">
            <h3 className="section-title">Cancel learning?</h3>
            <p className="text-sm text-stone-500 dark:text-stone-400">
              Cancel learning <span className="font-medium text-stone-700 dark:text-stone-200">{cancelTarget}</span>
              {cancelTeacher ? <> with <span className="font-medium text-stone-700 dark:text-stone-200">{cancelTeacher}</span></> : null}? This ends your active connection and removes the skill from your learning list. You can re-add it later to start fresh.
            </p>

            <div>
              <label className="block text-sm font-medium text-stone-700 dark:text-stone-300 mb-1.5">
                Reason <span className="text-rose-500">*</span>
              </label>
              <select
                value={cancelReason}
                onChange={(e) => setCancelReason(e.target.value)}
                className="input-base"
              >
                <option value="">Select a reason (required)</option>
                {CANCEL_REASONS.map((r) => <option key={r} value={r}>{r}</option>)}
              </select>
            </div>

            {cancelReason === "Other" && (
              <div>
                <label className="block text-sm font-medium text-stone-700 dark:text-stone-300 mb-1.5">Please specify</label>
                <input
                  type="text"
                  value={cancelOtherReason}
                  onChange={(e) => setCancelOtherReason(e.target.value)}
                  placeholder="Tell the teacher why you're cancelling..."
                  className="input-base"
                />
              </div>
            )}

            {cancelError && <p className="text-sm text-rose-600 dark:text-rose-400">{cancelError}</p>}

            <div className="flex gap-3 pt-1">
              <Button variant="secondary" className="flex-1" onClick={() => setCancelTarget(null)}>Keep learning</Button>
              <Button
                variant="ghost"
                className="flex-1 !text-rose-500 hover:!bg-rose-50"
                disabled={!((cancelReason === "Other" ? cancelOtherReason.trim() : cancelReason))}
                onClick={handleCancel}
                loading={cancelling}
              >
                {cancelling ? "Cancelling..." : "Cancel Connection"}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
