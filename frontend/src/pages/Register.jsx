import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import AuthShell, { OrDivider, SocialButtons } from "../components/AuthShell.jsx";
import Button from "../ui/Button.jsx";
import Input from "../ui/Input.jsx";
import PasswordInput from "../ui/PasswordInput.jsx";

export default function Register() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState({
    first_name: "",
    last_name: "",
    email: "",
    phone_number: "",
    password: "",
    confirm_password: "",
  });
  const [touched, setTouched] = useState({});
  const [submitted, setSubmitted] = useState(false);
  const [serverError, setServerError] = useState("");
  const [serverFieldErrors, setServerFieldErrors] = useState({});
  const [submitting, setSubmitting] = useState(false);

  const errors = {
    first_name: !form.first_name.trim() ? "First name is required" : "",
    last_name: !form.last_name.trim() ? "Last name is required" : "",
    email: !form.email
      ? "Email is required"
      : !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email)
        ? "Enter a valid email address"
        : "",
    phone_number: !form.phone_number
      ? "Phone number is required"
      : !/^\d{10,15}$/.test(form.phone_number)
        ? "Enter a phone number with 10 to 15 digits"
        : "",
    password: !form.password
      ? "Password is required"
      : form.password.length < 8
        ? "Password must be at least 8 characters"
        : "",
    confirm_password: !form.confirm_password
      ? "Please confirm your password"
      : form.password !== form.confirm_password
        ? "Passwords don't match"
        : "",
  };
  const isFormValid = Object.values(errors).every((error) => !error);

  function handleChange(e) {
    const { name, value } = e.target;
    setForm((current) => ({ ...current, [name]: value }));
    setServerError("");
    setServerFieldErrors((current) => ({ ...current, [name]: "" }));
  }

  const handleBlur = (e) => setTouched((current) => ({ ...current, [e.target.name]: true }));
  const showFieldError = (name) => touched[name] || submitted || (name === "confirm_password" && form.confirm_password);

  async function handleSubmit(e) {
    e.preventDefault();
    setSubmitted(true);
    setServerError("");
    if (!isFormValid) return;
    setSubmitting(true);
    try {
      await register(form);
      navigate("/verify-email");
    } catch (err) {
      if (err.message === "Email already registered") {
        setTouched((current) => ({ ...current, email: true }));
        setServerFieldErrors({ email: "That email address is already registered." });
      } else {
        setServerError(err.message);
      }
    } finally {
      setSubmitting(false);
    }
  }

  const handleGoogleRegister = () => {
    window.location.href = "/api/oauth/google/login";
  };

  const handleFacebookRegister = () => {
    window.location.href = "/api/oauth/facebook/login";
  };

  return (
    <AuthShell>
      <div className="w-full max-w-md">
        <div className="animate-slide-up text-center mb-8">
          <h1 className="page-title !text-4xl mb-2">Create your account</h1>
          <p className="text-stone-500 dark:text-stone-400">
            Start trading skills in minutes
          </p>
        </div>

        <div className="animate-fade-in card p-6 sm:p-8">
          <form onSubmit={handleSubmit} className="space-y-5">
            {serverError && (
              <div className="bg-rose-50 dark:bg-rose-900/30 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-4 py-2.5 rounded-xl">
                {serverError}
              </div>
            )}

            <SocialButtons onGoogle={handleGoogleRegister} onFacebook={handleFacebookRegister} />

            <OrDivider />

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-5">
              <Input label="First Name" name="first_name" value={form.first_name} onChange={handleChange} onBlur={handleBlur} error={showFieldError("first_name") ? errors.first_name : ""} valid={Boolean(form.first_name.trim()) && !errors.first_name} required placeholder="Jane" autoComplete="given-name" />
              <Input label="Last Name" name="last_name" value={form.last_name} onChange={handleChange} onBlur={handleBlur} error={showFieldError("last_name") ? errors.last_name : ""} valid={Boolean(form.last_name.trim()) && !errors.last_name} required placeholder="Doe" autoComplete="family-name" />
            </div>

            <Input
              label="Email"
              name="email"
              type="email"
              value={form.email}
              onChange={handleChange}
              onBlur={handleBlur}
              error={serverFieldErrors.email || (showFieldError("email") ? errors.email : "")}
              valid={Boolean(form.email) && !errors.email}
              required
              placeholder="you@example.com"
              autoComplete="email"
            />

            <Input label="Phone Number" name="phone_number" type="tel" inputMode="numeric" value={form.phone_number} onChange={handleChange} onBlur={handleBlur} error={showFieldError("phone_number") ? errors.phone_number : ""} valid={Boolean(form.phone_number) && !errors.phone_number} required placeholder="9876543210" autoComplete="tel-national" hint="We'll text you a 6-digit OTP to verify your account" />

            <PasswordInput
              label="Password"
              name="password"
              value={form.password}
              onChange={handleChange}
              onBlur={handleBlur}
              error={showFieldError("password") ? errors.password : ""}
              valid={Boolean(form.password) && !errors.password}
              required
              minLength={8}
              placeholder="Min 8 characters"
              autoComplete="new-password"
            />

            <PasswordInput
              label="Confirm Password"
              name="confirm_password"
              value={form.confirm_password}
              onChange={handleChange}
              onBlur={handleBlur}
              error={showFieldError("confirm_password") ? errors.confirm_password : ""}
              valid={Boolean(form.confirm_password) && !errors.confirm_password}
              required
              placeholder="Enter your password again"
              autoComplete="new-password"
            />

            <Button type="submit" variant="primary" loading={submitting} disabled={!isFormValid} className="w-full !py-3">
              {submitting ? "Creating account..." : "Sign Up"}
            </Button>
          </form>
        </div>

        <p className="text-center text-sm text-stone-500 dark:text-stone-400 mt-6">
          Already have an account?{" "}
          <Link to="/login" className="text-brand-600 dark:text-brand-400 font-semibold hover:text-brand-700 transition-colors">
            Log in
          </Link>
        </p>
      </div>
    </AuthShell>
  );
}
