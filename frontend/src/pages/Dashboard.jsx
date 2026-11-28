import { useState, useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Avatar from "../ui/Avatar.jsx";
import Card from "../ui/Card.jsx";
import Spinner from "../ui/Spinner.jsx";
import EmptyState from "../ui/EmptyState.jsx";
import { SkeletonStats, SkeletonBanner } from "../ui/Spinner.jsx";
import { formatDateTime, parseUTCDate } from "../lib/dateUtils.js";
import { BookOpen, GraduationCap, Calendar, Star, ArrowRight, BarChart3, PieChart, Sparkles, Lightbulb, Flame, Zap, Clock, TrendingUp, Video, Send, Inbox, MessageSquare, FileText } from "lucide-react";

const STAT_ICONS = {
  teaching: {
    bg: "bg-brand-100 dark:bg-brand-900/30",
    text: "text-brand-600 dark:text-brand-400",
    Icon: BookOpen,
  },
  learning: {
    bg: "bg-mint-100 dark:bg-mint-900/30",
    text: "text-mint-600 dark:text-mint-400",
    Icon: GraduationCap,
  },
  sessions: {
    bg: "bg-coral-100 dark:bg-coral-900/30",
    text: "text-coral-600 dark:text-coral-400",
    Icon: Calendar,
  },
  skills: {
    bg: "bg-amber-100 dark:bg-amber-900/30",
    text: "text-amber-600 dark:text-amber-400",
    Icon: Star,
  },
};

const CATEGORY_COLORS = {
  Programming: "bg-brand-100 text-brand-700 dark:bg-brand-900/30 dark:text-brand-300",
  "Web Development": "bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300",
  Database: "bg-sky-100 text-sky-700 dark:bg-sky-900/30 dark:text-sky-300",
  "Data Science": "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300",
  Design: "bg-rose-100 text-rose-700 dark:bg-rose-900/30 dark:text-rose-300",
  default: "bg-stone-100 text-stone-600 dark:bg-stone-800 dark:text-stone-300",
};

function getCategoryColor(category) {
  if (!category) return CATEGORY_COLORS.default;
  for (const [key, val] of Object.entries(CATEGORY_COLORS)) {
    if (key !== "default" && category.toLowerCase().includes(key.toLowerCase())) return val;
  }
  return CATEGORY_COLORS.default;
}

const ACTIVITY_CONFIG = {
  session_completed: {
    Icon: GraduationCap,
    color: "bg-brand-100 dark:bg-brand-900/30 text-brand-600 dark:text-brand-400",
  },
  session_scheduled: {
    Icon: Calendar,
    color: "bg-brand-100 dark:bg-brand-900/30 text-brand-600 dark:text-brand-400",
  },
  live_session_scheduled: {
    Icon: Calendar,
    color: "bg-mint-100 dark:bg-mint-900/30 text-mint-600 dark:text-mint-400",
  },
  live_session_completed: {
    Icon: Video,
    color: "bg-coral-100 dark:bg-coral-900/30 text-coral-600 dark:text-coral-400",
  },
  request_sent: {
    Icon: Send,
    color: "bg-amber-100 dark:bg-amber-900/30 text-amber-600 dark:text-amber-400",
  },
  request_received: {
    Icon: Inbox,
    color: "bg-violet-100 dark:bg-violet-900/30 text-violet-600 dark:text-violet-400",
  },
  message_sent: {
    Icon: MessageSquare,
    color: "bg-sky-100 dark:bg-sky-900/30 text-sky-600 dark:text-sky-400",
  },
  message_received: {
    Icon: MessageSquare,
    color: "bg-indigo-100 dark:bg-indigo-900/30 text-indigo-600 dark:text-indigo-400",
  },
  resume_analyzed: {
    Icon: FileText,
    color: "bg-emerald-100 dark:bg-emerald-900/30 text-emerald-600 dark:text-emerald-400",
  },
  default: {
    Icon: Clock,
    color: "bg-stone-100 dark:bg-stone-800 text-stone-500 dark:text-stone-400",
  },
};

function formatTimeAgo(dateStr) {
  if (!dateStr) return "";
  const diff = Date.now() - parseUTCDate(dateStr).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "Just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  if (days < 7) return `${days}d ago`;
  return parseUTCDate(dateStr).toLocaleDateString();
}

function WelcomeBanner({ user }) {
  const firstName = user?.name?.split(" ")[0] || "User";
  return (
    <div className="relative bg-gradient-to-br from-indigo-600 via-brand-500 to-violet-500 rounded-3xl p-5 sm:p-8 overflow-hidden shadow-lg shadow-brand-500/15">
      <div className="pointer-events-none absolute top-[-40px] right-[-40px] w-[200px] h-[200px] bg-white/10 rounded-full" aria-hidden="true" />
      <div className="pointer-events-none absolute bottom-[-60px] right-[120px] w-[120px] h-[120px] bg-white/5 rounded-full" aria-hidden="true" />
      <div className="pointer-events-none absolute top-[20px] right-[280px] w-[60px] h-[60px] bg-white/10 rounded-full" aria-hidden="true" />

      <div className="relative flex items-center justify-between gap-6">
        <div className="w-full max-w-md">
          <h2 className="font-display text-xl sm:text-2xl font-bold text-white mb-2">
            Welcome back, {firstName}
          </h2>
          <p className="text-white/80 text-sm leading-relaxed">
            Ready to continue your learning journey? You have new matches waiting and skills to explore.
          </p>
          <Link
            to="/discover"
            className="mt-4 w-full sm:w-auto inline-flex items-center justify-center gap-2 bg-white/20 hover:bg-white/30 text-white text-sm font-medium px-5 py-2.5 min-h-[44px] rounded-xl backdrop-blur-sm transition-all duration-200 hover:shadow-lg hover:shadow-white/10"
          >
            Explore Skills
            <ArrowRight size={18} />
          </Link>
        </div>

        <div className="hidden lg:flex items-end gap-3 relative flex-shrink-0">
          <div className="relative w-44 h-32">
            <div className="absolute bottom-0 w-full h-24 bg-white/20 rounded-t-xl backdrop-blur-sm border border-white/30 flex items-center justify-center">
              <div className="w-16 h-16 rounded-lg bg-white/30 flex items-center justify-center">
                <GraduationCap size={48} className="text-white/20" />
              </div>
            </div>
            <div className="absolute bottom-[-6px] left-1/2 -translate-x-1/2 w-[120%] h-2 bg-white/15 rounded-b-lg" />
          </div>
          <div className="absolute top-[-10px] right-[-20px] w-14 h-14 rounded-xl bg-white/20 backdrop-blur-sm flex items-center justify-center border border-white/30">
            <BarChart3 size={48} className="text-white/20" />
          </div>
          <div className="absolute bottom-[40px] right-[-40px] w-12 h-12 rounded-full bg-white/20 backdrop-blur-sm flex items-center justify-center border border-white/30">
            <PieChart size={48} className="text-white/20" />
          </div>
        </div>
      </div>
    </div>
  );
}

function StatCard({ iconKey, label, value, caption }) {
  const icon = STAT_ICONS[iconKey];
  return (
    <div className="bg-white dark:bg-stone-800 rounded-3xl p-4 sm:p-5 shadow-premium border border-stone-100 dark:border-stone-700/50 hover:shadow-premium-hover hover:-translate-y-0.5 transition-all duration-200">
      <div className="flex flex-col items-start gap-2.5 sm:flex-row sm:items-center sm:gap-4">
        <div className={`w-10 h-10 sm:w-12 sm:h-12 rounded-xl ${icon.bg} flex items-center justify-center flex-shrink-0`}>
          <icon.Icon className={`${icon.text} w-5 h-5 sm:w-6 sm:h-6`} />
        </div>
        <div className="min-w-0 w-full">
          <p className="text-[11px] sm:text-xs font-medium text-stone-400 dark:text-stone-500 uppercase tracking-wider truncate">{label}</p>
          <p className="text-2xl sm:text-3xl font-display font-bold text-stone-900 dark:text-stone-100 mt-0.5 leading-tight">{value}</p>
          {caption && <p className="text-xs text-stone-400 dark:text-stone-500 mt-0.5 truncate">{caption}</p>}
        </div>
      </div>
    </div>
  );
}

function RecommendedCard({ match }) {
  return (
    <Link
      to={`/profile/${match.user_id}`}
      className="w-[236px] flex-shrink-0 snap-start sm:w-full sm:flex-shrink card-interactive p-4 sm:p-5 flex flex-col"
    >
      <div className="w-11 h-11 sm:w-12 sm:h-12 rounded-xl bg-brand-100 dark:bg-brand-900/30 flex items-center justify-center mb-3">
        <GraduationCap size={24} className="text-brand-500 dark:text-brand-400" />
      </div>
      <h3 className="font-semibold text-stone-900 dark:text-stone-100 text-sm truncate">{match.name}</h3>
      <span className={`inline-block self-start max-w-full truncate mt-2 text-xs font-medium px-2.5 py-1 rounded-full ${getCategoryColor(match.skill || match.experience_level)}`}>
        {match.skill || match.experience_level || "Skill"}
      </span>
      <div className="flex items-center gap-2 mt-3">
        <div className="flex -space-x-2 flex-shrink-0">
          <div className="w-6 h-6 rounded-full bg-brand-200 dark:bg-brand-800 border-2 border-white dark:border-stone-800" />
          <div className="w-6 h-6 rounded-full bg-mint-200 dark:bg-mint-800 border-2 border-white dark:border-stone-800" />
        </div>
        <span className="text-xs text-stone-400 dark:text-stone-500">{Math.round(match.score)}% match</span>
      </div>
      <span className="mt-auto pt-3 block">
        <span className="block w-full text-center text-sm font-medium text-brand-600 dark:text-brand-400 border border-brand-200 dark:border-brand-800 rounded-xl py-2 hover:bg-brand-50 dark:hover:bg-brand-900/20 transition-colors">
          View Skill
        </span>
      </span>
    </Link>
  );
}

function ActivityItem({ Icon, color, text, time, engagementScore }) {
  const normalizedScore =
    engagementScore != null && engagementScore <= 10 && engagementScore > 0
      ? engagementScore * 10
      : engagementScore;

  return (
    <div className="flex items-start gap-3 py-3">
      <div className={`w-9 h-9 rounded-lg ${color} flex items-center justify-center flex-shrink-0 mt-0.5`}>
        <Icon size={20} />
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex items-start justify-between gap-2">
          <p className="text-sm font-medium text-stone-900 dark:text-stone-100 line-clamp-2 sm:truncate">{text}</p>
          {normalizedScore != null && (
            <span className={`flex-shrink-0 mt-0.5 text-[10px] font-bold px-1.5 py-0.5 rounded-full ${
              normalizedScore >= 70
                ? "bg-mint-100 dark:bg-mint-900/30 text-mint-700 dark:text-mint-400"
                : normalizedScore >= 40
                ? "bg-amber-100 dark:bg-amber-900/30 text-amber-700 dark:text-amber-400"
                : "bg-rose-100 dark:bg-rose-900/30 text-rose-700 dark:text-rose-400"
            }`}>
              {Math.round(normalizedScore)}%
            </span>
          )}
        </div>
        <p className="text-xs text-stone-400 dark:text-stone-500 mt-0.5">{formatTimeAgo(time)}</p>
      </div>
    </div>
  );
}

function TopCategoryBar({ name, count, max, color }) {
  const pct = max > 0 ? Math.round((count / max) * 100) : 0;
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-medium text-stone-700 dark:text-stone-200 truncate">{name}</span>
        <span className="text-xs text-stone-400 dark:text-stone-500 flex-shrink-0 whitespace-nowrap">{count} sessions</span>
      </div>
      <div className="w-full h-2.5 bg-stone-100 dark:bg-stone-700 rounded-full overflow-hidden">
        <div className={`h-full rounded-full ${color} transition-all duration-500`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

export default function Dashboard() {
  const { user } = useAuth();
  useSetTitle("Dashboard");
  const skillSignature = [
    ...(user?.skills_teaching || []).map((s) => s?.skill_name || s || ""),
    ...(user?.skills_learning || []),
  ].map((s) => String(s).trim().toLowerCase()).sort().join("|");
  const user_matches_key = `user_matches_${user?.id || "anon"}_${skillSignature}`;
  const dashboard_recs_key = `dashboard_recs_${user?.id || "anon"}_${skillSignature}`;
  const [matches, setMatches] = useState(() => {
    try { return JSON.parse(sessionStorage.getItem(user_matches_key) || "[]"); } catch { return []; }
  });
  const [matchesLoading, setMatchesLoading] = useState(false);
  const [stats, setStats] = useState(null);
  const [statsLoading, setStatsLoading] = useState(true);
  const [history, setHistory] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [recs, setRecs] = useState(() => {
    try { const v = sessionStorage.getItem(dashboard_recs_key); return v ? JSON.parse(v) : null; } catch { return null; }
  });
  const [recsLoading, setRecsLoading] = useState(false);
  const [recsRefreshing, setRecsRefreshing] = useState(false);
  const [upcomingLive, setUpcomingLive] = useState([]);
  const [upcomingLiveLoading, setUpcomingLiveLoading] = useState(true);
  const [liveSessionsMap, setLiveSessionsMap] = useState({});

  const teachCount = user?.skills_teaching?.length || 0;
  const learnCount = user?.skills_learning?.length || 0;
  const learningCount = learnCount;

  const userId = user?.id || "anon";
  const prevUserIdRef = useRef(userId);

  useEffect(() => {
    // Re-fetch whenever the dashboard mounts or the logged-in account
    // switches. Per-user state is reset first so another account's numbers
    // never linger on screen while the fresh data loads.
    const SIX_H = 6 * 60 * 60 * 1000;
    const nowTs = Date.now();
    if (prevUserIdRef.current !== userId) {
      prevUserIdRef.current = userId;
      setStats(null);
      setStatsLoading(true);
      setHistory([]);
      setHistoryLoading(true);
      setUpcomingLive([]);
      setUpcomingLiveLoading(true);
      setLiveSessionsMap({});
      setMatches([]);
      setMatchesLoading(false);
      setRecs(null);
    }

    api.getSessionStats()
      .then((data) => setStats(data))
      .catch(() => {})
      .finally(() => setStatsLoading(false));

    api.getActivity()
      .then((data) => setHistory(data.activity || []))
      .catch(() => setHistory([]))
      .finally(() => setHistoryLoading(false));

    api.getUpcomingLiveSessions()
      .then((data) => setUpcomingLive(data.live_sessions || []))
      .catch(() => setUpcomingLive([]))
      .finally(() => setUpcomingLiveLoading(false));

    api.listLiveSessions()
      .then((data) => {
        const map = {};
        (data.live_sessions || []).forEach((ls) => {
          if (ls.engagement_score != null) {
            map[ls.skill + "|" + ls.other_user?.name] = ls;
          }
        });
        setLiveSessionsMap(map);
      })
      .catch(() => {});

    // Auto-load recommendations (cache-first, revalidate if stale >6h)
    try {
      const ts = Number(sessionStorage.getItem(dashboard_recs_key + "_ts") || "0");
      const isStale = !ts || (nowTs - ts) > SIX_H;
      if (!recs || isStale) {
        fetchRecs();
      }
    } catch {
      if (!recs) fetchRecs();
    }

    // Auto-load matches (cache-first, revalidate if stale >6h)
    if (hasSkills) {
      try {
        const ts = Number(sessionStorage.getItem(user_matches_key + "_ts") || "0");
        const isStale = !ts || (nowTs - ts) > SIX_H;
        const cached = sessionStorage.getItem(user_matches_key);
        if (!cached || isStale) fetchMatches(false);
      } catch {
        fetchMatches(false);
      }
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userId, skillSignature]);

  const hasSkills = teachCount > 0 || learnCount > 0;

  const fetchMatches = (force = false) => {
    if (!hasSkills) return;
    setMatchesLoading(true);
    api.findMatches(5, force)
      .then((data) => {
        const m = data.matches || [];
        setMatches(m);
        try {
          sessionStorage.setItem(user_matches_key, JSON.stringify(m));
          sessionStorage.setItem(user_matches_key + "_ts", String(Date.now()));
        } catch {}
      })
      .catch(() => {})
      .finally(() => setMatchesLoading(false));
  };

  const fetchRecs = () => {
    setRecsLoading(true);
    api.getRecommendations()
      .then((data) => {
        setRecs(data);
        try {
          sessionStorage.setItem(dashboard_recs_key, JSON.stringify(data));
          sessionStorage.setItem(dashboard_recs_key + "_ts", String(Date.now()));
        } catch {}
      })
      .catch(() => setRecs(null))
      .finally(() => setRecsLoading(false));
  };

  const handleRefreshRecs = async () => {
    setRecsRefreshing(true);
    try {
      const data = await api.refreshRecommendations();
      setRecs(data);
      try { sessionStorage.setItem(dashboard_recs_key, JSON.stringify(data)); } catch {}
    } catch {} finally { setRecsRefreshing(false); }
  };

  const categories = [
    { name: "Programming", count: 3, color: "bg-brand-500" },
    { name: "Web Development", count: 2, color: "bg-blue-500" },
    { name: "Data Science", count: 1, color: "bg-emerald-500" },
  ];
  const maxCat = Math.max(...categories.map(c => c.count), 1);

  return (
    <div className="space-y-6 sm:space-y-8">
      <WelcomeBanner user={user} />

      {statsLoading ? (
        <SkeletonStats />
      ) : (
        <div className="grid gap-3 sm:gap-4 grid-cols-1 min-[340px]:grid-cols-2 lg:grid-cols-4">
          <StatCard iconKey="teaching" label="Teaching" value={teachCount} caption={teachCount === 0 ? "Add your first skill" : ""} />
          <StatCard iconKey="learning" label="Learning" value={learningCount} caption={learningCount === 0 ? "Add learning goals" : ""} />
          <StatCard iconKey="sessions" label="Sessions" value={stats ? stats.total_sessions_completed : "—"} caption={stats ? `${stats.sessions_completed_as_learner} as learner, ${stats.sessions_completed_as_teacher} as teacher` : ""} />
          <StatCard iconKey="skills" label="Skills Acquired" value={stats ? stats.skills_learned_count : "—"} caption={stats?.skills_learned?.length > 0 ? stats.skills_learned.join(", ") : ""} />
        </div>
      )}

      {!upcomingLiveLoading && upcomingLive.length > 0 && (
        <section className="animate-slide-up">
          <div className="flex items-center justify-between gap-2 mb-3 sm:mb-4">
            <h2 className="section-title flex items-center gap-2.5">
              <span className="w-8 h-8 rounded-lg bg-mint-100 dark:bg-mint-900/30 flex items-center justify-center flex-shrink-0">
                <Video size={18} className="text-mint-500 dark:text-mint-400" />
              </span>
              Upcoming Live Sessions
            </h2>
          </div>
          <Card className="divide-y divide-stone-100 dark:divide-stone-700/50 overflow-hidden">
            {upcomingLive.map((ls) => (
              <Link
                key={ls.id}
                to={`/classroom/${ls.id}`}
                className="flex items-center justify-between gap-3 px-4 sm:px-5 py-3.5 hover:bg-stone-50 dark:hover:bg-stone-800/60 transition-colors duration-200"
              >
                <div className="flex items-center gap-3 min-w-0 flex-1">
                  <Avatar src={ls.other_user?.profile_photo} name={ls.other_user?.name} size="sm" />
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-stone-900 dark:text-stone-100 truncate">
                      {ls.skill} with {ls.other_user?.name}
                    </p>
                    <p className="text-xs text-stone-500 dark:text-stone-400 truncate">
                      {ls.my_role} · {formatDateTime(ls.scheduled_time).full}
                    </p>
                  </div>
                </div>
                <span className={`text-xs font-medium px-2.5 py-1 rounded-full flex-shrink-0 whitespace-nowrap ${
                  ls.status === "live"
                    ? "bg-mint-100 dark:bg-mint-900/30 text-mint-700 dark:text-mint-400"
                    : "bg-brand-100 dark:bg-brand-900/30 text-brand-700 dark:text-brand-400"
                }`}>
                  {ls.status === "live" ? "Join Now" : "Join"}
                </span>
              </Link>
            ))}
          </Card>
        </section>
      )}

      <section className="animate-slide-up" style={{ animationDelay: "0.1s" }}>
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 mb-3 sm:mb-4">
          <h2 className="section-title flex items-center gap-2.5">
            <span className="w-8 h-8 rounded-lg bg-brand-100 dark:bg-brand-900/30 flex items-center justify-center flex-shrink-0">
              <Star size={18} className="text-brand-500 dark:text-brand-400" />
            </span>
            Recommended for You
          </h2>
          <div className="flex items-center gap-2.5">
            {!matchesLoading && matches.length > 0 && (
              <>
                <button
                  onClick={() => fetchMatches(true)}
                  className="py-1 text-sm text-brand-600 dark:text-brand-400 font-medium hover:text-brand-700 dark:hover:text-brand-300 transition-colors whitespace-nowrap"
                >
                  Refresh Matches
                </button>
                <span className="text-stone-300 dark:text-stone-600 select-none" aria-hidden="true">|</span>
              </>
            )}
            <Link to="/discover" className="py-1 text-sm text-brand-600 dark:text-brand-400 font-medium hover:text-brand-700 dark:hover:text-brand-300 transition-colors whitespace-nowrap">
              View all →
            </Link>
          </div>
        </div>

        {matchesLoading && (
          <div className="bg-white dark:bg-stone-800 rounded-3xl p-6 sm:p-8 text-center border border-stone-100 dark:border-stone-700/50">
            <Spinner size="lg" className="mx-auto mb-3" />
            <p className="text-sm font-medium text-stone-600 dark:text-stone-400">Finding your best matches...</p>
          </div>
        )}

        {!matchesLoading && matches.length === 0 && (
          <Card className="p-4 sm:p-6">
            <EmptyState
              className="!py-8 !px-3 sm:!py-12 sm:!px-6"
              icon={
                <Sparkles size={40} className="text-stone-300 dark:text-stone-600" />
              }
              title="No recommendations yet"
              description="Add skills to teach or learn to get AI-powered match recommendations tailored for you."
              action={
                !hasSkills ? (
                  <Link to="/skills" className="btn-primary">Add Your Skills</Link>
                ) : (
                  <button onClick={() => fetchMatches(false)} className="btn-primary">Find My Matches</button>
                )
              }
            />
          </Card>
        )}

        {!matchesLoading && matches.length > 0 && (
          <div className="flex overflow-x-auto snap-x snap-mandatory scroll-pl-4 gap-3 pt-1 pb-2 -mt-1 -mx-4 px-4 sm:mx-0 sm:px-0 sm:pt-0 sm:pb-0 sm:mt-0 sm:overflow-visible sm:grid sm:gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {matches.map((m) => (
              <RecommendedCard key={m.user_id} match={m} />
            ))}
          </div>
        )}
      </section>

      <div className="grid gap-6 lg:grid-cols-5">
        <section className="lg:col-span-3 space-y-4 sm:space-y-5 min-w-0">
          <div className="flex items-center justify-between gap-2">
            <h2 className="section-title flex items-center gap-2.5 min-w-0">
              <span className="w-8 h-8 rounded-lg bg-amber-100 dark:bg-amber-900/30 flex items-center justify-center flex-shrink-0">
                <Lightbulb size={18} className="text-amber-500 dark:text-amber-400" />
              </span>
              <span className="truncate">Learning Insights</span>
            </h2>
            <button
              onClick={handleRefreshRecs}
              disabled={recsRefreshing}
              className="py-1 text-sm text-brand-600 dark:text-brand-400 font-medium hover:text-brand-700 dark:hover:text-brand-300 transition-colors disabled:opacity-50 flex-shrink-0 whitespace-nowrap"
            >
              {recsRefreshing ? "Refreshing..." : "Refresh"}
            </button>
          </div>

          {recsLoading && (
            <Card className="p-6 sm:p-8 text-center">
              <Spinner size="lg" className="mx-auto mb-3" />
              <p className="text-sm text-stone-500 dark:text-stone-400">Analyzing your learning journey...</p>
            </Card>
          )}

          {!recsLoading && !recs && (
            <Card className="p-4 sm:p-6">
              <EmptyState
                className="!py-8 !px-3 sm:!py-12 sm:!px-6"
                icon={
                  <Lightbulb size={40} className="text-stone-300 dark:text-stone-600" />
                }
                title="Unlock learning insights"
                description="Get AI-powered insights about your learning journey and personalized recommendations."
                action={
                  <button onClick={fetchRecs} className="btn-primary">Load Insights</button>
                }
              />
            </Card>
          )}

          {!recsLoading && recs && (
            <>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 sm:gap-4">
                <div className="bg-white dark:bg-stone-800 rounded-3xl p-4 sm:p-5 border border-stone-100 dark:border-stone-700/50 shadow-premium hover:shadow-premium-hover hover:-translate-y-0.5 transition-all duration-200">
                  <p className="text-xs font-medium text-stone-400 dark:text-stone-500 uppercase tracking-wider">Learning Streak</p>
                  <div className="flex items-center gap-2 mt-2">
                    <Flame size={20} className="text-coral-500 flex-shrink-0" />
                    <p className="text-3xl sm:text-4xl font-display font-bold text-stone-900 dark:text-stone-100">
                      {stats?.total_sessions_completed || 0}
                    </p>
                  </div>
                  <p className="text-xs text-stone-400 dark:text-stone-500 mt-1">sessions completed</p>
                </div>
                <div className="bg-white dark:bg-stone-800 rounded-3xl p-4 sm:p-5 border border-stone-100 dark:border-stone-700/50 shadow-premium hover:shadow-premium-hover hover:-translate-y-0.5 transition-all duration-200 flex items-center gap-3.5 sm:gap-4">
                  <div className="relative w-14 h-14 sm:w-16 sm:h-16 flex-shrink-0">
                    <svg className="w-14 h-14 sm:w-16 sm:h-16 -rotate-90" viewBox="0 0 64 64">
                      <circle cx="32" cy="32" r="28" fill="none" stroke="currentColor" strokeWidth="6" className="text-stone-100 dark:text-stone-700" />
                      <circle cx="32" cy="32" r="28" fill="none" stroke="currentColor" strokeWidth="6" strokeDasharray="176" strokeDashoffset={176 - (176 * (stats?.total_sessions_completed || 0)) / Math.max(stats?.total_sessions_completed || 1, 10)} strokeLinecap="round" className="text-brand-500 dark:text-brand-400 transition-all duration-500" />
                    </svg>
                    <span className="absolute inset-0 flex items-center justify-center text-sm font-bold text-stone-900 dark:text-stone-100">
                      {stats?.total_sessions_completed || 0}
                    </span>
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-label">Weekly Progress</p>
                    <p className="text-xl sm:text-2xl font-display font-bold text-stone-900 dark:text-stone-100 mt-0.5 truncate">
                      {stats?.total_sessions_completed || 0} sessions
                    </p>
                  </div>
                </div>
              </div>

              <Card className="p-4 sm:p-5 space-y-4">
                <h3 className="card-title">Top Categories</h3>
                {categories.map((cat) => (
                  <TopCategoryBar key={cat.name} name={cat.name} count={cat.count} max={maxCat} color={cat.color} />
                ))}
              </Card>

              {recs.learning_path && recs.learning_path.length > 0 && (
                <Card className="p-4 sm:p-5">
                  <h3 className="card-title mb-3">Recommended Next Skills</h3>
                  <div className="space-y-3">
                    {recs.learning_path.slice(0, 3).map((item, i) => (
                      <div key={i} className="flex items-start gap-3">
                        <span className="w-6 h-6 rounded-full bg-brand-100 dark:bg-brand-900/40 text-brand-600 dark:text-brand-400 text-xs font-bold flex items-center justify-center flex-shrink-0 mt-0.5">
                          {i + 1}
                        </span>
                        <div className="min-w-0 flex-1">
                          <p className="text-sm font-medium text-stone-900 dark:text-stone-100 break-words">{item.skill_name}</p>
                          <p className="text-xs text-stone-500 dark:text-stone-400 break-words">{item.reason}</p>
                        </div>
                      </div>
                    ))}
                  </div>
                </Card>
              )}

              {recs.growth_summary && (
                <div className="bg-gradient-to-r from-brand-50 via-mint-50 to-coral-50 dark:from-brand-950/40 dark:via-mint-950/40 dark:to-coral-950/40 border border-brand-200/50 dark:border-brand-800/50 rounded-3xl p-4 sm:p-5">
                  <h3 className="card-title mb-2">Your Growth Summary</h3>
                  <p className="text-sm text-stone-700 dark:text-stone-300 leading-relaxed">{recs.growth_summary}</p>
                </div>
              )}
            </>
          )}
        </section>

        <section className="lg:col-span-2 min-w-0">
          <h2 className="section-title flex items-center gap-2.5 mb-3 sm:mb-4">
            <span className="w-8 h-8 rounded-lg bg-emerald-100 dark:bg-emerald-900/30 flex items-center justify-center flex-shrink-0">
              <Zap size={18} className="text-emerald-500 dark:text-emerald-400" />
            </span>
            Recent Activity
          </h2>

          <Card className="divide-y divide-stone-100 dark:divide-stone-700/50 overflow-hidden">
            {historyLoading && (
              <div className="p-6 text-center">
                <Spinner className="mx-auto" />
              </div>
            )}

            {!historyLoading && history.length === 0 && (
              <div className="p-4 sm:p-8">
                <EmptyState
                  className="!py-8 !px-3 sm:!py-12 sm:!px-6"
                  icon={
                    <Clock size={40} className="text-stone-300 dark:text-stone-600" />
                  }
                  title="No recent activity yet"
                  description="Match requests, messages, sessions and resume analyses will show up here as you use SkillSphere."
                />
              </div>
            )}

            {!historyLoading && history.length > 0 && (
              <>
                {history.slice(0, 6).map((h) => {
                  const cfg = ACTIVITY_CONFIG[h.type] || ACTIVITY_CONFIG.default;
                  const engagementScore = h.type?.startsWith("live_session") ? h.engagement_score : null;
                  return (
                    <Link key={h.id} to={h.link || `/session/${h.id}`} className="block px-4 sm:px-5 hover:bg-stone-50 dark:hover:bg-stone-800/60 transition-colors duration-200">
                      <ActivityItem
                        Icon={cfg.Icon}
                        color={cfg.color}
                        text={h.title}
                        time={h.created_at}
                        engagementScore={engagementScore}
                      />
                    </Link>
                  );
                })}
                {history.length > 6 && (
                  <Link to="/requests" className="block px-4 sm:px-5 py-3.5 text-center text-sm font-medium text-brand-600 dark:text-brand-400 hover:bg-stone-50 dark:hover:bg-stone-800/60 transition-colors">
                    View all activity →
                  </Link>
                )}
              </>
            )}
          </Card>
        </section>
      </div>
    </div>
  );
}
