import { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import AuthShell, { OrDivider, SocialButtons, GoogleIcon } from "../components/AuthShell.jsx";
import Button from "../ui/Button.jsx";
import Input from "../ui/Input.jsx";
import PasswordInput from "../ui/PasswordInput.jsx";

export default function Login() {
  const { login } = useAuth();
  const [form, setForm] = useState({ email: "", password: "" });
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [socialAccount, setSocialAccount] = useState(false);

  const handleChange = (e) => setForm({ ...form, [e.target.name]: e.target.value });

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setSocialAccount(false);
    setSubmitting(true);
    try {
      await login(form.email, form.password);
    } catch (err) {
      setError(err.message);
      setSocialAccount(
        err.code === "GOOGLE_ACCOUNT_NO_PASSWORD" ||
          err.code === "FACEBOOK_ACCOUNT_NO_PASSWORD" ||
          err.code === "SOCIAL_ACCOUNT_NO_PASSWORD"
      );
    } finally {
      setSubmitting(false);
    }
  }

  const handleGoogleLogin = () => {
    window.location.href = "/api/oauth/google/login";
  };

  const handleFacebookLogin = () => {
    window.location.href = "/api/oauth/facebook/login";
  };

  return (
    <AuthShell>
      <div className="w-full max-w-md">
        <div className="animate-slide-up text-center mb-8">
          <h1 className="page-title !text-4xl mb-2">Welcome back</h1>
          <p className="text-stone-500 dark:text-stone-400">
            Sign in to continue your learning journey
          </p>
        </div>

        <div className="animate-fade-in card p-6 sm:p-8">
          <form onSubmit={handleSubmit} className="space-y-5">
            {socialAccount && error ? (
              <div className="bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 rounded-xl p-4 space-y-3">
                <p className="text-sm text-amber-800 dark:text-amber-200 text-left">{error}</p>
                <button
                  type="button"
                  onClick={handleGoogleLogin}
                  className="w-full flex items-center justify-center gap-3 px-4 py-2.5 bg-white dark:bg-stone-800 border border-stone-200 dark:border-stone-700 rounded-xl hover:bg-stone-50 dark:hover:bg-stone-700 transition-all"
                >
                  <GoogleIcon />
                  <span className="text-sm font-medium text-stone-700 dark:text-stone-300">
                    Continue with Google
                  </span>
                </button>
              </div>
            ) : error ? (
              <div className="bg-rose-50 dark:bg-rose-900/30 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-4 py-2.5 rounded-xl">
                {error}
              </div>
            ) : null}

            <Input
              label="Email"
              name="email"
              type="email"
              value={form.email}
              onChange={handleChange}
              required
              placeholder="you@example.com"
              autoComplete="email"
            />

            <PasswordInput
              label="Password"
              name="password"
              value={form.password}
              onChange={handleChange}
              required
              placeholder="Your password"
              autoComplete="current-password"
            />

            <div className="flex justify-end -mt-2">
              <Link
                to="/forgot-password"
                className="text-xs font-medium text-brand-600 dark:text-brand-400 hover:text-brand-700 transition-colors"
              >
                Forgot password?
              </Link>
            </div>

            <Button type="submit" variant="primary" loading={submitting} className="w-full !py-3">
              {submitting ? "Logging in..." : "Log In"}
            </Button>
          </form>

          <OrDivider />

          <SocialButtons onGoogle={handleGoogleLogin} onFacebook={handleFacebookLogin} />
        </div>

        <p className="text-center text-sm text-stone-500 dark:text-stone-400 mt-6">
          Don&apos;t have an account?{" "}
          <Link
            to="/register"
            className="text-brand-600 dark:text-brand-400 font-semibold hover:text-brand-700 transition-colors"
          >
            Sign up
          </Link>
        </p>
      </div>
    </AuthShell>
  );
}
