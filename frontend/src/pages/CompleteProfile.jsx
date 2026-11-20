import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { Palette, UserCircle } from "lucide-react";
import Button from "../ui/Button.jsx";
import Input, { Textarea, Select } from "../ui/Input.jsx";
import Card from "../ui/Card.jsx";

const EXPERIENCE_LEVELS = ["Beginner", "Intermediate", "Expert"];

const TIMEZONES = [
  "UTC-12:00", "UTC-11:00", "UTC-10:00", "UTC-09:30", "UTC-09:00",
  "UTC-08:00", "UTC-07:00", "UTC-06:00", "UTC-05:00", "UTC-04:00",
  "UTC-03:00", "UTC-02:00", "UTC-01:00", "UTC+00:00",
  "UTC+01:00", "UTC+02:00", "UTC+03:00", "UTC+03:30", "UTC+04:00",
  "UTC+04:30", "UTC+05:00", "UTC+05:30", "UTC+05:45", "UTC+06:00",
  "UTC+06:30", "UTC+07:00", "UTC+08:00", "UTC+08:45", "UTC+09:00",
  "UTC+09:30", "UTC+10:00", "UTC+10:30", "UTC+11:00", "UTC+12:00",
  "UTC+12:45", "UTC+13:00", "UTC+14:00",
];

function emptyEducation() {
  return { degree: "", institution: "", field_of_study: "", year_of_completion: null };
}

