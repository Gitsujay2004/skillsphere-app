import { useEffect, useState, useCallback } from "react";
import { subscribeToast, dismissToast } from "../lib/toast.js";

function ToastItem({ toast, onClose }) {
  const [leaving, setLeaving] = useState(false);

  useEffect(() => {
    if (toast.duration <= 0) return;
    const t = setTimeout(() => setLeaving(true), toast.duration);
    return () => clearTimeout(t);
  }, [toast.duration]);

  useEffect(() => {
    if (!leaving) return;
    const t = setTimeout(() => onClose(toast.id), 200);
    return () => clearTimeout(t);
  }, [leaving, onClose, toast.id]);

  const base =
    "pointer-events-auto w-full max-w-sm rounded-xl border px-4 py-3 shadow-lg text-sm flex items-start gap-2 transition-all duration-200";
  const styles =
    toast.type === "error"
      ? "bg-rose-50 dark:bg-rose-950/40 border-rose-200 dark:border-rose-800 text-rose-900 dark:text-rose-100"
      : toast.type === "success"
        ? "bg-emerald-50 dark:bg-emerald-950/40 border-emerald-200 dark:border-emerald-800 text-emerald-900 dark:text-emerald-100"
        : "bg-white dark:bg-stone-800 border-stone-200 dark:border-stone-700 text-stone-900 dark:text-stone-100";

  return (
    <div
      className={`${base} ${styles} ${leaving ? "opacity-0 translate-y-1" : "opacity-100 translate-y-0"}`}
      role="status"
      aria-live="polite"
    >
      <span className="flex-1 break-words">{toast.message}</span>
      <button
        type="button"
        onClick={() => setLeaving(true)}
        className="shrink-0 text-current/70 hover:text-current"
        aria-label="Close"
      >
        ×
      </button>
    </div>
  );
}

export default function ToastHost() {
  const [toasts, setToasts] = useState([]);

  useEffect(() => {
    const unsub = subscribeToast((payload) => {
      if (payload && payload.__dismiss) {
        setToasts((prev) => prev.filter((t) => t.id !== payload.id));
        return;
      }
      if (payload && payload.id) {
        setToasts((prev) => [...prev, payload].slice(-5));
      }
    });
    return unsub;
  }, []);

  const remove = useCallback((id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
    dismissToast(id);
  }, []);

  return (
    <div
      className="fixed top-4 right-4 z-[9999] flex flex-col gap-2 pointer-events-none max-w-[calc(100vw-2rem)]"
      aria-label="Notifications"
    >
      {toasts.map((t) => (
        <ToastItem key={t.id} toast={t} onClose={remove} />
      ))}
    </div>
  );
}
