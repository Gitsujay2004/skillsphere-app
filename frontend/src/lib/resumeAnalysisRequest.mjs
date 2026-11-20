export function createResumeAnalysisRequestGuard() {
  let token = 0;

  return {
    invalidate() {
      token += 1;
    },
    start() {
      const current = ++token;
      return () => token === current;
    },
  };
}

export function resumeIdentity(user) {
  return {
    resumeId: user?.resume_id ?? null,
    contentHash: user?.resume_content_hash ?? null,
    resumeUrl: user?.resume_url ?? null,
  };
}

export function sameResumeIdentity(left, right) {
  const a = left || {};
  const b = right || {};
  return (
    (a.resumeId ?? null) === (b.resumeId ?? null) &&
    (a.contentHash ?? null) === (b.contentHash ?? null) &&
    (a.resumeUrl ?? null) === (b.resumeUrl ?? null)
  );
}
