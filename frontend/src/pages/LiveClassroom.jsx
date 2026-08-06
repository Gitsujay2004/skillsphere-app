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
import { Video, Mic, Hand } from "lucide-react";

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
  const [activePanel, setActivePanel] = useState("chat");
  const [classStarted, setClassStarted] = useState(false);
  const [endingClass, setEndingClass] = useState(false);

  const localVideoRef = useRef(null);
  const remoteVideoRef = useRef(null);
  const pcRef = useRef(null);
  const localStreamRef = useRef(null);
  const wsRef = useRef(null);
  const remotePeerIdRef = useRef(null);
  const pendingCandidatesRef = useRef([]);
  const pendingOutgoingCandidatesRef = useRef([]);

  const isTeacher = session?.my_role === "teacher";
  const { startRecording, stopRecording, uploadRecording } = useRecording(
    liveSessionId, remoteVideoRef, localStreamRef, isTeacher
  );

  useEffect(() => {
    if (classStarted && peerConnected && isTeacher) {
      startRecording();
    }
  }, [classStarted, peerConnected, isTeacher, startRecording]);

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
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      wsRef.current.send(JSON.stringify({ type: "offer", sdp: pc.localDescription, to: peerId }));
      console.log("[Signal] sent offer to", peerId);
    } catch (err) {
      console.error("[WebRTC] createOffer failed:", err);
    }
  }

  // ── WebSocket ──
  function connectWs() {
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
          createOfferTo(peers[0]);
        }
      } else if (data.type === "peer_joined") {
        console.log("[Signal] peer_joined:", data.peer_id, data.peer_name);
        remotePeerIdRef.current = data.peer_id;
        flushOutgoingCandidates();
        if (pcRef.current) {
          createOfferTo(data.peer_id);
        }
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
          const answer = await pcRef.current.createAnswer();
          await pcRef.current.setLocalDescription(answer);
          ws.send(JSON.stringify({ type: "answer", sdp: pcRef.current.localDescription, to: data.from }));
          console.log("[Signal] sent answer to", data.from);
        }
      } else if (data.type === "answer") {
        console.log("[Signal] received answer from", data.from);
        if (pcRef.current) {
          await pcRef.current.setRemoteDescription(new RTCSessionDescription(data.sdp));
          console.log("[WebRTC] remote description set (answer)");
          flushPendingCandidates();
        }
      } else if (data.type === "ice-candidate" && data.candidate) {
        if (pcRef.current && pcRef.current.remoteDescription) {
          await pcRef.current.addIceCandidate(new RTCIceCandidate(data.candidate));
        } else {
          pendingCandidatesRef.current.push(data.candidate);
        }
      } else if (data.type === "chat_message") {
        setChatMessages((prev) => [...prev, data]);
      } else if (data.type === "raise_hand") {
        setRaisedHands((prev) => {
          if (data.raised) return [...prev, { id: data.from, name: data.from_name }];
          return prev.filter((h) => h.id !== data.from);
        });
      } else if (data.type === "class_started") {
        setClassStarted(true);
      } else if (data.type === "class_ended") {
        setClassStarted(false);
        loadSession();
        navigate("/hub");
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
      if (localVideoRef.current) localVideoRef.current.srcObject = stream;

      const pc = new RTCPeerConnection(ICE_SERVERS);
      pcRef.current = pc;
      stream.getTracks().forEach((track) => pc.addTrack(track, stream));

      pc.ontrack = (ev) => {
        if (remoteVideoRef.current) remoteVideoRef.current.srcObject = ev.streams[0];
        setPeerConnected(true);
        if (classStarted && isTeacher) startRecording();
      };

      pc.onicecandidate = (ev) => {
        if (!ev.candidate || wsRef.current?.readyState !== WebSocket.OPEN) return;
        if (remotePeerIdRef.current) {
          wsRef.current.send(JSON.stringify({ type: "ice-candidate", candidate: ev.candidate, to: remotePeerIdRef.current }));
        } else {
          pendingOutgoingCandidatesRef.current.push(ev.candidate);
        }
      };

      pc.onconnectionstatechange = () => {
        console.log("[WebRTC] connection state:", pc.connectionState);
      };

      pc.oniceconnectionstatechange = () => {
        console.log("[WebRTC] ICE connection state:", pc.iceConnectionState);
        if (pc.iceConnectionState === "connected" || pc.iceConnectionState === "completed") {
          setPeerConnected(true);
        } else if (pc.iceConnectionState === "disconnected" || pc.iceConnectionState === "failed") {
          setPeerConnected(false);
        }
      };

      // If not the first to join, create an offer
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
    if (localVideoRef.current) localVideoRef.current.srcObject = null;
    if (remoteVideoRef.current) remoteVideoRef.current.srcObject = null;
    remotePeerIdRef.current = null;
    pendingCandidatesRef.current = [];
    pendingOutgoingCandidatesRef.current = [];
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

  function sendChat(msg) {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "chat_message", message: msg }));
      // add locally
      setChatMessages((prev) => [...prev, { from: user.id, from_name: user.name, message: msg, timestamp: new Date().toISOString() }]);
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
      navigate("/hub");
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
        <div className="grid gap-4 lg:grid-cols-3" style={{ height: "calc(100vh - 180px)" }}>
          <div className="lg:col-span-2 flex flex-col gap-4 min-h-0">
            <div className="bg-stone-900 rounded-2xl skeleton" style={{ height: "240px" }} />
            <div className="flex-1 min-h-0 border border-stone-200 dark:border-stone-700 rounded-xl skeleton" />
          </div>
          <div className="flex flex-col min-h-0">
            <div className="flex gap-1 mb-2">
              <div className="h-8 w-16 skeleton rounded-lg" />
              <div className="h-8 w-16 skeleton rounded-lg" />
            </div>
            <div className="flex-1 min-h-0 bg-white dark:bg-stone-800 rounded-xl border border-stone-200 dark:border-stone-700 skeleton" />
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

  return (
    <div className="space-y-4">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <h1 className="section-title">{session.skill}</h1>
            <span className={`text-xs font-medium px-2.5 py-1 rounded-full ${
              classStarted
                ? "bg-mint-100 dark:bg-mint-900/30 text-mint-700 dark:text-mint-400"
                : "bg-stone-100 dark:bg-stone-800 text-stone-500 dark:text-stone-400"
            }`}>
              {classStarted ? "Live" : session.status}
            </span>
            <span className="text-xs text-stone-400 dark:text-stone-500">
              with {session.other_user?.name}
            </span>
          </div>
          <div className="flex items-center gap-2">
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
        <div className="grid gap-4 lg:grid-cols-3" style={{ height: "calc(100vh - 180px)" }}>
          {/* Left: Video + Whiteboard */}
          <div className="lg:col-span-2 flex flex-col gap-4 min-h-0">
            {/* Video area */}
            <div className="bg-stone-900 rounded-2xl overflow-hidden relative flex-shrink-0" style={{ height: "240px" }}>
              {!inCall ? (
                <div className="flex items-center justify-center gap-3 py-8">
                  <Button variant="success" onClick={joinCall}>
                    <Video size={18} />
                    Join Video
                  </Button>
                </div>
              ) : (
                <>
                  <video ref={remoteVideoRef} autoPlay playsInline className="w-full h-full bg-black" style={{ objectFit: "contain" }} />
                  {!peerConnected && (
                    <div className="absolute inset-0 flex items-center justify-center">
                      <div className="text-center">
                        <Spinner size="lg" className="mx-auto mb-2" />
                        <span className="text-sm text-stone-400">Waiting for {session.other_user?.name}...</span>
                      </div>
                    </div>
                  )}
                  <video ref={localVideoRef} autoPlay playsInline muted className="absolute bottom-3 right-3 rounded-xl border-2 border-white/20 bg-black" style={{ width: "140px", height: "105px", objectFit: "cover" }} />
                  <div className="absolute bottom-3 left-3 flex gap-2">
                    <button onClick={toggleAudio} className="bg-white/20 hover:bg-white/30 text-white rounded-xl px-3 py-1.5 text-xs transition">
                      <Mic size={18} />
                    </button>
                    <button onClick={toggleVideo} className="bg-white/20 hover:bg-white/30 text-white rounded-xl px-3 py-1.5 text-xs transition">
                      <Video size={18} />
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

            {/* Whiteboard */}
            <div className="flex-1 min-h-0 border border-stone-200 dark:border-stone-700 rounded-xl overflow-hidden">
              <Whiteboard wsRef={wsRef} isTeacher={isTeacher} />
            </div>
          </div>

          {/* Right sidebar: Chat + Controls */}
          <div className="flex flex-col min-h-0">
            {/* Panel tabs */}
            <div className="flex items-center gap-1 mb-2">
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
