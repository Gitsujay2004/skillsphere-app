import { forwardRef } from "react";

const Input = forwardRef(function Input({ label, error, hint, valid = false, endAdornment, className = "", ...props }, ref) {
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
          aria-invalid={Boolean(error)}
          className={`input-base ${error ? "border-rose-300 dark:border-rose-700 focus:border-rose-400 focus:ring-rose-100 dark:focus:ring-rose-900/30" : valid ? "border-mint-400 dark:border-mint-700 focus:border-mint-500 focus:ring-mint-100 dark:focus:ring-mint-900/30" : ""} ${endAdornment ? "pr-12" : ""} ${className}`}
          {...props}
        />
        {endAdornment && <div className="absolute inset-y-0 right-0 flex items-center pr-3">{endAdornment}</div>}
      </div>
      {error && <p className="text-xs text-rose-600 dark:text-rose-400 mt-1.5">{error}</p>}
      {hint && !error && <p className="text-xs text-stone-400 dark:text-stone-500 mt-1.5">{hint}</p>}
    </div>
  );
});

export function Textarea({ label, error, hint, className = "", ...props }) {
  return (
    <div>
      {label && (
        <label className="block text-sm font-medium text-stone-700 dark:text-stone-300 mb-1.5">
          {label}
          {props.required && <span className="text-rose-500 ml-0.5">*</span>}
        </label>
      )}
      <textarea
        className={`input-base resize-none ${error ? "border-rose-300 dark:border-rose-700 focus:border-rose-400 focus:ring-rose-100 dark:focus:ring-rose-900/30" : ""} ${className}`}
        {...props}
      />
      {error && <p className="text-xs text-rose-600 dark:text-rose-400 mt-1.5">{error}</p>}
      {hint && !error && <p className="text-xs text-stone-400 dark:text-stone-500 mt-1.5">{hint}</p>}
    </div>
  );
}

export function Select({ label, error, children, className = "", ...props }) {
  return (
    <div>
      {label && (
        <label className="block text-sm font-medium text-stone-700 dark:text-stone-300 mb-1.5">
          {label}
        </label>
      )}
      <select
        className={`input-base bg-white dark:bg-stone-800 ${error ? "border-rose-300 dark:border-rose-700" : ""} ${className}`}
        {...props}
      >
        {children}
      </select>
      {error && <p className="text-xs text-rose-600 dark:text-rose-400 mt-1.5">{error}</p>}
    </div>
  );
}

export function FileInput({ label, hint, accept, className = "", ...props }) {
  return (
    <div>
      {label && (
        <label className="block text-sm font-medium text-stone-700 dark:text-stone-300 mb-1.5">{label}</label>
      )}
      <input
        type="file"
        accept={accept}
        className={`w-full text-sm text-stone-500 dark:text-stone-400 file:mr-3 file:py-2 file:px-4 file:rounded-xl file:border-0 file:text-sm file:font-semibold file:bg-brand-50 dark:file:bg-brand-950/50 file:text-brand-600 dark:file:text-brand-400 hover:file:bg-brand-100 dark:hover:file:bg-brand-900/50 file:cursor-pointer transition ${className}`}
        {...props}
      />
      {hint && <p className="text-xs text-stone-400 dark:text-stone-500 mt-1.5">{hint}</p>}
    </div>
  );
}

export default Input;
