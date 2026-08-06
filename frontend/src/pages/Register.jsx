import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { Eye, EyeOff } from "lucide-react";
import Button from "../ui/Button.jsx";
import Input from "../ui/Input.jsx";

const GoogleIcon = () => (
  <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true">
    <path
      fill="#4285F4"
      d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
    />
    <path
      fill="#34A853"
      d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
    />
    <path
      fill="#FBBC05"
      d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"
    />
    <path
      fill="#EA4335"
      d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"
    />
  </svg>
);

const FacebookIcon = () => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <path d="M24 12.073c0-6.627-5.373-12-12-12S0 5.446 0 12.073c0 5.99 4.388 10.954 10.125 11.854v-8.385H7.078v-3.47h3.047V9.43c0-3.007 1.792-4.669 4.533-4.669 1.312 0 2.686.235 2.686.235v2.953H15.83c-1.491 0-1.956.925-1.956 1.874v2.25h3.328l-.532 3.47h-2.796v8.385C19.612 23.027 24 18.062 24 12.073z" />
  </svg>
);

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
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);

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
  const EyeIcon = ({ visible }) => visible ? <Eye size={20} className="text-stone-400" /> : <EyeOff size={20} className="text-stone-400" />;
  const passwordToggle = (visible, onClick, fieldName) => (
    <button type="button" onClick={onClick} className="rounded p-1 text-stone-500 dark:text-stone-400 hover:text-brand-600 transition-colors focus:outline-none" aria-label={`${visible ? "Hide" : "Show"} ${fieldName}`}>
      <EyeIcon visible={visible} />
    </button>
  );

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
    <div className="min-h-[80vh] flex items-center justify-center px-4 py-12">
      <div className="w-full max-w-md">
        <div className="animate-slide-up text-center mb-8">
          <h1 className="page-title mb-2">
            Create your account
          </h1>
          <p className="text-stone-500 dark:text-stone-400">Start your learning journey today</p>
        </div>

        <div className="animate-fade-in card p-6 sm:p-8 shadow-premium">
          <form onSubmit={handleSubmit} className="space-y-5">
            {serverError && (
              <div className="bg-rose-50 dark:bg-rose-900/30 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400 text-sm px-4 py-2.5 rounded-xl">
                {serverError}
              </div>
            )}

            <div className="space-y-3">
              <button
                type="button"
                onClick={handleGoogleRegister}
                className="w-full flex items-center justify-center gap-3 px-4 py-3 bg-white dark:bg-stone-800 border border-stone-200 dark:border-stone-700 rounded-xl hover:bg-stone-50 dark:hover:bg-stone-700 transition-colors"
              >
                <GoogleIcon />
                <span className="text-sm font-medium text-stone-700 dark:text-stone-300">Continue with Google</span>
              </button>

              <button
                type="button"
                onClick={handleFacebookRegister}
                className="w-full flex items-center justify-center gap-3 px-4 py-3 bg-[#1877F2] hover:bg-[#166FE5] rounded-xl transition-colors"
              >
                <FacebookIcon />
                <span className="text-sm font-medium text-white">Continue with Facebook</span>
              </button>
            </div>

            <div className="my-6">
              <div className="relative flex items-center">
                <div className="flex-grow border-t border-stone-200 dark:border-stone-700"></div>
                <span className="flex-shrink-0 px-4 text-sm text-stone-500 dark:text-stone-400">OR</span>
                <div className="flex-grow border-t border-stone-200 dark:border-stone-700"></div>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-5">
              <Input label="First Name" name="first_name" value={form.first_name} onChange={handleChange} onBlur={handleBlur} error={showFieldError("first_name") ? errors.first_name : ""} valid={Boolean(form.first_name.trim()) && !errors.first_name} required placeholder="Jane" />
              <Input label="Last Name" name="last_name" value={form.last_name} onChange={handleChange} onBlur={handleBlur} error={showFieldError("last_name") ? errors.last_name : ""} valid={Boolean(form.last_name.trim()) && !errors.last_name} required placeholder="Doe" />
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
            />

            <Input label="Phone Number" name="phone_number" type="tel" inputMode="numeric" value={form.phone_number} onChange={handleChange} onBlur={handleBlur} error={showFieldError("phone_number") ? errors.phone_number : ""} valid={Boolean(form.phone_number) && !errors.phone_number} required placeholder="1234567890" />

            <Input
              label="Password"
              name="password"
              type={showPassword ? "text" : "password"}
              value={form.password}
              onChange={handleChange}
              onBlur={handleBlur}
              error={showFieldError("password") ? errors.password : ""}
              valid={Boolean(form.password) && !errors.password}
              endAdornment={passwordToggle(showPassword, () => setShowPassword((visible) => !visible), "password")}
              required
              minLength={8}
              placeholder="Min 8 characters"
            />

            <Input label="Confirm Password" name="confirm_password" type={showConfirmPassword ? "text" : "password"} value={form.confirm_password} onChange={handleChange} onBlur={handleBlur} error={showFieldError("confirm_password") ? errors.confirm_password : ""} valid={Boolean(form.confirm_password) && !errors.confirm_password} endAdornment={passwordToggle(showConfirmPassword, () => setShowConfirmPassword((visible) => !visible), "confirm password")} required placeholder="Enter your password again" />

            <Button type="submit" variant="coral" loading={submitting} disabled={!isFormValid} className="w-full !py-3">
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
    </div>
  );
}
