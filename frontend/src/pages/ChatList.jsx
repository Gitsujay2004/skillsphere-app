import { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import { api } from "../lib/api.js";
import { formatDate } from "../lib/dateUtils.js";
import { MessageCircle } from "lucide-react";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card from "../ui/Card.jsx";
import Avatar from "../ui/Avatar.jsx";
import Badge, { skillColor } from "../ui/Badge.jsx";
import Spinner from "../ui/Spinner.jsx";
import { SkeletonList } from "../ui/Spinner.jsx";
import EmptyState from "../ui/EmptyState.jsx";

export default function ChatList() {
  const [chats, setChats] = useState([]);
  const [loading, setLoading] = useState(true);
  useSetTitle("Messages");

  useEffect(() => { loadChats(); }, []);

  async function loadChats() {
    setLoading(true);
    try { const data = await api.listChats(); setChats(data.chats || []); } catch { setChats([]); } finally { setLoading(false); }
  }

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="animate-slide-up">
        <h1 className="page-title mb-2">Messages</h1>
        <p className="page-subtitle">Your conversations with teachers and learning partners.</p>
      </div>

      {loading && <div className="text-center py-10"><SkeletonList count={4} /></div>}

      {!loading && chats.length === 0 && (
        <Card className="p-6">
          <EmptyState
            icon={<MessageCircle size={40} className="text-stone-300 dark:text-stone-600" />}
            title="No conversations yet"
            description="Start chatting when your learning request is accepted."
            action={<Link to="/requests" className="btn-primary text-sm">View your requests</Link>}
          />
        </Card>
      )}

      {!loading && chats.length > 0 && (
        <Card className="divide-y divide-stone-100 dark:divide-stone-700/50 shadow-premium">
          {chats.map((chat) => (
            <Link key={chat.id} to={`/chat/${chat.id}`} className="flex items-center gap-3 px-4 py-3.5 hover:bg-stone-50 dark:hover:bg-stone-800 hover:shadow-premium-hover transition-all duration-200 rounded-xl">
              <Avatar src={chat.other_user.profile_photo} name={chat.other_user.name} size="md" />
              <div className="flex-1 min-w-0">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-stone-900 dark:text-stone-100 text-sm truncate">{chat.other_user.name}</span>
                  {chat.last_message_at && <span className="text-xs text-stone-400 dark:text-stone-500 flex-shrink-0">{formatDate(chat.last_message_at)}</span>}
                </div>
                <div className="flex items-center justify-between gap-2 mt-0.5">
                  <p className="text-xs text-stone-500 dark:text-stone-400 truncate">
                    {chat.last_message || <span className="italic text-stone-400 dark:text-stone-500">No messages yet</span>}
                  </p>
                  {chat.unread > 0 && (
                    <span className="flex-shrink-0 bg-gradient-to-r from-coral-500 to-coral-600 text-white text-xs font-bold px-2 py-0.5 rounded-full min-w-[20px] text-center shadow-sm">
                      {chat.unread}
                    </span>
                  )}
                </div>
                {chat.skills?.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 mt-0.5">
                    {chat.skills.map((s) => <SkillChip key={s} name={s} />)}
                  </div>
                )}
              </div>
            </Link>
          ))}
        </Card>
      )}
    </div>
  );
}

function SkillChip({ name }) {
  const color = skillColor(name);
  return (
    <span className={`text-xs inline-block font-medium ${color.text}`}>{name}</span>
  );
}
