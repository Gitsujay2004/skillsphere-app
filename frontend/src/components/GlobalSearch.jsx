import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api.js";
import { Search, X, Star, Loader2 } from "lucide-react";

export default function GlobalSearch({ onNavigate, autoFocus = false, className = "", placeholder = "Search skills, users..." }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState({ skills: [], users: [] });
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const containerRef = useRef(null);
  const inputRef = useRef(null);
  const debounceRef = useRef(null);

  useEffect(() => {
    if (autoFocus) inputRef.current?.focus();
  }, [autoFocus]);

  useEffect(() => {
    function handleClickOutside(e) {
      if (containerRef.current && !containerRef.current.contains(e.target)) setOpen(false);
    }
    function handleEscape(e) {
      if (e.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", handleClickOutside);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
      document.removeEventListener("keydown", handleEscape);
    };
  }, []);

  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    const q = query.trim();
    if (q.length < 2) {
      setLoading(false);
      setError("");
      setOpen(false);
      return;
    }
    setLoading(true);
    setError("");
    debounceRef.current = setTimeout(async () => {
      try {
        const data = await api.globalSearch(q);
        setResults({ skills: data.skills || [], users: data.users || [] });
        setOpen(true);
      } catch (err) {
        setError(err.message || "Search failed");
      } finally {
        setLoading(false);
      }
    }, 300);
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [query]);

  function handleSubmit(e) {
    e.preventDefault();
    const q = query.trim();
    if (!q) return;
    setOpen(false);
    onNavigate(`/discover?q=${encodeURIComponent(q)}`);
  }

  function pick(path) {
    setOpen(false);
    onNavigate(path);
  }

  const total = results.skills.length + results.users.length;

  return (
    <div ref={containerRef} className={`relative ${className}`}>
      <form onSubmit={handleSubmit} className="relative">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-stone-400 dark:text-stone-500 pointer-events-none" />
        <input
          ref={inputRef}
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onFocus={() => { if (query.trim().length >= 2) setOpen(true); }}
          placeholder={placeholder}
          className="input-base !py-2 !pl-9 !pr-9"
        />
        {loading ? (
          <Loader2 className="absolute right-3 top-1/2 -translate-y-1/2 w-4 h-4 animate-spin text-stone-400" />
        ) : query ? (
          <button
            type="button"
            onClick={() => { setQuery(""); setOpen(false); inputRef.current?.focus(); }}
            className="absolute right-2 top-1/2 -translate-y-1/2 p-1 rounded-md text-stone-400 hover:text-stone-600 dark:hover:text-stone-200 transition-colors"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        ) : null}
      </form>

      {open && (
        <div className="absolute left-0 right-0 top-full mt-2 bg-white dark:bg-stone-800 rounded-xl shadow-elevated-lg border border-stone-200 dark:border-stone-700 py-2 z-50 max-h-96 overflow-y-auto">
          {loading && (
            <div className="px-4 py-6 text-center text-sm text-stone-400">Searching...</div>
          )}
          {!loading && error && (
            <div className="px-4 py-6 text-center text-sm text-stone-500">{error}</div>
          )}
          {!loading && !error && total === 0 && (
            <div className="px-4 py-6 text-center text-sm text-stone-500">
              No results for "{query}"
            </div>
          )}

          {!loading && !error && results.skills.length > 0 && (
            <>
              <p className="px-4 pt-1 pb-1.5 text-[10px] font-semibold uppercase tracking-wide text-stone-400 dark:text-stone-500">
                Skills
              </p>
              {results.skills.map((s) => (
                <button
                  key={s}
                  onClick={() => pick(`/discover?q=${encodeURIComponent(s)}`)}
                  className="w-full text-left px-4 py-2 flex items-center gap-2.5 hover:bg-stone-50 dark:hover:bg-stone-700/50 transition-colors"
                >
                  <Star className="w-4 h-4 text-brand-500 flex-shrink-0" />
                  <span className="text-sm text-stone-700 dark:text-stone-200 truncate">{s}</span>
                </button>
              ))}
            </>
          )}

          {!loading && !error && results.users.length > 0 && (
            <>
              <p className="px-4 pt-2 pb-1.5 text-[10px] font-semibold uppercase tracking-wide text-stone-400 dark:text-stone-500">
                Users
              </p>
              {results.users.map((u) => (
                <button
                  key={u.id}
                  onClick={() => pick(`/profile/${u.id}`)}
                  className="w-full text-left px-4 py-2 flex items-center gap-2.5 hover:bg-stone-50 dark:hover:bg-stone-700/50 transition-colors"
                >
                  <div className="w-6 h-6 rounded-full bg-brand-100 dark:bg-brand-900/30 flex items-center justify-center text-brand-600 dark:text-brand-400 text-xs font-bold flex-shrink-0 overflow-hidden">
                    {u.profile_photo ? (
                      <img src={u.profile_photo} alt="" className="w-6 h-6 object-cover" />
                    ) : (
                      (u.name || "U").charAt(0).toUpperCase()
                    )}
                  </div>
                  <span className="text-sm text-stone-700 dark:text-stone-200 truncate">{u.name}</span>
                  {u.location && (
                    <span className="text-xs text-stone-400 dark:text-stone-500 ml-auto truncate">{u.location}</span>
                  )}
                </button>
              ))}
            </>
          )}
        </div>
      )}
    </div>
  );
}
