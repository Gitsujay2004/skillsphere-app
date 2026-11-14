import { Link, useLocation } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import Avatar from "../ui/Avatar.jsx";
import { Home, Search, Package, Lightbulb, MessageSquare, MessageCircle, Zap } from "lucide-react";

const NAV_LINKS = [
  { to: "/dashboard", label: "Dashboard", Icon: Home },
  { to: "/discover", label: "Discover", Icon: Search },
  { to: "/hub", label: "Hub", Icon: Package },
  { to: "/skills", label: "Skills", Icon: Lightbulb },
  { to: "/requests", label: "Requests", Icon: MessageSquare },
  { to: "/chat", label: "Messages", Icon: MessageCircle },
];

export default function Navbar() {
  const { user, logout } = useAuth();
  const location = useLocation();

  function isActive(path) {
    return location.pathname === path || location.pathname.startsWith(path + "/");
  }

  return (
    <nav className="w-full bg-white/80 dark:bg-stone-900/80 backdrop-blur-lg border-b border-stone-200/60 dark:border-stone-700/60 sticky top-0 z-50">
      <div className="w-full px-4 sm:px-6 lg:px-8 xl:px-10">
        <div className="flex items-center justify-between h-14">
          {/* Logo */}
          <Link to={user ? "/dashboard" : "/"} className="flex items-center gap-2.5 flex-shrink-0">
            <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-brand-500 to-coral-500 flex items-center justify-center">
              <Zap className="w-4.5 h-4.5 text-white" fill="none" strokeWidth={2.5} />
            </div>
            <span className="font-display text-lg font-bold bg-gradient-to-r from-brand-600 to-brand-500 bg-clip-text text-transparent">
              SkillSphere
            </span>
          </Link>

          {/* Nav Links */}
          {user ? (
            <div className="hidden md:flex items-center gap-1">
              {NAV_LINKS.map((link) => {
                const active = isActive(link.to);
                return (
                  <Link
                    key={link.to}
                    to={link.to}
                    className={`relative flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium transition-all duration-150 ${
                      active
                        ? "text-brand-600 dark:text-brand-400 bg-brand-50 dark:bg-brand-900/30"
                        : "text-stone-500 dark:text-stone-400 hover:text-stone-800 dark:hover:text-stone-200 hover:bg-stone-50 dark:hover:bg-stone-800"
                    }`}
                  >
                    <link.Icon className="w-4 h-4" strokeWidth={active ? 2.5 : 2} />
                    {link.label}
                    {active && (
                      <span className="absolute -bottom-1.5 left-3 right-3 h-0.5 bg-gradient-to-r from-brand-500 to-brand-400 rounded-full" />
                    )}
                  </Link>
                );
              })}
            </div>
          ) : (
            <div className="flex items-center gap-2">
              <Link
                to="/login"
                className="btn-ghost text-sm"
              >
                Log in
              </Link>
              <Link
                to="/register"
                className="btn-primary text-sm !px-4 !py-1.5"
              >
                Sign up
              </Link>
            </div>
          )}

          {/* User Menu */}
          {user && (
            <div className="flex items-center gap-3">
              <Link to="/settings" className="hidden sm:block">
                <Avatar src={user.profile_photo} name={user.name} size="sm" />
              </Link>
              <button
                onClick={logout}
                className="text-xs font-medium text-stone-400 dark:text-stone-500 hover:text-rose-500 dark:hover:text-rose-400 transition-colors duration-150"
              >
                Log out
              </button>
            </div>
          )}
        </div>

        {/* Mobile Nav */}
        {user && (
          <div className="md:hidden flex items-center gap-1 pb-2 -mx-2 overflow-x-auto scrollbar-hide">
            {NAV_LINKS.map((link) => {
              const active = isActive(link.to);
              return (
                <Link
                  key={link.to}
                  to={link.to}
                  className={`flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-medium whitespace-nowrap transition-all ${
                    active
                      ? "text-brand-600 dark:text-brand-400 bg-brand-50 dark:bg-brand-900/30"
                      : "text-stone-400 dark:text-stone-500 hover:text-stone-600 dark:hover:text-stone-300"
                  }`}
                >
                  <link.Icon className="w-3.5 h-3.5" strokeWidth={2} />
                  {link.label}
                </Link>
              );
            })}
          </div>
        )}
      </div>
    </nav>
  );
}
