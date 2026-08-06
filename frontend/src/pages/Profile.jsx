import { useState, useEffect, useRef } from "react";
import { useParams, Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card from "../ui/Card.jsx";
import Avatar from "../ui/Avatar.jsx";
import Badge, { SkillBadge, StatusBadge } from "../ui/Badge.jsx";
import Button from "../ui/Button.jsx";
import Input, { Textarea, Select, FileInput } from "../ui/Input.jsx";
import Spinner, { SkeletonProfile } from "../ui/Spinner.jsx";
import { FileText, Camera, GraduationCap, X, Star, User } from "lucide-react";

const EXPERIENCE_LEVELS = ["Beginner", "Intermediate", "Expert"];

function StarRating({ rating, size = "text-xs" }) {
  return (
    <div className="flex items-center gap-0.5">
      {[1, 2, 3, 4, 5].map((star) => (
        star <= Math.round(rating) ? <Star size={14} className="text-amber-400 fill-amber-400" /> : <Star size={14} className="text-stone-300 dark:text-stone-600" />
      ))}
    </div>
  );
}

function CertificateLinks({ certs, label }) {
  if (!certs || certs.length === 0) return null;
  return (
    <div className="mt-1">
      <p className="text-xs text-stone-400 dark:text-stone-500 mb-1">{label}:</p>
      <div className="flex flex-wrap gap-2">
        {certs.map((c, i) => (
          <a key={i} href={c.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs bg-brand-50 dark:bg-brand-900/30 text-brand-600 dark:text-brand-400 px-2 py-1 rounded-lg hover:bg-brand-100 dark:hover:bg-brand-900/50 transition">
            <FileText size={20} />
            {c.title || `Certificate ${i + 1}`}
          </a>
        ))}
      </div>
    </div>
  );
}

const emptyEducation = () => ({ degree: "", institution: "", field_of_study: "", year_of_completion: null });

export default function Profile() {
  const { id } = useParams();
  const { user: me, refreshUser } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const learnParam = searchParams.get("learn") || "";
  const [profile, setProfile] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [requestSkill, setRequestSkill] = useState("");
  const [requesting, setRequesting] = useState(false);
  const [requestMsg, setRequestMsg] = useState("");
  const [cancelConfirm, setCancelConfirm] = useState(false);
  const [cancelling, setCancelling] = useState(false);

  const [editing, setEditing] = useState(false);
  const [editForm, setEditForm] = useState({});
  const [editSaving, setEditSaving] = useState(false);
  const [editError, setEditError] = useState("");
  const [editPhoto, setEditPhoto] = useState(null);
  const [editPhotoPreview, setEditPhotoPreview] = useState(null);
  const [dragOver, setDragOver] = useState(false);
  const fileInputRef = useRef(null);

  const [resumeFile, setResumeFile] = useState(null);
  const [resumeUploading, setResumeUploading] = useState(false);
  const [resumeError, setResumeError] = useState("");

  useEffect(() => {
    setLoading(true);
    api.getUserProfile(id)
      .then((data) => {
        setProfile(data);
        const canTeach = data.skills_they_can_teach || [];
        if (canTeach.length === 0) { setRequestSkill(""); return; }
        let preferred = null;
        if (learnParam.trim()) {
          const want = learnParam.trim().toLowerCase();
          preferred = canTeach.find((s) => s.toLowerCase() === want) || null;
        }
        if (!preferred && me?.skills_learning?.length) {
          const wants = me.skills_learning.map((s) => s.toLowerCase());
          preferred = canTeach.find((s) => wants.includes(s.toLowerCase())) || null;
        }
        setRequestSkill(preferred || canTeach[0]);
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [id, learnParam]);

  const isOwnProfile = me?.id === profile?.id;
  useSetTitle(profile?.name || "Profile");

  function startEditing() {
    const firstName = isOwnProfile ? (me.first_name || "") : (profile.name || "").split(" ")[0] || "";
    const lastName = isOwnProfile ? (me.last_name || "") : (profile.name || "").split(" ").slice(1).join(" ") || "";
    setEditForm({
      first_name: firstName,
      last_name: lastName,
      bio: profile.bio || "",
      location: profile.location || "",
      experience_level: profile.experience_level || "Beginner",
      interests: (profile.interests || []).join(", "),
      education_details: (profile.education_details || []).map((e) => ({ ...e })),
    });
    setEditPhoto(null);
    setEditPhotoPreview(null);
    setEditError("");
    setEditing(true);
  }

  function handlePhotoFile(file) {
    if (!file) return;
    if (!file.type.startsWith("image/")) { setEditError("Please select an image file (JPG, PNG, or WebP)"); return; }
    if (file.size > 5 * 1024 * 1024) { setEditError("Photo must be under 5 MB"); return; }
    setEditPhoto(file);
    const reader = new FileReader();
    reader.onload = () => setEditPhotoPreview(reader.result);
    reader.readAsDataURL(file);
    setEditError("");
  }

  function handlePhotoSelect(e) {
    handlePhotoFile(e.target.files?.[0]);
  }

  function handlePhotoDrop(e) {
    e.preventDefault();
    setDragOver(false);
    handlePhotoFile(e.dataTransfer.files?.[0]);
  }

  function handlePhotoDragOver(e) {
    e.preventDefault();
    setDragOver(true);
  }

  function handlePhotoDragLeave() {
    setDragOver(false);
  }

  async function handleResumeUpload(file) {
    if (!file) return;
    const allowed = ["application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/msword"];
    if (!allowed.includes(file.type)) { setResumeError("Only PDF and DOCX files are accepted"); return; }
    if (file.size > 5 * 1024 * 1024) { setResumeError("Resume must be under 5 MB"); return; }
    setResumeUploading(true); setResumeError("");
    try {
      const fd = new FormData();
      fd.append("resume", file);
      await api.uploadResume(fd);
      const freshUser = await refreshUser();
      setProfile((prev) => ({ ...prev, resume_url: freshUser.resume_url }));
      setResumeFile(null);
    } catch (err) { setResumeError(err.message); } finally { setResumeUploading(false); }
  }

  async function handleResumeRemove() {
    if (!confirm("Remove your uploaded resume?")) return;
    setResumeUploading(true); setResumeError("");
    try {
      await api.removeResume();
      const freshUser = await refreshUser();
      setProfile((prev) => ({ ...prev, resume_url: null, resume_analysis: null }));
    } catch (err) { setResumeError(err.message); } finally { setResumeUploading(false); }
  }

  function updateEducationField(idx, field, value) {
    setEditForm((prev) => {
      const eds = [...(prev.education_details || [])];
      eds[idx] = { ...eds[idx], [field]: value };
      return { ...prev, education_details: eds };
    });
  }

  function addEducationEntry() {
    setEditForm((prev) => ({
      ...prev,
      education_details: [...(prev.education_details || []), emptyEducation()],
    }));
  }

  function removeEducationEntry(idx) {
    setEditForm((prev) => ({
      ...prev,
      education_details: (prev.education_details || []).filter((_, i) => i !== idx),
    }));
  }

  async function handleSaveProfile(e) {
    e.preventDefault(); setEditError("");
    if (!editForm.first_name?.trim()) { setEditError("First name is required"); return; }
    if (!editForm.last_name?.trim()) { setEditError("Last name is required"); return; }
    if (!editForm.bio?.trim()) { setEditError("Bio is required"); return; }
    if (!editForm.location?.trim()) { setEditError("Location is required"); return; }
    setEditSaving(true);
    try {
      const body = {
        first_name: editForm.first_name.trim(),
        last_name: editForm.last_name.trim(),
        bio: editForm.bio.trim(),
        location: editForm.location.trim(),
        experience_level: editForm.experience_level,
        interests: editForm.interests.split(",").map((s) => s.trim()).filter(Boolean),
        education_details: (editForm.education_details || []).filter(
          (en) => en.degree || en.institution || en.field_of_study || en.year_of_completion
        ),
      };
      if (editPhoto) {
        const reader = new FileReader();
        const base64 = await new Promise((resolve, reject) => {
          reader.onload = () => resolve(reader.result);
          reader.onerror = reject;
          reader.readAsDataURL(editPhoto);
        });
        body.profile_photo = base64;
      }
      await api.updateProfile(body);
      const freshUser = await refreshUser();
      setProfile((prev) => ({
        ...prev,
        ...body,
        name: `${body.first_name} ${body.last_name}`.trim(),
        profile_photo: body.profile_photo || prev.profile_photo,
      }));
      setEditing(false);
    } catch (err) { setEditError(err.message); } finally { setEditSaving(false); }
  }

  async function handleSendRequest() {
    if (!requestSkill) return;
    setRequesting(true); setRequestMsg("");
    try {
      const data = await api.sendRequest(id, requestSkill);
      setProfile((p) => ({ ...p, request_status: "pending", request_id: data.id }));
      setRequestMsg("Request sent!");
    }
    catch (err) { setRequestMsg(err.message); } finally { setRequesting(false); }
  }

  async function handleCancelRequest() {
    let requestId = profile.request_id;
    if (!requestId) {
      try {
        const fresh = await api.getUserProfile(id);
        requestId = fresh.request_id || null;
      } catch {}
      if (!requestId) { setRequestMsg("No pending request found to cancel."); return; }
    }
    setCancelling(true); setRequestMsg("");
    try {
      await api.cancelRequest(requestId);
      setProfile((p) => ({ ...p, request_status: null, request_id: null }));
      setRequestMsg("Request cancelled");
      setCancelConfirm(false);
    } catch (err) { setRequestMsg(err.message); } finally { setCancelling(false); }
  }

  async function handleStartChat() {
    if (!profile.session_id) return;
    try { const data = await api.createChat(profile.session_id); navigate(`/chat/${data.id}`); } catch (err) { alert(err.message); }
  }

  if (loading) return <SkeletonProfile />;
  if (error) return <div className="py-10 text-center"><p className="text-rose-600 text-sm">{error}</p><Link to="/discover" className="text-brand-600 text-sm hover:underline mt-2 inline-block">Back to Discover</Link></div>;
  if (!profile) return null;

  const canRequest = !isOwnProfile && profile.skills_they_can_teach?.length > 0;
  const educationList = editing ? (editForm.education_details || []) : (profile.education_details || []);
  const photoSrc = editPhotoPreview || profile.profile_photo || null;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-start gap-5">
        <div className="relative">
          {editing ? (
            <div
              onDrop={handlePhotoDrop}
              onDragOver={handlePhotoDragOver}
              onDragLeave={handlePhotoDragLeave}
              onClick={() => fileInputRef.current?.click()}
              className={`w-20 h-20 rounded-full flex items-center justify-center ring-4 cursor-pointer transition-all overflow-hidden ${
                dragOver ? "ring-brand-400 ring-offset-2 bg-brand-50 dark:bg-brand-900/30" : "ring-brand-50 bg-brand-100 dark:bg-brand-900/20"
              }`}
            >
              {editPhotoPreview ? (
                <img src={editPhotoPreview} alt="Preview" className="w-full h-full object-cover" />
              ) : profile.profile_photo ? (
                <img src={profile.profile_photo} alt={profile.name} className="w-full h-full object-cover" />
              ) : (
                <User size={48} className="text-stone-300 dark:text-stone-600" />
              )}
              <input ref={fileInputRef} type="file" accept="image/jpeg,image/png,image/webp" onChange={handlePhotoSelect} className="hidden" />
            </div>
          ) : (
            <Avatar src={profile.profile_photo} name={profile.name} size="xl" className="ring-4 ring-brand-50 dark:ring-brand-900/30" />
          )}
          {editing && (
            <div className="absolute -bottom-1 -right-1 flex flex-col items-center">
              <label className="bg-brand-500 text-white rounded-full w-8 h-8 flex items-center justify-center cursor-pointer hover:bg-brand-600 transition shadow-md">
                <Camera size={20} />
                <input type="file" accept="image/jpeg,image/png,image/webp" onChange={handlePhotoSelect} className="hidden" />
              </label>
            </div>
          )}
        </div>
        <div className="flex-1">
          {editing ? (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <Input value={editForm.first_name} onChange={(e) => setEditForm((f) => ({ ...f, first_name: e.target.value }))} placeholder="First name" label="First Name" />
                <Input value={editForm.last_name} onChange={(e) => setEditForm((f) => ({ ...f, last_name: e.target.value }))} placeholder="Last name" label="Last Name" />
              </div>
              <Input value={editForm.location} onChange={(e) => setEditForm((f) => ({ ...f, location: e.target.value }))} placeholder="Location" label="Location" />
              <Select value={editForm.experience_level} onChange={(e) => setEditForm((f) => ({ ...f, experience_level: e.target.value }))} label="Experience Level">
                {EXPERIENCE_LEVELS.map((l) => <option key={l} value={l}>{l}</option>)}
              </Select>
            </div>
          ) : (
            <>
              <h1 className="font-display text-2xl font-bold text-stone-900 dark:text-stone-100">{profile.name}</h1>
              <p className="text-stone-500 dark:text-stone-400 text-sm">{profile.location}</p>
              <div className="flex items-center gap-2 mt-2">
                <StatusBadge status={profile.experience_level} />
              </div>
            </>
          )}
        </div>
        {isOwnProfile && !editing && <Button variant="secondary" size="sm" onClick={startEditing}>Edit profile</Button>}
        {isOwnProfile && editing && (
          <div className="flex items-center gap-2">
            <Button variant="ghost" size="sm" onClick={() => setEditing(false)}>Cancel</Button>
            <Button variant="primary" size="sm" onClick={handleSaveProfile} loading={editSaving}>{editSaving ? "Saving..." : "Save"}</Button>
          </div>
        )}
      </div>

      {editing && editError && <div className="bg-rose-50 dark:bg-rose-900/20 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-3 py-2 rounded-xl">{editError}</div>}

      {/* Bio */}
      {(profile.bio || editing) && (
        <section>
          <h2 className="text-label mb-2">About</h2>
          {editing ? <Textarea value={editForm.bio} onChange={(e) => setEditForm((f) => ({ ...f, bio: e.target.value }))} rows={3} placeholder="Tell others about yourself..." /> : <p className="text-stone-600 dark:text-stone-300 text-sm leading-relaxed">{profile.bio}</p>}
        </section>
      )}

      {/* Education */}
      <section>
        <h2 className="text-label mb-2">Education</h2>
        {editing ? (
          <div className="space-y-3">
            {educationList.length === 0 && <p className="text-sm text-stone-400">No education details added yet.</p>}
            {educationList.map((ed, idx) => (
              <Card key={idx} className="p-4 space-y-2">
                <div className="flex items-start justify-between">
                  <p className="text-xs font-medium text-stone-500 dark:text-stone-400">Education {idx + 1}</p>
                  <button onClick={() => removeEducationEntry(idx)} className="text-rose-400 hover:text-rose-600 text-xs transition">&times; Remove</button>
                </div>
                <Input value={ed.degree || ""} onChange={(e) => updateEducationField(idx, "degree", e.target.value)} placeholder="Degree / Qualification (e.g. B.Sc, MCA, Diploma)" label="Degree" />
                <Input value={ed.institution || ""} onChange={(e) => updateEducationField(idx, "institution", e.target.value)} placeholder="Institution name (e.g. MIT, IIT Delhi)" label="Institution" />
                <Input value={ed.field_of_study || ""} onChange={(e) => updateEducationField(idx, "field_of_study", e.target.value)} placeholder="Field of study (e.g. Computer Science)" label="Field of Study" />
                <Input type="number" value={ed.year_of_completion || ""} onChange={(e) => updateEducationField(idx, "year_of_completion", e.target.value ? parseInt(e.target.value) : null)} placeholder="Year of completion (e.g. 2023)" label="Year of Completion" min="1950" max="2099" />
              </Card>
            ))}
            <Button variant="secondary" size="sm" onClick={addEducationEntry}>+ Add education</Button>
          </div>
        ) : (
          educationList.length > 0 ? (
            <div className="space-y-2">
              {educationList.map((ed, idx) => (
                <Card key={idx} className="p-3">
                  <div className="flex items-start gap-3">
                    <div className="w-8 h-8 rounded-lg bg-brand-50 dark:bg-brand-900/30 flex items-center justify-center text-brand-500 shrink-0 mt-0.5">
                      <GraduationCap size={20} />
                    </div>
                    <div>
                      {ed.degree && <p className="text-sm font-medium text-stone-900 dark:text-stone-100">{ed.degree}</p>}
                      {ed.field_of_study && <p className="text-xs text-stone-600 dark:text-stone-400">{ed.field_of_study}</p>}
                      {ed.institution && <p className="text-xs text-stone-500 dark:text-stone-500">{ed.institution}</p>}
                      {ed.year_of_completion && <p className="text-xs text-stone-400 dark:text-stone-500">Completed {ed.year_of_completion}</p>}
                    </div>
                  </div>
                </Card>
              ))}
            </div>
          ) : <p className="text-sm text-stone-400 dark:text-stone-500">No education details provided.</p>
        )}
      </section>

      {/* Interests */}
      {(profile.interests?.length > 0 || editing) && (
        <section>
          <h2 className="text-label mb-2">Interests</h2>
          {editing ? <Input value={editForm.interests} onChange={(e) => setEditForm((f) => ({ ...f, interests: e.target.value }))} placeholder="Comma-separated interests" /> : (
            <div className="flex flex-wrap gap-2">{profile.interests.map((i) => <span key={i} className="text-sm bg-stone-100 dark:bg-stone-800 text-stone-600 dark:text-stone-300 px-3 py-1 rounded-full">{i}</span>)}</div>
          )}
        </section>
      )}

      {editing && (
        <Card className="p-4 bg-brand-50 dark:bg-brand-900/20 border-brand-200 dark:border-brand-800">
          <p className="text-sm text-brand-800 dark:text-brand-300 mb-2">Manage your teaching and learning skills separately.</p>
          <Link to="/skills" className="text-sm text-brand-600 dark:text-brand-400 font-semibold hover:underline">Go to Skills page &rarr;</Link>
        </Card>
      )}

      {/* Resume */}
      {editing ? (
        <section>
          <h2 className="text-label mb-2">Resume</h2>
          {profile.resume_url ? (
            <Card className="p-4 space-y-3">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-xl bg-brand-50 dark:bg-brand-900/30 flex items-center justify-center text-brand-500 shrink-0">
                  <FileText size={20} />
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium text-stone-900 dark:text-stone-100 truncate">Current Resume</p>
                  <a href={profile.resume_url} target="_blank" rel="noreferrer" className="text-xs text-brand-600 dark:text-brand-400 hover:underline">View uploaded file</a>
                </div>
              </div>
              <div className="flex gap-2">
                <label className="btn-secondary !py-1.5 !px-3 !text-xs cursor-pointer">
                  {resumeUploading ? "Uploading..." : "Replace Resume"}
                  <input type="file" accept=".pdf,.docx,.doc,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/msword" className="hidden" disabled={resumeUploading} onChange={(e) => { const f = e.target.files?.[0]; if (f) handleResumeUpload(f); }} />
                </label>
                <Button variant="danger" size="sm" onClick={handleResumeRemove} loading={resumeUploading}>Remove Resume</Button>
              </div>
              {resumeError && <p className="text-xs text-rose-600 dark:text-rose-400">{resumeError}</p>}
            </Card>
          ) : (
            <Card className="p-4">
              <p className="text-sm text-stone-500 dark:text-stone-400 mb-3">No resume uploaded yet. Upload a PDF or DOCX to unlock skill analysis and quizzes.</p>
              <label className="btn-secondary !py-1.5 !px-3 !text-xs cursor-pointer inline-flex">
                {resumeUploading ? "Uploading..." : "Upload Resume"}
                <input type="file" accept=".pdf,.docx,.doc,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/msword" className="hidden" disabled={resumeUploading} onChange={(e) => { const f = e.target.files?.[0]; if (f) handleResumeUpload(f); }} />
              </label>
              {resumeError && <p className="text-xs text-rose-600 dark:text-rose-400 mt-2">{resumeError}</p>}
            </Card>
          )}
        </section>
      ) : profile.resume_url ? (
        <section>
          <h2 className="text-label mb-2">Resume</h2>
          <Card className="p-4">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-xl bg-brand-50 dark:bg-brand-900/30 flex items-center justify-center text-brand-500 shrink-0">
                <FileText size={20} />
              </div>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-stone-900 dark:text-stone-100">Resume uploaded</p>
                <a href={profile.resume_url} target="_blank" rel="noreferrer" className="text-xs text-brand-600 dark:text-brand-400 hover:underline">View file</a>
              </div>
              {isOwnProfile && <Link to="/resume-analyser" className="btn-primary !py-1.5 !px-3 !text-xs">Analyze Resume</Link>}
            </div>
          </Card>
        </section>
      ) : null}

      {/* They can teach you */}
      {canRequest && (
        <Card className="p-5 bg-gradient-to-br from-mint-50 to-mint-100/50 dark:from-mint-900/20 dark:to-mint-900/10 border-mint-200 dark:border-mint-800">
          <h3 className="text-sm font-semibold text-mint-800 dark:text-mint-300 mb-2">They can teach you:</h3>
          <div className="flex flex-wrap gap-2 mb-3">
            {profile.skills_they_can_teach.map((s) => <SkillBadge key={s} name={s} />)}
          </div>
          {profile.request_status === "pending" ? (
            cancelConfirm ? (
              <div className="flex items-center gap-2">
                <span className="text-sm text-stone-500 dark:text-stone-400">Cancel this request?</span>
                <Button variant="danger" size="sm" onClick={handleCancelRequest} loading={cancelling}>{cancelling ? "Cancelling..." : "Yes, cancel"}</Button>
                <Button variant="ghost" size="sm" onClick={() => setCancelConfirm(false)}>No</Button>
              </div>
            ) : (
              <div className="flex items-center gap-3">
                <p className="text-sm text-amber-700 dark:text-amber-400 font-medium">Request pending</p>
                <button
                  onClick={() => setCancelConfirm(true)}
                  className="inline-flex items-center gap-1 px-2.5 py-1 text-xs font-medium rounded-lg border border-stone-200 dark:border-stone-700 text-stone-500 dark:text-stone-400 hover:border-rose-300 hover:text-rose-600 dark:hover:border-rose-700 dark:hover:text-rose-400 transition-colors"
                >
                  <X size={18} />
                  Cancel
                </button>
              </div>
            )
          ) : profile.request_status === "accepted" ? (
            <div className="flex items-center gap-3">
              <p className="text-sm text-mint-700 dark:text-mint-400 font-medium">Connected!</p>
              <Button variant="success" size="sm" onClick={handleStartChat}>Start Chat</Button>
            </div>
          ) : (
            <div className="flex gap-2 items-center">
              <Select value={requestSkill} onChange={(e) => setRequestSkill(e.target.value)} className="!bg-white dark:!bg-stone-800">
                {profile.skills_they_can_teach.map((s) => <option key={s} value={s}>{s}</option>)}
              </Select>
              <Button variant="primary" size="sm" onClick={handleSendRequest} loading={requesting}>{requesting ? "Sending..." : "Send Request"}</Button>
            </div>
          )}
          {requestMsg && <p className={`text-xs mt-2 ${requestMsg.includes("sent") ? "text-mint-600" : "text-rose-600"}`}>{requestMsg}</p>}
        </Card>
      )}

      {/* Skills Teaching */}
      <section>
        <h2 className="text-label mb-3">Skills Taught</h2>
        {profile.skills_teaching.length === 0 ? <p className="text-sm text-stone-400 dark:text-stone-500">No teaching skills listed.</p> : (
          <div className="space-y-4">
            {profile.skills_teaching.map((s) => {
              const skillReviews = (profile.reviews || []).filter((r) => r.skill === s.skill_name);
              return (
                <Card key={s.skill_name} className="p-4 relative overflow-hidden">
                  <div className="absolute top-0 left-0 w-1 h-full bg-gradient-to-b from-brand-400 to-brand-500" />
                  <div className="pl-2">
                    <div className="flex items-start justify-between mb-2">
                      <SkillBadge name={s.skill_name} />
                      <div className="flex items-center gap-2 text-xs text-stone-500 dark:text-stone-400">
                        {s.rating_avg != null && <span className="text-amber-600 font-medium"><Star size={14} className="text-amber-400 fill-amber-400" /> {s.rating_avg.toFixed(1)}/5</span>}
                        <span>{s.sessions_taught} session{s.sessions_taught !== 1 ? "s" : ""}</span>
                      </div>
                    </div>
                    {s.rating_avg != null && (
                      <div className="flex items-center gap-2 mb-2">
                        <StarRating rating={s.rating_avg} />
                        <span className="text-xs text-stone-400 dark:text-stone-500">({skillReviews.length} review{skillReviews.length !== 1 ? "s" : ""})</span>
                      </div>
                    )}
                    {s.demo_video_url && (
                      <div className="mb-2"><p className="text-xs text-stone-400 dark:text-stone-500 mb-1">Demo Video</p><video src={s.demo_video_url} controls className="w-full max-h-64 rounded-xl bg-black" /></div>
                    )}
                    <CertificateLinks certs={s.certificates} label="Certificates" />
                    <CertificateLinks certs={s.experience_certificates} label="Experience Certificates" />
                  </div>
                </Card>
              );
            })}
          </div>
        )}
      </section>

      {/* Skills Learning */}
      {profile.skills_learning.length > 0 && (
        <section>
          <h2 className="text-label mb-3">Skills to Learn</h2>
          <div className="flex flex-wrap gap-2">{profile.skills_learning.map((s) => <SkillBadge key={s} name={s} />)}</div>
        </section>
      )}

      {/* Availability */}
      {profile.availability?.length > 0 && (
        <section>
          <h2 className="text-label mb-3">Availability</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {profile.availability.map((a, i) => (
              <Card key={i} className="px-3 py-2">
                <span className="text-sm font-medium text-stone-900 dark:text-stone-100">{a.day}</span>
                <span className="text-stone-500 dark:text-stone-400 text-sm ml-2">{a.start_time} - {a.end_time}</span>
              </Card>
            ))}
          </div>
        </section>
      )}

      {/* Reviews */}
      {profile.reviews?.length > 0 && (
        <section>
          <h2 className="text-label mb-3">Reviews ({profile.reviews.length})</h2>
          <div className="space-y-3">
            {profile.reviews.map((r, i) => (
              <Card key={i} className="p-4">
                <div className="flex items-center gap-2 mb-1">
                  <Avatar src={r.from_user_photo} name={r.from_user_name} size="xs" />
                  <span className="text-sm font-medium text-stone-900 dark:text-stone-100">{r.from_user_name}</span>
                  <Badge>{r.skill}</Badge>
                  <div className="ml-auto flex items-center gap-1">
                    <StarRating rating={r.rating} />
                    <span className="text-xs text-stone-400 ml-1">{r.rating}/5</span>
                  </div>
                </div>
                {r.feedback_text && <p className="text-sm text-stone-600 dark:text-stone-300 mt-1 ml-8">{r.feedback_text}</p>}
                <p className="text-[10px] text-stone-400 mt-1 ml-8">{new Date(r.created_at).toLocaleDateString()}</p>
              </Card>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
