import { useState, useEffect, useRef, useCallback } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { useRecording } from "../lib/useRecording.js";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card from "../ui/Card.jsx";
import Avatar from "../ui/Avatar.jsx";
import Button from "../ui/Button.jsx";
import Spinner from "../ui/Spinner.jsx";
import { Video, Mic, Hand, ScreenShare } from "lucide-react";

const ICE_SERVERS = { iceServers: [{ urls: "stun:stun.l.google.com:19302" }] };

const COLORS = ["#1a1a2e", "#e94560", "#0f3460", "#16213e", "#533483", "#e94560", "#f39c12", "#27ae60", "#3498db", "#9b59b6"];

// ── Whiteboard ─────────────────────────────────────────────────

function Whiteboard({ wsRef, isTeacher }) {
  const canvasRef = useRef(null);
  const [tool, setTool] = useState("pen");
  const [color, setColor] = useState(COLORS[0]);
  const [lineWidth, setLineWidth] = useState(3);
  const drawing = useRef(false);
  const lastPoint = useRef(null);
  const historyRef = useRef([]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    canvas.width = canvas.offsetWidth * 2;
    canvas.height = canvas.offsetHeight * 2;
    ctx.scale(2, 2);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";

    const resize = () => {
      const w = canvas.offsetWidth;
      const h = canvas.offsetHeight;
      canvas.width = w * 2;
      canvas.height = h * 2;
      ctx.scale(2, 2);
      redrawAll(ctx, w, h);
    };

    const ro = new ResizeObserver(resize);
    ro.observe(canvas.parentElement);
    return () => ro.disconnect();
  }, []);

  function redrawAll(ctx, w, h) {
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, w, h);
    historyRef.current.forEach((stroke) => drawStroke(ctx, stroke));
  }

  function drawStroke(ctx, stroke) {
    if (!stroke.points || stroke.points.length < 2) return;
    ctx.beginPath();
    ctx.strokeStyle = stroke.color || "#000";
    ctx.lineWidth = stroke.width || 3;
    ctx.moveTo(stroke.points[0].x, stroke.points[0].y);
    for (let i = 1; i < stroke.points.length; i++) {
      ctx.lineTo(stroke.points[i].x, stroke.points[i].y);
    }
    ctx.stroke();
  }

  function getPos(e) {
    const canvas = canvasRef.current;
    const rect = canvas.getBoundingClientRect();
    const clientX = e.touches ? e.touches[0].clientX : e.clientX;
    const clientY = e.touches ? e.touches[0].clientY : e.clientY;
    return { x: clientX - rect.left, y: clientY - rect.top };
  }

  function handlePointerDown(e) {
    drawing.current = true;
    lastPoint.current = getPos(e);
    if (tool === "pen" || tool === "eraser") {
      historyRef.current.push({ color: tool === "eraser" ? "#ffffff" : color, width: tool === "eraser" ? 20 : lineWidth, points: [lastPoint.current] });
    }
  }

  function handlePointerMove(e) {
    if (!drawing.current) return;
    const pos = getPos(e);
    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");

    if (tool === "pen" || tool === "eraser") {
      const strokeColor = tool === "eraser" ? "#ffffff" : color;
      const strokeW = tool === "eraser" ? 20 : lineWidth;
      ctx.beginPath();
      ctx.strokeStyle = strokeColor;
      ctx.lineWidth = strokeW;
      ctx.moveTo(lastPoint.current.x, lastPoint.current.y);
      ctx.lineTo(pos.x, pos.y);
      ctx.stroke();

      const lastStroke = historyRef.current[historyRef.current.length - 1];
      if (lastStroke) lastStroke.points.push(pos);

      // broadcast
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({
          type: tool === "eraser" ? "wb_erase" : "wb_draw",
          data: { color: strokeColor, width: strokeW, points: [lastPoint.current, pos] },
        }));
      }
    }
    lastPoint.current = pos;
  }

  function handlePointerUp() {
    drawing.current = false;
    lastPoint.current = null;
  }

  function handleClear() {
    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, canvas.offsetWidth, canvas.offsetHeight);
    historyRef.current = [];
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "wb_clear" }));
    }
  }

  function handleUndo() {
    historyRef.current.pop();
    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");
    const w = canvas.offsetWidth;
    const h = canvas.offsetHeight;
    ctx.clearRect(0, 0, w * 2, h * 2);
    ctx.scale(2, 2);
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, w, h);
    historyRef.current.forEach((s) => drawStroke(ctx, s));
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "wb_undo" }));
    }
  }

  // receive remote whiteboard events
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");

    window.__wb_handler = (data) => {
      if (data.type === "wb_draw" || data.type === "wb_erase") {
        const stroke = data.data;
        drawStroke(ctx, stroke);
        historyRef.current.push(stroke);
      } else if (data.type === "wb_clear") {
        const w = canvas.offsetWidth;
        const h = canvas.offsetHeight;
        ctx.clearRect(0, 0, w * 2, h * 2);
        ctx.scale(2, 2);
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, w, h);
        historyRef.current = [];
      } else if (data.type === "wb_undo") {
        historyRef.current.pop();
        const w = canvas.offsetWidth;
        const h = canvas.offsetHeight;
        ctx.clearRect(0, 0, w * 2, h * 2);
        ctx.scale(2, 2);
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, w, h);
        historyRef.current.forEach((s) => drawStroke(ctx, s));
      }
    };
  }, []);

  return (
    <div className="flex flex-col h-full">
      {/* Toolbar */}
      <div className="flex items-center gap-2 px-3 py-2 bg-stone-100 dark:bg-stone-800 rounded-t-xl border-b border-stone-200 dark:border-stone-700">
        {["pen", "eraser"].map((t) => (
          <button
            key={t}
            onClick={() => setTool(t)}
            className={`px-3 py-1.5 text-xs font-medium rounded-lg transition-colors ${
              tool === t
                ? "bg-brand-500 text-white"
                : "bg-white dark:bg-stone-700 text-stone-600 dark:text-stone-300 hover:bg-stone-50 dark:hover:bg-stone-600"
            }`}
          >
            {t === "pen" ? "Pen" : "Eraser"}
          </button>
        ))}

        <div className="w-px h-5 bg-stone-300 dark:bg-stone-600 mx-1" />

        <div className="flex items-center gap-1">
          {COLORS.slice(0, 6).map((c) => (
            <button
              key={c}
              onClick={() => setColor(c)}
              className={`w-5 h-5 rounded-full border-2 transition-colors ${
                color === c ? "border-brand-500 scale-110" : "border-transparent"
              }`}
              style={{ backgroundColor: c }}
            />
          ))}
        </div>

        <div className="w-px h-5 bg-stone-300 dark:bg-stone-600 mx-1" />

        <input
          type="range"
          min={1}
          max={10}
          value={lineWidth}
          onChange={(e) => setLineWidth(Number(e.target.value))}
          className="w-16"
        />

        <div className="ml-auto flex items-center gap-1">
          <button onClick={handleUndo} className="px-2 py-1 text-xs text-stone-600 dark:text-stone-300 hover:bg-stone-200 dark:hover:bg-stone-700 rounded-lg">
            Undo
          </button>
          {isTeacher && (
            <button onClick={handleClear} className="px-2 py-1 text-xs text-rose-600 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-900/20 rounded-lg">
              Clear
            </button>
          )}
        </div>
      </div>

      {/* Canvas */}
      <div className="relative flex-1 rounded-b-xl overflow-hidden bg-white">
        <canvas
          ref={canvasRef}
          className="w-full h-full cursor-crosshair"
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          onPointerLeave={handlePointerUp}
          style={{ touchAction: "none" }}
        />
      </div>
    </div>
  );
}


