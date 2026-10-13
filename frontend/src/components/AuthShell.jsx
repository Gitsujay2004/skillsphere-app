import { Lightbulb, MessageCircle, Users, Zap } from "lucide-react";

const FEATURES = [
  {
    Icon: Users,
    title: "Smart peer matching",
    copy: "Get matched with people who want to learn exactly what you can teach.",
  },
  {
    Icon: Lightbulb,
    title: "Barter, not billing",
    copy: "Trade what you know for what you want to learn — no money involved.",
  },
  {
    Icon: MessageCircle,
    title: "Live learning sessions",
    copy: "Chat, schedule and run real-time sessions without leaving SkillSphere.",
  },
];

function BrandLogo({ dark = false }) {
  return (
    <div className="flex items-center gap-2.5">
      <div
        className={`w-10 h-10 rounded-xl flex items-center justify-center ${
          dark
            ? "bg-white/15 backdrop-blur border border-white/25"
            : "bg-gradient-to-br from-brand-500 to-coral-500"
        }`}
      >
        <Zap
          className={`w-5 h-5 ${dark ? "text-white" : ""}`}
          fill={dark ? "currentColor" : "none"}
          strokeWidth={2.5}
        />
      </div>
      <span
        className={`font-display text-xl font-bold tracking-tight ${
          dark ? "text-white" : "bg-gradient-to-r from-brand-600 to-brand-500 bg-clip-text text-transparent"
        }`}
      >
        SkillSphere
      </span>
    </div>
  );
}

/**
 * Split-screen layout shared by Login / Register:
 * branded gradient panel on one side, form on a subtle tinted background.
 */
export default function AuthShell({ children }) {
  return (
    <div className="min-h-screen flex">
      {/* Branded illustration panel (desktop only) */}
      <aside className="hidden lg:flex lg:w-[46%] xl:w-[52%] relative overflow-hidden hero-gradient p-12 xl:p-16 flex-col justify-between">
        <div className="absolute -top-24 -left-24 w-96 h-96 rounded-full bg-white/10 blur-3xl" aria-hidden />
        <div className="absolute bottom-0 -right-24 w-[28rem] h-[28rem] rounded-full bg-coral-400/20 blur-3xl" aria-hidden />
        <div className="absolute top-1/3 right-8 w-40 h-40 rounded-3xl bg-white/5 rotate-12 border border-white/10" aria-hidden />

        <div className="relative">
          <BrandLogo dark />
        </div>

        <div className="relative max-w-lg">
          <h2 className="font-display text-4xl xl:text-5xl font-extrabold leading-tight text-white">
            Learn together.
            <br />
            Grow together.
          </h2>
          <p className="mt-4 text-indigo-100 text-base leading-relaxed">
            Join a barter-learning community where knowledge is the currency — trade
            what you know for what you want to master.
          </p>

          <ul className="mt-10 space-y-6">
            {FEATURES.map(({ Icon, title, copy }) => (
              <li key={title} className="flex items-start gap-4">
                <span className="flex-shrink-0 w-11 h-11 rounded-xl bg-white/10 backdrop-blur border border-white/20 flex items-center justify-center">
                  <Icon className="w-5 h-5 text-white" strokeWidth={2} />
                </span>
                <span>
                  <span className="block text-white font-semibold">{title}</span>
                  <span className="block text-sm text-indigo-100 mt-0.5 leading-relaxed">{copy}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>

        <p className="relative text-xs text-indigo-200">
          © {new Date().getFullYear()} SkillSphere — learn together, grow together
        </p>
      </aside>

      {/* Form panel */}
      <main className="relative flex-1 flex flex-col min-h-screen bg-gradient-to-br from-brand-50 via-white to-brand-100/60 dark:from-stone-950 dark:via-stone-900 dark:to-stone-950">
        <div
          className="pointer-events-none absolute inset-0 opacity-[0.05] dark:opacity-[0.07]"
          style={{
            backgroundImage: "radial-gradient(circle at 1px 1px, rgb(79, 57, 246) 1px, transparent 0)",
            backgroundSize: "26px 26px",
          }}
          aria-hidden
        />
        <div className="lg:hidden relative flex items-center justify-center pt-8 px-4">
          <BrandLogo />
        </div>
        <div className="relative flex-1 flex items-center justify-center px-4 sm:px-8 py-10">
          {children}
        </div>
      </main>
    </div>
  );
}

export function OrDivider() {
  return (
    <div className="my-6">
      <div className="relative flex items-center">
        <div className="flex-grow border-t border-stone-200 dark:border-stone-700" />
        <span className="flex-shrink-0 px-4 text-xs font-medium uppercase tracking-wider text-stone-400 dark:text-stone-500">
          or
        </span>
        <div className="flex-grow border-t border-stone-200 dark:border-stone-700" />
      </div>
    </div>
  );
}

const GoogleIcon = () => (
  <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true">
    <path
      fill="#4285F4"
      d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"
    />
    <path
      fill="#34A853"
      d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"
    />
    <path
      fill="#FBBC05"
      d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"
    />
    <path
      fill="#EA4335"
      d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"
    />
  </svg>
);

export { GoogleIcon };

const FacebookIcon = () => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <path d="M24 12.073c0-6.627-5.373-12-12-12S0 5.446 0 12.073c0 5.99 4.388 10.954 10.125 11.854v-8.385H7.078v-3.47h3.047V9.43c0-3.007 1.792-4.669 4.533-4.669 1.312 0 2.686.235 2.686.235v2.953H15.83c-1.491 0-1.956.925-1.956 1.874v2.25h3.328l-.532 3.47h-2.796v8.385C19.612 23.027 24 18.062 24 12.073z" />
  </svg>
);

export function SocialButtons({ onGoogle, onFacebook }) {
  return (
    <div className="space-y-3">
      <button
        type="button"
        onClick={onGoogle}
        className="w-full flex items-center justify-center gap-3 px-4 py-3 bg-white dark:bg-stone-800 border border-stone-200 dark:border-stone-700 rounded-xl hover:bg-stone-50 dark:hover:bg-stone-700 hover:shadow-sm transition-all"
      >
        <GoogleIcon />
        <span className="text-sm font-medium text-stone-700 dark:text-stone-300">
          Continue with Google
        </span>
      </button>

      <button
        type="button"
        onClick={onFacebook}
        className="w-full flex items-center justify-center gap-3 px-4 py-3 bg-[#1877F2] hover:bg-[#166FE5] rounded-xl shadow-sm hover:shadow transition-all"
      >
        <FacebookIcon />
        <span className="text-sm font-medium text-white">Continue with Facebook</span>
      </button>
    </div>
  );
}
