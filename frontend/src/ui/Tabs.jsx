export default function Tabs({ tabs, active, onChange, className = "" }) {
  return (
    <div className={`flex max-w-full gap-1 overflow-x-auto bg-stone-100 dark:bg-stone-800/80 p-1 rounded-xl w-fit ${className}`}>
      {tabs.map((tab) => {
        const isActive = active === tab.id;
        return (
          <button
            key={tab.id}
            onClick={() => onChange(tab.id)}
            className={`px-4 py-1.5 rounded-lg text-sm font-medium transition-all duration-200 ${
              isActive
                ? "bg-white dark:bg-stone-700 text-stone-900 dark:text-stone-100 shadow-sm"
                : "text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 hover:bg-stone-50 dark:hover:bg-stone-700/50"
            }`}
          >
            {tab.label}
            {tab.count != null && (
              <span className={`ml-1.5 text-xs px-1.5 py-0.5 rounded-full font-medium ${
                isActive ? "bg-brand-50 dark:bg-brand-950/50 text-brand-600 dark:text-brand-400" : "bg-stone-200 dark:bg-stone-700 text-stone-500 dark:text-stone-400"
              }`}>
                {tab.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
