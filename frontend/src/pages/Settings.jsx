import { useState, useEffect } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card from "../ui/Card.jsx";
import Button from "../ui/Button.jsx";
import PasswordInput from "../ui/PasswordInput.jsx";
import { User, Lock, Bell, Shield, Paintbrush, Sun, Moon, Monitor } from "lucide-react";

const SECTIONS = [
  { id: "account", label: "Account", Icon: User },
  { id: "privacy", label: "Privacy", Icon: Lock },
  { id: "notifications", label: "Notifications", Icon: Bell },
  { id: "security", label: "Security", Icon: Shield },
  { id: "theme", label: "Theme", Icon: Paintbrush },
];

function Toggle({ checked, onChange, disabled }) {
  return (
    <button
      type="button"
      onClick={() => !disabled && onChange(!checked)}
      className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${
        checked ? "bg-brand-600" : "bg-stone-300 dark:bg-stone-600"
      } ${disabled ? "opacity-50 cursor-not-allowed" : "cursor-pointer"}`}
    >
      <span
        className={`inline-block h-4 w-4 transform rounded-full bg-white shadow-sm transition-transform ${
          checked ? "translate-x-6" : "translate-x-1"
        }`}
      />
    </button>
  );
}

export default function Settings() {
  const { user, logout, refreshUser } = useAuth();
  const navigate = useNavigate();
  useSetTitle("Settings");
  const [activeSection, setActiveSection] = useState("account");
  const [settings, setSettings] = useState({
    show_email: false,
    show_location: true,
    show_availability: true,
    email_notifications: true,
    request_notifications: true,
    session_reminders: true,
    theme: "light",
  });
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState("");

  const [currentPw, setCurrentPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [confirmPw, setConfirmPw] = useState("");
  const [pwError, setPwError] = useState("");
  const [pwSaving, setPwSaving] = useState(false);
  const [pwMsg, setPwMsg] = useState("");

  useEffect(() => {
    if (user?.settings) setSettings(user.settings);
  }, [user?.settings]);

  useEffect(() => {
    applyTheme(settings.theme);
  }, [settings.theme]);

  function applyTheme(theme) {
    const root = document.documentElement;
    if (theme === "dark" || (theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches)) {
      root.classList.add("dark");
    } else {
      root.classList.remove("dark");
    }
  }

  async function handleSaveSettings(updates) {
    setSaving(true);
    setSaveMsg("");
    try {
      const data = await api.updateSettings(updates);
      setSettings(data.settings);
      await refreshUser();
      setSaveMsg("Settings saved");
      setTimeout(() => setSaveMsg(""), 2000);
    } catch {
      setSaveMsg("Failed to save");
    } finally {
      setSaving(false);
    }
  }

  function handleToggle(field) {
    const updates = { [field]: !settings[field] };
    setSettings((prev) => ({ ...prev, ...updates }));
    handleSaveSettings(updates);
  }

  function handleThemeChange(theme) {
    setSettings((prev) => ({ ...prev, theme }));
    handleSaveSettings({ theme });
  }

  async function handleChangePassword(e) {
    e.preventDefault();
    setPwError("");
    setPwMsg("");
    if (!currentPw) { setPwError("Current password is required"); return; }
    if (newPw.length < 8) { setPwError("New password must be at least 8 characters"); return; }
    if (newPw !== confirmPw) { setPwError("Passwords do not match"); return; }
    if (currentPw === newPw) { setPwError("New password must be different"); return; }
    setPwSaving(true);
    try {
      await api.changePassword(currentPw, newPw);
      setPwMsg("Password updated successfully");
      setCurrentPw(""); setNewPw(""); setConfirmPw("");
    } catch (err) { setPwError(err.message); } finally { setPwSaving(false); }
  }

  function handleLogoutAll() { logout(); navigate("/login"); }

  return (
    <div>

      <div className="flex flex-col sm:flex-row gap-6 lg:gap-8">
        {/* Sidebar */}
        <nav className="w-48 lg:w-56 flex-shrink-0 hidden sm:block">
          <div className="space-y-1">
            {SECTIONS.map((s) => (
              <button
                key={s.id}
                onClick={() => setActiveSection(s.id)}
                className={`w-full text-left px-3 py-2 text-sm rounded-xl transition font-medium ${
                  activeSection === s.id
                    ? "bg-brand-50 dark:bg-brand-900/30 text-brand-700 dark:text-brand-400"
                    : "text-stone-600 dark:text-stone-400 hover:bg-stone-100 dark:hover:bg-stone-800"
                } active:scale-[0.98]`}
              >
                <span className="mr-2"><s.Icon size={16} /></span>
                {s.label}
              </button>
            ))}
          </div>
          <div className="mt-6 pt-4 border-t border-stone-200 dark:border-stone-700">
            <Link to="/dashboard" className="text-sm text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 font-medium">Back to Dashboard</Link>
          </div>
        </nav>

        {/* Mobile section tabs */}
        <div className="sm:hidden mb-4 -mt-2 overflow-x-auto">
          <div className="flex gap-2 pb-2">
            {SECTIONS.map((s) => (
              <button
                key={s.id}
                onClick={() => setActiveSection(s.id)}
                className={`px-3 py-1.5 text-xs rounded-full whitespace-nowrap font-medium transition ${
                  activeSection === s.id
                    ? "bg-brand-600 text-white"
                    : "bg-stone-100 dark:bg-stone-800 text-stone-600 dark:text-stone-400 hover:bg-stone-200 dark:hover:bg-stone-700"
                } active:scale-[0.97]`}
              >
                {s.label}
              </button>
            ))}
          </div>
        </div>

        {/* Content */}
        <div className="flex-1 min-w-0">
          {saveMsg && (
            <div className={`mb-4 text-sm px-4 py-2.5 rounded-xl font-medium ${
              saveMsg.includes("Failed") ? "bg-rose-50 dark:bg-rose-900/20 text-rose-700 dark:text-rose-400" : "bg-mint-50 dark:bg-mint-900/20 text-mint-700 dark:text-mint-400"
            }`}>
              {saveMsg}
            </div>
          )}

          {/* Account */}
          {activeSection === "account" && (
            <div className="space-y-6 animate-slide-up">
              <h2 className="section-title mb-4">Account</h2>
              <Card className="divide-y divide-stone-100 dark:divide-stone-700/50 shadow-premium">
                <div className="px-5 py-4 flex items-center justify-between">
                  <div>
                    <p className="text-sm font-medium text-stone-900 dark:text-stone-100">Name</p>
                    <p className="text-xs text-stone-500 dark:text-stone-400">{user?.name}</p>
                  </div>
                  <Link to={`/profile/${user?.id}`} className="text-xs text-brand-600 dark:text-brand-400 hover:text-brand-700 dark:hover:text-brand-300 font-medium">Edit profile</Link>
                </div>
                <div className="px-5 py-4 flex items-center justify-between">
                  <div>
                    <p className="text-sm font-medium text-stone-900 dark:text-stone-100">Email</p>
                    <p className="text-xs text-stone-500 dark:text-stone-400">{user?.email}</p>
                  </div>
                  <span className="badge badge-success">Verified</span>
                </div>
                <div className="px-5 py-4">
                  <p className="text-sm font-medium text-stone-900 dark:text-stone-100 mb-3">Change Password</p>
                  <form onSubmit={handleChangePassword} className="space-y-3 max-w-sm">
                    {pwError && <div className="bg-rose-50 dark:bg-rose-900/20 text-rose-700 dark:text-rose-400 text-xs px-3 py-2 rounded-xl">{pwError}</div>}
                    {pwMsg && <div className="bg-mint-50 dark:bg-mint-900/20 text-mint-700 dark:text-mint-400 text-xs px-3 py-2 rounded-xl">{pwMsg}</div>}
                    <PasswordInput label="Current Password" name="current_password" value={currentPw} onChange={(e) => setCurrentPw(e.target.value)} placeholder="Current password" autoComplete="current-password" />
                    <PasswordInput label="New Password" name="new_password" value={newPw} onChange={(e) => setNewPw(e.target.value)} placeholder="New password (min 8 characters)" autoComplete="new-password" />
                    <PasswordInput label="Confirm New Password" name="confirm_password" value={confirmPw} onChange={(e) => setConfirmPw(e.target.value)} placeholder="Confirm new password" autoComplete="new-password" />
                    <Button variant="primary" type="submit" loading={pwSaving}>Update Password</Button>
                  </form>
                </div>
              </Card>
            </div>
          )}

          {/* Privacy */}
          {activeSection === "privacy" && (
            <div className="animate-slide-up">
              <h2 className="section-title mb-4">Privacy</h2>
              <Card className="divide-y divide-stone-100 dark:divide-stone-700/50 shadow-premium">
                <div className="px-5 py-4 flex items-center justify-between">
                  <div>
                    <p className="text-sm font-medium text-stone-900 dark:text-stone-100">Show email on profile</p>
                    <p className="text-xs text-stone-500 dark:text-stone-400">Other users can see your email address</p>
                  </div>
                  <Toggle checked={settings.show_email} onChange={() => handleToggle("show_email")} />
                </div>
                <div className="px-5 py-4 flex items-center justify-between">
                  <div>
                    <p className="text-sm font-medium text-stone-900 dark:text-stone-100">Show location on profile</p>
                    <p className="text-xs text-stone-500 dark:text-stone-400">Display your location to other users</p>
                  </div>
                  <Toggle checked={settings.show_location} onChange={() => handleToggle("show_location")} />
                </div>
                <div className="px-5 py-4 flex items-center justify-between">
                  <div>
                    <p className="text-sm font-medium text-stone-900 dark:text-stone-100">Show availability on profile</p>
                    <p className="text-xs text-stone-500 dark:text-stone-400">Let others see when you're available</p>
                  </div>
                  <Toggle checked={settings.show_availability} onChange={() => handleToggle("show_availability")} />
                </div>
              </Card>
            </div>
          )}

          {/* Notifications */}
          {activeSection === "notifications" && (
            <div className="animate-slide-up">
              <h2 className="section-title mb-4">Notifications</h2>
              <Card className="divide-y divide-stone-100 dark:divide-stone-700/50 shadow-premium">
                <div className="px-5 py-4 flex items-center justify-between">
                  <div>
                    <p className="text-sm font-medium text-stone-900 dark:text-stone-100">Email notifications</p>
                    <p className="text-xs text-stone-500 dark:text-stone-400">Receive email updates about your activity</p>
                  </div>
                  <Toggle checked={settings.email_notifications} onChange={() => handleToggle("email_notifications")} />
                </div>
                <div className="px-5 py-4 flex items-center justify-between">
                  <div>
                    <p className="text-sm font-medium text-stone-900 dark:text-stone-100">Request notifications</p>
                    <p className="text-xs text-stone-500 dark:text-stone-400">Get notified when someone sends you a learning request</p>
                  </div>
                  <Toggle checked={settings.request_notifications} onChange={() => handleToggle("request_notifications")} />
                </div>
                <div className="px-5 py-4 flex items-center justify-between">
                  <div>
                    <p className="text-sm font-medium text-stone-900 dark:text-stone-100">Session reminders</p>
                    <p className="text-xs text-stone-500 dark:text-stone-400">Reminders before scheduled sessions</p>
                  </div>
                  <Toggle checked={settings.session_reminders} onChange={() => handleToggle("session_reminders")} />
                </div>
              </Card>
            </div>
          )}

          {/* Security */}
          {activeSection === "security" && (
            <div className="animate-slide-up">
              <h2 className="section-title mb-4">Security</h2>
              <Card className="p-5 shadow-premium">
                <h3 className="text-sm font-medium text-stone-900 dark:text-stone-100 mb-2">Log out of all sessions</h3>
                <p className="text-xs text-stone-500 dark:text-stone-400 mb-4">This will log you out from this device. You'll need to sign in again.</p>
                <Button variant="danger" onClick={handleLogoutAll}>Log out</Button>
              </Card>
            </div>
          )}

          {/* Theme */}
          {activeSection === "theme" && (
            <div className="animate-slide-up">
              <h2 className="section-title mb-4">Theme</h2>
              <Card className="p-5 shadow-premium">
                <p className="text-sm text-stone-600 dark:text-stone-400 mb-4">Choose your preferred appearance.</p>
                <div className="grid gap-3 sm:grid-cols-3">
                  {[
                    { value: "light", label: "Light", Icon: Sun },
                    { value: "dark", label: "Dark", Icon: Moon },
                    { value: "system", label: "System", Icon: Monitor },
                  ].map((t) => (
                    <button
                      key={t.value}
                      onClick={() => handleThemeChange(t.value)}
                      className={`border-2 rounded-xl px-4 py-3 text-center transition-all duration-200 hover:shadow-premium-hover ${
                        settings.theme === t.value
                          ? "border-brand-600 bg-brand-50 dark:bg-brand-900/30 text-brand-700 dark:text-brand-400"
                          : "border-stone-200 dark:border-stone-700 hover:border-stone-300 dark:hover:border-stone-600 text-stone-700 dark:text-stone-300"
                      }`}
                    >
                      <span className="block mb-1"><t.Icon size={24} /></span>
                      <span className="text-sm font-medium">{t.label}</span>
                    </button>
                  ))}
                </div>
              </Card>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
