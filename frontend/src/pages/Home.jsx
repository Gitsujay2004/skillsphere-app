import { Link } from "react-router-dom";
import { Zap } from "lucide-react";

export default function Home() {
  return (
    <div className="min-h-[80vh] flex items-center justify-center px-4">
      <div className="max-w-2xl text-center">
        <div className="animate-float w-20 h-20 mx-auto mb-6 rounded-3xl bg-gradient-to-br from-brand-500 to-coral-500 flex items-center justify-center shadow-glow-brand">
          <Zap size={40} className="text-white" />
        </div>
        <h1 className="animate-fade-in font-display text-4xl sm:text-5xl font-extrabold text-stone-900 dark:text-stone-100 mb-4 leading-tight">
          Learn anything from
          <span className="bg-gradient-to-r from-brand-500 to-coral-500 bg-clip-text text-transparent"> anyone</span>
        </h1>
        <p className="animate-slide-up text-lg text-stone-500 dark:text-stone-400 mb-8 max-w-lg mx-auto leading-relaxed" style={{ animationDelay: "100ms" }}>
          SkillSphere connects you with peers who can teach what you want to learn — and learn what you can teach.
        </p>
        <div className="animate-slide-up flex flex-col sm:flex-row items-center justify-center gap-3" style={{ animationDelay: "200ms" }}>
          <Link to="/register" className="btn-coral text-base !px-8 !py-3 w-full sm:w-auto text-center">
            Get Started Free
          </Link>
          <Link to="/login" className="btn-secondary text-base !px-8 !py-3 w-full sm:w-auto text-center">
            I have an account
          </Link>
        </div>
      </div>
    </div>
  );
}
