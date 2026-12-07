import { useState, useEffect, useRef, useCallback } from "react";
import { useParams, Link, Navigate } from "react-router-dom";
import { api, resolveApiUrl } from "../lib/api.js";
import { useAuth } from "../context/AuthContext.jsx";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Avatar from "../ui/Avatar.jsx";
import Button from "../ui/Button.jsx";
import Spinner from "../ui/Spinner.jsx";
import { Pencil, Paperclip, File, Check, CheckCheck, ArrowLeft } from "lucide-react";
import { parseUTCDate, formatDateTime } from "../lib/dateUtils.js";
import { showError } from "../lib/toast.js";

export default function Chat() {
  const { chatId } = useParams();
  const { user } = useAuth();
  useSetTitle("Chat");
  const [chat, setChat] = useState(null);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(true);
  const [connected, setConnected] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [showNotes, setShowNotes] = useState(false);
  const [notes, setNotes] = useState("");
  const [notesSaving, setNotesSaving] = useState(false);
  const [imagePreview, setImagePreview] = useState(null);
  const wsRef = useRef(null);
  const messagesEndRef = useRef(null);
  const inputRef = useRef(null);
  const fileRef = useRef(null);
  const notesTimerRef = useRef(null);

  const scrollToBottom = useCallback(() => { messagesEndRef.current?.scrollIntoView({ behavior: "smooth" }); }, []);

  useEffect(() => { loadChat(); }, [chatId]);
  useEffect(() => { scrollToBottom(); }, [messages]);

  useEffect(() => {
    if (!chat || !user) return;
    const token = localStorage.getItem("token");
    const wsUrl = api.chatWsUrl(chatId, token);
    console.log("[Chat] Connecting WebSocket to:", wsUrl);
    let closing = false;
    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;
    const notifyDisconnect = () => {
      if (!closing) showError("Live chat connection lost. Trying to reconnect…", { category: "websocket" });
    };
    ws.onopen = () => { console.log("[Chat] WebSocket connected"); setConnected(true); };
    ws.onmessage = (e) => {
      try {
        const data = JSON.parse(e.data);
        console.log("[Chat] Received:", data.type, data);
        if (data.type === "message") { setMessages((prev) => { if (prev.find((m) => m.id === data.message.id)) return prev; return [...prev, data.message]; }); }
        else if (data.type === "notes_updated") { setNotes(data.notes); }
        else if (data.type === "messages_read") {
          setMessages((prev) => prev.map((m) =>
            m.sender_id === user.id && !m.read_by.includes(data.reader_id)
              ? { ...m, read: true, read_at: data.read_at || new Date().toISOString(), read_by: [...m.read_by, data.reader_id] }
              : m
          ));
        }
      } catch (err) { console.error("[Chat] Error parsing message:", err); }
    };
    ws.onclose = (e) => { console.log("[Chat] WebSocket closed:", e.code, e.reason); setConnected(false); notifyDisconnect(); };
    ws.onerror = (e) => { console.error("[Chat] WebSocket error:", e); setConnected(false); notifyDisconnect(); };
    return () => { closing = true; ws.close(); wsRef.current = null; };
  }, [chat, chatId, user]);

  if (!chatId) return <Navigate to="/chat" replace />;
  if (!user) return <div className="py-10 text-center"><Spinner size="lg" className="mx-auto" /></div>;

  async function loadChat() {
    setLoading(true);
    try {
      console.log("[Chat] Loading chat messages for chatId:", chatId);
      const data = await api.getChatMessages(chatId);
      console.log("[Chat] Chat loaded, messages:", data.messages?.length);
      setChat(data); setMessages(data.messages || []); if (data.session) setNotes(data.session.notes || "");
      api.markChatRead(chatId).then(() => {
        setMessages((prev) => prev.map((m) =>
          m.sender_id !== user.id && !m.read_by.includes(user.id)
            ? { ...m, read: true, read_at: new Date().toISOString(), read_by: [...m.read_by, user.id] }
            : m
        ));
      }).catch(() => {});
    }
    catch (err) { console.error("[Chat] Failed to load chat:", err); setChat(null); setMessages([]); } finally { setLoading(false); }
  }

  function sendMessage() {
    const text = input.trim();
    if (!text) return;
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
      console.warn("[Chat] Cannot send — WebSocket not open. readyState:", wsRef.current?.readyState);
      return;
    }
    const payload = { type: "text", content: text };
    console.log("[Chat] Sending:", payload);
    wsRef.current.send(JSON.stringify(payload));
    setInput(""); inputRef.current?.focus();
  }

  function handleKeyDown(e) { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMessage(); } }

  function handleFileSelect(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 20 * 1024 * 1024) { alert("File too large (max 20MB)"); return; }
    if (file.type.startsWith("image/")) { const reader = new FileReader(); reader.onload = (ev) => setImagePreview({ file, preview: ev.target.result }); reader.readAsDataURL(file); }
    else { uploadFile(file); }
    e.target.value = "";
  }

  async function uploadFile(file, caption) {
    setUploading(true);
    try { const fd = new FormData(); fd.append("file", file); if (caption) fd.append("caption", caption); await api.uploadChatFile(chatId, fd); setImagePreview(null); }
    catch (err) { alert(err.message); } finally { setUploading(false); }
  }

  function handleNotesChange(e) {
    const val = e.target.value; setNotes(val);
    if (notesTimerRef.current) clearTimeout(notesTimerRef.current);
    notesTimerRef.current = setTimeout(() => saveNotes(val), 1000);
  }

  async function saveNotes(val) { setNotesSaving(true); try { await api.updateChatNotes(chatId, val); } catch {} finally { setNotesSaving(false); } }

  function formatTime(iso) {
    if (!iso) return "";
    const d = parseUTCDate(iso);
    const now = new Date();
    const sameDay = d.toDateString() === now.toDateString();
    const { date, time } = formatDateTime(iso);
    return sameDay ? time : `${date} ${time}`;
  }

  if (loading) return (
    <div className="flex flex-col h-[calc(100dvh-96px)] sm:h-[calc(100dvh-112px)] lg:h-[calc(100dvh-120px)]">
      <div className="flex items-center gap-3 pb-3 border-b border-stone-200 dark:border-stone-700 flex-shrink-0 bg-white/80 dark:bg-stone-900/80 backdrop-blur-sm px-4 rounded-t-xl">
        <div className="w-9 h-9 rounded-full skeleton" />
        <div className="space-y-1.5 flex-1">
          <div className="h-4 w-28 skeleton" />
          <div className="h-3 w-16 skeleton" />
        </div>
      </div>
      <div className="flex-1 p-4 space-y-3">
        {[0,1,2].map((i) => (
          <div key={i} className={`flex ${i % 2 === 0 ? "justify-start" : "justify-end"}`}>
            <div className={`rounded-2xl ${i % 2 === 0 ? "w-2/3" : "w-1/2"} h-10 skeleton`} />
          </div>
        ))}
      </div>
      <div className="px-4 pt-3 pb-3 border-t border-stone-200 dark:border-stone-700">
        <div className="flex items-end gap-2">
          <div className="w-9 h-9 skeleton rounded-full" />
          <div className="flex-1 h-10 skeleton rounded-2xl" />
          <div className="w-16 h-10 skeleton rounded-2xl" />
        </div>
      </div>
    </div>
  );
  if (!chat) return <div className="py-10 text-center"><p className="text-sm text-stone-500 dark:text-stone-400">Chat not found.</p><Link to="/chat" className="text-sm text-brand-600 dark:text-brand-400 hover:underline mt-2 inline-block">Back to messages</Link></div>;

  const isMe = (sid) => String(sid) === String(user.id);

  return (
    <div className="flex flex-col h-[calc(100dvh-96px)] sm:h-[calc(100dvh-112px)] lg:h-[calc(100dvh-120px)]">
      {/* Header */}
      <div className="flex items-center gap-3 pb-3 border-b border-stone-200 dark:border-stone-700 flex-shrink-0 bg-white/80 dark:bg-stone-900/80 backdrop-blur-sm px-4 rounded-t-xl">
        <Link
          to="/chat"
          aria-label="Back to messages"
          className="lg:hidden w-11 h-11 flex-shrink-0 rounded-xl flex items-center justify-center text-stone-500 dark:text-stone-400 hover:bg-stone-100 dark:hover:bg-stone-800 transition-colors"
        >
          <ArrowLeft size={20} />
        </Link>
        <Link to={`/profile/${chat.other_user.id}`}>
          <Avatar src={chat.other_user.profile_photo} name={chat.other_user.name} size="sm" />
        </Link>
        <div className="min-w-0 flex-1">
          <Link to={`/profile/${chat.other_user.id}`} className="font-semibold text-stone-900 dark:text-stone-100 text-sm hover:text-brand-600 dark:hover:text-brand-400 transition-colors truncate block">
            {chat.other_user.name}
          </Link>
          <div className="flex items-center gap-2">
            {chat.skills?.length > 1 ? (
              <span className="text-xs text-brand-600 dark:text-brand-400 font-medium truncate">Connected via: {chat.skills.join(", ")}</span>
            ) : chat.skill ? (
              <span className="text-xs text-brand-600 dark:text-brand-400 font-medium">{chat.skill}</span>
            ) : null}
            <span className={`w-2 h-2 rounded-full ${connected ? "bg-mint-500 shadow-sm shadow-mint-500/50" : "bg-stone-300 dark:bg-stone-600"}`} />
          </div>
        </div>
        {chat.session && (
          <Button variant={showNotes ? "primary" : "ghost"} size="sm" onClick={() => setShowNotes(!showNotes)}>
            <Pencil size={18} />
            Notes
          </Button>
        )}
        <Link to="/chat" className="hidden lg:block text-xs text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 font-medium flex-shrink-0">All chats</Link>
      </div>

      {/* Main area */}
       <div className="flex-1 flex flex-col lg:flex-row min-h-0 gap-0">
         <div className={`flex flex-col min-h-0 flex-1 ${showNotes ? "lg:border-r border-stone-200 dark:border-stone-700" : ""}`}>
          <div className="flex-1 overflow-y-auto p-4 space-y-3 min-h-0">
            {messages.length === 0 && <p className="text-center text-xs text-stone-400 dark:text-stone-500 italic pt-8">Start the conversation</p>}
            {messages.map((msg) => <MessageBubble key={msg.id} msg={msg} isMe={isMe(msg.sender_id)} userId={user.id} formatTime={formatTime} />)}
            <div ref={messagesEndRef} />
          </div>

          {/* Input bar */}
          <div className="flex-shrink-0 px-4 pt-3 pb-3 border-t border-stone-200 dark:border-stone-700">
            {imagePreview && (
              <div className="mb-2 relative inline-block">
                <img src={imagePreview.preview} alt="" className="h-20 rounded-xl border border-stone-200" />
                <button onClick={() => setImagePreview(null)} className="absolute -top-1.5 -right-1.5 bg-rose-500 text-white rounded-full w-5 h-5 text-xs flex items-center justify-center">&times;</button>
              </div>
            )}
            <div className="flex items-end gap-2">
              <input ref={fileRef} type="file" accept="image/*,.pdf,.doc,.docx,.txt,.zip,.rar" onChange={handleFileSelect} className="hidden" />
              <button onClick={() => fileRef.current?.click()} disabled={uploading || !connected} className="text-stone-400 hover:text-brand-500 p-2 disabled:opacity-40 transition flex-shrink-0" title="Attach file">
                <Paperclip size={18} />
              </button>
              <textarea ref={inputRef} value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={handleKeyDown} placeholder={connected ? "Type a message..." : "Connecting..."} disabled={!connected} rows={1}
                className="flex-1 resize-none rounded-2xl border border-stone-200 dark:border-stone-600 px-4 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand-200 focus:border-brand-300 disabled:opacity-50 disabled:bg-stone-50 dark:disabled:bg-stone-800 max-h-24 bg-white dark:bg-stone-800 dark:text-stone-100 shadow-sm"
                style={{ minHeight: "42px" }}
                onInput={(e) => { e.target.style.height = "auto"; e.target.style.height = Math.min(e.target.scrollHeight, 96) + "px"; }}
              />
              <Button variant="coral" onClick={() => { if (imagePreview) uploadFile(imagePreview.file, input.trim()); else sendMessage(); }} disabled={(!input.trim() && !imagePreview) || !connected || uploading} className="!rounded-2xl !px-4 !py-2.5 flex-shrink-0">
                {uploading ? "..." : "Send"}
              </Button>
            </div>
          </div>
        </div>

        {showNotes && (
          <div className="w-full h-48 lg:w-80 lg:h-auto flex-shrink-0 flex flex-col min-h-0 border-t lg:border-t-0 border-stone-200 dark:border-stone-700">
            <div className="px-3 py-2 border-b border-stone-200 dark:border-stone-700 flex items-center justify-between">
              <h3 className="card-title">Shared Notes</h3>
              {notesSaving && <span className="text-[10px] text-stone-400 dark:text-stone-500">Saving...</span>}
            </div>
            <textarea value={notes} onChange={handleNotesChange} placeholder="Add notes about this session..." className="flex-1 resize-none p-3 text-sm text-stone-700 dark:text-stone-300 focus:outline-none min-h-0 bg-white dark:bg-stone-800" />
          </div>
        )}
      </div>

      {imagePreview && (
        <div className="fixed inset-0 bg-black/50 backdrop-blur-sm z-50 flex items-center justify-center p-4" onClick={() => setImagePreview(null)}>
          <div className="bg-white dark:bg-stone-800 rounded-3xl max-w-lg w-full p-4 shadow-elevated-lg animate-scale-in" onClick={(e) => e.stopPropagation()}>
            <img src={imagePreview.preview} alt="" className="w-full max-h-[60vh] object-contain rounded-xl mb-3" />
            <input type="text" placeholder="Add a caption (optional)" id="caption-input" className="input-base mb-3" />
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setImagePreview(null)}>Cancel</Button>
              <Button variant="coral" onClick={() => { const caption = document.getElementById("caption-input")?.value || ""; uploadFile(imagePreview.file, caption); }} loading={uploading}>
                {uploading ? "Sending..." : "Send Image"}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function MessageBubble({ msg, isMe, userId, formatTime }) {
  const type = msg.message_type || "text";
  const isRead = isMe && type !== "note" && msg.read_by && msg.read_by.some((id) => id !== userId);
  return (
    <div className={`flex ${isMe ? "justify-end" : "justify-start"}`}>
      <div className={`max-w-[85%] lg:max-w-[65%] rounded-2xl shadow-sm hover:shadow-premium-hover transition-all duration-200 ${
        isMe ? "bg-gradient-to-br from-brand-500 to-brand-600 text-white rounded-br-md" : "bg-stone-100 dark:bg-stone-700 text-stone-900 dark:text-stone-100 rounded-bl-md"
      } ${type === "image" ? "p-1 overflow-hidden" : "px-4 py-2.5"}`}>
        {type === "image" && msg.url && <a href={resolveApiUrl(msg.url)} target="_blank" rel="noreferrer"><img src={resolveApiUrl(msg.url)} alt={msg.content} className="rounded-xl max-h-64 max-w-full object-cover" /></a>}
        {type === "image" && msg.content && <p className={`text-xs px-3 py-1 ${isMe ? "text-brand-100" : "text-stone-600 dark:text-stone-400"}`}>{msg.content}</p>}
        {type === "file" && (
          <a href={resolveApiUrl(msg.url)} target="_blank" rel="noreferrer" className="flex items-center gap-2 no-underline">
            <File size={18} className="text-stone-400" />
            <div className="min-w-0">
              <p className={`text-sm font-medium truncate ${isMe ? "text-white" : "text-stone-900"}`}>{msg.content}</p>
              <p className={`text-[10px] ${isMe ? "text-brand-200" : "text-stone-400 dark:text-stone-500"}`}>Click to download</p>
            </div>
          </a>
        )}
        {type === "note" && <div className="flex items-center gap-1.5"><Pencil size={18} className="text-stone-400" /><p className="text-sm italic opacity-80">{msg.content}</p></div>}
        {type === "text" && <p className="text-sm whitespace-pre-wrap break-words">{msg.content}</p>}
        {type !== "image" && (
          <p className={`text-[10px] mt-1 ${isMe ? "text-brand-200" : "text-stone-400 dark:text-stone-500"}`}>
            {formatTime(msg.created_at)}
            {isMe && type !== "note" && (
              <span className={`ml-1 ${isRead ? "text-blue-300" : "text-brand-200/60"}`}>{isRead ? <CheckCheck size={12} /> : <Check size={12} />}</span>
            )}
          </p>
        )}
        {type === "image" && (
          <p className={`text-[10px] px-2 pb-1 ${isMe ? "text-brand-200" : "text-stone-400 dark:text-stone-500"}`}>
            {formatTime(msg.created_at)}
            {isMe && (
              <span className={`ml-1 ${isRead ? "text-blue-300" : "text-brand-200/60"}`}>{isRead ? <CheckCheck size={12} /> : <Check size={12} />}</span>
            )}
          </p>
        )}
      </div>
    </div>
  );
}
