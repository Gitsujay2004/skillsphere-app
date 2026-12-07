import test from "node:test";
import assert from "node:assert/strict";

import {
  skillsMatch,
  mergeConnectedStudents,
  resolveTeachingSkill,
  buildSkillOptions,
  validateScheduleForm,
} from "../scheduleSessionUtils.mjs";

test("skillsMatch handles casing, punctuation, short skills, and keeps distinct skills separate", () => {
  assert.equal(skillsMatch("python", "Python"), true);
  assert.equal(skillsMatch("GenAI", "Gen AI"), true);
  assert.equal(skillsMatch("Node.js", "NodeJS"), true);
  assert.equal(skillsMatch("AI", "Gen AI"), true);
  assert.equal(skillsMatch("Web Dev", "Web Development"), true);
  assert.equal(skillsMatch("Java", "JavaScript"), false);
  assert.equal(skillsMatch("C", "C++"), false);
  assert.equal(skillsMatch("Python", "Java"), false);
});

test("mergeConnectedStudents includes students from requests, sessions, and liveSessions while excluding cancelled", () => {
  const teacherId = "teacher-1";
  const students = mergeConnectedStudents({
    myId: teacherId,
    requests: [
      {
        from_user_id: "santhosh-id",
        from_user_name: "santhosh m",
        to_user_id: teacherId,
        skill: "python",
        status: "accepted",
      },
      {
        from_user_id: "cancelled-id",
        from_user_name: "Cancelled Student",
        to_user_id: teacherId,
        skill: "python",
        status: "cancelled",
      },
    ],
    sessions: [
      {
        my_role: "teacher",
        learner_id: "cancelled-id",
        skill: "python",
        status: "completed",
        other_user: { id: "cancelled-id", name: "Cancelled Student" },
      },
    ],
    liveSessions: [
      {
        my_role: "teacher",
        student_id: "gobi-id",
        skill: "python",
        status: "completed",
        effective_status: "completed",
        other_user: { id: "gobi-id", name: "Gobi V" },
      },
    ],
  });

  assert.equal(students.length, 2);
  assert.deepEqual(
    students.map((s) => ({ id: s.id, name: s.name, skills: s.skills })),
    [
      { id: "santhosh-id", name: "santhosh m", skills: ["python"] },
      { id: "gobi-id", name: "Gobi V", skills: ["python"] },
    ]
  );
});

test("resolveTeachingSkill and buildSkillOptions normalize variants to canonical teaching skill", () => {
  const teaching = [{ skill_name: "Python" }, { skill_name: "Web Development" }];
  assert.equal(resolveTeachingSkill(["python"], teaching), "Python");
  assert.equal(resolveTeachingSkill(["Web Dev"], teaching), "Web Development");

  const options = buildSkillOptions(teaching, { skills: ["python", "Web Dev"] }, "Python");
  assert.deepEqual(options, ["Python", "Web Development"]);
});

test("validateScheduleForm rejects missing fields and past date/time, accepts future date/time", () => {
  const fixedNow = new Date("2026-11-11T12:00:00");

  assert.equal(
    validateScheduleForm({
      selectedStudent: null,
      selectedSkill: "Python",
      date: "2026-11-12",
      time: "14:00",
      now: fixedNow,
    }),
    "Please fill in all fields"
  );

  assert.equal(
    validateScheduleForm({
      selectedStudent: { id: "s1" },
      selectedSkill: "Python",
      date: "2026-11-11",
      time: "11:30",
      now: fixedNow,
    }),
    "Scheduled date and time must be in the future"
  );

  assert.equal(
    validateScheduleForm({
      selectedStudent: { id: "s1" },
      selectedSkill: "Python",
      date: "2026-11-12",
      time: "14:00",
      now: fixedNow,
    }),
    null
  );
});
