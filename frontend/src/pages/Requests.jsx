import { useState, useEffect } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../lib/api.js";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card from "../ui/Card.jsx";
import Avatar from "../ui/Avatar.jsx";
import Badge, { SkillBadge, StatusBadge } from "../ui/Badge.jsx";
import Button from "../ui/Button.jsx";
import Tabs from "../ui/Tabs.jsx";
import Spinner from "../ui/Spinner.jsx";
import { SkeletonList } from "../ui/Spinner.jsx";
import EmptyState from "../ui/EmptyState.jsx";
import { Mail, Send, Star } from "lucide-react";

export default function Requests() {
  useSetTitle("Requests");
  const [tab, setTab] = useState("incoming");
  const [requests, setRequests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [acting, setActing] = useState(null);
  const [alternatives, setAlternatives] = useState([]);
  const [error, setError] = useState("");
  const navigate = useNavigate();

  useEffect(() => { loadRequests(); }, [tab]);

  async function loadRequests() {
    setLoading(true); setError("");
    try {
      console.log("[Requests] Loading", tab, "requests...");
      const data = await api.getRequests(tab);
      console.log("[Requests] Got", data.requests?.length, "requests:", data.requests);
      setRequests((data.requests || []).filter((r) => r.from_user_id !== r.to_user_id));
    } catch (err) {
      console.error("[Requests] Failed to load:", err);
      setError(err.message);
      setRequests([]);
    } finally { setLoading(false); }
  }

  async function handleAccept(reqId) {
    setActing(reqId);
    try { await api.acceptRequest(reqId); setRequests((prev) => prev.map((r) => (r.id === reqId ? { ...r, status: "accepted" } : r))); }
    catch (err) { alert(err.message); } finally { setActing(null); }
  }

  async function handleReject(reqId) {
    setActing(reqId);
    try {
      const data = await api.rejectRequest(reqId);
      setRequests((prev) => prev.map((r) => (r.id === reqId ? { ...r, status: "rejected" } : r)));
      if (data.alternatives?.length > 0) setAlternatives(data.alternatives);
    } catch (err) { alert(err.message); } finally { setActing(null); }
  }

  async function handleStartChat(sessionId) {
    try { const data = await api.createChat(sessionId); navigate(`/chat/${data.id}`); } catch (err) { alert(err.message); }
  }

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="animate-slide-up">
        <h1 className="page-title mb-2">Requests</h1>
        <p className="page-subtitle">Manage incoming and outgoing learning requests from your connections.</p>
      </div>

      <Tabs
        tabs={[
          { id: "incoming", label: "Incoming" },
          { id: "outgoing", label: "Outgoing" },
        ]}
        active={tab}
        onChange={setTab}
        className="mb-6"
      />

      {loading && <div className="text-center py-10"><SkeletonList count={3} /></div>}

      {!loading && error && (
        <Card className="p-6">
          <div className="text-center">
            <p className="text-sm text-rose-600 dark:text-rose-400 mb-2">{error}</p>
            <Button variant="secondary" size="sm" onClick={loadRequests}>Retry</Button>
          </div>
        </Card>
      )}

      {!loading && !error && requests.length === 0 && (
        <Card className="p-6">
          <EmptyState
            icon={tab === "incoming" ? (
              <Mail size={40} className="text-stone-300 dark:text-stone-600" />
            ) : (
              <Send size={40} className="text-stone-300 dark:text-stone-600" />
            )}
            title={tab === "incoming" ? "No incoming requests" : "No outgoing requests"}
            description={tab === "incoming" ? "When someone wants to learn from you, their request will appear here." : "Send learning requests to teachers you'd like to connect with."}
            action={<Link to="/discover" className="btn-primary text-sm">Find someone to learn from</Link>}
          />
        </Card>
      )}

      {!loading && requests.length > 0 && (
        <div className="space-y-3 animate-slide-up">
          {requests.map((r) => {
            const otherUser = tab === "incoming"
              ? { name: r.from_user_name, photo: r.from_user_photo, id: r.from_user_id }
              : { name: r.to_user_name, photo: r.to_user_photo, id: r.to_user_id };

            return (
              <Card key={r.id} className="p-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 shadow-premium hover:shadow-premium-hover transition-all duration-200">
                <div className="flex items-center gap-3 min-w-0">
                  <Link to={`/profile/${otherUser.id}`}>
                    <Avatar src={otherUser.photo} name={otherUser.name} size="md" />
                  </Link>
                  <div className="min-w-0">
                    <Link to={`/profile/${otherUser.id}`} className="font-semibold text-stone-900 dark:text-stone-100 text-sm hover:text-brand-600 dark:hover:text-brand-400 transition-colors truncate block">
                      {otherUser.name}
                    </Link>
                    <p className="text-xs text-stone-500 dark:text-stone-400">
                      {tab === "incoming" ? "wants to learn" : "you want to learn"}{" "}
                      <SkillBadge name={r.skill} />
                    </p>
                    <p className="text-xs text-stone-400 dark:text-stone-500 mt-0.5">{new Date(r.created_at).toLocaleDateString()}</p>
                  </div>
                </div>

                <div className="flex items-center gap-3 flex-shrink-0 flex-wrap">
                  <StatusBadge status={r.status} />

                  {tab === "incoming" && r.status === "pending" && (
                    <div className="flex gap-2">
                      <Button variant="success" size="sm" onClick={() => handleAccept(r.id)} loading={acting === r.id}>Accept</Button>
                      <Button variant="secondary" size="sm" onClick={() => handleReject(r.id)} loading={acting === r.id}>Reject</Button>
                    </div>
                  )}

                  {r.status === "accepted" && r.session_id && (
                    <div className="flex gap-2">
                      <Link to="/dashboard" className="text-xs text-brand-600 dark:text-brand-400 hover:underline font-medium">Session</Link>
                      <Button variant="ghost" size="sm" onClick={() => handleStartChat(r.session_id)} className="!text-mint-600">Chat</Button>
                    </div>
                  )}
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {!loading && alternatives.length > 0 && (
        <div className="mt-8 animate-slide-up">
          <div className="flex items-center justify-between mb-4">
            <h2 className="section-title flex items-center gap-2.5">
              <span className="w-8 h-8 rounded-lg bg-brand-100 dark:bg-brand-900/30 flex items-center justify-center text-brand-500 dark:text-brand-400">
                <Star size={18} />
              </span>
              Suggested Alternatives
            </h2>
            <Button variant="ghost" size="sm" onClick={() => setAlternatives([])}>Dismiss</Button>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {alternatives.map((m) => (
              <Link key={m.user_id} to={`/profile/${m.user_id}`}>
                <Card interactive className="p-4 shadow-premium hover:shadow-premium-hover transition-all duration-200">
                  <div className="flex items-start gap-3">
                    <Avatar src={m.profile_photo} name={m.name} size="md" />
                    <div className="min-w-0">
                      <h3 className="font-semibold text-stone-900 dark:text-stone-100 text-sm truncate">{m.name}</h3>
                      <p className="text-xs text-stone-500 dark:text-stone-400">{m.location}</p>
                    </div>
                    <StatusBadge status={m.experience_level} />
                  </div>
                  <div className="mt-2 flex items-center gap-2">
                    <span className="text-xs text-brand-600 dark:text-brand-400 font-medium">{Math.round(m.score)}% match</span>
                  </div>
                  <p className="text-xs text-stone-500 dark:text-stone-400 mt-1 line-clamp-2">{m.reason}</p>
                </Card>
              </Link>
            ))}
          </div>
          <div className="mt-4 text-center">
            <Link to="/discover" className="text-sm text-brand-600 dark:text-brand-400 font-medium hover:underline">Browse more teachers &rarr;</Link>
          </div>
        </div>
      )}
    </div>
  );
}
