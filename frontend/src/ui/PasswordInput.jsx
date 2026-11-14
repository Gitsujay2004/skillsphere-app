import { forwardRef, useState } from "react";
import { Eye, EyeOff } from "lucide-react";

const PasswordInput = forwardRef(function PasswordInput(
  { label, error, hint, valid = false, ariaLabel, className = "", ...props },
  ref,
) {
  const [visible, setVisible] = useState(false);
  const toggleLabel = ariaLabel || (label ? `Toggle ${label.toLowerCase()} visibility` : "Toggle password visibility");

  return (
    <div>
      {label && (
        <label className="block text-sm font-medium text-stone-700 dark:text-stone-300 mb-1.5">
          {label}
          {props.required && <span className="text-rose-500 ml-0.5">*</span>}
        </label>
      )}
      <div className="relative">
        <input
          ref={ref}
          id={props.id || props.name}
          type={visible ? "text" : "password"}
          aria-invalid={Boolean(error)}
          className={`input-base pr-12 ${error ? "border-rose-300 dark:border-rose-700 focus:border-rose-400 focus:ring-rose-100 dark:focus:ring-rose-900/30" : valid ? "border-mint-400 dark:border-mint-700 focus:border-mint-500 focus:ring-mint-100 dark:focus:ring-mint-900/30" : ""} ${className}`}
          {...props}
        />
        <button
          type="button"
          onClick={() => setVisible((v) => !v)}
          aria-label={visible ? `Hide ${toggleLabel}` : `Show ${toggleLabel}`}
          aria-pressed={visible}
          className="absolute inset-y-0 right-0 flex items-center justify-center px-3 text-stone-400 dark:text-stone-500 hover:text-stone-600 dark:hover:text-stone-300 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-400 rounded-xl"
        >
          <span className="flex items-center justify-center h-8 w-8">
            {visible ? <Eye size={18} /> : <EyeOff size={18} />}
          </span>
        </button>
      </div>
      {error && <p className="text-xs text-rose-600 dark:text-rose-400 mt-1.5">{error}</p>}
      {hint && !error && <p className="text-xs text-stone-400 dark:text-stone-500 mt-1.5">{hint}</p>}
    </div>
  );
});

export default PasswordInput;
