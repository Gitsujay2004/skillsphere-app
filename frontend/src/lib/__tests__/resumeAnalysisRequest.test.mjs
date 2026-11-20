import test from "node:test";
import assert from "node:assert/strict";

import {
  createResumeAnalysisRequestGuard,
  resumeIdentity,
  sameResumeIdentity,
} from "../resumeAnalysisRequest.mjs";

test("a delayed response from an invalidated analysis is ignored", () => {
  const guard = createResumeAnalysisRequestGuard();
  const isCurrent = guard.start();
  guard.invalidate();

  assert.equal(isCurrent(), false);
});

test("only the newest analysis request remains current", () => {
  const guard = createResumeAnalysisRequestGuard();
  const first = guard.start();
  const second = guard.start();

  assert.equal(first(), false);
  assert.equal(second(), true);
});

test("resume identity changes when a different resume is uploaded", () => {
  const first = resumeIdentity({
    resume_id: "resume-a",
    resume_content_hash: "hash-a",
    resume_url: "/api/uploads/resumes/a.pdf",
  });
  const same = resumeIdentity({
    resume_id: "resume-a",
    resume_content_hash: "hash-a",
    resume_url: "/api/uploads/resumes/a.pdf",
  });
  const changed = resumeIdentity({
    resume_id: "resume-b",
    resume_content_hash: "hash-b",
    resume_url: "/api/uploads/resumes/b.pdf",
  });

  assert.equal(sameResumeIdentity(first, same), true);
  assert.equal(sameResumeIdentity(first, changed), false);
});
