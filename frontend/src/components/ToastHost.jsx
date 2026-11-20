import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  FileText,
  FileWarning,
  Info,
  LockKeyhole,
  Radio,
  Sparkles,
  Timer,
  UploadCloud,
  Video,
  WifiOff,
  X,
} from "lucide-react";
import { subscribeToast, dismissToast, showError } from "../lib/toast.js";
import { notificationKey } from "../lib/notification.mjs";

const CATEGORY_ICONS = {
  auth: LockKeyhole,
  network: WifiOff,
  websocket: Radio,
  pdf: FileText,
  ai: Sparkles,
  notes: FileText,
  recording: Video,
  upload: UploadCloud,
  timeout: Timer,
  validation: AlertTriangle,
};

function ToastIcon({ toast, iconClass }) {
  const Icon =
    toast.type === "success"
      ? CheckCircle2
      : toast.type === "info"
        ? Info
        : toast.type === "warning"
          ? AlertTriangle
          : CATEGORY_ICONS[toast.category] || AlertCircle;
  return <Icon size={18} className={`mt-0.5 shrink-0 ${iconClass}`} aria-hidden="true" />;
}

function ToastItem({ toast, onClose }) {
  const [leaving, setLeaving] = useState(false);

  useEffect(() => {
    if (toast.duration <= 0) return undefined;
    const timer = setTimeout(() => setLeaving(true), toast.duration);
    return () => clearTimeout(timer);
  }, [toast.duration]);

  useEffect(() => {
    if (!leaving) return undefined;
    const timer = setTimeout(() => onClose(toast.id), 220);
    return () => clearTimeout(timer);
  }, [leaving, onClose, toast.id]);

  const isError = toast.type === "error" || toast.type === "warning";
  const styles = isError
    ? {
        container: "border-[#F2D28B] bg-[#FFF4D6] text-[#72521D]",
        icon: "text-[#A66A00]",
        button: "text-[#A66A00]/70 hover:text-[#A66A00] hover:bg-[#F2D28B]/40",
      }
    : toast.type === "success"
      ? {
          container: "border-emerald-200 bg-emerald-50 text-emerald-900",
          icon: "text-emerald-600",
          button: "text-emerald-700/70 hover:text-emerald-800 hover:bg-emerald-100",
        }
      : {
          container: "border-sky-200 bg-sky-50 text-sky-900",
          icon: "text-sky-600",
          button: "text-sky-700/70 hover:text-sky-800 hover:bg-sky-100",
        };

  return (
    <div
      data-type={toast.type}
      data-category={toast.category}
      className={`pointer-events-auto w-full rounded-2xl border px-4 py-3 text-[13px] leading-relaxed shadow-[0_12px_32px_-12px_rgba(110,78,16,0.4)] backdrop-blur-sm ${styles.container} ${
        leaving ? "notification-exit" : "notification-enter"
      }`}
      role={isError ? "alert" : "status"}
      aria-live={toast.type === "error" ? "assertive" : "polite"}
      aria-atomic="true"
    >
      <div className="flex items-start gap-3">
        <ToastIcon toast={toast} iconClass={styles.icon} />
        <span className="min-w-0 flex-1 break-words font-medium">{toast.message}</span>
        <button
          type="button"
          onClick={() => setLeaving(true)}
          className={`-mr-1 -mt-0.5 shrink-0 rounded-lg p-1 transition-colors ${styles.button}`}
          aria-label="Dismiss notification"
        >
          <X size={15} strokeWidth={2.4} aria-hidden="true" />
        </button>
      </div>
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
      if (!payload?.id) return;
      setToasts((prev) => {
        const key = notificationKey(payload);
        if (prev.some((t) => notificationKey(t) === key)) return prev;
        return [...prev, payload].slice(-5);
      });
    });
    return unsub;
  }, []);

  useEffect(() => {
    const onError = (event) => {
      if (event.target && event.target !== window) return;
      showError(event.error || "Something went wrong. Please try again.", { category: "general" });
    };
    const onRejection = (event) => {
      showError(event.reason || "Something went wrong. Please try again.", { category: "general" });
    };
    window.addEventListener("error", onError);
    window.addEventListener("unhandledrejection", onRejection);
    return () => {
      window.removeEventListener("error", onError);
      window.removeEventListener("unhandledrejection", onRejection);
    };
  }, []);

  const remove = useCallback((id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
    dismissToast(id);
  }, []);

  return (
    <div
      className="pointer-events-none fixed inset-x-3 top-3 z-[9999] flex max-h-[calc(100dvh-1.5rem)] flex-col gap-2.5 overflow-y-auto overscroll-contain sm:inset-x-auto sm:right-5 sm:top-5 sm:w-[min(26rem,calc(100vw-2.5rem))] sm:max-h-[calc(100dvh-2.5rem)]"
      aria-label="Notifications"
    >
      {toasts.map((toast) => (
        <ToastItem key={toast.id} toast={toast} onClose={remove} />
      ))}
    </div>
  );
}
