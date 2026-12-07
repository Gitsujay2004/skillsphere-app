import { useState, useEffect, useRef, useId, Fragment } from "react";
import { useParams, Link, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api, resolveApiUrl } from "../lib/api.js";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card from "../ui/Card.jsx";
import Avatar from "../ui/Avatar.jsx";
import { SkillBadge, StatusBadge } from "../ui/Badge.jsx";
import Button from "../ui/Button.jsx";
import Input, { Textarea, Select } from "../ui/Input.jsx";
import { SkeletonProfile } from "../ui/Spinner.jsx";
import EmptyState from "../ui/EmptyState.jsx";
import {
  FileText,
  Camera,
  GraduationCap,
  X,
  Star,
  User,
  MapPin,
  BookOpen,
  Calendar,
  Sparkles,
  Heart,
  Plus,
  Award,
  CalendarDays,
  CalendarPlus,
  MessageSquare,
  Pencil,
  Video,
  Globe,
} from "lucide-react";

function GitHubIcon({ className = "" }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden="true">
      <path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57C20.565 21.795 24 17.31 24 12 24 5.37 18.63 0 12 0z" />
    </svg>
  );
}

function LinkedInIcon({ className = "" }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden="true">
      <path d="M20.447 20.452h-3.554v-5.569c0-1.328-.027-3.037-1.852-3.037-1.853 0-2.136 1.445-2.136 2.939v5.667H9.351V9h3.414v1.561h.046c.477-.9 1.637-1.85 3.37-1.85 3.601 0 4.267 2.37 4.267 5.455v6.286zM5.337 7.433c-1.144 0-2.063-.926-2.063-2.065 0-1.138.92-2.063 2.063-2.063 1.14 0 2.064.925 2.064 2.063 0 1.139-.925 2.065-2.064 2.065zm1.782 13.019H3.555V9h3.564v11.452zM22.225 0H1.771C.792 0 0 .774 0 1.729v20.542C0 23.227.792 24 1.771 24h20.451C23.2 24 24 23.227 24 22.271V1.729C24 .774 23.2 0 22.225 0z" />
    </svg>
  );
}

const EXPERIENCE_LEVELS = ["Beginner", "Intermediate", "Expert"];

function cleanLocation(loc) {
  const v = (loc || "").trim();
  return v && !["undefined", "null"].includes(v.toLowerCase()) ? v : "";
}

function StarRating({ rating, size = "text-xs" }) {
  return (
    <div className="flex items-center gap-0.5">
      {[1, 2, 3, 4, 5].map((star) => (
        star <= Math.round(rating) ? <Star size={14} className="text-amber-400 fill-amber-400 drop-shadow-[0_0_3px_rgba(245,158,11,0.5)]" /> : <Star size={14} className="text-stone-300 dark:text-stone-600" />
      ))}
    </div>
  );
}

function SectionHeader({ icon, title, count, chipClass }) {
  return (
    <div className="flex items-center mb-4">
      <h2 className="section-title flex items-center gap-2.5">
        <span className={`w-8 h-8 rounded-lg flex items-center justify-center shadow-sm ${chipClass}`}>{icon}</span>
        {title}
      </h2>
      {typeof count === "number" && count > 0 && (
        <span className="ml-3 text-xs font-semibold px-2 py-0.5 rounded-full bg-stone-100 dark:bg-stone-800 text-stone-500 dark:text-stone-400">{count}</span>
      )}
      <span className="flex-1 h-px ml-3 bg-gradient-to-r from-stone-200 via-stone-200/50 to-transparent dark:from-stone-700/60 dark:via-stone-700/30" aria-hidden="true" />
    </div>
  );
}

function StatCard({ icon, bg, label, value, caption }) {
  return (
    <div className="bg-white dark:bg-stone-800 rounded-3xl p-4 sm:p-5 shadow-premium border border-stone-100 dark:border-stone-700/50 hover:shadow-premium-hover hover:-translate-y-0.5 transition-all duration-200">
      <div className="flex items-center gap-3 sm:gap-4">
        <div className={`w-10 h-10 sm:w-12 sm:h-12 rounded-xl ${bg} flex items-center justify-center flex-shrink-0`}>{icon}</div>
        <div className="min-w-0">
          <p className="text-xs font-medium text-stone-400 dark:text-stone-500 uppercase tracking-wider truncate">{label}</p>
          <p className="text-2xl sm:text-3xl font-display font-bold text-stone-900 dark:text-stone-100 mt-0.5 leading-tight">{value}</p>
          {caption && <p className="text-xs text-stone-400 dark:text-stone-500 truncate">{caption}</p>}
        </div>
      </div>
    </div>
  );
}

function CertificateLinks({ certs, label }) {
  if (!certs || certs.length === 0) return null;
  return (
    <div>
      <p className="text-xs font-medium text-stone-400 dark:text-stone-500 mb-1.5">{label}:</p>
      <div className="flex flex-wrap gap-2">
        {certs.map((c, i) => (
          <a key={i} href={resolveApiUrl(c.url)} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-xs bg-brand-50 dark:bg-brand-900/30 text-brand-600 dark:text-brand-400 px-2.5 py-1 rounded-lg hover:bg-brand-100 dark:hover:bg-brand-900/50 transition">
            <FileText size={14} />
            {c.title || `Certificate ${i + 1}`}
          </a>
        ))}
      </div>
    </div>
  );
}

