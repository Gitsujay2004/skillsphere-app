const AVATAR_COLORS = [
  "bg-brand-100 text-brand-700",
  "bg-coral-100 text-coral-700",
  "bg-mint-100 text-mint-700",
  "bg-amber-100 text-amber-700",
  "bg-rose-100 text-rose-700",
  "bg-sky-100 text-sky-700",
];

function hashString(str) {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = str.charCodeAt(i) + ((hash << 5) - hash);
  }
  return Math.abs(hash);
}

const SIZES = {
  xs: "w-6 h-6 text-[10px]",
  sm: "w-8 h-8 text-xs",
  md: "w-10 h-10 text-sm",
  lg: "w-12 h-12 text-base",
  xl: "w-20 h-20 text-2xl",
  "2xl": "w-24 h-24 text-3xl",
};

export default function Avatar({ src, name, size = "md", className = "" }) {
  const colorClass = AVATAR_COLORS[hashString(name || "") % AVATAR_COLORS.length];
  const sizeClass = SIZES[size] || SIZES.md;

  return (
    <div className={`${sizeClass} rounded-full flex items-center justify-center font-bold flex-shrink-0 overflow-hidden ring-2 ring-white dark:ring-stone-900 shadow-soft ${colorClass} ${className}`}>
      {src ? (
        <img src={src} alt={name || ""} className="w-full h-full object-cover" />
      ) : (
        name?.charAt(0) || "?"
      )}
    </div>
  );
}
