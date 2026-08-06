import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { Mail } from "lucide-react";
import Button from "../ui/Button.jsx";
import Input from "../ui/Input.jsx";
import Spinner from "../ui/Spinner.jsx";

export default function VerifyEmail() {
  const { user, refreshUser } = useAuth();
  const navigate = useNavigate();
  const [token, setToken] = useState("");
  const [verifying, setVerifying] = useState(false);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  useEffect(() => {
    if (user?.email_verified) {
      navigate(user.profile_complete ? "/dashboard" : "/complete-profile");
    }
  }, [user, navigate]);

  async function handleVerifyToken(e) {
    e.preventDefault();
    setError("");
    setSuccess("");
    const trimmed = token.trim();
    if (!trimmed) {
      setError("Please paste your verification token.");
      return;
    }
    setVerifying(true);
    try {
      const result = await api.verifyEmail(trimmed);
      setSuccess("Email verified! Refreshing...");
      const u = await refreshUser();
      if (u.email_verified) {
        navigate(u.profile_complete ? "/dashboard" : "/complete-profile");
      }
    } catch (err) {
      setError(err.message || "Verification failed. Check the token and try again.");
    } finally {
      setVerifying(false);
    }
  }

  async function handleCheckVerification() {
    setError("");
    setSuccess("");
    setChecking(true);
    try {
      const u = await refreshUser();
      if (u.email_verified) {
        navigate(u.profile_complete ? "/dashboard" : "/complete-profile");
      } else {
        setError("Not verified yet. Paste the token from the backend console and click Verify, or click the link in your email.");
      }
    } catch (err) {
      setError(err.message || "Failed to check verification status.");
    } finally {
      setChecking(false);
    }
  }

  return (
    <div className="min-h-[80vh] flex items-center justify-center px-4 py-12">
      <div className="w-full max-w-md text-center">
        <div className="card p-6 sm:p-8">
          <div className="w-16 h-16 mx-auto mb-4 rounded-2xl bg-brand-50 dark:bg-brand-900/30 flex items-center justify-center">
            <Mail size={48} className="text-brand-400" />
          </div>
          <h1 className="page-title mb-2">
            Check your email
          </h1>
          <p className="text-stone-500 dark:text-stone-400 mb-6 text-sm">
            We sent a verification link to{" "}
            <span className="font-medium text-stone-700 dark:text-stone-200">
              {user?.email || "your email"}
            </span>
            . Click the link to verify your account.
          </p>

          {error && (
            <div className="bg-rose-50 dark:bg-rose-900/30 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-4 py-2.5 rounded-xl mb-4 text-left">
              {error}
            </div>
          )}
          {success && (
            <div className="bg-mint-50 dark:bg-mint-900/20 border border-mint-200 dark:border-mint-800 text-mint-700 dark:text-mint-400 text-sm px-4 py-2.5 rounded-xl mb-4">
              {success}
            </div>
          )}

          <form onSubmit={handleVerifyToken} className="mb-4">
            <p className="text-xs text-stone-400 dark:text-stone-500 mb-3">
              In dev mode, check the backend console for the verification token.
            </p>
            <Input
              type="text"
              value={token}
              onChange={(e) => setToken(e.target.value)}
              placeholder="Paste verification token"
              className="mb-3"
            />
            <Button type="submit" variant="success" loading={verifying} className="w-full">
              {verifying ? "Verifying..." : "Verify with token"}
            </Button>
          </form>

          <div className="relative mb-4">
            <div className="absolute inset-0 flex items-center">
              <div className="w-full border-t border-stone-200" />
            </div>
            <div className="relative flex justify-center text-sm">
              <span className="bg-white dark:bg-stone-800 px-3 text-stone-400 dark:text-stone-500">or</span>
            </div>
          </div>

          <Button variant="secondary" onClick={handleCheckVerification} loading={checking} className="w-full">
            {checking ? "Checking..." : "I've verified - continue"}
          </Button>
        </div>
      </div>
    </div>
  );
}