// ── Classroom Chat ─────────────────────────────────────────────

function ClassroomChat({ messages, onSend }) {
  const [input, setInput] = useState("");
  const scrollRef = useRef(null);
  const { user } = useAuth();

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages]);

  const handleSend = (e) => {
    e.preventDefault();
    if (!input.trim()) return;
    onSend(input.trim());
    setInput("");
  };

  return (
    <div className="flex flex-col h-full">
      <div className="px-3 py-2 border-b border-stone-200 dark:border-stone-700">
        <h3 className="text-label">Class Chat</h3>
      </div>

      <div ref={scrollRef} className="flex-1 overflow-y-auto px-3 py-2 space-y-2">
        {messages.length === 0 && (
          <p className="text-xs text-stone-400 dark:text-stone-500 text-center py-4">No messages yet</p>
        )}
        {messages.map((msg, i) => {
          const isMine = msg.from === user?.id;
          return (
            <div key={i} className={`flex flex-col ${isMine ? "items-end" : "items-start"}`}>
              {!isMine && <span className="text-[10px] text-stone-400 dark:text-stone-500 mb-0.5">{msg.from_name}</span>}
              <div className={`max-w-[85%] px-3 py-1.5 rounded-xl text-sm ${
                isMine
                  ? "bg-brand-500 text-white rounded-br-sm"
                  : "bg-stone-100 dark:bg-stone-700 text-stone-900 dark:text-stone-100 rounded-bl-sm"
              }`}>
                {msg.message}
              </div>
            </div>
          );
        })}
      </div>

      <form onSubmit={handleSend} className="flex items-center gap-2 px-3 py-2 border-t border-stone-200 dark:border-stone-700">
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Type a message..."
          className="flex-1 text-sm rounded-lg border border-stone-200 dark:border-stone-600 bg-white dark:bg-stone-800 dark:text-stone-100 px-3 py-1.5 focus:outline-none focus:ring-2 focus:ring-brand-200"
        />
        <Button variant="primary" size="sm" type="submit" disabled={!input.trim()}>
          Send
        </Button>
      </form>
    </div>
  );
}


// ── Main LiveClassroom ─────────────────────────────────────────