function SkillCard({ skill, reviews }) {
  const skillReviews = (reviews || []).filter((r) => r.skill === skill.skill_name);
  const reviewCount = skill.review_count != null ? skill.review_count : skillReviews.length;
  const certCount = (skill.certificates?.length || 0) + (skill.experience_certificates?.length || 0);
  return (
    <Card className="overflow-hidden flex flex-col border border-stone-100 dark:border-stone-700/50 hover:border-brand-200/70 dark:hover:border-brand-800/60">
      <div className="h-1 bg-gradient-to-r from-brand-500 via-violet-400 to-coral-400" />
      {skill.demo_video_url ? (
        <div className="bg-black">
          <video src={resolveApiUrl(skill.demo_video_url)} controls preload="metadata" className="w-full aspect-video max-h-[440px] object-cover bg-black" />
        </div>
      ) : (
        <div className="aspect-video bg-stone-100 dark:bg-stone-800 flex items-center justify-center">
          <Video size={28} className="text-stone-300 dark:text-stone-600" />
        </div>
      )}
      <div className="p-5 sm:p-6 flex-1 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <SkillBadge name={skill.skill_name} className="!text-base !px-4 !py-1.5" />
          <div className="flex items-center gap-2.5 text-xs text-stone-500 dark:text-stone-400">
            {skill.rating_avg != null && (
              <span className="inline-flex items-center gap-1 text-amber-600 dark:text-amber-400 font-medium">
                <Star size={14} className="text-amber-400 fill-amber-400 drop-shadow-[0_0_4px_rgba(245,158,11,0.55)] animate-pulse-soft" />
                {skill.rating_avg.toFixed(1)}/5
              </span>
            )}
            <span className="inline-flex items-center gap-1">
              <Calendar size={14} className="text-stone-400 dark:text-stone-500" />
              {skill.sessions_taught} session{skill.sessions_taught !== 1 ? "s" : ""}
            </span>
          </div>
        </div>
        {skill.rating_avg != null && (
          <div className="flex items-center gap-2">
            <StarRating rating={skill.rating_avg} />
            <span className="text-xs text-stone-400 dark:text-stone-500">({reviewCount} review{reviewCount !== 1 ? "s" : ""})</span>
          </div>
        )}
        {certCount > 0 && (
          <div className="inline-flex items-center gap-1.5 rounded-lg bg-amber-50 dark:bg-amber-900/20 px-2.5 py-1 text-xs font-medium text-amber-700 dark:text-amber-400">
            <Award size={14} />
            {certCount} certificate{certCount !== 1 ? "s" : ""}
          </div>
        )}
        <CertificateLinks certs={skill.certificates} label="Certificates" />
        <CertificateLinks certs={skill.experience_certificates} label="Experience Certificates" />
      </div>
    </Card>
  );
}

const emptyEducation = () => ({ degree: "", institution: "", field_of_study: "", year_of_completion: null });

const WEEK_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const WEEK_ABBR = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const AVAILABILITY_PREVIEW_TIMES = ["08:00", "10:00", "12:00", "14:00", "16:00", "18:00"];

function AvailabilityGrid({ availability }) {
  const rows = Array.from(new Set(availability.map((a) => a.start_time))).sort();
  const isAvailable = (day, time) =>
    availability.some((a) => a.day?.toLowerCase() === day.toLowerCase() && a.start_time <= time && time < a.end_time);
  return (
    <Card className="p-4 sm:p-5 border-l-4 border-l-emerald-200 dark:border-l-emerald-800">
      <div className="overflow-x-auto -mx-1 px-1">
        <div className="min-w-[340px]">
          <div className="grid grid-cols-[46px_repeat(7,minmax(0,1fr))] gap-1.5">
            <span aria-hidden="true" />
            {WEEK_ABBR.map((d) => (
              <span key={d} className="pb-1 text-center text-[10px] font-semibold uppercase tracking-wider text-stone-400 dark:text-stone-500">{d}</span>
            ))}
            {rows.map((time) => (
              <Fragment key={time}>
                <span className="flex items-center justify-end pr-1 text-[10px] font-medium tabular-nums text-stone-400 dark:text-stone-500">{time}</span>
                {WEEK_DAYS.map((day, i) => {
                  const available = isAvailable(day, time);
                  return (
                    <div
                      key={day + time}
                      title={`${WEEK_ABBR[i]} ${time} — ${available ? "Available" : "Unavailable"}`}
                      className={`h-7 rounded-md transition-colors ${available ? "bg-emerald-500 shadow-sm shadow-emerald-500/30" : "bg-stone-100 dark:bg-stone-800"}`}
                    />
                  );
                })}
              </Fragment>
            ))}
          </div>
        </div>
      </div>
      <div className="mt-3 flex items-center justify-center gap-4 text-[11px] text-stone-400 dark:text-stone-500">
        <span className="inline-flex items-center gap-1.5"><span className="h-3 w-3 rounded bg-emerald-500" /> Available</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-3 w-3 rounded border border-stone-200 bg-stone-100 dark:border-stone-700 dark:bg-stone-800" /> Unavailable</span>
      </div>
      <p className="mt-1 text-center text-[11px] text-stone-400 dark:text-stone-500">Weekly schedule &mdash; shown in your local timezone</p>
    </Card>
  );
}

function AvailabilityEmptyGrid({ action }) {
  return (
    <div className="relative">
      <div className="select-none opacity-70" aria-hidden="true">
        <div className="overflow-x-auto -mx-1 px-1">
          <div className="min-w-[340px]">
            <div className="grid grid-cols-[46px_repeat(7,minmax(0,1fr))] gap-1.5">
              <span />
              {WEEK_ABBR.map((d) => (
                <span key={d} className="pb-1 text-center text-[10px] font-semibold uppercase tracking-wider text-stone-300 dark:text-stone-600">{d}</span>
              ))}
              {AVAILABILITY_PREVIEW_TIMES.map((time) => (
                <Fragment key={time}>
                  <span className="flex items-center justify-end pr-1 text-[10px] font-medium tabular-nums text-stone-300 dark:text-stone-600">{time}</span>
                  {WEEK_ABBR.map((d) => (
                    <div key={d + time} className="h-7 rounded-md bg-stone-100 dark:bg-stone-800" />
                  ))}
                </Fragment>
              ))}
            </div>
          </div>
        </div>
      </div>
      <div className="absolute inset-0 flex items-center justify-center p-3">
        <div className="rounded-2xl border border-white/60 bg-white/80 px-4 py-3 text-center shadow-sm backdrop-blur-sm dark:border-stone-700/60 dark:bg-stone-900/80">
          <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-full bg-emerald-100 text-emerald-500 dark:bg-emerald-900/40 dark:text-emerald-400">
            <CalendarDays size={22} />
          </div>
          <p className="mt-2 font-display text-sm font-bold text-stone-800 dark:text-stone-100">No availability set yet</p>
          <p className="mt-0.5 text-xs text-stone-500 dark:text-stone-400">Your weekly schedule will show here.</p>
          {action && <div className="mt-3 flex justify-center">{action}</div>}
        </div>
      </div>
    </div>
  );
}

