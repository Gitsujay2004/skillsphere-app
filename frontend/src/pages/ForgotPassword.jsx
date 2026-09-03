import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Clock, KeyRound, ShieldCheck } from "lucide-react";
import AuthShell from "../components/AuthShell.jsx";
import Button from "../ui/Button.jsx";
import Input from "../ui/Input.jsx";
import PasswordInput from "../ui/PasswordInput.jsx";
import { api } from "../lib/api.js";

const RESEND_COOLDOWN_SECONDS = 60;
// Matches the backend's OTP_EXPIRY_MINUTES.
const OTP_VALIDITY_SECONDS = 10 * 60;

function formatCountdown(totalSeconds) {
  const safe = Math.max(0, totalSeconds);
  const minutes = Math.floor(safe / 60);
  const seconds = safe % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

export default function ForgotPassword() {
  const navigate = useNavigate();
  // Wizard steps: "email" -> "otp" -> "password" -> success screen
  const [step, setStep] = useState("email");
  const [email, setEmail] = useState("");
  const [otp, setOtp] = useState("");
  const [verificationToken, setVerificationToken] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [resending, setResending] = useState(false);

  const [secondsLeft, setSecondsLeft] = useState(0);
  const [cooldown, setCooldown] = useState(0);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState(false);

  const otpExpired = step === "otp" && secondsLeft <= 0;

  useEffect(() => {
    if (cooldown <= 0) return undefined;
    const timer = setTimeout(() => setCooldown((s) => s - 1), 1000);
    return () => clearTimeout(timer);
  }, [cooldown]);

  useEffect(() => {
    if (success) {
      const timer = setTimeout(() => navigate("/login"), 2500);
      return () => clearTimeout(timer);
    }
    if (step !== "otp" || secondsLeft <= 0) return undefined;
    const timer = setTimeout(() => setSecondsLeft((s) => s - 1), 1000);
    return () => clearTimeout(timer);
  }, [success, navigate, step, secondsLeft]);

  function resetFlowState() {
    setOtp("");
    setVerificationToken("");
    setPassword("");
    setConfirmPassword("");
    setSecondsLeft(0);
    setCooldown(0);
    setError("");
  }

  async function handleEmailSubmit(e) {
    e.preventDefault();
    setError("");
    const trimmed = email.trim();
    if (!trimmed) {
      setError("Enter your email address.");
      return;
    }
    setSubmitting(true);
    try {
      await api.forgotPassword(trimmed);
      resetFlowState();
      setSecondsLeft(OTP_VALIDITY_SECONDS);
      setCooldown(RESEND_COOLDOWN_SECONDS);
      setStep("otp");
    } catch (err) {
      setError(err.message || "Something went wrong. Please try again.");
    } finally {
      setSubmitting(false);
    }
  }

  function handleOtpChange(e) {
    setOtp(e.target.value.replace(/\D/g, "").slice(0, 6));
    setError("");
  }

  async function handleVerifyOtp(e) {
    e.preventDefault();
    setError("");
    if (otpExpired) return;
    if (!/^\d{6}$/.test(otp.trim())) {
      setError("Enter the 6-digit code from your email.");
      return;
    }
    setVerifying(true);
    try {
      const data = await api.verifyResetOtp(email.trim(), otp.trim());
      setVerificationToken(data.verification_token || "");
      setStep("password");
    } catch (err) {
      if (err.code === "RESET_OTP_EXPIRED") {
        // Server says the code is dead — sync the timer so the expiry UI kicks in.
        setSecondsLeft(0);
        setError("Your reset code has expired. Please request a new one.");
      } else {
        setError("Invalid OTP, please try again");
      }
    } finally {
      setVerifying(false);
    }
  }

  async function handleResendOtp() {
    if (cooldown > 0 || resending) return;
    setError("");
    setResending(true);
    try {
      await api.resendResetOtp(email.trim());
      setOtp("");
      setSecondsLeft(OTP_VALIDITY_SECONDS);
      setCooldown(RESEND_COOLDOWN_SECONDS);
    } catch (err) {
      setError(err.message || "Could not resend the code. Please try again.");
    } finally {
      setResending(false);
    }
  }

  async function handlePasswordSubmit(e) {
    e.preventDefault();
    setError("");
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    setSubmitting(true);
    try {
      await api.resetPassword(email.trim(), verificationToken, password);
      setSuccess(true);
    } catch (err) {
      if (
        err.code === "VERIFICATION_TOKEN_EXPIRED" ||
        err.code === "VERIFICATION_TOKEN_INVALID"
      ) {
        // Took too long after verifying — restart the whole flow at Step 1.
        setEmail(email.trim());
        resetFlowState();
        setError(
          err.message ||
            "Your verification session has expired. Please start the reset process again.",
        );
        setStep("email");
      } else {
        setError(err.message || "Could not reset your password. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthShell>
      <div className="w-full max-w-md text-center">
        <div className="animate-fade-in card p-6 sm:p-8">
          {success ? (
            <>
              <div className="w-16 h-16 mx-auto mb-4 rounded-2xl bg-brand-50 dark:bg-brand-900/30 flex items-center justify-center">
                <ShieldCheck size={48} className="text-brand-400" strokeWidth={1.75} />
              </div>
              <h1 className="page-title !text-3xl mb-2">Password reset successful</h1>
              <div className="bg-mint-50 dark:bg-mint-900/20 border border-mint-200 dark:border-mint-800 text-mint-700 dark:text-mint-400 text-sm px-4 py-2.5 rounded-xl mb-6">
                Your password has been changed. Redirecting you to log in…
              </div>
              <Link to="/login">
                <Button variant="secondary" className="w-full">
                  Go to log in
                </Button>
              </Link>
            </>
          ) : step === "email" ? (
            <>
              <div className="w-16 h-16 mx-auto mb-4 rounded-2xl bg-brand-50 dark:bg-brand-900/30 flex items-center justify-center">
                <KeyRound size={48} className="text-brand-400" strokeWidth={1.75} />
              </div>
              <h1 className="page-title !text-3xl mb-2">Forgot your password?</h1>
              <p className="text-stone-500 dark:text-stone-400 mb-6 text-sm">
                Enter the email linked to your account and we&apos;ll send you a
                6-digit code to reset your password.
              </p>

              <StepIndicator current={1} />

              {error && <ErrorBanner message={error} />}

              <form onSubmit={handleEmailSubmit} className="space-y-5">
                <Input
                  label="Email"
                  name="email"
                  type="email"
                  value={email}
                  onChange={(e) => {
                    setEmail(e.target.value);
                    setError("");
                  }}
                  required
                  placeholder="you@example.com"
                  autoComplete="email"
                />
                <Button type="submit" variant="primary" loading={submitting} className="w-full !py-3">
                  {submitting ? "Sending..." : "Send reset code"}
                </Button>
              </form>
            </>
          ) : step === "otp" ? (
            <>
              <div className="w-16 h-16 mx-auto mb-4 rounded-2xl bg-brand-50 dark:bg-brand-900/30 flex items-center justify-center">
                <Clock size={48} className="text-brand-400" strokeWidth={1.75} />
              </div>
              <h1 className="page-title !text-3xl mb-2">Check your email</h1>
              <p className="text-stone-500 dark:text-stone-400 mb-6 text-sm">
                We sent a 6-digit password reset code to{" "}
                <span className="font-medium text-stone-700 dark:text-stone-200">
                  {email}
                </span>
                . Enter it below to continue.
              </p>

              <StepIndicator current={2} />

              <div
                className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-full text-sm font-semibold tabular-nums mb-5 ${
                  otpExpired
                    ? "bg-rose-50 dark:bg-rose-900/30 text-rose-700 dark:text-rose-400 border border-rose-200 dark:border-rose-800"
                    : "bg-stone-100 dark:bg-stone-800 text-stone-600 dark:text-stone-300"
                }`}
                aria-live="polite"
              >
                Code expires in{" "}
                <span className="font-mono">{formatCountdown(secondsLeft)}</span>
              </div>

              {otpExpired && (
                <div className="bg-rose-50 dark:bg-rose-900/30 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-4 py-2.5 rounded-xl mb-4 text-left">
                  OTP expired — request a new code below.
                </div>
              )}

              {error && !otpExpired && <ErrorBanner message={error} />}

              <form onSubmit={handleVerifyOtp} className="space-y-4 text-left">
                <input
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  autoFocus
                  maxLength={6}
                  value={otp}
                  onChange={handleOtpChange}
                  disabled={otpExpired}
                  placeholder="••••••"
                  aria-label="6-digit reset code"
                  className="input-base text-center text-2xl font-semibold tracking-[0.5em]"
                />

                <Button
                  type="submit"
                  variant="primary"
                  loading={verifying}
                  disabled={otpExpired || resending}
                  className="w-full !py-3"
                >
                  {verifying ? "Verifying..." : "Verify OTP"}
                </Button>
              </form>

              <p className="text-sm text-stone-500 dark:text-stone-400 mt-4">
                Didn&apos;t get the code or it expired?{" "}
                {cooldown > 0 ? (
                  <span className="text-stone-400 dark:text-stone-500">
                    Resend in {cooldown}s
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

              <button
                type="button"
                onClick={() => {
                  resetFlowState();
                  setStep("email");
                }}
                className="text-xs text-stone-400 dark:text-stone-500 hover:text-stone-600 dark:hover:text-stone-300 transition-colors mt-4"
              >
                Use a different email
              </button>
            </>
          ) : (
            <>
              <div className="w-16 h-16 mx-auto mb-4 rounded-2xl bg-mint-50 dark:bg-mint-900/30 flex items-center justify-center">
                <ShieldCheck size={48} className="text-mint-500" strokeWidth={1.75} />
              </div>
              <h1 className="page-title !text-3xl mb-2">Code verified</h1>
              <p className="text-stone-500 dark:text-stone-400 mb-6 text-sm">
                Your identity has been verified. Now choose a new password for{" "}
                <span className="font-medium text-stone-700 dark:text-stone-200">
                  {email}
                </span>
                .
              </p>

              <StepIndicator current={3} />

              {error && <ErrorBanner message={error} />}

              <form onSubmit={handlePasswordSubmit} className="space-y-4 text-left">
                <PasswordInput
                  label="New Password"
                  name="password"
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    setError("");
                  }}
                  required
                  minLength={8}
                  placeholder="Min 8 characters"
                  autoComplete="new-password"
                />

                <PasswordInput
                  label="Confirm New Password"
                  name="confirm_password"
                  value={confirmPassword}
                  onChange={(e) => {
                    setConfirmPassword(e.target.value);
                    setError("");
                  }}
                  required
                  placeholder="Enter your password again"
                  autoComplete="new-password"
                />

                <Button type="submit" variant="primary" loading={submitting} className="w-full !py-3">
                  {submitting ? "Resetting..." : "Reset Password"}
                </Button>
              </form>
            </>
          )}
        </div>

        <p className="text-sm text-stone-500 dark:text-stone-400 mt-6">
          Remembered it?{" "}
          <Link
            to="/login"
            className="text-brand-600 dark:text-brand-400 font-semibold hover:text-brand-700 transition-colors"
          >
            Log in
          </Link>
        </p>
      </div>
    </AuthShell>
  );
}

function StepIndicator({ current }) {
  return (
    <div className="flex items-center justify-center gap-2 mb-5" aria-label={`Step ${current} of 3`}>
      {[1, 2, 3].map((n) => (
        <span
          key={n}
          className={`h-1.5 rounded-full transition-all ${
            n === current
              ? "w-8 bg-brand-500"
              : n < current
                ? "w-4 bg-brand-300 dark:bg-brand-700"
                : "w-4 bg-stone-200 dark:bg-stone-700"
          }`}
        />
      ))}
      <span className="ml-2 text-xs text-stone-400 dark:text-stone-500">
        Step {current} of 3
      </span>
    </div>
  );
}

function ErrorBanner({ message }) {
  return (
    <div
      role="alert"
      className="bg-rose-50 dark:bg-rose-900/30 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-4 py-2.5 rounded-xl mb-4 text-left"
    >
      {message}
    </div>
  );
}