export default function LiveClassroom() {
  const { liveSessionId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const setTitle = useSetTitle();

  const [session, setSession] = useState(null);
  const [loading, setLoading] = useState(true);
  const [inCall, setInCall] = useState(false);
  const [peerConnected, setPeerConnected] = useState(false);
  const [handRaised, setHandRaised] = useState(false);
  const [raisedHands, setRaisedHands] = useState([]);
  const [chatMessages, setChatMessages] = useState([]);
  const [activePanel, setActivePanel] = useState(() => (typeof window !== "undefined" && window.innerWidth >= 1024 ? "chat" : "wb"));
  const [mainTab, setMainTab] = useState("screen");
  const [classStarted, setClassStarted] = useState(false);
  const [endingClass, setEndingClass] = useState(false);
  const [endedMessage, setEndedMessage] = useState(null);
  const [screenSharing, setScreenSharing] = useState(false);
  const [remoteScreenSharing, setRemoteScreenSharing] = useState(false);

  const localVideoRef = useRef(null);
  const remoteVideoRef = useRef(null);
  const remoteScreenVideoRef = useRef(null);
  const localScreenVideoRef = useRef(null);
  const pcRef = useRef(null);
  const localStreamRef = useRef(null);
  const screenShareStreamRef = useRef(null);
  const screenTrackRef = useRef(null);
  const remoteCameraStreamRef = useRef(null);
  const remoteScreenStreamRef = useRef(null);
  const renegotiatingRef = useRef(false);
  const wsRef = useRef(null);
  const remotePeerIdRef = useRef(null);
  const pendingCandidatesRef = useRef([]);
  const pendingOutgoingCandidatesRef = useRef([]);

  const attachLocalVideo = useCallback((el) => {
    localVideoRef.current = el;
    if (el && localStreamRef.current) el.srcObject = localStreamRef.current;
  }, []);

  const attachRemoteScreenVideo = useCallback((el) => {
    remoteScreenVideoRef.current = el;
    if (el && remoteScreenStreamRef.current) el.srcObject = remoteScreenStreamRef.current;
  }, []);

  const attachLocalScreenVideo = useCallback((el) => {
    localScreenVideoRef.current = el;
    if (el && screenShareStreamRef.current) el.srcObject = screenShareStreamRef.current;
  }, []);

  const attachRemoteCameraStream = useCallback(() => {
    if (remoteVideoRef.current && remoteCameraStreamRef.current) {
      remoteVideoRef.current.srcObject = remoteCameraStreamRef.current;
    }
  }, []);

  const isTeacher = session?.my_role === "teacher";
  const isSharing = screenSharing || remoteScreenSharing;
  const showScreenMain = isSharing && mainTab === "screen";
  const { startRecording, stopRecording, uploadRecording } = useRecording(
    liveSessionId, remoteVideoRef, localStreamRef, isTeacher
  );

  useEffect(() => {
    if (classStarted && peerConnected && isTeacher) {
      startRecording();
    }
  }, [classStarted, peerConnected, isTeacher, startRecording]);

  useEffect(() => {
    if (isSharing) setMainTab("screen");
  }, [isSharing]);

  useEffect(() => {
    loadSession();
    return () => { hangup(); };
  }, [liveSessionId]);

  async function loadSession() {
    setLoading(true);
    try {
      const data = await api.getLiveSession(liveSessionId);
      setSession(data);
      setTitle(`${data.skill} — Live Classroom`);
      setClassStarted(data.status === "live");
      if (data.status === "completed" || data.status === "cancelled" || data.status === "expired") {
        setEndedMessage(
          data.status === "cancelled"
            ? "This session was cancelled."
            : "This session has already ended."
        );
      }
    } catch {
      setSession(null);
    } finally {
      setLoading(false);
    }
  }

  function flushPendingCandidates() {
    if (!pcRef.current) return;
    while (pendingCandidatesRef.current.length > 0) {
      const c = pendingCandidatesRef.current.shift();
      pcRef.current.addIceCandidate(new RTCIceCandidate(c));
    }
  }

  function flushOutgoingCandidates() {
    if (!remotePeerIdRef.current || wsRef.current?.readyState !== WebSocket.OPEN) return;
    while (pendingOutgoingCandidatesRef.current.length > 0) {
      const c = pendingOutgoingCandidatesRef.current.shift();
      wsRef.current.send(JSON.stringify({ type: "ice-candidate", candidate: c, to: remotePeerIdRef.current }));
    }
  }

  async function createOfferTo(peerId) {
    const pc = pcRef.current;
    if (!pc || wsRef.current?.readyState !== WebSocket.OPEN) return;
    if (pc.connectionState === "connected" || pc.connectionState === "completed") return;
    remotePeerIdRef.current = peerId;
    try {
      console.log("[WebRTC] creating offer for", peerId);
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      console.log("[Signal] sending offer via signaling to", peerId);
      wsRef.current.send(JSON.stringify({ type: "offer", sdp: pc.localDescription, to: peerId }));
    } catch (err) {
      console.error("[WebRTC] createOffer failed:", err);
    }
  }

  async function renegotiate() {
    const pc = pcRef.current;
    if (!pc || wsRef.current?.readyState !== WebSocket.OPEN || !remotePeerIdRef.current) return;
    if (renegotiatingRef.current || pc.signalingState !== "stable") return;
    renegotiatingRef.current = true;
    try {
      console.log("[WebRTC] renegotiating with", remotePeerIdRef.current);
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      wsRef.current.send(JSON.stringify({ type: "offer", sdp: pc.localDescription, to: remotePeerIdRef.current }));
    } catch (err) {
      console.error("[WebRTC] renegotiation failed:", err);
    } finally {
      renegotiatingRef.current = false;
    }
  }

  // ── WebSocket ──
  function connectWs() {
    // Close any previous socket first so re-joining (or a double "Join Video"
    // click) can never leave two live connections for the same room — each
    // would otherwise receive its own copy of every broadcast.
    if (wsRef.current && wsRef.current.readyState <= WebSocket.OPEN) {
      try { wsRef.current.close(); } catch {}
      wsRef.current = null;
    }
    const token = localStorage.getItem("token");
    const ws = new WebSocket(api.classroomWsUrl(liveSessionId, token));
    wsRef.current = ws;

    ws.onmessage = async (e) => {
      const data = JSON.parse(e.data);

      if (data.type === "joined") {
        console.log("[Signal] joined room:", data.room_id, "peers:", data.peers);
        setClassStarted(data.is_teacher || classStarted);
        const peers = (data.peers || []).filter((p) => p !== data.user_id);
        if (pcRef.current && peers.length > 0 && !remotePeerIdRef.current) {
          console.log("[Signal] I am the offerer (peer present at join):", peers[0]);
          createOfferTo(peers[0]);
        } else {
          console.log("[Signal] waiting for incoming offer from the peer who joins after me");
        }
      } else if (data.type === "peer_joined") {
        console.log("[Signal] peer_joined:", data.peer_id, data.peer_name);
        remotePeerIdRef.current = data.peer_id;
        flushOutgoingCandidates();
        // IMPORTANT: do NOT create an offer here. Exactly one peer must be the
        // offerer — the peer that joins a non-empty room (its "joined" message
        // has a non-empty peers list) creates the offer; everyone else waits for
        // the incoming offer and answers it. If both sides create offers
        // (signaling glare), the rollback path leaves each side's local/remote
        // SDPs pointing at offers the other side already discarded, so the
        // negotiation never matches and the call never connects — even on the
        // same local network.
      } else if (data.type === "peer_left") {
        console.log("[Signal] peer_left:", data.peer_id);
        setPeerConnected(false);
        remotePeerIdRef.current = null;
        pendingCandidatesRef.current = [];
        pendingOutgoingCandidatesRef.current = [];
      } else if (data.type === "offer") {
        console.log("[Signal] received offer from", data.from);
        remotePeerIdRef.current = data.from;
        flushOutgoingCandidates();
        if (pcRef.current) {
          if (pcRef.current.signalingState === "have-local-offer") {
            await pcRef.current.setLocalDescription({ type: "rollback" });
          }
          await pcRef.current.setRemoteDescription(new RTCSessionDescription(data.sdp));
          console.log("[WebRTC] remote description set (offer)");
          flushPendingCandidates();
          console.log("[WebRTC] creating answer for", data.from);
          const answer = await pcRef.current.createAnswer();
          await pcRef.current.setLocalDescription(answer);
          console.log("[Signal] sending answer via signaling to", data.from);
          ws.send(JSON.stringify({ type: "answer", sdp: pcRef.current.localDescription, to: data.from }));
        }
      } else if (data.type === "answer") {
        console.log("[Signal] received answer from", data.from);
        if (pcRef.current) {
          await pcRef.current.setRemoteDescription(new RTCSessionDescription(data.sdp));
          console.log("[WebRTC] remote description set (answer)");
          flushPendingCandidates();
        }
      } else if (data.type === "ice-candidate" && data.candidate) {
        console.log("[Signal] received remote ICE candidate from", data.from);
        if (pcRef.current && pcRef.current.remoteDescription) {
          console.log("[WebRTC] adding ICE candidate");
          await pcRef.current.addIceCandidate(new RTCIceCandidate(data.candidate));
        } else {
          console.log("[WebRTC] queueing ICE candidate until remote description set");
          pendingCandidatesRef.current.push(data.candidate);
        }
      } else if (data.type === "chat_message") {
        setChatMessages((prev) => {
          // The message was already optimistically added when the sender hit
          // Send. Match it back by client_id so the server echo replaces the
          // placeholder instead of duplicating it. For everyone else the echo
          // has no matching local entry, so it is simply appended once.
          const idx = prev.findIndex((m) => m.client_id && m.client_id === data.client_id);
          if (idx !== -1) {
            const next = [...prev];
            next[idx] = { ...prev[idx], ...data, optimistic: false };
            return next;
          }
          return [...prev, data];
        });
      } else if (data.type === "raise_hand") {
        setRaisedHands((prev) => {
          if (data.raised) return [...prev, { id: data.from, name: data.from_name }];
          return prev.filter((h) => h.id !== data.from);
        });
      } else if (data.type === "screen_share") {
        if (remotePeerIdRef.current && data.from === remotePeerIdRef.current) {
          setRemoteScreenSharing(!!data.active);
          if (!data.active) {
            // Stop only the screen video track; the audio track is shared with
            // the camera stream and must keep playing.
            if (remoteScreenStreamRef.current) {
              remoteScreenStreamRef.current.getVideoTracks().forEach((t) => t.stop());
              remoteScreenStreamRef.current = new MediaStream();
            }
            if (remoteScreenVideoRef.current) remoteScreenVideoRef.current.srcObject = null;
          }
        }
      } else if (data.type === "class_started") {
        setClassStarted(true);
      } else if (data.type === "class_ended") {
        setClassStarted(false);
        const message = data.message || "The teacher has ended this class.";
        hangup();
        const isStudent = session?.my_role === "student";
        navigate("/hub", {
          state: {
            endedMessage: message,
            rateSession: isStudent
              ? {
                  id: liveSessionId,
                  skill: session?.skill,
                  teacherName: session?.other_user?.name,
                }
              : null,
          },
        });
      } else if (data.type === "recording_status") {
        console.log("[Classroom] recording_status:", data.recording_status);
      } else if (data.type === "wb_draw" || data.type === "wb_erase" || data.type === "wb_clear" || data.type === "wb_undo") {
        if (window.__wb_handler) window.__wb_handler(data);
      }
    };

    ws.onclose = () => { setPeerConnected(false); };
  }

  // ── WebRTC ──
  async function joinCall() {
    if (!window.isSecureContext) {
      alert("Camera access requires HTTPS. Please use https:// or localhost.");
      return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      alert("Your browser does not support camera access.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: { width: 640, height: 480 } });
      localStreamRef.current = stream;

      const pc = new RTCPeerConnection(ICE_SERVERS);
      pcRef.current = pc;
      remoteCameraStreamRef.current = new MediaStream();
      remoteScreenStreamRef.current = new MediaStream();
      renegotiatingRef.current = false;
      stream.getTracks().forEach((track) => pc.addTrack(track, stream));

      pc.ontrack = (ev) => {
        const track = ev.track;
        const cameraStream = remoteCameraStreamRef.current;
        const screenStream = remoteScreenStreamRef.current;

        if (track.kind === "video") {
          // The first video track to arrive is the peer's camera; any additional
          // video track is their screen share.
          if (cameraStream.getVideoTracks().length === 0) {
            cameraStream.addTrack(track);
            attachRemoteCameraStream();
          } else {
            screenStream.addTrack(track);
            if (remoteScreenVideoRef.current) remoteScreenVideoRef.current.srcObject = screenStream;
          }
        } else if (track.kind === "audio") {
          // Keep audio in both streams so it plays whether the camera or the
          // screen is shown as the main view.
          cameraStream.addTrack(track);
          screenStream.addTrack(track);
        }
        setPeerConnected(true);
        if (classStarted && isTeacher) startRecording();
      };

      pc.onicecandidate = (ev) => {
        if (!ev.candidate || wsRef.current?.readyState !== WebSocket.OPEN) return;
        if (remotePeerIdRef.current) {
          console.log("[WebRTC] sending ICE candidate to", remotePeerIdRef.current);
          wsRef.current.send(JSON.stringify({ type: "ice-candidate", candidate: ev.candidate, to: remotePeerIdRef.current }));
        } else {
          console.log("[WebRTC] queueing ICE candidate (peer not known yet)");
          pendingOutgoingCandidatesRef.current.push(ev.candidate);
        }
      };

      pc.onnegotiationneeded = () => {
        if (remotePeerIdRef.current && pc.signalingState === "stable") {
          renegotiate();
        }
      };

      pc.onconnectionstatechange = () => {
        console.log("[WebRTC] connection state:", pc.connectionState, "(peer:", remotePeerIdRef.current, ")");
      };

      pc.oniceconnectionstatechange = () => {
        console.log("[WebRTC] ICE connection state:", pc.iceConnectionState, "(peer:", remotePeerIdRef.current, ")");
        if (pc.iceConnectionState === "connected" || pc.iceConnectionState === "completed") {
          setPeerConnected(true);
        } else if (pc.iceConnectionState === "disconnected" || pc.iceConnectionState === "failed") {
          setPeerConnected(false);
        }
      };

      // Connect the signaling socket; the offer/answer role is decided when the
      // "joined" message arrives (offerer = the peer that joins a non-empty room).
      connectWs();
      setInCall(true);
    } catch (err) {
      if (err.name === "NotAllowedError") {
        alert("Camera permission was denied. Please allow camera access in your browser settings and try again.");
      } else if (err.name === "NotFoundError") {
        alert("No camera found. Please connect a camera and try again.");
      } else {
        alert("Could not start camera: " + err.message);
      }
    }
  }

  function hangup() {
    if (wsRef.current) {
      try { wsRef.current.send(JSON.stringify({ type: "end_call" })); } catch {}
      wsRef.current.close();
      wsRef.current = null;
    }
    if (pcRef.current) { pcRef.current.close(); pcRef.current = null; }
    if (localStreamRef.current) { localStreamRef.current.getTracks().forEach((t) => t.stop()); localStreamRef.current = null; }
    if (screenShareStreamRef.current) { screenShareStreamRef.current.getTracks().forEach((t) => t.stop()); screenShareStreamRef.current = null; }
    if (screenTrackRef.current) screenTrackRef.current.onended = null;
    screenTrackRef.current = null;
    remoteCameraStreamRef.current = null;
    remoteScreenStreamRef.current = null;
    if (localVideoRef.current) localVideoRef.current.srcObject = null;
    if (remoteVideoRef.current) remoteVideoRef.current.srcObject = null;
    if (remoteScreenVideoRef.current) remoteScreenVideoRef.current.srcObject = null;
    if (localScreenVideoRef.current) localScreenVideoRef.current.srcObject = null;
    remotePeerIdRef.current = null;
    pendingCandidatesRef.current = [];
    pendingOutgoingCandidatesRef.current = [];
    renegotiatingRef.current = false;
    setScreenSharing(false);
    setRemoteScreenSharing(false);
    setInCall(false);
    setPeerConnected(false);
  }

  function toggleAudio() {
    if (!localStreamRef.current) return;
    localStreamRef.current.getAudioTracks().forEach((t) => { t.enabled = !t.enabled; });
  }

  function toggleVideo() {
    if (!localStreamRef.current) return;
    localStreamRef.current.getVideoTracks().forEach((t) => { t.enabled = !t.enabled; });
  }

  async function handleScreenShare() {
    if (screenSharing) {
      stopScreenShare();
      return;
    }
    if (!navigator.mediaDevices?.getDisplayMedia) {
      alert("Your browser does not support screen sharing.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: false });
      const videoTrack = stream.getVideoTracks()[0];
      if (!videoTrack) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      screenShareStreamRef.current = stream;
      screenTrackRef.current = videoTrack;
      if (localScreenVideoRef.current) localScreenVideoRef.current.srcObject = stream;
      // The browser's own "Stop sharing" bar on the shared tab/window ends this
      // track; listen for it so we tear everything down the same way.
      videoTrack.onended = () => stopScreenShare();
      if (pcRef.current) {
        pcRef.current.addTrack(videoTrack, stream);
        renegotiate();
      }
      setScreenSharing(true);
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: "screen_share", active: true }));
      }
    } catch (err) {
      if (err.name !== "AbortError" && err.name !== "NotAllowedError") {
        alert("Could not share screen: " + err.message);
      }
    }
  }

  function stopScreenShare() {
    const track = screenTrackRef.current;
    if (track) track.onended = null;
    const stream = screenShareStreamRef.current;
    if (stream) stream.getTracks().forEach((t) => t.stop());
    screenTrackRef.current = null;
    screenShareStreamRef.current = null;
    if (pcRef.current && track) {
      const sender = pcRef.current.getSenders().find((s) => s.track === track);
      if (sender) pcRef.current.removeTrack(sender);
      renegotiate();
    }
    if (localScreenVideoRef.current) localScreenVideoRef.current.srcObject = null;
    setScreenSharing(false);
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "screen_share", active: false }));
    }
  }

  function sendChat(msg) {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      const clientId = `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
      wsRef.current.send(JSON.stringify({ type: "chat_message", message: msg, client_id: clientId }));
      // optimistically add locally; the server echo (same client_id) replaces
      // this placeholder when it arrives, so it is shown exactly once
      setChatMessages((prev) => [...prev, {
        from: user.id,
        from_name: user.name,
        message: msg,
        timestamp: new Date().toISOString(),
        client_id: clientId,
        optimistic: true,
      }]);
    }
  }

  function toggleHand() {
    const next = !handRaised;
    setHandRaised(next);
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "raise_hand", raised: next }));
    }
  }

  async function handleStartClass() {
    if (!session || !isTeacher) return;
    try {
      await api.updateLiveSessionStatus(liveSessionId, "live");
      setClassStarted(true);
    } catch (err) {
      alert(err.message);
    }
  }

  async function handleEndClass() {
    if (!session || !isTeacher) return;
    setEndingClass(true);
    try {
      try {
        await stopRecording();
        const result = await uploadRecording();
        if (result?.has_recording) {
          setSession((s) => (s ? { ...s, has_recording: true } : s));
        }
      } catch (recErr) {
        console.error("[Recording] failed to save recording:", recErr);
      }

      // notify the other participant BEFORE closing our socket
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: "end_class" }));
      }

      await api.updateLiveSessionStatus(liveSessionId, "completed");
      hangup();
      navigate("/hub", { state: { endedMessage: "Class ended. This session has been marked as completed." } });
    } catch (err) {
      alert(err.message);
    } finally {
      setEndingClass(false);
    }
  }

  if (loading) {
    return (
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="h-5 w-32 skeleton" />
            <div className="h-5 w-16 skeleton rounded-full" />
            <div className="h-4 w-32 skeleton" />
          </div>
          <div className="h-8 w-24 skeleton rounded-lg" />
        </div>
        <div className="grid gap-4 lg:grid-cols-3 lg:h-[calc(100dvh-180px)]">
          <div className="lg:col-span-2 flex flex-col gap-4 lg:min-h-0">
            <div className="bg-stone-900 rounded-2xl skeleton h-[200px] lg:h-[240px]" />
            <div className="h-[50dvh] lg:h-auto lg:flex-1 lg:min-h-0 border border-stone-200 dark:border-stone-700 rounded-xl skeleton" />
          </div>
          <div className="flex flex-col h-[50dvh] lg:h-auto lg:min-h-0">
            <div className="flex gap-1 mb-2">
              <div className="h-8 w-16 skeleton rounded-lg" />
              <div className="h-8 w-16 skeleton rounded-lg" />
            </div>
            <div className="flex-1 lg:min-h-0 bg-white dark:bg-stone-800 rounded-xl border border-stone-200 dark:border-stone-700 skeleton" />
          </div>
        </div>
      </div>
    );
  }

  if (!session) {
    return (
      <div className="py-10 text-center">
        <p className="text-sm text-stone-500 dark:text-stone-400">Live session not found.</p>
        <Link to="/dashboard" className="text-sm text-brand-600 dark:text-brand-400 hover:underline mt-2 inline-block">Dashboard</Link>
      </div>
    );
  }

  if (endedMessage) {
    return (
      <div className="py-16 text-center">
        <p className="section-title mb-2">{endedMessage}</p>
        <p className="text-sm text-stone-500 dark:text-stone-400 mb-6">This classroom is closed and cannot be re-entered.</p>
        <Link to="/hub" className="btn-primary inline-block">Back to Hub</Link>
      </div>
    );
  }

  return (
    <div className="space-y-4">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3 min-w-0">
            <h1 className="section-title">{session.skill}</h1>
            <span className={`text-xs font-medium px-2.5 py-1 rounded-full ${
              classStarted
                ? "bg-mint-100 dark:bg-mint-900/30 text-mint-700 dark:text-mint-400"
                : "bg-stone-100 dark:bg-stone-800 text-stone-500 dark:text-stone-400"
            }`}>
              {classStarted ? "Live" : session.status}
            </span>
            <span className="hidden sm:inline text-xs text-stone-400 dark:text-stone-500">
              with {session.other_user?.name}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {isTeacher && !classStarted && session.status === "scheduled" && (
              <Button variant="success" size="sm" onClick={handleStartClass}>Start Class</Button>
            )}
            {isTeacher && classStarted && (
              <Button variant="danger" size="sm" onClick={handleEndClass} loading={endingClass}>{endingClass ? "Ending..." : "End Class"}</Button>
            )}
            {!classStarted && session.status === "completed" && (
              <Link
                to={`/classroom/${liveSessionId}/notes`}
                className="text-xs font-medium text-brand-600 dark:text-brand-400 hover:text-brand-700 dark:hover:text-brand-300 px-3 py-1.5 rounded-lg border border-brand-200 dark:border-brand-700"
              >
                {session.ai_notes ? "View Notes" : "Session Notes"}
              </Link>
            )}
            <Link to="/hub" className="text-xs text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 font-medium">
              Back to Hub
            </Link>
          </div>
        </div>

        {/* Main layout: video + sidebar */}
        <div className="flex flex-col gap-4 lg:grid lg:grid-cols-3 lg:gap-4 lg:h-[calc(100dvh-180px)]">
          {/* Left: Video + Whiteboard */}
          <div className="lg:col-span-2 flex flex-col gap-4 lg:min-h-0">
            {/* Video area */}
            <div className={`bg-stone-900 rounded-2xl overflow-hidden relative ${
              showScreenMain ? "flex-1 h-[50dvh] lg:h-auto lg:min-h-0" : "flex-shrink-0 h-[200px] lg:h-[240px]"
            }`}>
              {!inCall ? (
                <div className="flex items-center justify-center gap-3 py-8">
                  <Button variant="success" onClick={joinCall}>
                    <Video size={18} />
                    Join Video
                  </Button>
                </div>
              ) : (
                <>
                  {/* Remote camera — fills the area normally, becomes a corner thumbnail while sharing */}
                  <video
                    ref={remoteVideoRef}
                    autoPlay
                    playsInline
                    muted={showScreenMain && remoteScreenSharing}
                    className={showScreenMain
                      ? "absolute top-3 left-3 rounded-xl border-2 border-white/20 bg-black w-24 h-16 sm:w-[140px] sm:h-[105px]"
                      : "absolute inset-0 w-full h-full bg-black"}
                    style={{ objectFit: showScreenMain ? "cover" : "contain" }}
                  />
                  {/* Remote screen share — the main view when the peer is sharing */}
                  <video
                    ref={attachRemoteScreenVideo}
                    autoPlay
                    playsInline
                    muted={!(showScreenMain && remoteScreenSharing)}
                    className={showScreenMain && remoteScreenSharing ? "absolute inset-0 w-full h-full bg-black" : "hidden"}
                    style={{ objectFit: "contain" }}
                  />
                  {/* Local screen share preview — the main view while I am sharing */}
                  <video
                    ref={attachLocalScreenVideo}
                    autoPlay
                    playsInline
                    muted
                    className={showScreenMain && screenSharing ? "absolute inset-0 w-full h-full bg-black" : "hidden"}
                    style={{ objectFit: "contain" }}
                  />
                  {!peerConnected && (
                    <div className="absolute inset-0 flex items-center justify-center">
                      <div className="text-center">
                        <Spinner size="lg" className="mx-auto mb-2" />
                        <span className="text-sm text-stone-400">Waiting for {session.other_user?.name}...</span>
                      </div>
                    </div>
                  )}
                  <video ref={attachLocalVideo} autoPlay playsInline muted className="absolute bottom-3 right-3 rounded-xl border-2 border-white/20 bg-black w-24 h-16 sm:w-[140px] sm:h-[105px]" style={{ objectFit: "cover" }} />
                  <div className="absolute bottom-3 left-3 flex gap-2">
                    <button onClick={toggleAudio} className="bg-white/20 hover:bg-white/30 text-white rounded-xl px-3 py-1.5 text-xs transition">
                      <Mic size={18} />
                    </button>
                    <button onClick={toggleVideo} className="bg-white/20 hover:bg-white/30 text-white rounded-xl px-3 py-1.5 text-xs transition">
                      <Video size={18} />
                    </button>
                    <button
                      onClick={handleScreenShare}
                      title={screenSharing ? "Stop sharing your screen" : "Share your screen"}
                      className={`rounded-xl px-3 py-1.5 text-xs transition font-medium flex items-center gap-1.5 ${
                        screenSharing ? "bg-brand-500 text-white" : "bg-white/20 hover:bg-white/30 text-white"
                      }`}
                    >
                      <ScreenShare size={18} />
                      {screenSharing ? "Stop Sharing" : "Share Screen"}
                    </button>
                    <button onClick={hangup} className="bg-rose-600 hover:bg-rose-700 text-white rounded-xl px-3 py-1.5 text-xs transition font-medium">
                      Leave
                    </button>
                    <button onClick={toggleHand} className={`rounded-xl px-3 py-1.5 text-xs transition font-medium ${
                      handRaised ? "bg-amber-500 text-white" : "bg-white/20 hover:bg-white/30 text-white"
                    }`}>
                      <Hand size={18} /> {handRaised ? "Lower" : "Hand"}
                    </button>
                  </div>
                  {peerConnected && (
                    <div className="absolute top-3 right-3">
                      <span className="bg-mint-500/80 text-white text-[10px] px-2 py-0.5 rounded-full">Connected</span>
                    </div>
                  )}
                </>
              )}
            </div>

            {/* Screen Share / Whiteboard content switcher */}
            {isSharing && (
              <div className="flex items-center gap-1 flex-shrink-0">
                {[
                  { id: "screen", label: "Screen Share" },
                  { id: "wb", label: "Whiteboard" },
                ].map((t) => (
                  <button
                    key={t.id}
                    onClick={() => setMainTab(t.id)}
                    className={`px-3 py-1.5 text-xs font-medium rounded-lg transition-colors ${
                      mainTab === t.id
                        ? "bg-brand-500 text-white"
                        : "bg-stone-100 dark:bg-stone-800 text-stone-600 dark:text-stone-300 hover:bg-stone-200 dark:hover:bg-stone-700"
                    }`}
                  >
                    {t.label}
                  </button>
                ))}
              </div>
            )}

            {/* Mobile panel tabs */}
            <div className="lg:hidden flex items-center gap-1 flex-shrink-0">
              {[
                { id: "wb", label: "Whiteboard" },
                { id: "chat", label: "Chat" },
                { id: "people", label: "People" },
              ].map((p) => (
                <button
                  key={p.id}
                  onClick={() => setActivePanel(p.id)}
                  className={`flex-1 px-3 py-2 text-xs font-medium rounded-lg transition-colors ${
                    activePanel === p.id
                      ? "bg-brand-500 text-white"
                      : "bg-stone-100 dark:bg-stone-800 text-stone-600 dark:text-stone-300 hover:bg-stone-200 dark:hover:bg-stone-700"
                  }`}
                >
                  {p.label}
                </button>
              ))}
            </div>

            {/* Whiteboard */}
            <div className={`flex-col h-[50dvh] lg:h-auto lg:flex-1 lg:min-h-0 border border-stone-200 dark:border-stone-700 rounded-xl overflow-hidden ${
              showScreenMain ? "hidden" : ""
            } ${
              activePanel === "wb" ? "flex" : "hidden lg:flex"
            }`}>
              <Whiteboard wsRef={wsRef} isTeacher={isTeacher} />
            </div>
          </div>

          {/* Right sidebar: Chat + Controls */}
          <div className={`flex-col h-[50dvh] lg:h-auto lg:min-h-0 ${activePanel !== "wb" ? "flex" : "hidden lg:flex"}`}>
            {/* Panel tabs — desktop only (mobile uses the top tab bar) */}
            <div className="hidden lg:flex items-center gap-1 mb-2">
              {[
                { id: "chat", label: "Chat" },
                { id: "people", label: "People" },
              ].map((p) => (
                <button
                  key={p.id}
                  onClick={() => setActivePanel(p.id)}
                  className={`px-3 py-1.5 text-xs font-medium rounded-lg transition-colors ${
                    activePanel === p.id
                      ? "bg-brand-500 text-white"
                      : "bg-stone-100 dark:bg-stone-800 text-stone-600 dark:text-stone-300 hover:bg-stone-200 dark:hover:bg-stone-700"
                  }`}
                >
                  {p.label}
                </button>
              ))}
            </div>

            {/* Panel content */}
            <div className="flex-1 min-h-0 bg-white dark:bg-stone-800 rounded-xl border border-stone-200 dark:border-stone-700 overflow-hidden">
              {activePanel === "chat" ? (
                <ClassroomChat messages={chatMessages} onSend={sendChat} />
              ) : (
                <div className="p-4 space-y-3">
                  <div className="flex items-center gap-3">
                    <Avatar src={session.other_user?.profile_photo} name={session.other_user?.name} size="sm" color="brand" />
                    <div>
                      <p className="text-sm font-medium text-stone-900 dark:text-stone-100">{session.other_user?.name}</p>
                      <p className="text-xs text-stone-400 dark:text-stone-500">{session.my_role === "teacher" ? "Student" : "Teacher"}</p>
                    </div>
                  </div>
                  {raisedHands.length > 0 && (
                    <div className="pt-2 border-t border-stone-200 dark:border-stone-700">
                      <p className="text-xs font-medium text-amber-600 dark:text-amber-400 mb-2"><Hand size={18} /> Hands Raised</p>
                      {raisedHands.map((h) => (
                        <div key={h.id} className="text-sm text-stone-700 dark:text-stone-300">{h.name}</div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
  );
}
