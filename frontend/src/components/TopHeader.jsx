import { useState, useRef, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { parseUTCDate } from "../lib/dateUtils.js";
import { Bell, ChevronDown } from "lucide-react";

export default function TopHeader({ title }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const [bellOpen, setBellOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [notifications, setNotifications] = useState([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [notifsLoading, setNotifsLoading] = useState(false);

  const bellRef = useRef(null);
  const profileRef = useRef(null);

  useEffect(() => {
    function handleClickOutside(e) {
      if (bellRef.current && !bellRef.current.contains(e.target)) setBellOpen(false);
      if (profileRef.current && !profileRef.current.contains(e.target)) setProfileOpen(false);
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  useEffect(() => {
    fetchUnreadCount();
    const interval = setInterval(fetchUnreadCount, 30000);
    return () => clearInterval(interval);
  }, []);

  async function fetchUnreadCount() {
    try {
      const data = await api.getUnreadCount();
      setUnreadCount(data.count || 0);
    } catch {}
  }

  async function openBell() {
    const next = !bellOpen;
    setBellOpen(next);
    setProfileOpen(false);
    if (next && notifications.length === 0) {
      setNotifsLoading(true);
      try {
        const data = await api.listNotifications();
        setNotifications(data.notifications || []);
      } catch {} finally {
        setNotifsLoading(false);
      }
    }
  }

  async function handleMarkAllRead() {
    try {
      await api.markAllNotificationsRead();
      setNotifications((prev) => prev.map((n) => ({ ...n, read: true })));
      setUnreadCount(0);
    } catch {}
  }

  async function handleNotifClick(notif) {
    if (!notif.read) {
      try {
        await api.markNotificationRead(notif.id);
        setNotifications((prev) => prev.map((n) => n.id === notif.id ? { ...n, read: true } : n));
        setUnreadCount((c) => Math.max(0, c - 1));
      } catch {}
    }
    setBellOpen(false);
    if (notif.data?.live_session_id) {
      navigate(`/classroom/${notif.data.live_session_id}`);
    } else if (notif.data?.chat_id) {
      navigate(`/chat/${notif.data.chat_id}`);
    }
  }

  function formatNotifTime(dateStr) {
    if (!dateStr) return "";
    const parsed = parseUTCDate(dateStr);
    const diff = Date.now() - parsed.getTime();
    const mins = Math.floor(diff / 60000);
    if (mins < 1) return "Just now";
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}h ago`;
    return parsed.toLocaleDateString();
  }

  return (
    <header className="flex items-center justify-between px-8 py-4 border-b border-stone-100 dark:border-stone-800 bg-white/70 dark:bg-stone-900/70 backdrop-blur-xl sticky top-0 z-30">
      <h1 className="font-display text-xl font-bold text-stone-900 dark:text-stone-100">
        {title}
      </h1>

      <div className="flex items-center gap-3">
        {/* Notification bell */}
        <div className="relative" ref={bellRef}>
          <button
            onClick={openBell}
            className="relative p-2.5 rounded-xl hover:bg-stone-100 dark:hover:bg-stone-800 transition-all duration-200"
          >
            <Bell className="w-5 h-5 text-stone-500 dark:text-stone-400" />
            {unreadCount > 0 && (
              <span className="absolute top-1.5 right-1.5 w-2.5 h-2.5 bg-coral-500 rounded-full border-2 border-white dark:border-stone-900 shadow-sm shadow-coral-500/50" />
            )}
          </button>

          {bellOpen && (
            <div className="absolute right-0 mt-2 w-80 bg-white dark:bg-stone-800 rounded-xl shadow-elevated-lg border border-stone-200 dark:border-stone-700 py-2 z-50 max-h-96 overflow-y-auto">
              <div className="px-4 py-2 border-b border-stone-100 dark:border-stone-700 flex items-center justify-between">
                <p className="text-sm font-semibold text-stone-900 dark:text-stone-100">Notifications</p>
                {unreadCount > 0 && (
                  <button
                    onClick={handleMarkAllRead}
                    className="text-xs text-brand-600 dark:text-brand-400 hover:text-brand-700 dark:hover:text-brand-300 font-medium"
                  >
                    Mark all read
                  </button>
                )}
              </div>

              {notifsLoading ? (
                <div className="px-4 py-6 text-center">
                  <p className="text-sm text-stone-400 dark:text-stone-500">Loading...</p>
                </div>
              ) : notifications.length === 0 ? (
                <div className="px-4 py-6 text-center">
                  <p className="text-sm text-stone-500 dark:text-stone-400">No notifications yet</p>
                </div>
              ) : (
                notifications.slice(0, 10).map((notif) => (
                  <button
                    key={notif.id}
                    onClick={() => handleNotifClick(notif)}
                    className={`w-full text-left px-4 py-3 hover:bg-stone-50 dark:hover:bg-stone-700/50 transition-colors border-b border-stone-50 dark:border-stone-700/50 last:border-0 ${
                      !notif.read ? "bg-brand-50/50 dark:bg-brand-900/10" : ""
                    }`}
                  >
                    <div className="flex items-start gap-3">
                      <div className={`w-2 h-2 rounded-full mt-1.5 flex-shrink-0 ${
                        !notif.read ? "bg-brand-500" : "bg-transparent"
                      }`} />
                      <div className="min-w-0 flex-1">
                        <p className="text-sm font-medium text-stone-900 dark:text-stone-100 truncate">{notif.title}</p>
                        <p className="text-xs text-stone-500 dark:text-stone-400 mt-0.5 line-clamp-2">{notif.message}</p>
                        <p className="text-[10px] text-stone-400 dark:text-stone-500 mt-1">{formatNotifTime(notif.created_at)}</p>
                      </div>
                    </div>
                  </button>
                ))
              )}
            </div>
          )}
        </div>

        {/* User info & profile dropdown */}
        <div className="relative" ref={profileRef}>
          <button
            onClick={() => { setProfileOpen((v) => !v); setBellOpen(false); }}
            className="flex items-center gap-2.5 p-1.5 -m-1.5 rounded-xl hover:bg-stone-100 dark:hover:bg-stone-800 transition-colors duration-200"
          >
            <div className="w-8 h-8 rounded-full bg-brand-100 dark:bg-brand-900/30 flex items-center justify-center text-brand-600 dark:text-brand-400 text-sm font-bold flex-shrink-0">
              {user?.profile_photo ? (
                <img src={user.profile_photo} alt="" className="w-8 h-8 rounded-full object-cover" />
              ) : (
                (user?.name || "U").charAt(0).toUpperCase()
              )}
            </div>
            <span className="text-sm font-medium text-stone-700 dark:text-stone-200 hidden sm:block">
              {user?.name || "User"}
            </span>
            <ChevronDown className="w-4 h-4 text-stone-400 dark:text-stone-500" />
          </button>

          {profileOpen && (
            <div className="absolute right-0 mt-2 w-48 bg-white dark:bg-stone-800 rounded-xl shadow-xl border border-stone-200 dark:border-stone-700 py-1 z-50">
              <button
                onClick={() => { setProfileOpen(false); navigate(`/profile/${user?.id}`); }}
                className="w-full text-left px-4 py-2 text-sm text-stone-700 dark:text-stone-200 hover:bg-stone-50 dark:hover:bg-stone-700 transition-colors"
              >
                View Profile
              </button>
              <button
                onClick={() => { setProfileOpen(false); navigate("/settings"); }}
                className="w-full text-left px-4 py-2 text-sm text-stone-700 dark:text-stone-200 hover:bg-stone-50 dark:hover:bg-stone-700 transition-colors"
              >
                Settings
              </button>
              <div className="border-t border-stone-100 dark:border-stone-700 my-1" />
              <button
                onClick={() => { setProfileOpen(false); logout(); navigate("/login"); }}
                className="w-full text-left px-4 py-2 text-sm text-rose-600 dark:text-rose-400 hover:bg-stone-50 dark:hover:bg-stone-700 transition-colors"
              >
                Log out
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
