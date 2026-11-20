import { Component } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle } from "lucide-react";
import { friendlyNotification } from "../lib/notification.mjs";

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, errorInfo) {
    console.error("[ErrorBoundary]", error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      const message = friendlyNotification(this.state.error, { category: "general" }).message;
      return (
        <div className="min-h-screen bg-stone-50 dark:bg-stone-900 dark:text-stone-100 flex items-center justify-center p-8">
          <div className="max-w-md w-full text-center">
            <div className="mb-4 flex justify-center"><AlertTriangle size={48} className="text-[#A66A00]" /></div>
            <h1 className="section-title mb-2">Something went wrong</h1>
            <p className="text-sm text-[#72521D] mb-6">
              {message}
            </p>
            <div className="flex gap-3 justify-center">
              <button onClick={() => this.setState({ hasError: false, error: null })} className="btn-primary text-sm">
                Try again
              </button>
              <Link to="/dashboard" className="btn-ghost text-sm">
                Go to Dashboard
              </Link>
            </div>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}
