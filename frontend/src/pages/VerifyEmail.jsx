import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { Smartphone } from "lucide-react";
import Button from "../ui/Button.jsx";

const RESEND_COOLDOWN_SECONDS = 60;

function maskPhone(phone) {
  const digits = String(phone || "").replace(/\D/g, "");
  if (digits.length < 4) return "your phone";
  return `+91 XXXXX ${digits.slice(-4)}`;
}

export default function VerifyEmail() {
  const { user, refreshUser } = useAuth();
  const navigate = useNavigate();
  const inputsRef = useRef([]);
  const [digits, setDigits] = useState(Array(6).fill(""));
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
    inputsRef.current[0]?.focus();
  }, []);

  useEffect(() => {
    if (cooldown <= 0) return undefined;
    const timer = setTimeout(() => setCooldown((s) => s - 1), 1000);
    return () => clearTimeout(timer);
  }, [cooldown]);

  function handleDigitChange(index, value) {
    const digit = value.replace(/\D/g, "").slice(-1);
    setDigits((prev) => {
      const next = [...prev];
      next[index] = digit;
      return next;
    });
    setError("");
    if (digit && index < 5) inputsRef.current[index + 1]?.focus();
  }

  function handleKeyDown(index, e) {
    if (e.key === "Backspace") {
      if (digits[index]) {
        setDigits((prev) => {
          const next = [...prev];
          next[index] = "";
          return next;
        });
        setError("");
      } else if (index > 0) {
        e.preventDefault();
        setDigits((prev) => {
          const next = [...prev];
          next[index - 1] = "";
          return next;
        });
        inputsRef.current[index - 1]?.focus();
      }
    } else if (e.key === "ArrowLeft" && index > 0) {
      e.preventDefault();
      inputsRef.current[index - 1]?.focus();
    } else if (e.key === "ArrowRight" && index < 5) {
      e.preventDefault();
      inputsRef.current[index + 1]?.focus();
    }
  }

  function handlePaste(e) {
    e.preventDefault();
    const text = (e.clipboardData?.getData("text") || "").replace(/\D/g, "").slice(0, 6);
    if (!text) return;
    const next = Array(6).fill("");
    for (let i = 0; i < text.length; i++) next[i] = text[i];
    setDigits(next);
    setError("");
    inputsRef.current[Math.min(text.length, 5)]?.focus();
  }

  async function handleVerifyOtp(e) {
    e.preventDefault();
    setError("");
    setSuccess("");
    if (!user?.email) {
      setError("Your session has expired. Please log in again.");
      return;
    }
    const code = digits.join("");
    if (!/^\d{6}$/.test(code)) {
      setError("Enter the 6-digit code sent to your phone.");
      return;
    }
    setVerifying(true);
    try {
      await api.verifyOtp(user.email, code);
      setSuccess("Phone verified! Redirecting...");
      const u = await refreshUser();
      navigate(u.profile_complete ? "/dashboard" : "/complete-profile");
    } catch (err) {
      setError(err.message || "Verification failed. Please try again.");
      setDigits(Array(6).fill(""));
      inputsRef.current[0]?.focus();
    } finally {
      setVerifying(false);
    }
  }

  function resetDigits() {
    setDigits(Array(6).fill(""));
    requestAnimationFrame(() => inputsRef.current[0]?.focus());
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
      const res = await api.resendOtp(user.email);
      setSuccess(res?.message || `A new verification code was sent to ${maskPhone(user.phone_number)}.`);
      resetDigits();
      setCooldown(RESEND_COOLDOWN_SECONDS);
    } catch (err) {
      setError(err.message || "Could not resend the code. Please try again.");
    } finally {
      setResending(false);
    }
  }

  const masked = maskPhone(user?.phone_number);

  return (
    <div className="min-h-[calc(100vh-3.5rem)] flex items-center justify-center px-4 py-12">
      <div className="w-full max-w-md text-center">
        <div className="card p-6 sm:p-8">
          <div className="w-16 h-16 mx-auto mb-4 rounded-2xl bg-gradient-to-br from-brand-500 to-coral-500 flex items-center justify-center shadow-glow-brand-sm">
            <Smartphone size={48} className="text-white" strokeWidth={1.75} />
          </div>
          <h1 className="page-title !text-3xl mb-2">Verify your account</h1>
          <p className="text-stone-500 dark:text-stone-400 mb-6 text-sm">
            We sent a 6-digit verification code to{" "}
            <span className="font-semibold text-stone-700 dark:text-stone-200">
              {user?.email || masked}
            </span>
            {user?.email && masked ? ` (or ${masked} when SMS is active)` : ""}. Enter it below to verify your account.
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

          <form onSubmit={handleVerifyOtp} onPaste={handlePaste} className="mb-4">
            <div className="flex items-center justify-center gap-2 sm:gap-3 mb-5" role="group" aria-label="6-digit verification code">
              {digits.map((digit, index) => (
                <input
                  key={index}
                  ref={(el) => (inputsRef.current[index] = el)}
                  type="text"
                  inputMode="numeric"
                  autoComplete={index === 0 ? "one-time-code" : "off"}
                  maxLength={1}
                  value={digit}
                  onChange={(e) => handleDigitChange(index, e.target.value)}
                  onKeyDown={(e) => handleKeyDown(index, e)}
                  aria-label={`Digit ${index + 1} of 6`}
                  className={`w-11 h-14 sm:w-12 sm:h-14 text-center text-2xl font-semibold rounded-xl border bg-white dark:bg-stone-800 text-stone-900 dark:text-stone-100 placeholder:text-stone-300 dark:placeholder:text-stone-600 shadow-inner-shadow transition-all duration-200 focus:outline-none focus:ring-2 focus:ring-brand-100 dark:focus:ring-brand-900/30 ${
                    digit
                      ? "border-brand-300 dark:border-brand-600"
                      : "border-stone-200 dark:border-stone-700 focus:border-brand-400"
                  }`}
                />
              ))}
            </div>
            <Button type="submit" variant="primary" loading={verifying} className="w-full">
              {verifying ? "Verifying..." : "Verify"}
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
            Check your email inbox (and Spam folder). Running locally without email/SMS configured? The code is printed in the backend console.
          </p>
        </div>
      </div>
    </div>
  );
}