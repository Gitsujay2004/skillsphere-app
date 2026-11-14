import { useState, useEffect, useCallback } from "react";
import { Link, useLocation } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { Home, Search, LayoutGrid, Lightbulb, MessageCircle, Mail, FileText, Video, Settings, LogOut, Zap } from "lucide-react";

const NAV_LINKS = [
  { to: "/dashboard", label: "Dashboard", icon: Home },
  { to: "/discover", label: "Discover", icon: Search },
  { to: "/hub", label: "Hub", icon: LayoutGrid },
  { to: "/skills", label: "Skills", icon: Lightbulb },
  { to: "/requests", label: "Requests", icon: MessageCircle },
  { to: "/chat", label: "Messages", icon: Mail },
  { to: "/resume-analyser", label: "Resume Analyzer", icon: FileText },
  { to: "/live-sessions", label: "Live Sessions", icon: Video },
];

const COLORS = ["bg-brand-100 text-brand-600", "bg-coral-100 text-coral-600", "bg-mint-100 text-mint-600", "bg-amber-100 text-amber-600", "bg-rose-100 text-rose-600"];

function getInitial(name) {
  return (name || "U").charAt(0).toUpperCase();
}

function getColorIndex(name) {
  let h = 0;
  for (let i = 0; i < (name || "").length; i++) h = name.charCodeAt(i) + ((h << 5) - h);
  return Math.abs(h) % COLORS.length;
}

function getSubtitle(user) {
  const teach = user?.skills_teaching?.[0]?.skill_name;
  const learn = user?.skills_learning?.[0];
  if (teach) return teach;
  if (learn) return learn;
  if (user?.experience_level) return user.experience_level;
  return "View Profile";
}

