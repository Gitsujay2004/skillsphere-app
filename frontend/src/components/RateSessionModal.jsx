import { useState } from "react";
import { Star, X } from "lucide-react";
import { api } from "../lib/api.js";
import Button from "../ui/Button.jsx";

export default function RateSessionModal({ session, onClose, onRated }) {
  const [rating, setRating] = useState(0);
  const [hover, setHover] = useState(0);
  const [feedback, setFeedback] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const teacherName = session.teacherName || session.other_user?.name;

  async function handleSubmit() {
    if (rating < 1) {
      setError("Please select a rating from 1 to 5 stars.");
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      await api.submitLiveSessionReview(session.id, rating, feedback.trim());
      if (onRated) onRated();
      onClose();
    } catch (err) {
      setError(err.message || "Failed to submit review. Please try again.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="fixed inset-0 bg-black/50 backdrop-blur-sm flex items-center justify-center z-50 p-4">
      <div className="bg-white dark:bg-stone-800 rounded-3xl shadow-card-active animate-scale-in w-full max-w-md p-6">
        <div className="flex items-center justify-between mb-1">
          <h2 className="font-display text-xl font-bold text-stone-900 dark:text-stone-100">
            Rate your session
          </h2>
          <button
            onClick={onClose}
            className="p-2 hover:bg-stone-100 dark:hover:bg-stone-700 rounded-lg transition-colors"
            aria-label="Close"
          >
            <X size={18} />
          </button>
        </div>
        <p className="text-sm text-stone-500 dark:text-stone-400 mb-5">
          with {teacherName || "your teacher"}
        </p>

        <div className="flex items-center justify-center gap-1.5 mb-3">
          {[1, 2, 3, 4, 5].map((star) => (
            <button
              key={star}
              type="button"
              onMouseEnter={() => setHover(star)}
              onMouseLeave={() => setHover(0)}
              onClick={() => setRating(star)}
              className="p-1 transition-transform hover:scale-110"
              aria-label={`${star} star`}
            >
              <Star
                size={36}
                className={
                  (hover || rating) >= star
                    ? "text-amber-400 fill-amber-400"
                    : "text-stone-300 dark:text-stone-600"
                }
              />
            </button>
          ))}
        </div>
        <p className="text-center text-sm text-stone-500 dark:text-stone-400 mb-4">
          {rating ? `${rating} / 5` : "Tap a star to rate"}
        </p>

        <textarea
          value={feedback}
          onChange={(e) => setFeedback(e.target.value)}
          rows={3}
          placeholder="Optional: share a short note about the session..."
          className="input-base w-full mb-4"
        />

        {error && (
          <p className="text-xs text-rose-600 dark:text-rose-400 mb-3">{error}</p>
        )}

        <div className="flex gap-3">
          <Button variant="ghost" className="flex-1" onClick={onClose}>
            Skip
          </Button>
          <Button variant="primary" className="flex-1" onClick={handleSubmit} loading={submitting}>
            {submitting ? "Submitting..." : "Submit Rating"}
          </Button>
        </div>
      </div>
    </div>
  );
}
