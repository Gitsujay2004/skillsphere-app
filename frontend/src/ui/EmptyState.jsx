export default function EmptyState({
  icon,
  title,
  description,
  action,
  className = "",
}) {
  return (
    <div className={`text-center py-16 px-6 ${className}`}>
      {icon && (
        <div className="w-20 h-20 mx-auto mb-6 rounded-2xl bg-gradient-to-br from-brand-50 via-brand-100/80 to-coral-50 dark:from-brand-950/60 dark:via-brand-900/30 dark:to-coral-950/60 flex items-center justify-center text-brand-400 dark:text-brand-300 shadow-sm animate-float">
          {icon}
        </div>
      )}
      {title && (
        <h3 className="font-display text-lg font-bold text-stone-800 dark:text-stone-100 mb-2">
          {title}
        </h3>
      )}
      {description && (
        <p className="text-sm text-stone-500 dark:text-stone-400 max-w-sm mx-auto leading-relaxed">
          {description}
        </p>
      )}
      {action && <div className="mt-6">{action}</div>}
    </div>
  );
}