export default function Sidebar({ mobileOpen, onClose }) {
  const { user, logout } = useAuth();
  const location = useLocation();
  const [showLogoutConfirm, setShowLogoutConfirm] = useState(false);

  const handleEscape = useCallback((e) => {
    if (e.key === "Escape") setShowLogoutConfirm(false);
  }, []);

  useEffect(() => {
    if (showLogoutConfirm) {
      document.addEventListener("keydown", handleEscape);
      return () => document.removeEventListener("keydown", handleEscape);
    }
  }, [showLogoutConfirm, handleEscape]);

  function isActive(path) {
    return location.pathname === path || location.pathname.startsWith(path + "/");
  }

  return (
    <>
      {/* Mobile overlay */}
      <div
        className={`fixed inset-0 bg-black/40 backdrop-blur-sm z-40 lg:hidden transition-opacity duration-300 ${
          mobileOpen ? "opacity-100" : "opacity-0 pointer-events-none"
        }`}
        onClick={onClose}
        aria-hidden="true"
      />

      <aside
        className={`fixed left-0 top-0 bottom-0 w-[230px] bg-white dark:bg-stone-900 border-r border-stone-200/30 dark:border-stone-700/20 flex flex-col z-50 lg:z-40 transition-transform duration-300 ease-in-out ${
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        } lg:translate-x-0`}
      >
      {/* Logo */}
      <div className="px-5 py-5 flex items-center gap-2.5">
        <div className="w-9 h-9 rounded-xl hero-gradient flex items-center justify-center shadow-glow-brand-sm flex-shrink-0">
          <Zap size={28} className="text-white" />
        </div>
        <span className="font-display text-lg font-bold bg-gradient-to-r from-brand-600 to-brand-400 bg-clip-text text-transparent">
          SkillSphere
        </span>
      </div>

      {/* Navigation */}
      <nav className="flex-1 px-3 py-2 space-y-0.5">
        {NAV_LINKS.map((link) => {
          const active = isActive(link.to);
          return (
            <Link
              key={link.to}
              to={link.to}
              onClick={onClose}
              className={`flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm font-medium transition-all duration-200 ${
                active
                  ? "bg-gradient-to-r from-brand-50 to-brand-100/50 dark:from-brand-950/60 dark:to-brand-900/30 text-brand-700 dark:text-brand-300 shadow-soft"
                  : "text-stone-500 dark:text-stone-400 hover:text-stone-800 dark:hover:text-stone-200 hover:bg-stone-50 dark:hover:bg-stone-800/60"
              }`}
            >
              <span className={`flex-shrink-0 ${active ? "text-brand-700 dark:text-brand-300" : "text-stone-400 dark:text-stone-500"}`}>
                <link.icon size={20} />
              </span>
              {link.label}
              {active && (
                <div className="ml-auto w-1.5 h-1.5 rounded-full bg-brand-500 dark:bg-brand-400 shadow-glow-brand-xs" />
              )}
            </Link>
          );
        })}
      </nav>

      {/* User section at bottom */}
      <div className="px-3 pb-4 pt-3 border-t border-stone-100 dark:border-stone-800/60">
        <div className="rounded-2xl bg-stone-100/70 dark:bg-stone-800/40 p-1.5 space-y-0.5">
          {/* Profile — whole block is clickable */}
          <Link
            to={`/profile/${user?.id}`}
            onClick={onClose}
            className="block rounded-xl px-2.5 py-2 hover:bg-white dark:hover:bg-stone-700/50 transition-all duration-200"
          >
            <div className="flex items-center gap-3">
              <div className="relative flex-shrink-0">
                <div className={`w-10 h-10 rounded-full flex items-center justify-center text-sm font-bold overflow-hidden ring-2 ring-white dark:ring-stone-900 shadow-soft ${COLORS[getColorIndex(user?.name)]}`}>
                  {user?.profile_photo ? (
                    <img src={user.profile_photo} alt="" className="w-10 h-10 object-cover" />
                  ) : (
                    getInitial(user?.name)
                  )}
                </div>
                <span className="absolute bottom-0 right-0 w-3 h-3 rounded-full bg-mint-500 dark:bg-mint-400 ring-2 ring-white dark:ring-stone-900" />
              </div>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold text-stone-900 dark:text-stone-100 truncate">{user?.name || "User"}</p>
                <p className="text-xs text-stone-400 dark:text-stone-500 truncate">{getSubtitle(user)}</p>
              </div>
            </div>
          </Link>

          <Link
            to="/settings"
            onClick={onClose}
            className={`flex items-center gap-3 px-2.5 py-2 rounded-lg text-sm font-medium transition-all duration-200 ${
              isActive("/settings")
                ? "bg-gradient-to-r from-brand-50 to-brand-100/50 dark:from-brand-950/60 dark:to-brand-900/30 text-brand-700 dark:text-brand-300 shadow-soft"
                : "text-stone-500 dark:text-stone-400 hover:text-stone-800 dark:hover:text-stone-200 hover:bg-white dark:hover:bg-stone-700/50"
            }`}
          >
            <span className="flex-shrink-0 text-stone-400 dark:text-stone-500">
              <Settings size={20} />
            </span>
            Settings
          </Link>

          <button
            onClick={() => setShowLogoutConfirm(true)}
            className="w-full flex items-center gap-3 px-2.5 py-2 rounded-lg text-sm font-medium text-stone-500 dark:text-stone-400 transition-all duration-200 hover:text-rose-600 dark:hover:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-950/40"
          >
            <span className="flex-shrink-0 text-stone-400 dark:text-stone-500">
              <LogOut size={20} />
            </span>
            Log out
          </button>
        </div>
      </div>

      {/* Logout Confirmation Modal */}
      {showLogoutConfirm && (
        <div className="fixed inset-0 bg-black/40 backdrop-blur-sm flex items-center justify-center z-[60] px-4" onClick={() => setShowLogoutConfirm(false)}>
          <div className="bg-white dark:bg-stone-800 rounded-3xl shadow-lifted w-full max-w-sm p-6 animate-scale-in border border-stone-200/50 dark:border-stone-700/50" onClick={(e) => e.stopPropagation()}>
            <h3 className="section-title mb-2">Log out?</h3>
            <p className="text-sm text-stone-500 dark:text-stone-400 mb-6">Are you sure you want to log out? You'll need to log in again to access your account.</p>
            <div className="flex gap-3 justify-end">
              <button onClick={() => setShowLogoutConfirm(false)} className="btn-ghost">Cancel</button>
              <button onClick={logout} className="btn-danger !px-4 !py-2 !text-sm">Log out</button>
            </div>
          </div>
        </div>
      )}
      </aside>
    </>
  );
}