export default function CompleteProfile() {
  const { user, refreshUser } = useAuth();
  const navigate = useNavigate();

  const [form, setForm] = useState({
    first_name: user?.first_name || "",
    last_name: user?.last_name || "",
    bio: user?.bio || "",
    location: user?.location || "",
    experience_level: "Beginner",
    interests: "",
    timezone: "",
  });

  const [education, setEducation] = useState([emptyEducation()]);

  const [photoPreview, setPhotoPreview] = useState(null);
  const [photoBase64, setPhotoBase64] = useState(null);
  const [error, setError] = useState("");
  const [fieldErrors, setFieldErrors] = useState({});
  const [submitting, setSubmitting] = useState(false);

  const handleChange = (e) => {
    const { name, value } = e.target;
    setForm((f) => ({ ...f, [name]: value }));
    setFieldErrors((fe) => ({ ...fe, [name]: "" }));
  };

  function handlePhotoChange(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) {
      setError("Photo must be under 5 MB");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      setPhotoPreview(reader.result);
      setPhotoBase64(reader.result);
    };
    reader.readAsDataURL(file);
  }

  function updateEducation(idx, field, value) {
    setEducation((prev) => {
      const next = [...prev];
      next[idx] = { ...next[idx], [field]: value };
      return next;
    });
  }

  function addEducation() {
    setEducation((prev) => [...prev, emptyEducation()]);
  }

  function removeEducation(idx) {
    setEducation((prev) => prev.filter((_, i) => i !== idx));
  }

  function validate() {
    const errs = {};
    if (!form.first_name.trim()) errs.first_name = "First name is required";
    if (!form.last_name.trim()) errs.last_name = "Last name is required";
    if (!form.bio.trim()) errs.bio = "Bio is required";
    if (!form.location.trim()) errs.location = "Location is required";

    const filledEdu = education.filter(
      (e) => e.degree || e.institution || e.field_of_study || e.year_of_completion
    );
    for (let i = 0; i < filledEdu.length; i++) {
      const e = filledEdu[i];
      if (!e.degree.trim()) errs[`edu_${i}_degree`] = "Degree is required";
      if (!e.institution.trim()) errs[`edu_${i}_institution`] = "Institution is required";
    }

    setFieldErrors(errs);
    return Object.keys(errs).length === 0;
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    if (!validate()) {
      setError("Please fix the errors below.");
      return;
    }

    setSubmitting(true);
    try {
      const interests = form.interests
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);

      const filledEducation = education
        .filter((en) => en.degree || en.institution || en.field_of_study || en.year_of_completion)
        .map((en) => ({
          degree: en.degree.trim(),
          institution: en.institution.trim(),
          field_of_study: en.field_of_study.trim(),
          year_of_completion: en.year_of_completion || null,
        }));

      await api.updateProfile({
        first_name: form.first_name.trim(),
        last_name: form.last_name.trim(),
        bio: form.bio.trim(),
        location: form.location.trim(),
        experience_level: form.experience_level,
        interests,
        timezone: form.timezone,
        education_details: filledEducation,
        profile_photo: photoBase64,
        profile_complete: true,
      });

      await refreshUser();
      navigate("/dashboard");
    } catch (err) {
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-[80vh] px-4 py-10">
      <div className="max-w-2xl mx-auto">
        <div className="text-center mb-8">
          <div className="w-14 h-14 mx-auto mb-4 rounded-2xl bg-gradient-to-br from-brand-500 to-coral-500 flex items-center justify-center">
            <Palette size={48} className="text-brand-400" />
          </div>
          <h1 className="page-title mb-2">
            Set up your profile
          </h1>
          <p className="text-stone-500">Tell the community about yourself and your background.</p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-6">
          {error && (
            <div className="border border-[#F2D28B] bg-[#FFF4D6] text-[#72521D] text-sm px-4 py-2.5 rounded-xl">
              {error}
            </div>
          )}

          {/* ── Personal Details ──────────────────────── */}
          <Card className="p-6 sm:p-8 space-y-5">
            <div>
              <h2 className="font-display text-lg font-semibold text-stone-900">Personal Details</h2>
              <p className="text-xs text-stone-400 mt-0.5">Basic information about you</p>
            </div>

            {/* Photo */}
            <div className="flex flex-col items-center">
              <div className="w-24 h-24 rounded-full overflow-hidden mb-3 flex items-center justify-center ring-4 ring-brand-50 bg-brand-100">
                {photoPreview ? (
                  <img src={photoPreview} alt="Preview" className="w-full h-full object-cover" />
                ) : (
                  <UserCircle size={48} className="text-stone-300 dark:text-stone-600" />
                )}
              </div>
              <label className="text-sm text-brand-600 font-semibold cursor-pointer hover:text-brand-700 transition-colors">
                Upload photo
                <input type="file" accept="image/*" onChange={handlePhotoChange} className="hidden" />
              </label>
              <span className="text-xs text-stone-400 mt-1">Max 5 MB</span>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <Input
                label="First Name"
                name="first_name"
                value={form.first_name}
                onChange={handleChange}
                error={fieldErrors.first_name}
                required
                placeholder="Jane"
              />
              <Input
                label="Last Name"
                name="last_name"
                value={form.last_name}
                onChange={handleChange}
                error={fieldErrors.last_name}
                required
                placeholder="Doe"
              />
            </div>

            <Textarea
              label="Bio"
              name="bio"
              value={form.bio}
              onChange={handleChange}
              error={fieldErrors.bio}
              required
              rows={3}
              placeholder="A short bio about yourself..."
            />

            <Input
              label="Location"
              name="location"
              value={form.location}
              onChange={handleChange}
              error={fieldErrors.location}
              required
              placeholder="e.g. Chennai, India"
            />

            <div>
              <label className="block text-sm font-medium text-stone-700 mb-2">
                Experience Level
              </label>
              <div className="flex gap-3">
                {EXPERIENCE_LEVELS.map((level) => (
                  <button
                    key={level}
                    type="button"
                    onClick={() => setForm((f) => ({ ...f, experience_level: level }))}
                    className={`flex-1 py-2.5 rounded-xl text-sm font-semibold border-2 transition-all duration-150 ${
                      form.experience_level === level
                        ? "bg-brand-500 text-white border-brand-500 shadow-sm"
                        : "bg-white text-stone-600 border-stone-200 hover:border-brand-300 hover:text-brand-600"
                    }`}
                  >
                    {level}
                  </button>
                ))}
              </div>
            </div>

            <Input
              label="Interests"
              name="interests"
              value={form.interests}
              onChange={handleChange}
              placeholder="e.g. guitar, python, cooking"
              hint="Comma-separated tags"
            />

            <Select
              label="Timezone"
              name="timezone"
              value={form.timezone}
              onChange={handleChange}
            >
              <option value="">Select your timezone</option>
              {TIMEZONES.map((tz) => (
                <option key={tz} value={tz}>{tz}</option>
              ))}
            </Select>
          </Card>

          {/* ── Education ──────────────────────────────── */}
          <Card className="p-6 sm:p-8 space-y-5">
            <div>
              <h2 className="font-display text-lg font-semibold text-stone-900">Education</h2>
              <p className="text-xs text-stone-400 mt-0.5">Add your qualifications (at least one recommended)</p>
            </div>

            {education.map((ed, idx) => (
              <div key={idx} className="relative border border-stone-200 rounded-xl p-4 space-y-3 bg-stone-50/50">
                <div className="flex items-center justify-between">
                  <p className="text-xs font-medium text-stone-500">
                    Qualification {idx + 1}
                  </p>
                  {education.length > 1 && (
                    <button
                      type="button"
                      onClick={() => removeEducation(idx)}
                      className="text-xs text-rose-500 hover:text-rose-700 transition"
                    >
                      Remove
                    </button>
                  )}
                </div>

                <Input
                  label="Degree / Qualification"
                  value={ed.degree}
                  onChange={(e) => updateEducation(idx, "degree", e.target.value)}
                  error={fieldErrors[`edu_${idx}_degree`]}
                  placeholder="e.g. B.Sc, MCA, Diploma"
                  required
                />
                <Input
                  label="Institution"
                  value={ed.institution}
                  onChange={(e) => updateEducation(idx, "institution", e.target.value)}
                  error={fieldErrors[`edu_${idx}_institution`]}
                  placeholder="e.g. MIT, IIT Delhi"
                  required
                />
                <Input
                  label="Field of Study"
                  value={ed.field_of_study}
                  onChange={(e) => updateEducation(idx, "field_of_study", e.target.value)}
                  placeholder="e.g. Computer Science"
                />
                <Input
                  type="number"
                  label="Year of Completion"
                  value={ed.year_of_completion || ""}
                  onChange={(e) => updateEducation(idx, "year_of_completion", e.target.value ? parseInt(e.target.value) : null)}
                  placeholder="e.g. 2023"
                  min="1950"
                  max="2099"
                />
              </div>
            ))}

            <button
              type="button"
              onClick={addEducation}
              className="w-full py-2.5 rounded-xl border-2 border-dashed border-stone-300 text-sm font-medium text-stone-500 hover:border-brand-400 hover:text-brand-600 transition"
            >
              + Add another education
            </button>
          </Card>

          {/* ── Submit ──────────────────────────────── */}
          <Button
            type="submit"
            variant="coral"
            loading={submitting}
            className="w-full !py-3 text-base"
          >
            {submitting ? "Saving..." : "Save & Continue"}
          </Button>
        </form>
      </div>
    </div>
  );
}
