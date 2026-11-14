export default function Spinner({ size = "md", className = "" }) {
  const sizes = {
    sm: "h-4 w-4",
    md: "h-5 w-5",
    lg: "h-8 w-8",
  };

  return (
    <svg
      className={`animate-spin text-brand-500 ${sizes[size] || sizes.md} ${className}`}
      viewBox="0 0 24 24"
      fill="none"
    >
      <circle className="opacity-15" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path className="opacity-90" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
    </svg>
  );
}

export function LoadingState({ text = "Loading...", className = "" }) {
  return (
    <div className={`flex flex-col items-center justify-center gap-4 py-16 ${className}`}>
      <div className="relative">
        <Spinner size="lg" />
        <div className="absolute inset-0 rounded-full bg-brand-400/20 animate-ping" />
      </div>
      <span className="text-sm text-stone-500 dark:text-stone-400 font-medium">{text}</span>
    </div>
  );
}

export function SkeletonCard({ className = "" }) {
  return (
    <div className={`rounded-3xl bg-white dark:bg-stone-900 p-5 space-y-3 shadow-premium ${className}`}>
      <div className="flex items-center gap-3">
        <div className="w-12 h-12 rounded-full skeleton" />
        <div className="flex-1 space-y-2">
          <div className="h-4 w-32 skeleton" />
          <div className="h-3 w-24 skeleton" />
        </div>
      </div>
      <div className="space-y-2">
        <div className="h-3 w-full skeleton" />
        <div className="h-3 w-3/4 skeleton" />
      </div>
    </div>
  );
}

export function SkeletonList({ count = 3, className = "" }) {
  return (
    <div className={`space-y-4 ${className}`}>
      {Array.from({ length: count }).map((_, i) => (
        <SkeletonCard key={i} />
      ))}
    </div>
  );
}

export function SkeletonStats({ className = "" }) {
  return (
    <div className={`grid gap-3 sm:gap-4 grid-cols-1 min-[340px]:grid-cols-2 lg:grid-cols-4 ${className}`}>
      {Array.from({ length: 4 }).map((_, i) => (
        <div key={i} className="rounded-3xl bg-white dark:bg-stone-900 p-4 sm:p-5 shadow-premium">
          <div className="flex flex-col items-start gap-2.5 sm:flex-row sm:items-center sm:gap-4">
            <div className="w-10 h-10 sm:w-12 sm:h-12 rounded-xl skeleton flex-shrink-0" />
            <div className="flex-1 min-w-0 w-full space-y-2">
              <div className="h-3 w-16 skeleton" />
              <div className="h-7 w-12 skeleton" />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

export function SkeletonBanner({ className = "" }) {
  return (
    <div className={`hero-gradient rounded-3xl p-8 ${className}`}>
      <div className="max-w-md space-y-3">
        <div className="h-7 w-48 bg-white/20 rounded-lg skeleton" />
        <div className="h-4 w-64 bg-white/15 rounded-lg skeleton" />
        <div className="h-10 w-36 bg-white/20 rounded-xl skeleton mt-2" />
      </div>
    </div>
  );
}

export function SkeletonListItem({ className = "" }) {
  return (
    <div className={`rounded-3xl bg-white dark:bg-stone-900 p-4 shadow-premium flex items-center gap-4 ${className}`}>
      <div className="w-11 h-11 rounded-full skeleton flex-shrink-0" />
      <div className="flex-1 space-y-2">
        <div className="h-4 w-28 skeleton" />
        <div className="h-3 w-48 skeleton" />
      </div>
      <div className="h-3 w-12 skeleton" />
    </div>
  );
}

export function SkeletonProfile({ className = "" }) {
  return (
    <div className={`space-y-6 ${className}`}>
      <div className="rounded-3xl bg-white dark:bg-stone-900 p-6 shadow-premium">
        <div className="flex items-center gap-5">
          <div className="w-20 h-20 rounded-full skeleton" />
          <div className="space-y-3 flex-1">
            <div className="h-6 w-40 skeleton" />
            <div className="h-4 w-28 skeleton" />
            <div className="h-5 w-24 rounded-full skeleton" />
          </div>
        </div>
      </div>
      <div className="space-y-3">
        <div className="h-3 w-20 skeleton" />
        <div className="rounded-3xl bg-white dark:bg-stone-900 p-5 shadow-premium space-y-2">
          <div className="h-3 w-full skeleton" />
          <div className="h-3 w-3/4 skeleton" />
        </div>
      </div>
      <div className="space-y-3">
        <div className="h-3 w-24 skeleton" />
        <div className="grid grid-cols-2 gap-3">
          <div className="rounded-3xl bg-white dark:bg-stone-900 p-4 shadow-premium space-y-2">
            <div className="h-4 w-20 skeleton" />
            <div className="h-3 w-16 skeleton" />
          </div>
          <div className="rounded-3xl bg-white dark:bg-stone-900 p-4 shadow-premium space-y-2">
            <div className="h-4 w-20 skeleton" />
            <div className="h-3 w-16 skeleton" />
          </div>
        </div>
      </div>
    </div>
  );
}
