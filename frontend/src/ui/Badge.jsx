const SKILL_COLORS = [
  { bg: "bg-brand-50 dark:bg-brand-950/50", text: "text-brand-600 dark:text-brand-400", border: "border-brand-200 dark:border-brand-800" },
  { bg: "bg-coral-50 dark:bg-coral-950/50", text: "text-coral-600 dark:text-coral-400", border: "border-coral-200 dark:border-coral-800" },
  { bg: "bg-emerald-50 dark:bg-emerald-950/50", text: "text-emerald-600 dark:text-emerald-400", border: "border-emerald-200 dark:border-emerald-800" },
  { bg: "bg-amber-50 dark:bg-amber-950/50", text: "text-amber-600 dark:text-amber-400", border: "border-amber-200 dark:border-amber-800" },
  { bg: "bg-rose-50 dark:bg-rose-950/50", text: "text-rose-600 dark:text-rose-400", border: "border-rose-200 dark:border-rose-800" },
  { bg: "bg-sky-50 dark:bg-sky-950/50", text: "text-sky-600 dark:text-sky-400", border: "border-sky-200 dark:border-sky-800" },
  { bg: "bg-violet-50 dark:bg-violet-950/50", text: "text-violet-600 dark:text-violet-400", border: "border-violet-200 dark:border-violet-800" },
  { bg: "bg-teal-50 dark:bg-teal-950/50", text: "text-teal-600 dark:text-teal-400", border: "border-teal-200 dark:border-teal-800" },
];

function hashString(str) {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = str.charCodeAt(i) + ((hash << 5) - hash);
  }
  return Math.abs(hash);
}

export function skillColor(name) {
  return SKILL_COLORS[hashString(name || "") % SKILL_COLORS.length];
}

export default function Badge({ children, color, variant = "filled", className = "" }) {
  if (color) {
    if (variant === "outlined") {
      return (
        <span className={`badge border ${color.bg.replace("bg-", "border-")} ${color.text} ${className}`}>
          {children}
        </span>
      );
    }
    return (
      <span className={`badge ${color.bg} ${color.text} ${className}`}>
        {children}
      </span>
    );
  }

  return (
    <span className={`badge bg-stone-100 dark:bg-stone-800 text-stone-600 dark:text-stone-300 ${className}`}>
      {children}
    </span>
  );
}

export function SkillBadge({ name, className = "" }) {
  const color = skillColor(name);
  return (
    <span className={`badge ${color.bg} ${color.text} font-medium ${className}`}>
      {name}
    </span>
  );
}

export function StatusBadge({ status, className = "" }) {
  const styles = {
    pending: "bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-400 border border-amber-200/80 dark:border-amber-800/60",
    accepted: "bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-400 border border-emerald-200/80 dark:border-emerald-800/60",
    rejected: "bg-rose-50 dark:bg-rose-950/50 text-rose-700 dark:text-rose-400 border border-rose-200/80 dark:border-rose-800/60",
    scheduled: "bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-400 border border-emerald-200/80 dark:border-emerald-800/60",
    completed: "bg-brand-50 dark:bg-brand-950/50 text-brand-700 dark:text-brand-400 border border-brand-200/80 dark:border-brand-800/60",
    cancelled: "bg-rose-50 dark:bg-rose-950/50 text-rose-700 dark:text-rose-400 border border-rose-200/80 dark:border-rose-800/60",
    "no-show": "bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-400 border border-amber-200/80 dark:border-amber-800/60",
    live: "bg-emerald-50 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-400 border border-emerald-200/80 dark:border-emerald-800/60",
    upcoming: "bg-brand-50 dark:bg-brand-950/50 text-brand-700 dark:text-brand-400 border border-brand-200/80 dark:border-brand-800/60",
    expired: "bg-stone-100 dark:bg-stone-800 text-stone-600 dark:text-stone-300 border border-stone-200 dark:border-stone-600",
    Beginner: "bg-sky-50 dark:bg-sky-950/50 text-sky-700 dark:text-sky-400 border border-sky-200/80 dark:border-sky-800/60",
    Intermediate: "bg-violet-50 dark:bg-violet-950/50 text-violet-700 dark:text-violet-400 border border-violet-200/80 dark:border-violet-800/60",
    Expert: "bg-amber-50 dark:bg-amber-950/50 text-amber-700 dark:text-amber-400 border border-amber-200/80 dark:border-amber-800/60",
  };

  return (
    <span className={`badge font-medium ${styles[status] || "bg-stone-100 dark:bg-stone-800 text-stone-600 dark:text-stone-300"} ${className}`}>
      {status}
    </span>
  );
}
