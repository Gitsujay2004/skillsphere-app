import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { Mail } from "lucide-react";
import Button from "../ui/Button.jsx";

const RESEND_COOLDOWN_SECONDS = 60;

export default function VerifyEmail() {
  const { user, refreshUser } = useAuth();
  const navigate = useNavigate();
  const [otp, setOtp] = useState("");
  const [verifying, setVerifying] = useState(false);
  const [resending, setResending] = useState(false);
  const [cooldown, setCooldown] = useState(RESEND_COOLDOWN_SECONDS);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  useEffect(() => {
    if (user?.email_verified) {
      navigate(user.profile_complete ? "/dashboard" : "/complete-profile");
    }
  }, [user, navigate]);

  useEffect(() => {
    if (cooldown <= 0) return undefined;
    const timer = setTimeout(() => setCooldown((s) => s - 1), 1000);
    return () => clearTimeout(timer);
  }, [cooldown]);

  function handleOtpChange(e) {
    setOtp(e.target.value.replace(/\D/g, "").slice(0, 6));
    setError("");
  }

  async function handleVerifyOtp(e) {
    e.preventDefault();
    setError("");
    setSuccess("");
    if (!user?.email) {
      setError("Your session has expired. Please log in again.");
      return;
    }
    const code = otp.trim();
    if (!/^\d{6}$/.test(code)) {
      setError("Enter the 6-digit code from your email.");
      return;
    }
    setVerifying(true);
    try {
      await api.verifyOtp(user.email, code);
      setSuccess("Email verified! Redirecting...");
      const u = await refreshUser();
      navigate(u.profile_complete ? "/dashboard" : "/complete-profile");
    } catch (err) {
      setError(err.message || "Verification failed. Please try again.");
    } finally {
      setVerifying(false);
    }
  }

  async function handleResendOtp() {
    if (cooldown > 0 || resending) return;
    setError("");
    setSuccess("");
    if (!user?.email) {
      setError("Your session has expired. Please log in again.");
      return;
    }
    setResending(true);
    try {
      await api.resendOtp(user.email);
      setSuccess(`A new verification code was sent to ${user.email}.`);
      setOtp("");
      setCooldown(RESEND_COOLDOWN_SECONDS);
    } catch (err) {
      setError(err.message || "Could not resend the code. Please try again.");
    } finally {
      setResending(false);
    }
  }

  return (
    <div className="min-h-[calc(100vh-3.5rem)] flex items-center justify-center px-4 py-12">
      <div className="w-full max-w-md text-center">
        <div className="card p-6 sm:p-8">
          <div className="w-16 h-16 mx-auto mb-4 rounded-2xl bg-brand-50 dark:bg-brand-900/30 flex items-center justify-center">
            <Mail size={48} className="text-brand-400" strokeWidth={1.75} />
          </div>
          <h1 className="page-title !text-3xl mb-2">Check your email</h1>
          <p className="text-stone-500 dark:text-stone-400 mb-6 text-sm">
            We sent a 6-digit verification code to{" "}
            <span className="font-medium text-stone-700 dark:text-stone-200">
              {user?.email || "your email"}
            </span>
            . Enter it below to verify your account.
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

          <form onSubmit={handleVerifyOtp} className="mb-4">
            <input
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              autoFocus
              maxLength={6}
              value={otp}
              onChange={handleOtpChange}
              placeholder="••••••"
              aria-label="6-digit verification code"
              className="input-base text-center text-2xl font-semibold tracking-[0.5em] mb-4"
            />
            <Button type="submit" variant="primary" loading={verifying} className="w-full">
              {verifying ? "Verifying..." : "Verify OTP"}
            </Button>
          </form>

          <p className="text-sm text-stone-500 dark:text-stone-400">
            Didn&apos;t get the code?{" "}
            {cooldown > 0 ? (
              <span className="text-stone-400 dark:text-stone-500">
                Resend OTP ({cooldown}s)
              </span>
            ) : (
              <button
                type="button"
                onClick={handleResendOtp}
                disabled={resending}
                className="font-semibold text-brand-600 dark:text-brand-400 hover:text-brand-700 dark:hover:text-brand-300 transition-colors disabled:opacity-50"
              >
                {resending ? "Sending..." : "Resend OTP"}
              </button>
            )}
          </p>

          <p className="text-xs text-stone-400 dark:text-stone-500 mt-5">
            Running locally without SMTP? The current code is printed in the backend console.
          </p>
        </div>
      </div>
    </div>
  );
}