function GhostChip({ label }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-dashed border-stone-300 px-3 py-1.5 text-xs font-medium text-stone-300 dark:border-stone-600 dark:text-stone-600">
      <Plus size={12} />
      {label}
    </span>
  );
}

function EmptyStateCard({ icon, tint = "bg-brand-100 dark:bg-brand-900/30", title, hint, action, children }) {
  return (
    <Card className="border border-dashed border-stone-200 bg-gradient-to-b from-stone-50/70 to-white p-6 text-center hover:!translate-y-0 dark:border-stone-700/60 dark:from-stone-800/30 dark:to-stone-900 sm:p-7">
      <div className={`mx-auto flex h-14 w-14 items-center justify-center rounded-full shadow-sm ${tint}`}>{icon}</div>
      {title && <h3 className="mt-4 font-display text-base font-bold text-stone-800 dark:text-stone-100">{title}</h3>}
      {hint && <p className="mx-auto mt-1 max-w-xs text-sm leading-relaxed text-stone-500 dark:text-stone-400">{hint}</p>}
      {children}
      {action && <div className="mt-5 flex flex-wrap justify-center gap-2">{action}</div>}
    </Card>
  );
}

export default function Profile() {
  const { id } = useParams();
  const { user: me, refreshUser } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const learnParam = searchParams.get("learn") || "";
  const dotPatternId = `profile-hero-dots-${useId().replace(/:/g, "")}`;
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

  const [learningProgress, setLearningProgress] = useState([]);
  const [startedSkills, setStartedSkills] = useState([]);

  const [addingInterests, setAddingInterests] = useState(false);
  const [interestDraft, setInterestDraft] = useState("");
  const [interestSaving, setInterestSaving] = useState(false);
  const [interestError, setInterestError] = useState("");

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
        if (me?.id === id) {
          api.getSkills()
            .then((sd) => {
              setLearningProgress(sd.skill_progress || []);
              setStartedSkills(sd.learning_started_skills || []);
            })
            .catch(() => {});
        } else {
          setLearningProgress([]);
          setStartedSkills([]);
        }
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
      location: cleanLocation(profile.location),
      experience_level: profile.experience_level || "Beginner",
      interests: (profile.interests || []).join(", "),
      education_details: (profile.education_details || []).map((e) => ({ ...e })),
      github_url: profile.github_url || "",
      linkedin_url: profile.linkedin_url || "",
      portfolio_url: profile.portfolio_url || "",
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
      setProfile((prev) => ({
        ...prev,
        resume_url: freshUser.resume_url,
        resume_id: freshUser.resume_id,
        resume_filename: freshUser.resume_filename,
        resume_content_hash: freshUser.resume_content_hash,
        resume_analysis: freshUser.resume_analysis ?? null,
        resume_analysis_updated_at: freshUser.resume_analysis_updated_at ?? null,
      }));
      setResumeFile(null);
    } catch (err) { setResumeError(err.message); } finally { setResumeUploading(false); }
  }

  async function handleResumeRemove() {
    if (!confirm("Remove your uploaded resume?")) return;
    setResumeUploading(true); setResumeError("");
    try {
      await api.removeResume();
      const freshUser = await refreshUser();
      setProfile((prev) => ({
        ...prev,
        resume_url: null,
        resume_id: null,
        resume_filename: null,
        resume_content_hash: null,
        resume_analysis: null,
        resume_analysis_updated_at: null,
      }));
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

    const socialLinks = {
      github_url: (editForm.github_url || "").trim(),
      linkedin_url: (editForm.linkedin_url || "").trim(),
      portfolio_url: (editForm.portfolio_url || "").trim(),
    };
    for (const [key, label] of [
      ["github_url", "GitHub URL"],
      ["linkedin_url", "LinkedIn URL"],
      ["portfolio_url", "Portfolio / Website URL"],
    ]) {
      const url = socialLinks[key];
      if (url && !/^https?:\/\/\S+$/i.test(url)) {
        setEditError(`${label} must start with http:// or https://`);
        return;
      }
    }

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
        ...socialLinks,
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

  async function handleAddInterests(e) {
    e.preventDefault();
    const existing = profile.interests || [];
    const additions = interestDraft.split(",").map((s) => s.trim()).filter(Boolean);
    if (additions.length === 0) { setInterestError("Type at least one interest."); return; }
    const merged = [...existing];
    additions.forEach((a) => {
      if (!merged.some((x) => x.toLowerCase() === a.toLowerCase())) merged.push(a);
    });
    setInterestSaving(true); setInterestError("");
    try {
      const data = await api.updateProfile({ interests: merged });
      setProfile((p) => ({ ...p, interests: data.interests || merged }));
      await refreshUser();
      setInterestDraft("");
      setAddingInterests(false);
    } catch (err) { setInterestError(err.message); } finally { setInterestSaving(false); }
  }

  async function handleSendRequest() {
    if (!requestSkill) return;
    if (id === me?.id) { setRequestMsg("You cannot send a request to yourself"); return; }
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
  const totalSessions = (profile.skills_teaching || []).reduce((sum, s) => sum + (s.sessions_taught || 0), 0);
  const ratedSkills = (profile.skills_teaching || []).filter((s) => s.rating_avg != null);
  const avgRating = ratedSkills.length > 0 ? ratedSkills.reduce((sum, s) => sum + s.rating_avg, 0) / ratedSkills.length : null;
  const locationValue = cleanLocation(profile.location);
  const hasLocation = Boolean(locationValue);

  /* ===== Sections — assembled into the two-column (view) / single-column (edit) layouts below ===== */

  const educationSection = (
    <section>
      <SectionHeader icon={<GraduationCap size={18} className="text-brand-500 dark:text-brand-400" />} chipClass="bg-brand-100 dark:bg-brand-900/30" title="Education" count={educationList.length} />
      {editing ? (
        <div className="space-y-3">
          {educationList.length === 0 && <p className="text-sm text-stone-400">No education details added yet.</p>}
          {educationList.map((ed, idx) => (
            <Card key={idx} className="p-5 space-y-2">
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
      ) : educationList.length > 0 ? (
        <div className="space-y-4">
          {educationList.map((ed, idx) => (
            <Card key={idx} className="p-5 sm:p-6 border border-stone-100 dark:border-stone-700/50 border-l-4 border-l-brand-200 dark:border-l-brand-800">
              <div className="flex items-start gap-4">
                <div className="w-12 h-12 rounded-xl bg-gradient-to-br from-brand-100 to-brand-50 dark:from-brand-900/40 dark:to-brand-900/20 flex items-center justify-center text-brand-500 shrink-0">
                  <GraduationCap size={24} />
                </div>
                <div className="min-w-0">
                  {ed.degree && <p className="text-base font-bold text-stone-900 dark:text-stone-100">{ed.degree}</p>}
                  {ed.field_of_study && <p className="text-sm text-stone-600 dark:text-stone-400">{ed.field_of_study}</p>}
                  {ed.institution && <p className="text-sm text-stone-500 dark:text-stone-500">{ed.institution}</p>}
                  {ed.year_of_completion && (
                    <p className="inline-flex items-center gap-1.5 text-xs text-stone-400 dark:text-stone-500 mt-1.5">
                      <Calendar size={12} />
                      Completed {ed.year_of_completion}
                    </p>
                  )}
                </div>
              </div>
            </Card>
          ))}
        </div>
      ) : (
        <EmptyStateCard
          icon={<GraduationCap size={26} className="text-brand-500 dark:text-brand-400" />}
          tint="bg-brand-100 dark:bg-brand-900/30"
          title={isOwnProfile ? "No education added yet" : "No education listed"}
          hint={isOwnProfile ? "Add your degrees and certifications to build trust with learners." : "This member hasn't added any education details."}
          action={isOwnProfile ? <Button variant="primary" size="sm" onClick={startEditing}><Plus size={14} /> Add education</Button> : undefined}
        />
      )}
    </section>
  );

  const interestsSection = (
    <section>
      <SectionHeader icon={<Sparkles size={18} className="text-rose-500 dark:text-rose-400" />} chipClass="bg-rose-100 dark:bg-rose-900/30" title="Interests" count={profile.interests?.length || 0} />
      {editing ? (
        <Card className="p-5 sm:p-6 border-l-4 border-l-rose-200 dark:border-l-rose-800">
          <Input value={editForm.interests} onChange={(e) => setEditForm((f) => ({ ...f, interests: e.target.value }))} placeholder="e.g. AI, Design, Music" label="Interests" hint="Separate each interest with a comma" />
        </Card>
      ) : profile.interests?.length > 0 ? (
        <Card className="p-5 sm:p-6 border-l-4 border-l-rose-200 dark:border-l-rose-800">
          <div className="flex flex-wrap gap-3">
            {profile.interests.map((i) => <SkillBadge key={i} name={i} className="!px-4 !py-2 !text-sm" />)}
          </div>
        </Card>
      ) : isOwnProfile ? (
        <EmptyStateCard
          icon={<Heart size={26} className="text-rose-500 dark:text-rose-400" />}
          tint="bg-rose-100 dark:bg-rose-900/30"
          title="No interests added yet"
          hint="Add a few interests so people know what you enjoy learning."
          action={
            addingInterests ? (
              <form onSubmit={handleAddInterests} className="w-full max-w-sm space-y-2">
                <Input autoFocus value={interestDraft} onChange={(e) => { setInterestDraft(e.target.value); setInterestError(""); }} placeholder="e.g. AI, Design, Music" />
                <div className="flex justify-center gap-2">
                  <Button type="submit" variant="primary" size="sm" loading={interestSaving}>Add</Button>
                  <Button type="button" variant="ghost" size="sm" onClick={() => { setAddingInterests(false); setInterestDraft(""); setInterestError(""); }}>Cancel</Button>
                </div>
              </form>
            ) : (
              <Button variant="primary" size="sm" onClick={() => setAddingInterests(true)}><Plus size={14} /> Add interests</Button>
            )
          }
        >
          <div className="mt-4 flex flex-wrap justify-center gap-2">
            <GhostChip label="Web Dev" />
            <GhostChip label="AI" />
            <GhostChip label="Design" />
          </div>
          {interestError && <p className="mt-2 text-xs text-rose-600 dark:text-rose-400">{interestError}</p>}
        </EmptyStateCard>
      ) : (
        <EmptyStateCard
          icon={<Heart size={26} className="text-stone-400 dark:text-stone-500" />}
          tint="bg-stone-100 dark:bg-stone-800"
          title="Not shared yet"
          hint="This member hasn't added any interests."
        />
      )}
    </section>
  );

  const skillsTaughtSection = (
    <section>
      <SectionHeader icon={<BookOpen size={18} className="text-brand-500 dark:text-brand-400" />} chipClass="bg-brand-100 dark:bg-brand-900/30" title="Skills Taught" count={profile.skills_teaching.length} />
      {profile.skills_teaching.length === 0 ? (
        <EmptyStateCard
          icon={<BookOpen size={26} className="text-brand-500 dark:text-brand-400" />}
          tint="bg-brand-100 dark:bg-brand-900/30"
          title={isOwnProfile ? "No teaching skills yet" : "No teaching skills listed"}
          hint={isOwnProfile ? "Add skills you can teach to start receiving requests." : "This member hasn't listed any teaching skills yet."}
          action={isOwnProfile ? <Button variant="primary" size="sm" as={Link} to="/skills"><Plus size={14} /> Add a skill</Button> : undefined}
        />
      ) : (
        <div className="flex flex-col gap-6">
          {profile.skills_teaching.map((s) => (
            <SkillCard key={s.skill_name} skill={s} reviews={profile.reviews || []} />
          ))}
        </div>
      )}
    </section>
  );

  const skillsLearningSection = (
    <section>
      {isOwnProfile ? (
        <>
          <SectionHeader icon={<GraduationCap size={18} className="text-mint-500 dark:text-mint-400" />} chipClass="bg-mint-100 dark:bg-mint-900/30" title="Skills to Learn" count={profile.skills_learning.length} />
          {profile.skills_learning.length > 0 ? (
            <Card className="p-5 sm:p-6 border-l-4 border-l-mint-200 dark:border-l-mint-800">
              <div className="divide-y divide-stone-100 dark:divide-stone-700/40">
                {profile.skills_learning.map((name) => {
                  const p = learningProgress.find((pr) => pr.skill_name.toLowerCase() === name.toLowerCase());
                  const started = startedSkills.some((s) => s.toLowerCase() === name.toLowerCase());
                  const sessions = p?.sessions_completed_for_this_skill || 0;
                  return (
                    <div key={name} className="py-4 first:pt-0 last:pb-0 flex flex-wrap items-center justify-between gap-3">
                      <div className="flex items-center gap-3 min-w-0">
                        <div className="w-10 h-10 rounded-xl bg-mint-100 dark:bg-mint-900/30 flex items-center justify-center text-mint-600 dark:text-mint-400 flex-shrink-0">
                          <GraduationCap size={18} />
                        </div>
                        <div className="min-w-0">
                          <p className="text-sm font-semibold text-stone-900 dark:text-stone-100">{name}</p>
                          <p className="text-xs text-stone-400 dark:text-stone-500">{started ? "Learning in progress" : "Not started yet"}</p>
                        </div>
                      </div>
                      {started ? (
                        <span className="inline-flex items-center gap-1.5 text-xs font-medium rounded-full bg-mint-50 dark:bg-mint-900/30 text-mint-700 dark:text-mint-400 border border-mint-100 dark:border-mint-800/60 px-3 py-1.5">
                          <Calendar size={12} />
                          {sessions} session{sessions !== 1 ? "s" : ""} completed
                        </span>
                      ) : (
                        <Link to={`/discover?q=${encodeURIComponent(name)}`} className="inline-flex items-center gap-1 text-xs font-medium text-brand-600 dark:text-brand-400 hover:underline">
                          Find a teacher
                        </Link>
                      )}
                    </div>
                  );
                })}
              </div>
            </Card>
          ) : (
            <EmptyState icon={<GraduationCap size={32} />} title="Nothing in progress" description="Pick a new skill to start learning and track your sessions." className="!py-8" />
          )}
        </>
      ) : (
        <>
          <SectionHeader icon={<Sparkles size={18} className="text-violet-500 dark:text-violet-400" />} chipClass="bg-violet-100 dark:bg-violet-900/30" title="Can Learn From Me" count={profile.skills_they_can_teach?.length || 0} />
          {(profile.skills_they_can_teach?.length || 0) > 0 ? (
            <Card className="p-5 sm:p-6 border-l-4 border-l-violet-200 dark:border-l-violet-800">
              <p className="text-xs text-stone-400 dark:text-stone-500 mb-4">Ask {profile.name.split(" ")[0]} to teach you any of these:</p>
              <div className="flex flex-wrap gap-3">
                {profile.skills_they_can_teach.map((s) => <SkillBadge key={s} name={s} className="!px-4 !py-2 !text-sm" />)}
              </div>
            </Card>
          ) : (
            <EmptyState icon={<Sparkles size={32} />} title="No teachable skills" description={`${profile.name.split(" ")[0]} hasn't listed skills to teach yet.`} className="!py-8" />
          )}
        </>
      )}
    </section>
  );

  const availabilitySection = (
    <section>
      <SectionHeader icon={<CalendarDays size={18} className="text-emerald-500 dark:text-emerald-400" />} chipClass="bg-emerald-100 dark:bg-emerald-900/30" title="Availability" count={profile.availability?.length || 0} />
      {profile.availability?.length > 0 ? (
        <AvailabilityGrid availability={profile.availability} />
      ) : isOwnProfile ? (
        <Card className="p-4 sm:p-5 border-l-4 border-l-emerald-200 dark:border-l-emerald-800 hover:!translate-y-0">
          <AvailabilityEmptyGrid
            action={
              <Button variant="primary" size="sm" as={Link} to="/hub" state={{ tab: "teaching" }}>
                <CalendarPlus size={14} /> Set availability
              </Button>
            }
          />
        </Card>
      ) : (
        <EmptyStateCard
          icon={<CalendarDays size={26} className="text-stone-400 dark:text-stone-500" />}
          tint="bg-stone-100 dark:bg-stone-800"
          title="Availability not shared yet"
          hint="This member hasn't shared their weekly schedule."
        />
      )}
    </section>
  );

  const reviewsSection = (
    <section>
      <SectionHeader icon={<MessageSquare size={18} className="text-amber-500 dark:text-amber-400" />} chipClass="bg-amber-100 dark:bg-amber-900/30" title="Reviews" count={profile.reviews?.length || 0} />
      {profile.reviews?.length > 0 ? (
        <div className="flex flex-col gap-6">
          {profile.reviews.map((r, i) => (
            <Card key={i} className="p-5 sm:p-6 border border-stone-100 dark:border-stone-700/50 border-l-4 border-l-amber-200 dark:border-l-amber-800 bg-gradient-to-br from-white to-amber-50/40 dark:from-stone-900 dark:to-amber-900/10">
              <div className="flex items-start gap-4">
                <Avatar src={r.from_user_photo} name={r.from_user_name} size="md" />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-sm font-semibold text-stone-900 dark:text-stone-100">{r.from_user_name}</p>
                      <p className="text-xs text-stone-400 dark:text-stone-500">
                        {new Date(r.created_at).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" })}
                      </p>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <StarRating rating={r.rating} />
                      <span className="text-xs font-medium text-stone-500 dark:text-stone-400">{r.rating}/5</span>
                    </div>
                  </div>
                  <div className="mt-3"><SkillBadge name={r.skill} /></div>
                  {r.feedback_text ? (
                    <p className="mt-3 text-sm text-stone-600 dark:text-stone-300 leading-relaxed">&ldquo;{r.feedback_text}&rdquo;</p>
                  ) : (
                    <p className="mt-3 text-sm text-stone-400 dark:text-stone-500 italic">No written feedback.</p>
                  )}
                </div>
              </div>
            </Card>
          ))}
        </div>
      ) : (
        <EmptyStateCard
          icon={<MessageSquare size={26} className="text-amber-500 dark:text-amber-400" />}
          tint="bg-amber-100 dark:bg-amber-900/30"
          title="No reviews yet"
          hint={isOwnProfile ? "Complete a session to receive your first one." : "Reviews appear here after a completed session."}
        />
      )}
    </section>
  );

  const skillsManageCard = editing ? (
    <Card className="p-5 bg-brand-50 dark:bg-brand-900/20 border-brand-200 dark:border-brand-800">
      <p className="text-sm text-brand-800 dark:text-brand-300 mb-2">Manage your teaching and learning skills separately.</p>
      <Link to="/skills" className="text-sm text-brand-600 dark:text-brand-400 font-semibold hover:underline">Go to Skills page &rarr;</Link>
    </Card>
  ) : null;

  const resumeSection = editing ? (
    <section>
      <SectionHeader icon={<FileText size={18} className="text-brand-500 dark:text-brand-400" />} chipClass="bg-brand-100 dark:bg-brand-900/30" title="Resume" />
      {profile.resume_url ? (
        <Card className="p-5 space-y-3">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-brand-50 dark:bg-brand-900/30 flex items-center justify-center text-brand-500 shrink-0">
              <FileText size={20} />
            </div>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium text-stone-900 dark:text-stone-100 truncate">Current Resume</p>
              <a href={resolveApiUrl(profile.resume_url)} target="_blank" rel="noreferrer" className="text-xs text-brand-600 dark:text-brand-400 hover:underline">View uploaded file</a>
            </div>
          </div>
          <div className="flex gap-2 flex-wrap">
            <label className="btn-secondary !py-1.5 !px-3 !text-xs cursor-pointer">
              {resumeUploading ? "Uploading..." : "Replace Resume"}
              <input type="file" accept=".pdf,.docx,.doc,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/msword" className="hidden" disabled={resumeUploading} onChange={(e) => { const f = e.target.files?.[0]; if (f) handleResumeUpload(f); }} />
            </label>
            <Button variant="danger" size="sm" onClick={handleResumeRemove} loading={resumeUploading}>Remove Resume</Button>
          </div>
          {resumeError && <p className="text-xs text-rose-600 dark:text-rose-400">{resumeError}</p>}
        </Card>
      ) : (
        <Card className="p-5">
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
      <SectionHeader icon={<FileText size={18} className="text-brand-500 dark:text-brand-400" />} chipClass="bg-brand-100 dark:bg-brand-900/30" title="Resume" />
      <Card className="p-5">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-brand-50 dark:bg-brand-900/30 flex items-center justify-center text-brand-500 shrink-0">
            <FileText size={20} />
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-sm font-medium text-stone-900 dark:text-stone-100">Resume uploaded</p>
            <a href={resolveApiUrl(profile.resume_url)} target="_blank" rel="noreferrer" className="text-xs text-brand-600 dark:text-brand-400 hover:underline">View file</a>
          </div>
          {isOwnProfile && <Link to="/resume-analyser" className="btn-primary !py-1.5 !px-3 !text-xs">Analyze Resume</Link>}
        </div>
      </Card>
    </section>
  ) : null;

  return (
    <div className="space-y-8">
      {/* ===== Header / Hero ===== */}
      <section className="overflow-hidden rounded-3xl bg-white dark:bg-stone-900 shadow-premium border border-stone-100 dark:border-stone-700/50 animate-fade-in">
        {/* Cover banner */}
        <div className="profile-hero-banner relative h-[120px] sm:h-[180px] overflow-hidden">
          <svg className="absolute inset-0 w-full h-full pointer-events-none" aria-hidden="true">
            <defs>
              <pattern id={dotPatternId} width="22" height="22" patternUnits="userSpaceOnUse">
                <circle cx="2" cy="2" r="1" fill="#FFFFFF" fillOpacity="0.14" />
              </pattern>
            </defs>
            <rect width="100%" height="100%" fill={`url(#${dotPatternId})`} />
            <circle cx="12%" cy="22%" r="88" fill="#FFFFFF" fillOpacity="0.06" />
            <circle cx="88%" cy="16%" r="126" fill="#FFFFFF" fillOpacity="0.08" />
            <circle cx="76%" cy="78%" r="62" fill="#FFE4E6" fillOpacity="0.08" />
          </svg>

          <svg
            className="absolute -bottom-px inset-x-0 w-full h-5 sm:h-7 text-white dark:text-stone-900 pointer-events-none block"
            viewBox="0 0 1440 28"
            preserveAspectRatio="none"
            aria-hidden="true"
          >
            <path
              d="M0,14 C320,28 720,26 1080,10 C1260,2 1370,6 1440,12 L1440,28 L0,28 Z"
              fill="currentColor"
            />
          </svg>

          {isOwnProfile && (
            <div className="absolute top-3 right-3 sm:top-4 sm:right-4 z-10 flex items-center gap-2">
              {editing ? (
                <>
                  <Button variant="ghost" size="sm" onClick={() => setEditing(false)} className="!rounded-full !bg-white dark:!bg-stone-800 !text-stone-700 dark:!text-stone-200 hover:!bg-stone-100 dark:hover:!bg-stone-700 !shadow-elevated">Cancel</Button>
                  <Button variant="primary" size="sm" onClick={handleSaveProfile} loading={editSaving} className="!rounded-full">{editSaving ? "Saving..." : "Save Changes"}</Button>
                </>
              ) : (
                <Button variant="secondary" size="sm" onClick={startEditing} className="!rounded-full !border-0 !bg-white dark:!bg-stone-800 !text-stone-800 dark:!text-stone-100 hover:!bg-stone-50 dark:hover:!bg-stone-700 !shadow-elevated">
                  <Pencil size={14} />
                  Edit Profile
                </Button>
              )}
            </div>
          )}
        </div>

        {/* Avatar + identity */}
        <div className="px-5 sm:px-8 pb-6 pt-1">
          <div className="flex flex-col sm:flex-row items-center sm:items-start gap-4 sm:gap-5">
            <div className="relative z-10 flex-shrink-0 -mt-14">
              {editing ? (
                <div
                  onDrop={handlePhotoDrop}
                  onDragOver={handlePhotoDragOver}
                  onDragLeave={handlePhotoDragLeave}
                  onClick={() => fileInputRef.current?.click()}
                  className={`w-24 h-24 rounded-full flex items-center justify-center ring-4 ring-white dark:ring-stone-900 cursor-pointer transition-all overflow-hidden shadow-lifted ${
                    dragOver ? "ring-brand-400 ring-offset-2 bg-brand-50 dark:bg-brand-900/30" : "bg-brand-100 dark:bg-brand-900/20"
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
                <div className="rounded-full ring-4 ring-white dark:ring-stone-900 shadow-lifted">
                  <Avatar src={profile.profile_photo} name={profile.name} size="2xl" className="!ring-0 !shadow-none" />
                </div>
              )}
              {editing && (
                <div className="absolute -bottom-1 -right-1">
                  <label className="bg-brand-500 text-white rounded-full w-9 h-9 flex items-center justify-center cursor-pointer hover:bg-brand-600 transition shadow-md">
                    <Camera size={20} />
                    <input type="file" accept="image/jpeg,image/png,image/webp" onChange={handlePhotoSelect} className="hidden" />
                  </label>
                </div>
              )}
            </div>

            <div className="flex-1 min-w-0 w-full flex flex-col md:flex-row md:items-start md:justify-between gap-4 sm:pt-1">
              <div className="min-w-0 flex-1 text-center sm:text-left">
                {editing ? (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mt-1 sm:mt-0">
                    <Input value={editForm.first_name} onChange={(e) => setEditForm((f) => ({ ...f, first_name: e.target.value }))} placeholder="First name" label="First Name" />
                    <Input value={editForm.last_name} onChange={(e) => setEditForm((f) => ({ ...f, last_name: e.target.value }))} placeholder="Last name" label="Last Name" />
                    <Input value={editForm.location} onChange={(e) => setEditForm((f) => ({ ...f, location: e.target.value }))} placeholder="Location" label="Location" />
                    <Select value={editForm.experience_level} onChange={(e) => setEditForm((f) => ({ ...f, experience_level: e.target.value }))} label="Experience Level">
                      {EXPERIENCE_LEVELS.map((l) => <option key={l} value={l}>{l}</option>)}
                    </Select>
                  </div>
                ) : (
                  <div>
                    <div className="flex flex-col sm:flex-row sm:flex-wrap items-center justify-center sm:justify-start gap-1.5 sm:gap-2.5">
                      <h1 className="font-display text-2xl sm:text-3xl font-bold text-stone-900 dark:text-stone-100 leading-tight">
                        {profile.name}
                      </h1>
                      {profile.experience_level && <StatusBadge status={profile.experience_level} />}
                    </div>

                    {hasLocation ? (
                      <p className="inline-flex items-center justify-center sm:justify-start gap-1.5 text-sm text-stone-500 dark:text-stone-400 mt-1.5">
                        <MapPin size={15} className="text-brand-500 dark:text-brand-400 flex-shrink-0" />
                        <span>{locationValue}</span>
                      </p>
                    ) : (
                      <p className="inline-flex items-center justify-center sm:justify-start gap-1.5 text-sm text-stone-400 dark:text-stone-500 mt-1.5">
                        <MapPin size={15} className="text-stone-300 dark:text-stone-600 flex-shrink-0" />
                        <span>Location not set</span>
                      </p>
                    )}

                    {profile.bio && (
                      <p className="text-sm text-stone-600 dark:text-stone-300 leading-relaxed mt-3 max-w-2xl mx-auto sm:mx-0">
                        {profile.bio}
                      </p>
                    )}
                  </div>
                )}
              </div>

              {!editing && (
                <div className="flex flex-col items-center sm:items-start md:items-end gap-2.5 flex-shrink-0 md:pt-1">
                  <div className="flex flex-wrap items-center justify-center sm:justify-start md:justify-end gap-2">
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-stone-200/80 dark:border-stone-700/60 bg-stone-50 dark:bg-stone-800/70 px-3 py-1 text-xs font-semibold text-stone-600 dark:text-stone-300 shadow-sm whitespace-nowrap">
                      <BookOpen size={13} className="text-brand-500 dark:text-brand-400" />
                      {(profile.skills_teaching || []).length} skill{(profile.skills_teaching || []).length !== 1 ? "s" : ""}
                    </span>
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-stone-200/80 dark:border-stone-700/60 bg-stone-50 dark:bg-stone-800/70 px-3 py-1 text-xs font-semibold text-stone-600 dark:text-stone-300 shadow-sm whitespace-nowrap">
                      <Calendar size={13} className="text-coral-500 dark:text-coral-400" />
                      {totalSessions} session{totalSessions !== 1 ? "s" : ""}
                    </span>
                    {avgRating != null && (
                      <span className="inline-flex items-center gap-1.5 rounded-full border border-stone-200/80 dark:border-stone-700/60 bg-stone-50 dark:bg-stone-800/70 px-3 py-1 text-xs font-semibold text-stone-600 dark:text-stone-300 shadow-sm whitespace-nowrap">
                        <Star size={13} className="text-amber-500 fill-amber-500 dark:text-amber-400" />
                        {avgRating.toFixed(1)} avg rating
                      </span>
                    )}
                  </div>

                  {(profile.github_url || profile.linkedin_url || profile.portfolio_url) && (
                    <div className="flex items-center gap-1.5">
                      {profile.github_url && (
                        <a
                          href={profile.github_url}
                          target="_blank"
                          rel="noreferrer"
                          aria-label="GitHub"
                          title="GitHub"
                          className="w-8 h-8 rounded-full border border-stone-200/80 dark:border-stone-700/60 bg-stone-50 dark:bg-stone-800/70 flex items-center justify-center text-stone-500 dark:text-stone-400 hover:text-white hover:border-stone-900 hover:bg-stone-900 dark:hover:border-stone-100 dark:hover:bg-stone-100 dark:hover:text-stone-900 transition-colors duration-200 shadow-sm"
                        >
                          <GitHubIcon className="w-4 h-4" />
                        </a>
                      )}
                      {profile.linkedin_url && (
                        <a
                          href={profile.linkedin_url}
                          target="_blank"
                          rel="noreferrer"
                          aria-label="LinkedIn"
                          title="LinkedIn"
                          className="w-8 h-8 rounded-full border border-stone-200/80 dark:border-stone-700/60 bg-stone-50 dark:bg-stone-800/70 flex items-center justify-center text-stone-500 dark:text-stone-400 hover:text-white hover:border-[#0A66C2] hover:bg-[#0A66C2] transition-colors duration-200 shadow-sm"
                        >
                          <LinkedInIcon className="w-4 h-4" />
                        </a>
                      )}
                      {profile.portfolio_url && (
                        <a
                          href={profile.portfolio_url}
                          target="_blank"
                          rel="noreferrer"
                          aria-label="Portfolio / Website"
                          title="Portfolio / Website"
                          className="w-8 h-8 rounded-full border border-stone-200/80 dark:border-stone-700/60 bg-stone-50 dark:bg-stone-800/70 flex items-center justify-center text-stone-500 dark:text-stone-400 hover:text-white hover:border-brand-500 hover:bg-brand-500 transition-colors duration-200 shadow-sm"
                        >
                          <Globe className="w-4 h-4" />
                        </a>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>

          {editing && (
            <div className="mt-4 space-y-4">
              <Textarea value={editForm.bio} onChange={(e) => setEditForm((f) => ({ ...f, bio: e.target.value }))} rows={3} placeholder="Tell others about yourself..." label="Bio" />
              <div>
                <p className="block text-sm font-medium text-stone-700 dark:text-stone-300 mb-1.5">
                  Professional links <span className="text-stone-400 font-normal">(optional)</span>
                </p>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <Input value={editForm.github_url} onChange={(e) => setEditForm((f) => ({ ...f, github_url: e.target.value }))} placeholder="https://github.com/yourname" label="GitHub URL" />
                  <Input value={editForm.linkedin_url} onChange={(e) => setEditForm((f) => ({ ...f, linkedin_url: e.target.value }))} placeholder="https://linkedin.com/in/yourname" label="LinkedIn URL" />
                  <Input value={editForm.portfolio_url} onChange={(e) => setEditForm((f) => ({ ...f, portfolio_url: e.target.value }))} placeholder="https://yourportfolio.com" label="Portfolio / Website" />
                </div>
              </div>
            </div>
          )}
        </div>
      </section>

      <div className="h-px bg-gradient-to-r from-transparent via-brand-300/50 dark:via-brand-600/40 to-transparent" aria-hidden="true" />

      {editing && editError && <div className="bg-rose-50 dark:bg-rose-900/20 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-3 py-2 rounded-xl">{editError}</div>}

      {/* ===== Stats row ===== */}
      <section className="animate-slide-up" style={{ animationDelay: "0.05s" }}>
        <div className="grid gap-4 grid-cols-2 lg:grid-cols-4">
          <StatCard icon={<BookOpen size={24} className="text-brand-600 dark:text-brand-400" />} bg="bg-brand-100 dark:bg-brand-900/30" label="Skills Taught" value={profile.skills_teaching.length} />
          <StatCard icon={<GraduationCap size={24} className="text-mint-600 dark:text-mint-400" />} bg="bg-mint-100 dark:bg-mint-900/30" label="Learning" value={profile.skills_learning.length} />
          <StatCard icon={<Calendar size={24} className="text-coral-600 dark:text-coral-400" />} bg="bg-coral-100 dark:bg-coral-900/30" label="Sessions Taught" value={totalSessions} />
          <StatCard icon={<Star size={24} className="text-amber-600 dark:text-amber-400" />} bg="bg-amber-100 dark:bg-amber-900/30" label="Rating" value={avgRating ? avgRating.toFixed(1) : "—"} caption={avgRating ? "avg across skills" : "no ratings yet"} />
        </div>
      </section>

      {/* ===== Request CTA (someone else's profile) ===== */}
      {canRequest && (
        <section className="animate-slide-up" style={{ animationDelay: "0.1s" }}>
          <Card className="p-5 sm:p-6 bg-gradient-to-br from-mint-50 to-mint-100/50 dark:from-mint-900/20 dark:to-mint-900/10 border-mint-200 dark:border-mint-800">
            <div className="flex items-start gap-3 mb-3">
              <div className="w-10 h-10 rounded-xl bg-mint-100 dark:bg-mint-900/30 flex items-center justify-center text-mint-600 dark:text-mint-400 flex-shrink-0">
                <Sparkles size={20} />
              </div>
              <div>
                <h3 className="text-sm font-semibold text-mint-800 dark:text-mint-300">They can teach you:</h3>
                <p className="text-xs text-mint-700/70 dark:text-mint-400/70 mt-0.5">Send a request to start learning together.</p>
              </div>
            </div>
            <div className="flex flex-wrap gap-2 mb-3">
              {profile.skills_they_can_teach.map((s) => <SkillBadge key={s} name={s} />)}
            </div>
            {profile.request_status === "pending" ? (
              cancelConfirm ? (
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-sm text-stone-500 dark:text-stone-400">Cancel this request?</span>
                  <Button variant="danger" size="sm" onClick={handleCancelRequest} loading={cancelling}>{cancelling ? "Cancelling..." : "Yes, cancel"}</Button>
                  <Button variant="ghost" size="sm" onClick={() => setCancelConfirm(false)}>No</Button>
                </div>
              ) : (
                <div className="flex items-center gap-3 flex-wrap">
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
              <div className="flex items-center gap-3 flex-wrap">
                <p className="text-sm text-mint-700 dark:text-mint-400 font-medium">Connected!</p>
                <Button variant="success" size="sm" onClick={handleStartChat}>Start Chat</Button>
              </div>
            ) : (
              <div className="flex flex-wrap gap-2 items-center">
                <Select value={requestSkill} onChange={(e) => setRequestSkill(e.target.value)} className="!bg-white dark:!bg-stone-800 min-w-0 flex-1">
                  {profile.skills_they_can_teach.map((s) => <option key={s} value={s}>{s}</option>)}
                </Select>
                <Button variant="primary" size="sm" onClick={handleSendRequest} loading={requesting}>{requesting ? "Sending..." : "Send Request"}</Button>
              </div>
            )}
            {requestMsg && <p className={`text-xs mt-2 ${requestMsg.includes("sent") ? "text-mint-600" : "text-rose-600"}`}>{requestMsg}</p>}
          </Card>
        </section>
      )}

      {/* ===== Two-column content layout ===== */}
      {editing ? (
        <div className="space-y-8">
          {educationSection}
          {interestsSection}
          {skillsManageCard}
          {resumeSection}
          {skillsTaughtSection}
          {skillsLearningSection}
          {availabilitySection}
          {reviewsSection}
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1.9fr)_minmax(0,1fr)] gap-8 items-start">
          {/* ===== LEFT / MAIN COLUMN (~65%) ===== */}
          <div className="space-y-8 min-w-0">
            {skillsTaughtSection}
            {skillsLearningSection}
            {reviewsSection}
          </div>

          {/* ===== RIGHT / SIDE COLUMN (~35%) ===== */}
          <div className="space-y-8 min-w-0">
            {educationSection}
            {interestsSection}
            {availabilitySection}
            {resumeSection}
          </div>
        </div>
      )}
    </div>
  );
}
