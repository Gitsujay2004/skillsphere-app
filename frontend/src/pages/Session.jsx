import { useState, useEffect, useRef, useCallback } from "react";
import { useParams, Link } from "react-router-dom";
import { api } from "../lib/api.js";
import { useAuth } from "../context/AuthContext.jsx";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card from "../ui/Card.jsx";
import Avatar from "../ui/Avatar.jsx";
import Badge, { StatusBadge } from "../ui/Badge.jsx";
import Button from "../ui/Button.jsx";
import Spinner from "../ui/Spinner.jsx";
import { formatDateTime } from "../lib/dateUtils.js";
import { Video, Mic, MessageCircle, Star, Check, Circle } from "lucide-react";

const ICE_SERVERS = { iceServers: [{ urls: "stun:stun.l.google.com:19302" }] };

export default function SessionPage() {
  const { sessionId } = useParams();
  const { user } = useAuth();
  useSetTitle("Session");
  const [session, setSession] = useState(null);
  const [loading, setLoading] = useState(true);
  const [inCall, setInCall] = useState(false);
  const [peerConnected, setPeerConnected] = useState(false);
  const [peerCount, setPeerCount] = useState(0);
  const [audioOnly, setAudioOnly] = useState(false);
  const localVideoRef = useRef(null);
  const remoteVideoRef = useRef(null);
  const pcRef = useRef(null);
  const localStreamRef = useRef(null);
  const signalWsRef = useRef(null);
  const pendingCandidatesRef = useRef([]);
  const [notes, setNotes] = useState("");
  const [notesSaving, setNotesSaving] = useState(false);
  const notesTimerRef = useRef(null);
  const [taskInput, setTaskInput] = useState("");
  const [submitInput, setSubmitInput] = useState("");
  const [feedbackInput, setFeedbackInput] = useState("");
  const [acting, setActing] = useState(false);
  const [cancelReason, setCancelReason] = useState("");
  const [showCancel, setShowCancel] = useState(false);
  const [reviewRating, setReviewRating] = useState(0);
  const [reviewHover, setReviewHover] = useState(0);
  const [reviewText, setReviewText] = useState("");
  const [reviewMsg, setReviewMsg] = useState("");
  const [reviewing, setReviewing] = useState(false);

  useEffect(() => { loadSession(); return () => cleanupCall(); }, [sessionId]);

  function flushPendingCandidates() {
    if (!pcRef.current) return;
    while (pendingCandidatesRef.current.length > 0) {
      const c = pendingCandidatesRef.current.shift();
      pcRef.current.addIceCandidate(new RTCIceCandidate(c));
    }
  }

  async function loadSession() {
    setLoading(true);
    try { const data = await api.getSession(sessionId); setSession(data); setNotes(data.notes || ""); setTaskInput(data.practice_task || ""); setSubmitInput(data.practice_submission || ""); setFeedbackInput(data.practice_feedback || ""); }
    catch { setSession(null); } finally { setLoading(false); }
  }

  async function startCall(audioOnlyMode) {
    setAudioOnly(audioOnlyMode);
    pendingCandidatesRef.current = [];
    if (!window.isSecureContext) {
      alert("Camera access requires HTTPS. Please use https:// or localhost.");
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      alert("Your browser does not support camera access.");
      return;
    }
    try {
      const constraints = audioOnlyMode ? { audio: true } : { audio: true, video: { width: 640, height: 480 } };
      const stream = await navigator.mediaDevices.getUserMedia(constraints);
      localStreamRef.current = stream;
      if (localVideoRef.current) localVideoRef.current.srcObject = stream;
      const pc = new RTCPeerConnection(ICE_SERVERS);
      pcRef.current = pc;
      stream.getTracks().forEach((track) => pc.addTrack(track, stream));
      pc.ontrack = (e) => { console.log("[WebRTC] ontrack"); if (remoteVideoRef.current) remoteVideoRef.current.srcObject = e.streams[0]; setPeerConnected(true); };
      pc.onconnectionstatechange = () => { console.log("[WebRTC] connection state:", pc.connectionState); };
      pc.oniceconnectionstatechange = () => { console.log("[WebRTC] ICE connection state:", pc.iceConnectionState); if (pc.iceConnectionState === "connected" || pc.iceConnectionState === "completed") setPeerConnected(true); else if (pc.iceConnectionState === "disconnected" || pc.iceConnectionState === "failed") setPeerConnected(false); };
      const token = localStorage.getItem("token");
      const ws = new WebSocket(api.signalWsUrl(sessionId, token));
      signalWsRef.current = ws;
      ws.onmessage = async (e) => {
        const data = JSON.parse(e.data);
        if (data.type === "peer_count") { console.log("[Signal] peer_count:", data.count); setPeerCount(data.count); }
        else if (data.type === "peer_joined") { console.log("[Signal] peer_joined:", data.peer_id); setPeerCount(data.peer_count); const offer = await pc.createOffer(); await pc.setLocalDescription(offer); ws.send(JSON.stringify({ type: "offer", sdp: pc.localDescription })); console.log("[Signal] sent offer"); }
        else if (data.type === "offer") { console.log("[Signal] received offer from", data.from); await pc.setRemoteDescription(new RTCSessionDescription(data.sdp)); flushPendingCandidates(); const answer = await pc.createAnswer(); await pc.setLocalDescription(answer); ws.send(JSON.stringify({ type: "answer", sdp: pc.localDescription })); console.log("[Signal] sent answer"); }
        else if (data.type === "answer") { console.log("[Signal] received answer from", data.from); await pc.setRemoteDescription(new RTCSessionDescription(data.sdp)); flushPendingCandidates(); }
        else if (data.type === "ice-candidate" && data.candidate) { if (pc.remoteDescription) await pc.addIceCandidate(new RTCIceCandidate(data.candidate)); else pendingCandidatesRef.current.push(data.candidate); }
        else if (data.type === "call-ended" || data.type === "peer_left") endCall();
      };
      pc.onicecandidate = (e) => { if (e.candidate && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "ice-candidate", candidate: e.candidate })); };
      setInCall(true);
    } catch (err) {
      if (err.name === "NotAllowedError") {
        alert("Camera permission was denied. Please allow camera access in your browser settings and try again.");
      } else if (err.name === "NotFoundError") {
        alert("No camera found. Please connect a camera and try again.");
      } else {
        alert("Could not start call: " + err.message);
      }
    }
  }

  function endCall() {
    if (signalWsRef.current) { try { signalWsRef.current.send(JSON.stringify({ type: "end-call" })); } catch {} signalWsRef.current.close(); signalWsRef.current = null; }
    if (pcRef.current) { pcRef.current.close(); pcRef.current = null; }
    if (localStreamRef.current) { localStreamRef.current.getTracks().forEach((t) => t.stop()); localStreamRef.current = null; }
    if (localVideoRef.current) localVideoRef.current.srcObject = null;
    if (remoteVideoRef.current) remoteVideoRef.current.srcObject = null;
    setInCall(false); setPeerConnected(false); setPeerCount(0);
  }

  function cleanupCall() { endCall(); }
  function toggleAudio() { if (!localStreamRef.current) return; localStreamRef.current.getAudioTracks().forEach((t) => { t.enabled = !t.enabled; }); }
  function toggleVideo() { if (!localStreamRef.current) return; localStreamRef.current.getVideoTracks().forEach((t) => { t.enabled = !t.enabled; }); }

  function handleNotesChange(e) { const val = e.target.value; setNotes(val); if (notesTimerRef.current) clearTimeout(notesTimerRef.current); notesTimerRef.current = setTimeout(() => saveNotes(val), 1000); }
  async function saveNotes(val) { setNotesSaving(true); try { if (session.chat_id) await api.updateChatNotes(session.chat_id, val); } catch {} finally { setNotesSaving(false); } }

  async function handleSetTask() { if (!taskInput.trim()) return; setActing(true); try { const data = await api.setPracticeTask(sessionId, taskInput.trim()); setSession((s) => ({ ...s, ...data })); } catch (err) { alert(err.message); } finally { setActing(false); } }
  async function handleSubmit() { if (!submitInput.trim()) return; setActing(true); try { const data = await api.submitPractice(sessionId, submitInput.trim()); setSession((s) => ({ ...s, ...data })); } catch (err) { alert(err.message); } finally { setActing(false); } }
  async function handleReview() { if (!feedbackInput.trim()) return; setActing(true); try { const data = await api.reviewPractice(sessionId, feedbackInput.trim()); setSession((s) => ({ ...s, ...data })); } catch (err) { alert(err.message); } finally { setActing(false); } }
  async function handleStatus(status, reason) { setActing(true); try { const data = await api.updateSessionStatus(sessionId, status, reason || undefined); setSession((s) => ({ ...s, ...data })); setShowCancel(false); setCancelReason(""); } catch (err) { alert(err.message); } finally { setActing(false); } }
  async function handleReviewSubmit() { if (reviewRating < 1) return; setReviewing(true); setReviewMsg(""); try { await api.submitReview(sessionId, reviewRating, reviewText.trim()); setSession((s) => ({ ...s, has_reviewed: true })); setReviewMsg("Review submitted!"); } catch (err) { setReviewMsg(err.message); } finally { setReviewing(false); } }

  if (loading) return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div className="space-y-2">
          <div className="flex items-center gap-3">
            <div className="h-6 w-32 skeleton" />
            <div className="h-5 w-16 skeleton rounded-full" />
          </div>
          <div className="h-4 w-48 skeleton" />
        </div>
      </div>
      <div className="bg-stone-900 rounded-2xl h-20 skeleton" />
      <div className="grid gap-6 lg:grid-cols-3 xl:grid-cols-4">
        <div className="lg:col-span-2 xl:col-span-3 space-y-6">
          <div className="rounded-3xl bg-white dark:bg-stone-900 p-5 shadow-premium space-y-3">
            <div className="h-4 w-28 skeleton" />
            <div className="h-32 w-full skeleton rounded-xl" />
          </div>
          <div className="rounded-3xl bg-white dark:bg-stone-900 p-5 shadow-premium space-y-3">
            <div className="h-4 w-28 skeleton" />
            <div className="h-20 w-full skeleton rounded-xl" />
          </div>
        </div>
        <div className="space-y-4">
          <div className="rounded-3xl bg-white dark:bg-stone-900 p-5 shadow-premium space-y-3">
            <div className="h-4 w-28 skeleton" />
            <div className="h-10 w-full skeleton rounded-xl" />
            <div className="h-10 w-full skeleton rounded-xl" />
            <div className="h-10 w-full skeleton rounded-xl" />
          </div>
          <div className="rounded-3xl bg-white dark:bg-stone-900 p-5 shadow-premium space-y-2">
            <div className="h-4 w-28 skeleton" />
            {[0,1,2,3].map((i) => (
              <div key={i} className="flex justify-between">
                <div className="h-3 w-16 skeleton" />
                <div className="h-3 w-20 skeleton" />
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
  if (!session) return <div className="py-10 text-center"><p className="text-sm text-stone-500 dark:text-stone-400">Session not found.</p><Link to="/dashboard" className="text-sm text-brand-600 dark:text-brand-400 hover:underline mt-2 inline-block">Dashboard</Link></div>;

  const isTeacher = session.my_role === "teacher";
  const isLearner = session.my_role === "learner";
  const isActive = session.status === "scheduled";

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-3 mb-1">
            <h1 className="font-display text-xl font-bold text-stone-900 dark:text-stone-100">{session.skill}</h1>
            <StatusBadge status={session.status} />
            <span className="text-xs text-stone-400 dark:text-stone-500 capitalize">{session.my_role}</span>
          </div>
          <div className="flex items-center gap-2 text-sm text-stone-500 dark:text-stone-400">
            <Link to={`/profile/${session.other_user.id}`} className="hover:text-brand-600 dark:hover:text-brand-400 text-stone-700 dark:text-stone-200 font-medium">{session.other_user.name}</Link>
            {session.scheduled_time && <span className="text-xs text-stone-400 dark:text-stone-500">&middot; {formatDateTime(session.scheduled_time).full}</span>}
          </div>
        </div>
        <Link to="/dashboard" className="text-xs text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 font-medium flex-shrink-0">Dashboard</Link>
      </div>

      {/* Video call */}
      {isActive && (
        <section className="bg-stone-900 rounded-2xl overflow-hidden">
          <div className="relative" style={{ minHeight: inCall ? "320px" : "80px" }}>
            {!inCall ? (
              <div className="flex items-center justify-center gap-3 py-5 px-4">
                <Button variant="success" onClick={() => startCall(false)}>
                  <Video size={18} />
                  Start Video Call
                </Button>
                <Button variant="primary" onClick={() => startCall(true)}>
                  <Mic size={18} />
                  Audio Only
                </Button>
              </div>
            ) : (
              <>
                <video ref={remoteVideoRef} autoPlay playsInline className="w-full aspect-video bg-black" style={{ minHeight: "220px", objectFit: "contain" }} />
                {!peerConnected && (
                  <div className="absolute inset-0 flex items-center justify-center">
                    <div className="text-center"><Spinner size="lg" className="mx-auto mb-2" /><span className="text-sm text-stone-400 dark:text-stone-500">Waiting for {session.other_user.name} to join...</span></div>
                  </div>
                )}
                {!audioOnly && <video ref={localVideoRef} autoPlay playsInline muted className="absolute bottom-3 right-3 rounded-xl border-2 border-white/20 bg-black w-24 h-16 sm:w-[140px] sm:h-[105px]" style={{ objectFit: "cover" }} />}
                {audioOnly && <video ref={localVideoRef} autoPlay playsInline muted className="hidden" />}
                <div className="absolute bottom-3 left-3 flex gap-2">
                  <button onClick={toggleAudio} className="bg-white/20 hover:bg-white/30 text-white rounded-xl px-3 py-1.5 text-xs transition"><Mic size={18} /></button>
                  {!audioOnly && <button onClick={toggleVideo} className="bg-white/20 hover:bg-white/30 text-white rounded-xl px-3 py-1.5 text-xs transition"><Video size={18} /></button>}
                  <button onClick={endCall} className="bg-rose-600 hover:bg-rose-700 text-white rounded-xl px-3 py-1.5 text-xs transition font-medium">End Call</button>
                </div>
                {peerConnected && <div className="absolute top-3 right-3"><span className="bg-mint-500/80 text-white text-[10px] px-2 py-0.5 rounded-full">Connected</span></div>}
              </>
            )}
          </div>
        </section>
      )}

      {/* Main grid */}
      <div className="grid gap-6 lg:grid-cols-3 xl:grid-cols-4">
        <div className="lg:col-span-2 xl:col-span-3 space-y-6">
          <Card className="p-5">
            <div className="flex items-center justify-between mb-3">
              <h2 className="card-title">Shared Notes</h2>
              {notesSaving && <span className="text-[10px] text-stone-400 dark:text-stone-500">Saving...</span>}
            </div>
            <textarea value={notes} onChange={handleNotesChange} placeholder="Add notes about this session..." className="w-full resize-none rounded-xl border border-stone-200 dark:border-stone-600 bg-white dark:bg-stone-800 dark:text-stone-100 p-3 text-sm focus:outline-none focus:ring-2 focus:ring-brand-200 min-h-[120px]" />
          </Card>

          {session.chat_id && (
            <Link to={`/chat/${session.chat_id}`} className="block card-interactive p-4">
              <div className="flex items-center gap-3">
                <span className="text-lg"><MessageCircle size={18} /></span>
                <div>
                  <p className="text-sm font-semibold text-stone-900 dark:text-stone-100">Open Chat</p>
                  <p className="text-xs text-stone-500 dark:text-stone-400">Send messages and files to {session.other_user.name}</p>
                </div>
                <span className="ml-auto text-stone-400 dark:text-stone-500">&rarr;</span>
              </div>
            </Link>
          )}

          {/* Practice task */}
          <Card className="p-5">
            <h2 className="card-title mb-3">Practice Task</h2>
            {session.practice_task ? (
              <div className="bg-stone-50 dark:bg-stone-700/50 rounded-xl p-3 mb-3"><p className="text-sm text-stone-700 dark:text-stone-200 whitespace-pre-wrap">{session.practice_task}</p></div>
            ) : <p className="text-xs text-stone-400 dark:text-stone-500 italic mb-3">No practice task assigned yet.</p>}
            {isTeacher && isActive && !session.practice_task && (
              <div className="flex gap-2">
                <textarea value={taskInput} onChange={(e) => setTaskInput(e.target.value)} placeholder="Assign a practice task..." rows={2} className="flex-1 resize-none rounded-xl border border-stone-200 dark:border-stone-600 bg-white dark:bg-stone-800 dark:text-stone-100 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-200" />
                <Button variant="primary" onClick={handleSetTask} disabled={acting || !taskInput.trim()} className="self-end">Assign</Button>
              </div>
            )}
          </Card>

          {session.practice_task && (
            <Card className="p-5">
              <h2 className="card-title mb-3">Your Submission</h2>
              {session.practice_submission ? (
                <div className="bg-stone-50 dark:bg-stone-700/50 rounded-xl p-3 mb-3"><p className="text-sm text-stone-700 dark:text-stone-200 whitespace-pre-wrap">{session.practice_submission}</p></div>
              ) : isLearner && isActive ? (
                <div className="flex gap-2">
                  <textarea value={submitInput} onChange={(e) => setSubmitInput(e.target.value)} placeholder="Submit your work..." rows={2} className="flex-1 resize-none rounded-xl border border-stone-200 dark:border-stone-600 bg-white dark:bg-stone-800 dark:text-stone-100 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-200" />
                  <Button variant="success" onClick={handleSubmit} disabled={acting || !submitInput.trim()} className="self-end">Submit</Button>
                </div>
              ) : <p className="text-xs text-stone-400 dark:text-stone-500 italic">Waiting for learner to submit...</p>}
            </Card>
          )}

          {session.practice_submission && (
            <Card className="p-5">
              <h2 className="card-title mb-3">
                Teacher Review
                {session.practice_reviewed && <span className="ml-2 text-mint-600 dark:text-mint-400 text-xs font-normal">Reviewed</span>}
              </h2>
              {session.practice_feedback ? (
                <div className="bg-mint-50 dark:bg-mint-900/20 border border-mint-200 dark:border-mint-800 rounded-xl p-3"><p className="text-sm text-mint-800 dark:text-mint-300 whitespace-pre-wrap">{session.practice_feedback}</p></div>
              ) : isTeacher && isActive ? (
                <div className="flex gap-2">
                  <textarea value={feedbackInput} onChange={(e) => setFeedbackInput(e.target.value)} placeholder="Provide feedback..." rows={2} className="flex-1 resize-none rounded-xl border border-stone-200 dark:border-stone-600 bg-white dark:bg-stone-800 dark:text-stone-100 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand-200" />
                  <Button variant="primary" onClick={handleReview} disabled={acting || !feedbackInput.trim()} className="self-end">Approve</Button>
                </div>
              ) : <p className="text-xs text-stone-400 dark:text-stone-500 italic">Waiting for teacher to review...</p>}
            </Card>
          )}

          {session.status === "completed" && !session.has_reviewed && (
            <Card className="p-5">
              <h2 className="card-title mb-3">Rate your experience with {session.other_user.name}</h2>
              <div className="flex items-center gap-1 mb-3">
                {[1, 2, 3, 4, 5].map((star) => (
                  <button key={star} type="button" onClick={() => setReviewRating(star)} onMouseEnter={() => setReviewHover(star)} onMouseLeave={() => setReviewHover(0)} className="text-2xl transition">
                    <span className={star <= (reviewHover || reviewRating) ? "text-amber-400" : "text-stone-300 dark:text-stone-600"}><Star size={14} className={star <= (reviewHover || reviewRating) ? "text-amber-400 fill-amber-400" : ""} /></span>
                  </button>
                ))}
                {reviewRating > 0 && <span className="text-sm text-stone-500 dark:text-stone-400 ml-2">{reviewRating}/5</span>}
              </div>
              <textarea value={reviewText} onChange={(e) => setReviewText(e.target.value)} placeholder="Write a review (optional)..." rows={3} className="w-full resize-none rounded-xl border border-stone-200 dark:border-stone-600 bg-white dark:bg-stone-800 dark:text-stone-100 p-3 text-sm focus:outline-none focus:ring-2 focus:ring-brand-200 mb-3" />
              <Button variant="coral" onClick={handleReviewSubmit} disabled={reviewing || reviewRating < 1}>{reviewing ? "Submitting..." : "Submit Review"}</Button>
              {reviewMsg && <p className={`text-xs mt-2 ${reviewMsg.includes("Thank") || reviewMsg.includes("submitted") ? "text-mint-600" : "text-rose-600"}`}>{reviewMsg}</p>}
            </Card>
          )}

          {session.status === "completed" && session.has_reviewed && (
            <Card className="p-5 bg-mint-50 dark:bg-mint-900/20 border-mint-200 dark:border-mint-800">
              <p className="text-sm text-mint-700 dark:text-mint-300 font-medium">You have already reviewed this session.</p>
              <Link to={`/profile/${session.other_user.id}`} className="text-xs text-mint-600 dark:text-mint-400 hover:underline mt-1 inline-block">View profile</Link>
            </Card>
          )}

          {session.status === "no-show" && <Card className="p-5 bg-amber-50 dark:bg-amber-900/20 border-amber-200 dark:border-amber-800"><h2 className="text-sm font-semibold text-amber-800 dark:text-amber-300 mb-1">Session No-Show</h2><p className="text-xs text-amber-600 dark:text-amber-400">This session was marked as no-show.</p></Card>}
          {session.status === "cancelled" && <Card className="p-5 bg-rose-50 dark:bg-rose-900/20 border-rose-200 dark:border-rose-800"><h2 className="text-sm font-semibold text-rose-800 dark:text-rose-300 mb-1">Session Cancelled</h2>{session.cancellation_reason && <p className="text-xs text-rose-600 dark:text-rose-400 italic">Reason: {session.cancellation_reason}</p>}</Card>}
        </div>

        {/* Right column */}
        <div className="space-y-4">
          {isActive && (
            <Card className="p-5 space-y-3">
              <h2 className="card-title">Session Actions</h2>
              <Button variant="success" className="w-full" onClick={() => handleStatus("completed")} loading={acting}>Mark Completed</Button>
              <Button variant="secondary" className="w-full !bg-amber-500 !text-white !border-amber-500 hover:!bg-amber-600" onClick={() => handleStatus("no-show")} loading={acting}>Mark No-Show</Button>
              {!showCancel ? (
                <Button variant="danger" className="w-full" onClick={() => setShowCancel(true)} disabled={acting}>Cancel Session</Button>
              ) : (
                <div className="space-y-2">
                  <textarea value={cancelReason} onChange={(e) => setCancelReason(e.target.value)} placeholder="Reason (optional)" rows={2} className="w-full resize-none rounded-xl border border-rose-300 dark:border-rose-700 bg-white dark:bg-stone-800 dark:text-stone-100 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-rose-200" />
                  <div className="flex gap-2">
                    <Button variant="danger" className="flex-1" onClick={() => handleStatus("cancelled", cancelReason)} loading={acting}>Confirm</Button>
                    <Button variant="secondary" className="flex-1" onClick={() => { setShowCancel(false); setCancelReason(""); }}>Go Back</Button>
                  </div>
                </div>
              )}
            </Card>
          )}

          <Card className="p-5 space-y-3">
              <h2 className="card-title">Session Info</h2>
            <div className="space-y-2 text-sm">
              {[["Skill", session.skill], ["Role", session.my_role], ["Status", session.status], ["Created", new Date(session.created_at).toLocaleDateString()], session.scheduled_time && ["Scheduled", formatDateTime(session.scheduled_time).full]].filter(Boolean).map(([k, v]) => (
                <div key={k} className="flex justify-between"><span className="text-stone-500 dark:text-stone-400">{k}</span><span className="text-stone-900 dark:text-stone-100 font-medium capitalize">{v}</span></div>
              ))}
            </div>
          </Card>

          <Card className="p-5">
            <h2 className="card-title mb-2">Practice Status</h2>
            <div className="space-y-1.5 text-xs">
              {[["Task assigned", session.practice_task], ["Learner submitted", session.practice_submission], ["Teacher reviewed", session.practice_reviewed]].map(([label, done]) => (
                <div key={label} className="flex items-center gap-2">
                  <span className={done ? "text-mint-600 dark:text-mint-400" : "text-stone-300 dark:text-stone-600"}>{done ? <Check size={14} /> : <Circle size={14} />}</span>
                  <span className="text-stone-600 dark:text-stone-300">{label}</span>
                </div>
              ))}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
