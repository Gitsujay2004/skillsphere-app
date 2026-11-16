import { useState, useEffect, useCallback, useRef } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card from "../ui/Card.jsx";
import Avatar from "../ui/Avatar.jsx";
import Badge, { SkillBadge, StatusBadge } from "../ui/Badge.jsx";
import Button from "../ui/Button.jsx";
import Input, { Select } from "../ui/Input.jsx";
import { SkeletonList } from "../ui/Spinner.jsx";
import EmptyState from "../ui/EmptyState.jsx";
import { Star, Sparkles, Search, Loader2, RefreshCw } from "lucide-react";

const EXPERIENCE_OPTIONS = ["Beginner", "Intermediate", "Expert"];

export default function Discover() {
  const { user } = useAuth();
  useSetTitle("Discover");
  const user_matches_key = `user_matches_${user?.id || "anon"}`;

  const [recs, setRecs] = useState(() => {
    try { return JSON.parse(sessionStorage.getItem(user_matches_key) || "[]"); } catch { return []; }
  });
  const [recsLoading, setRecsLoading] = useState(false);
  const [recsError, setRecsError] = useState("");

  const [searchParams] = useSearchParams();
  const lastSearchParam = useRef(searchParams.get("q") || "");

  const [query, setQuery] = useState(lastSearchParam.current);
  const [teachQuery, setTeachQuery] = useState("");
  const [expFilter, setExpFilter] = useState("");
  const [browseUsers, setBrowseUsers] = useState([]);
  const [browseTotal, setBrowseTotal] = useState(0);
  const [browsePage, setBrowsePage] = useState(1);
  const [browsePages, setBrowsePages] = useState(1);
  const [browseLoading, setBrowseLoading] = useState(true);

  const hasSkills = (user?.skills_teaching?.length > 0) || (user?.skills_learning?.length > 0);

  function fetchRecs(force = false) {
    if (!hasSkills) return;
    setRecsLoading(true);
    setRecsError("");
    api.findMatches(5, force)
      .then((data) => {
        const matches = data.matches || [];
        setRecs(matches);
        try { sessionStorage.setItem(user_matches_key, JSON.stringify(matches)); } catch {}
      })
      .catch((err) => setRecsError(err.message))
      .finally(() => setRecsLoading(false));
  }

  useEffect(() => {
    fetchRecs(false);
  }, [user?.id]);

  const browseRequestId = useRef(0);

  const loadBrowse = useCallback(async (page = 1) => {
    const requestId = ++browseRequestId.current;
    setBrowseLoading(true);
    try {
      const data = await api.browseUsers({
        learn: query || undefined,
        teach: teachQuery || undefined,
        experience: expFilter || undefined, page, limit: 20,
      });
      if (requestId !== browseRequestId.current) return;
      setBrowseUsers(data.users);
      setBrowseTotal(data.total);
      setBrowsePage(data.page);
      setBrowsePages(data.pages);
    } catch {
      if (requestId !== browseRequestId.current) return;
      setBrowseUsers([]);
    } finally {
      if (requestId === browseRequestId.current) setBrowseLoading(false);
    }
  }, [query, teachQuery, expFilter]);

  useEffect(() => { loadBrowse(1); }, [loadBrowse]);

  useEffect(() => {
    const q = searchParams.get("q") || "";
    if (q !== lastSearchParam.current) {
      lastSearchParam.current = q;
      setQuery(q);
    }
  }, [searchParams]);

  function handleSearch(e) {
    e.preventDefault();
    loadBrowse(1);
  }

  function clearFilters() { setQuery(""); setTeachQuery(""); setExpFilter(""); }

  return (
    <div className="space-y-8">
      {/* Page Header */}
      <div className="animate-slide-up">
        <h1 className="page-title mb-2">Discover</h1>
        <p className="page-subtitle">Find the perfect teacher or learning partner based on your skills and interests.</p>
      </div>

      {/* AI Recommendations */}
      <section className="animate-slide-up">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <h2 className="section-title flex items-center gap-2.5">
            <span className="w-8 h-8 rounded-lg bg-brand-100 dark:bg-brand-900/30 flex items-center justify-center">
              <Star size={18} />
            </span>
            AI Recommended
          </h2>

          {recs.length > 0 && (
            <Button
              variant="primary"
              size="sm"
              onClick={() => fetchRecs(true)}
              disabled={recsLoading}
              aria-label="Refresh AI matches"
              title="Refresh AI recommendations"
            >
              {recsLoading ? (
                <RefreshCw size={14} className="animate-spin" />
              ) : (
                <Sparkles size={14} />
              )}
              {recsLoading ? "Finding Matches..." : "Refresh Matches"}
            </Button>
          )}
        </div>

        {recsLoading && (
          <Card className="p-6 text-center">
            <Loader2 size={20} className="animate-spin mx-auto mb-2 text-brand-500" />
            <p className="text-sm font-medium text-stone-600 dark:text-stone-400">Finding your best matches...</p>
          </Card>
        )}

        {!recsLoading && recsError && (
          <Card className="p-6 text-center">
            <p className="text-sm text-stone-500 dark:text-stone-400 mb-3">{recsError}</p>
            <Button variant="primary" size="sm" onClick={() => fetchRecs(false)} disabled={!hasSkills}>Try Again</Button>
          </Card>
        )}

        {!recsLoading && !recsError && recs.length === 0 && (
          <Card className="p-6 text-center">
            {!hasSkills ? (
              <EmptyState
                icon={<Sparkles size={40} className="text-stone-300 dark:text-stone-600" />}
                title="No recommendations yet"
                description="Add skills to teach or learn to get AI-powered recommendations."
              />
            ) : (
              <>
                <EmptyState
                  icon={<Sparkles size={40} className="text-stone-300 dark:text-stone-600" />}
                  title="Discover your best matches"
                  description="Click below to get AI-powered match recommendations based on your skills and interests."
                />
                <Button variant="primary" size="sm" onClick={() => fetchRecs(false)} className="mt-3" disabled={recsLoading}>
                  {recsLoading ? <Loader2 size={14} className="animate-spin mr-1.5" /> : null}
                  {recsLoading ? "Finding matches..." : "Get AI Recommendations"}
                </Button>
              </>
            )}
          </Card>
        )}

        {!recsLoading && recs.length > 0 && (
          <>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {recs.map((m) => (
                <Link key={m.user_id} to={`/profile/${m.user_id}`} className="block">
                  <Card interactive className="p-4 h-full shadow-premium hover:shadow-premium-hover transition-all duration-300">
                    <div className="flex items-start gap-3">
                      <Avatar src={m.profile_photo} name={m.name} size="md" />
                      <div className="min-w-0">
                        <h3 className="card-title truncate">{m.name}</h3>
                        <p className="text-xs text-stone-500 dark:text-stone-400 truncate">{m.location}</p>
                      </div>
                    </div>
                    <div className="mt-3 flex items-center gap-2">
                      <StatusBadge status={m.experience_level} />
                      <span className="text-xs font-bold bg-gradient-to-r from-brand-500 to-indigo-500 bg-clip-text text-transparent">{Math.round(m.score)}% match</span>
                    </div>
                    <p className="text-xs text-stone-500 dark:text-stone-400 mt-2 line-clamp-2">{m.reason}</p>
                  </Card>
                </Link>
              ))}
            </div>
          </>
        )}
      </section>

      {/* Search & Filter */}
      <section className="animate-slide-up">
        <h2 className="section-title flex items-center gap-2.5 mb-4">
          <span className="w-8 h-8 rounded-lg bg-coral-100 dark:bg-coral-900/30 flex items-center justify-center">
            <Search size={18} />
          </span>
          Browse Users
        </h2>

        <Card className="p-5 mb-6 shadow-premium">
          <form onSubmit={handleSearch} className="space-y-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <Input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Skill you want to learn (e.g. Python, Guitar)..."
                />
                <p className="text-xs text-stone-400 dark:text-stone-500 mt-1.5">
                  Shows teachers who can teach the skill you type — matched against their skills, not your profile.
                </p>
              </div>
              <div>
                <Input
                  value={teachQuery}
                  onChange={(e) => setTeachQuery(e.target.value)}
                  placeholder="Skill you can teach (e.g. Python, Guitar)..."
                />
                <p className="text-xs text-stone-400 dark:text-stone-500 mt-1.5">
                  Shows people who want to learn the skill you type — matched against what you can teach.
                </p>
              </div>
            </div>

            <div className="flex flex-wrap gap-3 items-center">
              <Button type="submit" variant="coral">Search</Button>
              <div className="w-full sm:w-40">
                <Select value={expFilter} onChange={(e) => setExpFilter(e.target.value)}>
                  <option value="">All levels</option>
                  {EXPERIENCE_OPTIONS.map((l) => <option key={l} value={l}>{l}</option>)}
                </Select>
              </div>
              {(query || teachQuery || expFilter) && (
                <Button variant="ghost" size="sm" onClick={clearFilters}>Clear</Button>
              )}
                <span className="text-xs text-stone-400 dark:text-stone-500 ml-auto font-medium">
                {browseTotal} user{browseTotal !== 1 ? "s" : ""}
              </span>
            </div>
          </form>
        </Card>

        {browseLoading && (
          <SkeletonList count={4} />
        )}

        {!browseLoading && browseUsers.length === 0 && (
          <Card className="p-6">
            <EmptyState
              icon={<Search size={40} className="text-stone-300 dark:text-stone-600" />}
              title="No users found"
              description="Try adjusting your filters or search query."
            />
          </Card>
        )}

        {!browseLoading && browseUsers.length > 0 && (
          <>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {browseUsers.map((u) => (
                <Link key={u.id} to={`/profile/${u.id}${query.trim() ? `?learn=${encodeURIComponent(query.trim())}` : ""}`} className="block">
                  <Card interactive className="p-4 h-full shadow-premium hover:shadow-premium-hover transition-all duration-300">
                    <div className="flex items-start gap-3 mb-3">
                      <Avatar src={u.profile_photo} name={u.name} size="lg" />
                      <div className="min-w-0">
                      <h3 className="card-title truncate">{u.name}</h3>
                      <p className="text-xs text-stone-500 dark:text-stone-400 truncate">{u.location}</p>
                      </div>
                    </div>

                    {(u.skills_teaching?.length > 0 || u.skills_learning?.length > 0) && (
                      <div className="space-y-2 mb-3">
                        {u.skills_teaching?.length > 0 && (
                          <div>
                            <p className="text-[10px] uppercase tracking-wide font-semibold text-stone-400 dark:text-stone-500 mb-1">Teaches</p>
                            <div className="flex flex-wrap gap-1.5">
                              {u.skills_teaching.map((s) => <SkillBadge key={s.skill_name} name={s.skill_name} />)}
                            </div>
                          </div>
                        )}
                        {u.skills_learning?.length > 0 && (
                          <div>
                            <p className="text-[10px] uppercase tracking-wide font-semibold text-stone-400 dark:text-stone-500 mb-1">Wants to learn</p>
                            <div className="flex flex-wrap gap-1.5">
                              {u.skills_learning.map((s) => <SkillBadge key={s} name={s} />)}
                            </div>
                          </div>
                        )}
                      </div>
                    )}

                    <div className="flex items-center gap-3 text-xs text-stone-500 dark:text-stone-400">
                      <StatusBadge status={u.experience_level} />
                      {u.rating_avg != null && (
                        <span className="text-amber-600 dark:text-amber-400 font-bold flex items-center gap-1">
                          <Star size={14} className="text-amber-400 fill-amber-400" />
                          {u.rating_avg}/5
                        </span>
                      )}
                    </div>
                  </Card>
                </Link>
              ))}
            </div>

            {browsePages > 1 && (
              <div className="flex items-center justify-center gap-4 mt-8">
                <Button variant="secondary" size="sm" onClick={() => loadBrowse(browsePage - 1)} disabled={browsePage <= 1}>
                  Prev
                </Button>
                <span className="text-sm text-stone-500 dark:text-stone-400 font-medium">
                  Page {browsePage} of {browsePages}
                </span>
                <Button variant="secondary" size="sm" onClick={() => loadBrowse(browsePage + 1)} disabled={browsePage >= browsePages}>
                  Next
                </Button>
              </div>
            )}
          </>
        )}
      </section>
    </div>
  );
}
