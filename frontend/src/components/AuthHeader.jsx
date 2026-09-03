import { Link, useNavigate } from "react-router-dom";
import { Zap } from "lucide-react";
import { useAuth } from "../context/AuthContext.jsx";

/**
 * Minimal header for pre-onboarding pages (verify email, complete profile).
 * Only the SkillSphere logo and a Log out option — no app navigation,
 * since the rest of the product is locked until the account is verified.
 */
export default function AuthHeader() {
  const { logout } = useAuth();
  const navigate = useNavigate();

  function handleLogout() {
    logout();
    navigate("/login");
  }

  return (
    <header className="w-full bg-white/80 dark:bg-stone-900/80 backdrop-blur-lg border-b border-stone-200/60 dark:border-stone-700/60 sticky top-0 z-50">
      <div className="max-w-6xl mx-auto px-4 sm:px-6">
        <div className="flex items-center justify-between h-14">
          <Link to="/" className="flex items-center gap-2.5 flex-shrink-0">
            <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-brand-500 to-coral-500 flex items-center justify-center">
              <Zap className="w-4.5 h-4.5 text-white" fill="none" strokeWidth={2.5} />
            </div>
            <span className="font-display text-lg font-bold bg-gradient-to-r from-brand-600 to-brand-500 bg-clip-text text-transparent">
              SkillSphere
            </span>
          </Link>

          <button
            type="button"
            onClick={handleLogout}
            className="text-sm font-medium text-stone-500 dark:text-stone-400 hover:text-stone-800 dark:hover:text-stone-200 hover:bg-stone-100 dark:hover:bg-stone-800 rounded-lg px-3 py-1.5 transition-colors"
          >
            Log out
          </button>
        </div>
      </div>
    </header>
  );
}
