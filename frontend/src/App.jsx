import { useEffect } from "react";
import { Routes, Route, Navigate } from "react-router-dom";
import { AuthProvider, useAuth } from "./context/AuthContext.jsx";
import Navbar from "./components/Navbar.jsx";
import AuthHeader from "./components/AuthHeader.jsx";
import ProtectedRoute from "./components/ProtectedRoute.jsx";
import ProtectedLayout from "./components/ProtectedLayout.jsx";
import Home from "./pages/Home.jsx";
import Register from "./pages/Register.jsx";
import Login from "./pages/Login.jsx";
import VerifyEmail from "./pages/VerifyEmail.jsx";
import CompleteProfile from "./pages/CompleteProfile.jsx";
import ForgotPassword from "./pages/ForgotPassword.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import Skills from "./pages/Skills.jsx";
import Discover from "./pages/Discover.jsx";
import Profile from "./pages/Profile.jsx";
import Requests from "./pages/Requests.jsx";
import ChatList from "./pages/ChatList.jsx";
import Chat from "./pages/Chat.jsx";
import SessionPage from "./pages/Session.jsx";
import Hub from "./pages/Hub.jsx";
import Settings from "./pages/Settings.jsx";
import ResumeAnalyser from "./pages/ResumeAnalyser.jsx";
import Quiz from "./pages/Quiz.jsx";
import ScheduleSession from "./pages/ScheduleSession.jsx";
import LiveClassroom from "./pages/LiveClassroom.jsx";
import SessionNotes from "./pages/SessionNotes.jsx";
import LiveSessions from "./pages/LiveSessions.jsx";
import ErrorBoundary from "./components/ErrorBoundary.jsx";
import OAuthCallback from "./components/OAuthCallback.jsx";
import ToastHost from "./components/ToastHost.jsx";

function ThemeManager() {
  const { user } = useAuth();

  useEffect(() => {
    const theme = user?.settings?.theme || "light";
    const root = document.documentElement;
    if (theme === "dark" || (theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches)) {
      root.classList.add("dark");
    } else {
      root.classList.remove("dark");
    }
  }, [user?.settings?.theme]);

  return null;
}

function PublicRoute({ children }) {
  const { user, loading } = useAuth();
  if (loading) return null;
  if (user) {
    if (!user.email_verified) return <Navigate to="/verify-email" replace />;
    if (!user.profile_complete) return <Navigate to="/complete-profile" replace />;
    return <Navigate to="/dashboard" replace />;
  }
  return children;
}

export default function App() {
  return (
    <AuthProvider>
      <ThemeManager />
      <ToastHost />
      <Routes>
        {/* Public routes: top navbar (auth pages use their own split-screen shell) */}
        <Route path="/" element={<div className="min-h-screen bg-surface-50 dark:bg-stone-900 dark:text-stone-100"><Navbar /><Home /></div>} />
        <Route path="/register" element={<PublicRoute><Register /></PublicRoute>} />
        <Route path="/login" element={<PublicRoute><Login /></PublicRoute>} />
        {/* Pre-onboarding pages: minimal header (logo + log out) only */}
        <Route path="/verify-email" element={<div className="min-h-screen bg-surface-50 dark:bg-stone-900 dark:text-stone-100"><AuthHeader /><VerifyEmail /></div>} />
        <Route path="/complete-profile" element={<ProtectedRoute><div className="min-h-screen bg-surface-50 dark:bg-stone-900 dark:text-stone-100"><AuthHeader /><CompleteProfile /></div></ProtectedRoute>} />
        <Route path="/forgot-password" element={<PublicRoute><ForgotPassword /></PublicRoute>} />
        <Route path="/oauth/callback" element={<OAuthCallback />} />

        {/* Protected routes: sidebar layout — wrapped in ErrorBoundary so a crash
            in ProtectedLayout / Sidebar / TopHeader shows a fallback instead of a blank page */}
        <Route element={<ProtectedRoute><ErrorBoundary><ProtectedLayout /></ErrorBoundary></ProtectedRoute>}>
          <Route path="/dashboard" element={<ErrorBoundary><Dashboard /></ErrorBoundary>} />
          <Route path="/skills" element={<ErrorBoundary><Skills /></ErrorBoundary>} />
          <Route path="/hub" element={<ErrorBoundary><Hub /></ErrorBoundary>} />
          <Route path="/settings" element={<ErrorBoundary><Settings /></ErrorBoundary>} />
          <Route path="/discover" element={<ErrorBoundary><Discover /></ErrorBoundary>} />
          <Route path="/profile/:id" element={<ErrorBoundary><Profile /></ErrorBoundary>} />
          <Route path="/requests" element={<ErrorBoundary><Requests /></ErrorBoundary>} />
          <Route path="/chat" element={<ErrorBoundary><ChatList /></ErrorBoundary>} />
          <Route path="/chat/:chatId" element={<ErrorBoundary><Chat /></ErrorBoundary>} />
          <Route path="/session/:sessionId" element={<ErrorBoundary><SessionPage /></ErrorBoundary>} />
          <Route path="/resume-analyser" element={<ErrorBoundary><ResumeAnalyser /></ErrorBoundary>} />
          <Route path="/quiz/:skill" element={<ErrorBoundary><Quiz /></ErrorBoundary>} />
          <Route path="/schedule-session" element={<ErrorBoundary><ScheduleSession /></ErrorBoundary>} />
          <Route path="/live-sessions" element={<ErrorBoundary><LiveSessions /></ErrorBoundary>} />
          <Route path="/classroom/:liveSessionId" element={<ErrorBoundary><LiveClassroom /></ErrorBoundary>} />
          <Route path="/classroom/:liveSessionId/notes" element={<ErrorBoundary><SessionNotes /></ErrorBoundary>} />
        </Route>

        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AuthProvider>
  );
}
