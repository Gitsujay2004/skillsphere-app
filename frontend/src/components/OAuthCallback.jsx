import { useEffect, useState, useRef } from "react";
import { useNavigate, useLocation } from "react-router-dom";
import { saveToken } from "../lib/api.js";
import { useAuth } from "../context/AuthContext.jsx";

export default function OAuthCallback() {
  const { refreshUser } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const processed = useRef(false);

  useEffect(() => {
    if (processed.current) return;

    const params = new URLSearchParams(location.search);
    const token = params.get("token");
    const errorParam = params.get("error");

    if (errorParam) {
      setError(decodeURIComponent(errorParam));
      setLoading(false);
      return;
    }

    if (token) {
      processed.current = true;
      saveToken(token);
      refreshUser()
        .then((user) => {
          const target = user?.profile_complete ? "/dashboard" : "/complete-profile";
          navigate(target, { replace: true });
        })
        .catch(() => {
          setError("Failed to authenticate. Please try again.");
        })
        .finally(() => {
          setLoading(false);
        });
    } else {
      setError("No authentication token received.");
      setLoading(false);
    }
  }, [location, navigate, refreshUser]);

  if (loading) {
    return (
      <div className="min-h-[80vh] flex items-center justify-center px-4">
        <div className="text-center">
          <div className="w-12 h-12 rounded-full bg-gradient-to-br from-brand-500 to-coral-500 animate-spin mx-auto mb-4" />
          <p className="text-stone-600 dark:text-stone-400">Authenticating...</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="min-h-[80vh] flex items-center justify-center px-4">
        <div className="max-w-md w-full text-center">
          <div className="bg-rose-50 dark:bg-rose-900/30 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 px-6 py-8 rounded-xl">
            <h2 className="text-xl font-semibold mb-4">Authentication Failed</h2>
            <p className="mb-6">{error}</p>
            <button
              onClick={() => navigate("/login", { replace: true })}
              className="btn-primary"
            >
              Back to Login
            </button>
          </div>
        </div>
      </div>
    );
  }

  return null;
}
