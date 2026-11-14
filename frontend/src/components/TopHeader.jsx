import { useState, useRef, useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api.js";
import { parseUTCDate } from "../lib/dateUtils.js";
import GlobalSearch from "./GlobalSearch.jsx";
import { Bell, Search, X, Menu } from "lucide-react";

export default function TopHeader({ title, onToggleSidebar }) {
  const navigate = useNavigate();

  const [bellOpen, setBellOpen] = useState(false);
  const [mobileSearchOpen, setMobileSearchOpen] = useState(false);
  const [notifications, setNotifications] = useState([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [notifsLoading, setNotifsLoading] = useState(false);

  const bellRef = useRef(null);

  useEffect(() => {
    function handleClickOutside(e) {
      if (bellRef.current && !bellRef.current.contains(e.target)) setBellOpen(false);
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

  function handleSearchNavigate(path) {
    setMobileSearchOpen(false);
    navigate(path);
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
    <header className="relative flex items-center justify-between gap-3 px-3 sm:px-8 py-3 sm:py-4 border-b border-stone-100 dark:border-stone-800 bg-white/70 dark:bg-stone-900/70 backdrop-blur-xl sticky top-0 z-30">
      <div className="flex items-center gap-1 sm:gap-3 min-w-0">
        {/* Mobile hamburger */}
        {onToggleSidebar && (
          <button
            onClick={onToggleSidebar}
            aria-label="Open menu"
            className="lg:hidden w-11 h-11 flex-shrink-0 rounded-xl flex items-center justify-center hover:bg-stone-100 dark:hover:bg-stone-800 transition-all duration-200"
          >
            <Menu className="w-5 h-5 text-stone-500 dark:text-stone-400" />
          </button>
        )}

        <h1 className="font-display text-lg sm:text-xl font-bold text-stone-900 dark:text-stone-100 truncate min-w-0">
          {title}
        </h1>
      </div>

      {/* Global search — desktop (centered in the free space, wider now) */}
      <div className="hidden md:flex flex-1 justify-center px-4">
        <GlobalSearch className="w-full max-w-2xl" onNavigate={handleSearchNavigate} />
      </div>

      <div className="flex items-center gap-1 sm:gap-2 flex-shrink-0">
        {/* Mobile search toggle */}
        <button
          onClick={() => setMobileSearchOpen((v) => !v)}
          aria-label="Search"
          className="md:hidden w-11 h-11 flex-shrink-0 rounded-xl flex items-center justify-center hover:bg-stone-100 dark:hover:bg-stone-800 transition-all duration-200"
        >
          <Search className="w-5 h-5 text-stone-500 dark:text-stone-400" />
        </button>

        {/* Notification bell */}
        <div className="relative" ref={bellRef}>
          <button
            onClick={openBell}
            aria-label="Notifications"
            className="relative w-11 h-11 flex-shrink-0 rounded-xl flex items-center justify-center hover:bg-stone-100 dark:hover:bg-stone-800 transition-all duration-200"
          >
            <Bell className="w-5 h-5 text-stone-500 dark:text-stone-400" />
            {unreadCount > 0 && (
              <span className="absolute top-1.5 right-1.5 w-2.5 h-2.5 bg-coral-500 rounded-full border-2 border-white dark:border-stone-900 shadow-sm shadow-coral-500/50" />
            )}
          </button>

          {bellOpen && (
            <div className="absolute right-0 mt-2 w-80 max-w-[calc(100vw-2.5rem)] bg-white dark:bg-stone-800 rounded-xl shadow-elevated-lg border border-stone-200 dark:border-stone-700 py-2 z-50 max-h-96 overflow-y-auto">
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
      </div>

      {/* Global search — mobile expanded */}
      {mobileSearchOpen && (
        <div className="md:hidden absolute top-full left-0 right-0 px-4 py-3 bg-white/95 dark:bg-stone-900/95 backdrop-blur-xl border-b border-stone-100 dark:border-stone-800 shadow-sm z-40">
          <div className="flex items-center gap-2">
            <GlobalSearch autoFocus className="flex-1" onNavigate={handleSearchNavigate} />
            <button
              onClick={() => setMobileSearchOpen(false)}
              aria-label="Close search"
              className="p-2 rounded-lg text-stone-400 hover:text-stone-600 dark:hover:text-stone-200 hover:bg-stone-100 dark:hover:bg-stone-800 transition-colors"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}
    </header>
  );
}
