// Pure, framework-free helpers for resolving connected students, matching
// teaching skill labels, and validating schedule inputs.

const SKILL_STOPWORDS = new Set([
  "a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to", "with",
]);

export function skillsMatch(a, b) {
  const na = (a || "").trim().toLowerCase().replace(/\s+/g, " ");
  const nb = (b || "").trim().toLowerCase().replace(/\s+/g, " ");
  if (!na || !nb) return false;
  if (na === nb) return true;

  const ca = na.replace(/[^a-z0-9+#]/g, "");
  const cb = nb.replace(/[^a-z0-9+#]/g, "");
  if (ca && ca === cb) return true;

  const tokens = (s) =>
    new Set(
      s
        .split(/[\s/,&()\-_]+/)
        .map((w) => (w.length > 1 && w.endsWith(".") ? w.slice(0, -1) : w))
        .filter((w) => w && !SKILL_STOPWORDS.has(w) && (w.length >= 2 || w === "c" || w === "r"))
    );

  const ta = tokens(na);
  const tb = tokens(nb);
  if (!ta.size || !tb.size) return false;

  const isSubset = (sub, sup) => [...sub].every((t) => sup.has(t));
  if (isSubset(ta, tb) || isSubset(tb, ta)) return true;

  const shared = [...ta].filter((t) => tb.has(t));
  if (shared.length > 0) {
    const [smaller, larger] = ta.size <= tb.size ? [ta, tb] : [tb, ta];
    return [...smaller].every(
      (t) =>
        larger.has(t) ||
        [...larger].some(
          (lt) => (t.length >= 3 && lt.startsWith(t)) || (lt.length >= 3 && t.startsWith(lt))
        )
    );
  }

  return false;
}

export function mergeConnectedStudents({
  myId,
  requests = [],
  sessions = [],
  liveSessions = [],
}) {
  if (!myId) return [];
  const selfId = String(myId);
  const byStudent = new Map();
  const acceptedPairs = new Set();
  const cancelledPairs = new Set();
  const pairKey = (sid, skill) => `${sid}::${(skill || "").trim().toLowerCase()}`;

  requests.forEach((r) => {
    if (String(r.to_user_id) !== selfId || String(r.from_user_id) === selfId) return;
    const st = (r.status || "").trim().toLowerCase();
    const key = pairKey(String(r.from_user_id), r.skill);
    if (st === "accepted") acceptedPairs.add(key);
    else if (st === "cancelled") cancelledPairs.add(key);
  });

  const addStudent = (studentId, name, photo, skill) => {
    if (!studentId || String(studentId) === selfId) return;
    const sid = String(studentId);
    const cleanSkill = (skill || "").trim();
    const existing = byStudent.get(sid) || {
      id: sid,
      name: name || "Unknown",
      photo: photo || null,
      skills: [],
    };
    if (existing.name === "Unknown" && name) existing.name = name;
    if (!existing.photo && photo) existing.photo = photo;
    if (cleanSkill && !existing.skills.some((s) => s.toLowerCase() === cleanSkill.toLowerCase())) {
      existing.skills.push(cleanSkill);
    }
    byStudent.set(sid, existing);
  };

  requests
    .filter(
      (r) =>
        (r.status || "").trim().toLowerCase() === "accepted" &&
        String(r.to_user_id) === selfId &&
        String(r.from_user_id) !== selfId
    )
    .forEach((r) => {
      addStudent(r.from_user_id, r.from_user_name, r.from_user_photo, r.skill);
    });

  sessions
    .filter((s) => s.my_role === "teacher" && s.status !== "cancelled")
    .forEach((s) => {
      const sid = s.learner_id || s.other_user?.id;
      if (!sid) return;
      const key = pairKey(String(sid), s.skill);
      if (cancelledPairs.has(key) && !acceptedPairs.has(key)) return;
      addStudent(sid, s.other_user?.name, s.other_user?.profile_photo, s.skill);
    });

  liveSessions
    .filter(
      (ls) =>
        ls.my_role === "teacher" &&
        ls.status !== "cancelled" &&
        ls.effective_status !== "cancelled"
    )
    .forEach((ls) => {
      const sid = ls.student_id || ls.other_user?.id;
      if (!sid) return;
      const key = pairKey(String(sid), ls.skill);
      if (cancelledPairs.has(key) && !acceptedPairs.has(key)) return;
      addStudent(sid, ls.other_user?.name, ls.other_user?.profile_photo, ls.skill);
    });

  return Array.from(byStudent.values()).map((c) => ({
    ...c,
    skill: c.skills[0] || "",
  }));
}

export function resolveTeachingSkill(skillList, teachingSkills = []) {
  for (const sk of skillList || []) {
    const exact = teachingSkills.find((s) => s.skill_name === sk);
    if (exact) return exact.skill_name;
    const ci = teachingSkills.find((s) => s.skill_name.toLowerCase() === sk.toLowerCase());
    if (ci) return ci.skill_name;
    const fuzzy = teachingSkills.find((s) => skillsMatch(s.skill_name, sk));
    if (fuzzy) return fuzzy.skill_name;
  }
  return skillList?.[0] || "";
}

export function buildSkillOptions(teachingSkills = [], selectedStudent = null, selectedSkill = "") {
  const options = [];
  teachingSkills
    .map((s) => s.skill_name)
    .filter(Boolean)
    .forEach((name) => {
      if (!options.some((o) => o.toLowerCase() === name.trim().toLowerCase())) {
        options.push(name);
      }
    });
  [...(selectedStudent?.skills || []), ...(selectedSkill ? [selectedSkill] : [])]
    .filter(Boolean)
    .forEach((name) => {
      if (!options.some((o) => skillsMatch(o, name))) {
        options.push(name);
      }
    });
  return options;
}

export function validateScheduleForm({ selectedStudent, selectedSkill, date, time, now = new Date() }) {
  if (!selectedStudent || !selectedSkill || !date || !time) {
    return "Please fill in all fields";
  }
  const scheduled = new Date(`${date}T${time}`);
  if (Number.isNaN(scheduled.getTime())) {
    return "Please enter a valid date and time";
  }
  if (scheduled <= now) {
    return "Scheduled date and time must be in the future";
  }
  return null;
}
