import { useState, useEffect, useRef, useCallback, forwardRef, useImperativeHandle } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext.jsx";
import { api } from "../lib/api.js";
import { useRecording } from "../lib/useRecording.js";
import {
  buildIceServers,
  classifyRemoteTrack,
  computeFrameSignature,
  framesAreNearlyIdentical,
  formatRecordingDuration,
  isScreenShareSupported,
  stepZoom,
  acquireMediaStream,
  mapMediaErrorToMessage,
  computeRmsLevel,
  hasAudioSender,
  mergeRemoteStreams,
} from "../lib/liveClassroomUtils.mjs";
import { useSetTitle } from "../components/ProtectedLayout.jsx";
import Card from "../ui/Card.jsx";
import Avatar from "../ui/Avatar.jsx";
import Button from "../ui/Button.jsx";
import Spinner from "../ui/Spinner.jsx";
import NotesDownloadButton from "../components/NotesDownloadButton.jsx";
import {
  Video,
  VideoOff,
  Mic,
  MicOff,
  Hand,
  ScreenShare,
  Camera,
  FileText,
  Square,
  Circle,
  AlertCircle,
  RefreshCw,
  Info,
  Maximize,
  Minimize,
  ZoomIn,
  ZoomOut,
  RotateCcw,
  Volume2,
  VolumeX,
  Sliders,
  X,
} from "lucide-react";
import { showToast, showError } from "../lib/toast.js";

// TURN is optional but required for reliable mobile/cellular sessions. Configure
// VITE_TURN_URL, VITE_TURN_USER, and VITE_TURN_PASS in frontend/.env.
const ICE_SERVERS = buildIceServers(import.meta.env);

// Set `localStorage.SKILLSPHERE_DEBUG = "1"` (or run a dev build) to enable the
// verbose WebRTC/signaling tracing used to diagnose screen-share negotiation.
const DEBUG =
  (typeof import.meta !== "undefined" && import.meta.env?.DEV) ||
  (typeof window !== "undefined" && window.localStorage?.getItem("SKILLSPHERE_DEBUG") === "1");

function debugLog(...args) {
  if (DEBUG) console.log(...args);
}

const COLORS = ["#1a1a2e", "#e94560", "#0f3460", "#16213e", "#533483", "#e94560", "#f39c12", "#27ae60", "#3498db", "#9b59b6"];

// ── Screen share zoom (tap-to-enlarge + drag-to-pan) ───────────

function useScreenZoom(containerRef, active, { step = 0.75, min = 1, max = 4, doubleTapScale = 2.5 } = {}) {
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const zoomRef = useRef(1);
  const panRef = useRef({ x: 0, y: 0 });

  useEffect(() => {
    zoomRef.current = zoom;
  }, [zoom]);
  useEffect(() => {
    panRef.current = pan;
  }, [pan]);

  const reset = useCallback(() => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  }, []);
  const zoomIn = useCallback(() => setZoom((z) => stepZoom(z, 1, step, min, max)), [step, min, max]);
  const zoomOut = useCallback(() => {
    setZoom((z) => {
      const next = stepZoom(z, -1, step, min, max);
      if (next <= min) setPan({ x: 0, y: 0 });
      return next;
    });
  }, [step, min, max]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || !active) return undefined;

    let lastTap = 0;
    let downPos = null;
    let dragging = false;
    let startPoint = { x: 0, y: 0 };
    let startPan = { x: 0, y: 0 };

    const isInteractive = (target) =>
      Boolean(target && typeof target.closest === "function" && target.closest("button, a, input, label, select, textarea"));

    const onDown = (e) => {
      if (isInteractive(e.target)) return;
      downPos = { x: e.clientX, y: e.clientY };
      if (zoomRef.current > min) {
        dragging = true;
        startPoint = { x: e.clientX, y: e.clientY };
        startPan = { ...panRef.current };
        try { el.setPointerCapture(e.pointerId); } catch {}
      }
    };

    const onMove = (e) => {
      if (!dragging) return;
      setPan({ x: startPan.x + (e.clientX - startPoint.x), y: startPan.y + (e.clientY - startPoint.y) });
    };

    const onUp = (e) => {
      const moved = downPos ? Math.hypot(e.clientX - downPos.x, e.clientY - downPos.y) : 999;
      const wasDragging = dragging;
      dragging = false;
      if (wasDragging) {
        try { el.releasePointerCapture(e.pointerId); } catch {}
      }
      if (moved >= 8 || isInteractive(e.target)) {
        downPos = null;
        return;
      }
      downPos = null;
      const now = Date.now();
      if (now - lastTap < 300) {
        if (zoomRef.current > min) reset();
        else setZoom(doubleTapScale);
        lastTap = 0;
      } else {
        lastTap = now;
      }
    };

    el.addEventListener("pointerdown", onDown);
    el.addEventListener("pointermove", onMove);
    el.addEventListener("pointerup", onUp);
    el.addEventListener("pointercancel", onUp);
    return () => {
      el.removeEventListener("pointerdown", onDown);
      el.removeEventListener("pointermove", onMove);
      el.removeEventListener("pointerup", onUp);
      el.removeEventListener("pointercancel", onUp);
    };
  }, [active, containerRef, min, max, doubleTapScale, reset]);

  return { zoom, pan, reset, zoomIn, zoomOut };
}

// ── Whiteboard ─────────────────────────────────────────────────

const Whiteboard = forwardRef(function Whiteboard({ wsRef, isTeacher, onBeforeClear }, ref) {
  const canvasRef = useRef(null);
  const [tool, setTool] = useState("pen");
  const [color, setColor] = useState(COLORS[0]);
  const [lineWidth, setLineWidth] = useState(3);
  const drawing = useRef(false);
  const lastPoint = useRef(null);
  const historyRef = useRef([]);

  useImperativeHandle(ref, () => ({
    getCanvas: () => canvasRef.current,
    hasStrokes: () => historyRef.current.length > 0,
    getStrokeCount: () => historyRef.current.length,
    capturePng: () =>
      new Promise((resolve) => {
        const source = canvasRef.current;
        if (!source || !source.width || !source.height) {
          resolve(null);
          return;
        }
        try {
          const out = document.createElement("canvas");
          out.width = source.width;
          out.height = source.height;
          const outCtx = out.getContext("2d");
          outCtx.fillStyle = "#ffffff";
          outCtx.fillRect(0, 0, out.width, out.height);
          outCtx.drawImage(source, 0, 0);
          out.toBlob((blob) => resolve(blob), "image/png");
        } catch (err) {
          console.warn("[Whiteboard] capture failed:", err);
          resolve(null);
        }
      }),
  }), []);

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
    if (isTeacher && historyRef.current.length > 0) {
      try { onBeforeClear?.(); } catch {}
    }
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
            className={`inline-flex items-center px-3 py-1.5 min-h-[44px] text-xs font-medium rounded-lg transition-colors ${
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
          <button onClick={handleUndo} className="inline-flex items-center px-2 py-1 min-h-[44px] text-xs text-stone-600 dark:text-stone-300 hover:bg-stone-200 dark:hover:bg-stone-700 rounded-lg">
            Undo
          </button>
          {isTeacher && (
            <button onClick={handleClear} className="inline-flex items-center px-2 py-1 min-h-[44px] text-xs text-rose-600 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-900/20 rounded-lg">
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
          onPointerCancel={handlePointerUp}
          onPointerLeave={handlePointerUp}
          style={{ touchAction: "none", WebkitTapHighlightColor: "transparent", userSelect: "none" }}
        />
      </div>
    </div>
  );
});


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


// ── Reusable Remote Audio Player ──────────────────────────────
function RemoteAudio({ stream, version = 0, audioRef, onBlockedChange }) {
  const localRef = useRef(null);
  const [blocked, setBlocked] = useState(false);

  const setAudioElement = useCallback((el) => {
    localRef.current = el;
    if (audioRef) audioRef.current = el;
  }, [audioRef]);

  useEffect(() => {
    const el = localRef.current;
    if (!el) return;
    if (!stream || stream.getAudioTracks().length === 0) {
      el.srcObject = null;
      setBlocked(false);
      onBlockedChange?.(false);
      return;
    }

    el.srcObject = stream;
    const playPromise = el.play();
    if (playPromise !== undefined) {
      playPromise
        .then(() => {
          setBlocked(false);
          onBlockedChange?.(false);
        })
        .catch((err) => {
          if (err?.name === "NotAllowedError") {
            setBlocked(true);
            onBlockedChange?.(true);
          }
          console.warn("[RemoteAudio] play blocked by browser autoplay policy:", err?.name);
        });
    }
  }, [stream, version, onBlockedChange]);

  const handleUnblock = () => {
    const el = localRef.current;
    if (el) {
      el.play()
        .then(() => {
          setBlocked(false);
          onBlockedChange?.(false);
        })
        .catch(() => {});
    }
  };

  return (
    <>
      <audio ref={setAudioElement} autoPlay playsInline />
      {blocked && (
        <div className="absolute top-16 left-1/2 -translate-x-1/2 z-50 bg-amber-500 text-stone-900 font-semibold text-xs px-4 py-2.5 rounded-xl shadow-xl flex items-center gap-2 animate-bounce border border-amber-600">
          <Volume2 size={16} className="shrink-0" />
          <span>Remote audio blocked by browser autoplay policy.</span>
          <button
            type="button"
            onClick={handleUnblock}
            className="bg-stone-900 text-white px-2.5 py-1 rounded-lg hover:bg-stone-800 transition shadow font-medium"
          >
            Tap to enable sound
          </button>
        </div>
      )}
    </>
  );
}

// ── Test Microphone & Audio Diagnostic Modal ────────────────────
function TestMicrophoneModal({
  open,
  onClose,
  inCall,
  audioMuted,
  micLevel,
  selectedAudioDeviceId,
  onSelectDevice,
  localTrack,
  audioContextState,
}) {
  const [devices, setDevices] = useState([]);
  const [deviceError, setDeviceError] = useState(null);

  useEffect(() => {
    if (!open) return;
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.enumerateDevices) {
      setDeviceError("Device enumeration is not supported in this browser.");
      return;
    }
    navigator.mediaDevices
      .enumerateDevices()
      .then((all) => {
        const inputs = all.filter((d) => d.kind === "audioinput");
        setDevices(inputs);
        setDeviceError(null);
      })
      .catch((err) => {
        setDeviceError(err.message || "Failed to list audio devices.");
      });
  }, [open]);

  if (!open) return null;

  const isTrackMutedByOs = Boolean(localTrack && localTrack.muted);
  const trackLabel = localTrack?.label || "Default audio input";
  const readyState = localTrack?.readyState || (inCall ? "not acquired" : "call not joined");

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
      <div className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl dark:bg-stone-900 border border-stone-200 dark:border-stone-800 text-stone-900 dark:text-stone-100 space-y-4 animate-scale-in">
        <div className="flex items-center justify-between border-b border-stone-200 dark:border-stone-800 pb-3">
          <div className="flex items-center gap-2">
            <Sliders size={18} className="text-brand-500" />
            <h3 className="text-sm font-semibold">Test Microphone & Diagnostics</h3>
          </div>
          <button type="button" onClick={onClose} className="text-stone-400 hover:text-stone-600 dark:hover:text-stone-200">
            <X size={18} />
          </button>
        </div>

        {/* Device Picker */}
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-stone-600 dark:text-stone-400">
            Microphone Device
          </label>
          {deviceError ? (
            <p className="text-xs text-rose-600 dark:text-rose-400">{deviceError}</p>
          ) : (
            <select
              value={selectedAudioDeviceId || ""}
              onChange={(e) => onSelectDevice(e.target.value)}
              className="w-full text-xs rounded-xl border border-stone-300 dark:border-stone-700 bg-white dark:bg-stone-800 p-2.5 text-stone-900 dark:text-stone-100 focus:outline-none focus:ring-2 focus:ring-brand-500"
            >
              {devices.length === 0 && <option value="">Default Microphone</option>}
              {devices.map((d, i) => (
                <option key={d.deviceId || i} value={d.deviceId}>
                  {d.label || `Microphone ${i + 1}`}
                </option>
              ))}
            </select>
          )}
        </div>

        {/* Live Audio Level Meter */}
        <div className="rounded-xl bg-stone-50 dark:bg-stone-800/60 p-3.5 space-y-2 border border-stone-200 dark:border-stone-700">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-stone-600 dark:text-stone-300">Live Input Level</span>
            <span className="font-mono text-stone-500 dark:text-stone-400">{Math.round(micLevel * 100)}%</span>
          </div>
          <div className="h-3 w-full overflow-hidden rounded-full bg-stone-200 dark:bg-stone-700">
            <div
              className={`h-full rounded-full transition-all duration-100 ${
                micLevel > 0.6 ? "bg-amber-500" : micLevel > 0.05 ? "bg-mint-500" : "bg-stone-400"
              }`}
              style={{ width: `${Math.round(micLevel * 100)}%` }}
            />
          </div>
          <p className="text-[11px] text-stone-500 dark:text-stone-400">
            {audioMuted
              ? "Microphone is muted in classroom controls."
              : micLevel > 0.03
              ? "Speaking detected! Your microphone is transmitting clearly."
              : "No sound detected. Speak into your microphone to verify."}
          </p>
        </div>

        {/* Track Diagnostics */}
        <div className="rounded-xl border border-stone-200 dark:border-stone-800 p-3 space-y-1.5 text-xs">
          <div className="font-semibold text-stone-700 dark:text-stone-300 mb-1">Track Diagnostics</div>
          <div className="flex justify-between text-stone-500 dark:text-stone-400">
            <span>Device</span>
            <span className="truncate max-w-[200px] text-stone-800 dark:text-stone-200 font-medium">{trackLabel}</span>
          </div>
          <div className="flex justify-between text-stone-500 dark:text-stone-400">
            <span>Ready State</span>
            <span className={readyState === "live" ? "text-mint-600 dark:text-mint-400 font-semibold" : "text-rose-600 font-semibold"}>
              {readyState}
            </span>
          </div>
          <div className="flex justify-between text-stone-500 dark:text-stone-400">
            <span>App Enabled</span>
            <span className={localTrack?.enabled ? "text-mint-600 font-semibold" : "text-amber-600 font-semibold"}>
              {localTrack?.enabled ? "Enabled (unmuted)" : "Muted in app"}
            </span>
          </div>
          <div className="flex justify-between text-stone-500 dark:text-stone-400">
            <span>OS/Hardware Mute</span>
            <span className={isTrackMutedByOs ? "text-rose-600 font-bold" : "text-mint-600 font-medium"}>
              {isTrackMutedByOs ? "MUTED by OS / Switch" : "No OS mute"}
            </span>
          </div>
          <div className="flex justify-between text-stone-500 dark:text-stone-400">
            <span>AudioContext</span>
            <span className="font-mono text-stone-800 dark:text-stone-200">{audioContextState || "idle"}</span>
          </div>
        </div>

        {isTrackMutedByOs && (
          <div className="rounded-xl bg-rose-50 dark:bg-rose-900/20 border border-rose-200 dark:border-rose-800 p-2.5 text-xs text-rose-700 dark:text-rose-300">
            Your microphone is muted at the OS or hardware level. Check your physical headset button or Windows Settings &gt; Privacy &gt; Microphone.
          </div>
        )}

        <div className="flex justify-end pt-2">
          <Button variant="primary" size="sm" onClick={onClose}>
            Done
          </Button>
        </div>
      </div>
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
  const [wsStatus, setWsStatus] = useState("disconnected");
  const [audioMuted, setAudioMuted] = useState(false);
  const [videoMuted, setVideoMuted] = useState(false);
  const [audioPlayBlocked, setAudioPlayBlocked] = useState(false);
  const [testMicModalOpen, setTestMicModalOpen] = useState(false);
  const [selectedAudioDeviceId, setSelectedAudioDeviceId] = useState("");
  const [selectedVideoDeviceId, setSelectedVideoDeviceId] = useState("");
  const [micLevel, setMicLevel] = useState(0);
  const [tabLevel, setTabLevel] = useState(0);
  const [micSilentWarning, setMicSilentWarning] = useState(false);
  const [remoteAudioStream, setRemoteAudioStream] = useState(null);
  const [remoteAudioVersion, setRemoteAudioVersion] = useState(0);
  const [audioStats, setAudioStats] = useState({ bytesSent: 0, bytesReceived: 0 });
  const [handRaised, setHandRaised] = useState(false);
  const [raisedHands, setRaisedHands] = useState([]);
  const [chatMessages, setChatMessages] = useState([]);
  const [activePanel, setActivePanel] = useState(() => (typeof window !== "undefined" && window.innerWidth >= 1024 ? "chat" : "wb"));
  const [mainTab, setMainTab] = useState("screen");
  const [classStarted, setClassStarted] = useState(false);
  const [classNotStartedReason, setClassNotStartedReason] = useState(null);
  const [endingClass, setEndingClass] = useState(false);
  const [endedMessage, setEndedMessage] = useState(null);
  const [screenSharing, setScreenSharing] = useState(false);
  const [remoteScreenSharing, setRemoteScreenSharing] = useState(false);
  // Mobile browsers can reject autoplay even for muted video when the source is
  // attached while the element is hidden; surface a tap-to-play fallback.
  const [screenPlayBlocked, setScreenPlayBlocked] = useState(false);
  const [cameraPlayBlocked, setCameraPlayBlocked] = useState(false);
  const [debugOpen, setDebugOpen] = useState(false);
  const [debugInfo, setDebugInfo] = useState(() => ({
    secure: typeof window !== "undefined" ? Boolean(window.isSecureContext) : false,
    mediaDevices:
      typeof navigator !== "undefined" && Boolean(navigator.mediaDevices?.getUserMedia),
    webrtc: typeof RTCPeerConnection !== "undefined",
    inCall: false,
    pc: false,
    signaling: "closed",
    ice: "new",
    connection: "new",
    remoteTracks: 0,
    screenActive: false,
    lastError: "",
  }));
  const [remoteRecordingStatus, setRemoteRecordingStatus] = useState("idle");
  const [shareRecordingWithStudent, setShareRecordingWithStudent] = useState(true);
  const [snapshotCount, setSnapshotCount] = useState(0);
  const [capturingSnapshot, setCapturingSnapshot] = useState(false);
  const [mediaNotice, setMediaNotice] = useState(null);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [uploadingPresentation, setUploadingPresentation] = useState(false);

  const screenShareActive = Boolean(screenSharing || remoteScreenSharing);
  const snapshotStatus = capturingSnapshot
    ? "Uploading snapshots"
    : screenShareActive
    ? "Capturing snapshots"
    : "Waiting for screen sharing";

  const canShareScreen = isScreenShareSupported();
  const updateDebug = useCallback((patch) => {
    setDebugInfo((prev) => ({ ...prev, ...patch }));
  }, []);

  const sessionRef = useRef(null);
  const videoStageRef = useRef(null);
  const localVideoRef = useRef(null);
  const remoteVideoRef = useRef(null);
  const remoteScreenVideoRef = useRef(null);
  const localScreenVideoRef = useRef(null);
  const remoteAudioRef = useRef(null);
  const sharedAudioCtxRef = useRef(null);

  const pcRef = useRef(null);
  const localStreamRef = useRef(null);
  const screenShareStreamRef = useRef(null);
  const screenTrackRef = useRef(null);
  const screenAudioTrackRef = useRef(null);
  const screenSendersRef = useRef([]);
  const remoteCameraStreamRef = useRef(null);
  const remoteScreenStreamRef = useRef(null);
  const remoteAudioStreamRef = useRef(null);

  const remoteCameraStreamIdRef = useRef(null);
  const remoteScreenStreamIdRef = useRef(null);
  const remoteScreenTrackIdRef = useRef(null);
  const remoteScreenActiveRef = useRef(false);

  const renegotiatingRef = useRef(false);
  const makingOfferRef = useRef(false);
  const ignoreOfferRef = useRef(false);
  const handlingOfferRef = useRef(false);
  const pendingRenegotiationRef = useRef(false);
  const wsRef = useRef(null);
  const remotePeerIdRef = useRef(null);
  const pendingCandidatesRef = useRef([]);
  const pendingOutgoingCandidatesRef = useRef([]);

  const intentionalHangupRef = useRef(false);
  const sessionEndedRef = useRef(false);
  const inCallRef = useRef(false);
  const reconnectTimerRef = useRef(null);
  const reconnectAttemptRef = useRef(0);
  const autoStartedRecRef = useRef(false);
  const snapshotTimerRef = useRef(null);
  const snapshotInitialTimerRef = useRef(null);
  const classStartedAtRef = useRef(null);
  const whiteboardRef = useRef(null);
  const whiteboardTimerRef = useRef(null);
  const lastWhiteboardStrokeCountRef = useRef(0);
  const lastScreenSignatureRef = useRef(null);
  const screenSnapshotBusyRef = useRef(false);
  const snapshotSequenceRef = useRef(0);
  const lastIncomingSnapshotAtRef = useRef(0);
  const presentationInputRef = useRef(null);

  const snapshotClientId = useCallback(() => {
    if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
      return crypto.randomUUID();
    }
    return `snap_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
  }, []);

  const attachLocalVideo = useCallback((el) => {
    localVideoRef.current = el;
    if (el && localStreamRef.current) {
      el.srcObject = localStreamRef.current;
      el.play?.().catch(() => {});
    }
  }, []);

  const attachRemoteCameraVideo = useCallback((el) => {
    remoteVideoRef.current = el;
    if (el && remoteCameraStreamRef.current) {
      el.srcObject = remoteCameraStreamRef.current;
      el.play?.().catch(() => {});
    }
  }, []);

  const attachRemoteScreenVideo = useCallback((el) => {
    remoteScreenVideoRef.current = el;
    if (el && remoteScreenStreamRef.current) {
      el.srcObject = remoteScreenStreamRef.current;
      el.play?.().catch(() => {});
    }
  }, []);

  const attachLocalScreenVideo = useCallback((el) => {
    localScreenVideoRef.current = el;
    if (el && screenShareStreamRef.current) {
      el.srcObject = screenShareStreamRef.current;
      el.play?.().catch(() => {});
    }
  }, []);

  const attachRemoteAudio = useCallback((el) => {
    if (el) remoteAudioRef.current = el;
    const targetEl = el || remoteAudioRef.current;
    if (targetEl && remoteAudioStreamRef.current) {
      targetEl.srcObject = remoteAudioStreamRef.current;
      targetEl.play?.().catch(() => {});
    }
  }, []);

  const attachRemoteCameraStream = useCallback(() => {
    const el = remoteVideoRef.current;
    if (!el || !remoteCameraStreamRef.current) return;
    el.srcObject = remoteCameraStreamRef.current;
    const played = el.play?.();
    played
      ?.then?.(() => setCameraPlayBlocked(false))
      .catch?.((err) => {
        if (err?.name === "NotAllowedError") setCameraPlayBlocked(true);
        debugLog("[WebRTC] remote camera play() blocked:", err?.name);
      });
  }, []);

  const attachRemoteScreenStream = useCallback(() => {
    const el = remoteScreenVideoRef.current;
    if (!el || !remoteScreenStreamRef.current) return;
    el.srcObject = remoteScreenStreamRef.current;
    const played = el.play?.();
    played
      ?.then?.(() => {
        setScreenPlayBlocked(false);
        debugLog("[WebRTC] remote screen playing", {
          streamId: remoteScreenStreamRef.current?.id,
          videoWidth: el.videoWidth,
          videoHeight: el.videoHeight,
        });
      })
      .catch?.((err) => {
        // Autoplay policy rejection — show an explicit "tap to view" affordance.
        if (err?.name === "NotAllowedError") setScreenPlayBlocked(true);
        debugLog("[WebRTC] remote screen play() blocked:", err?.name);
      });
  }, []);

  const resumeRemoteScreenPlayback = useCallback(() => {
    const el = remoteScreenVideoRef.current;
    if (!el) return;
    el.play?.().then(() => setScreenPlayBlocked(false)).catch(() => {});
  }, []);

  const resumeRemoteCameraPlayback = useCallback(() => {
    const el = remoteVideoRef.current;
    if (!el) return;
    el.play?.().then(() => setCameraPlayBlocked(false)).catch(() => {});
  }, []);

  const isTeacher = session?.my_role === "teacher";
  const isSharing = screenSharing || remoteScreenSharing;
  const showScreenMain = isSharing && mainTab === "screen";

  const { zoom, pan, reset: resetZoom, zoomIn, zoomOut } = useScreenZoom(videoStageRef, inCall && showScreenMain);

  useEffect(() => {
    resetZoom();
  }, [screenSharing, remoteScreenSharing, mainTab, resetZoom]);

  useEffect(() => {
    const sync = () =>
      setIsFullscreen(Boolean(document.fullscreenElement || document.webkitFullscreenElement));
    document.addEventListener("fullscreenchange", sync);
    document.addEventListener("webkitfullscreenchange", sync);
    return () => {
      document.removeEventListener("fullscreenchange", sync);
      document.removeEventListener("webkitfullscreenchange", sync);
    };
  }, []);

  const toggleScreenFullscreen = useCallback(() => {
    const stage = videoStageRef.current;
    const video = remoteScreenSharing ? remoteScreenVideoRef.current : localScreenVideoRef.current;
    if (document.fullscreenElement || document.webkitFullscreenElement) {
      const exit = document.exitFullscreen || document.webkitExitFullscreen;
      try { exit?.call(document); } catch {}
      return;
    }
    const target = stage || video;
    if (!target) return;
    const request = target.requestFullscreen || target.webkitRequestFullscreen || target.msRequestFullscreen;
    if (request) {
      try {
        const result = request.call(target);
        result?.catch?.(() => {});
      } catch {}
      return;
    }
    if (video && typeof video.webkitEnterFullscreen === "function") {
      try { video.webkitEnterFullscreen(); } catch {}
    }
  }, [remoteScreenSharing]);

  const notifyRecordingState = useCallback((nextStatus, durSecs) => {
    if (wsRef.current?.readyState === WebSocket.OPEN && (nextStatus === "recording" || nextStatus === "idle")) {
      wsRef.current.send(
        JSON.stringify({
          type: "recording_status",
          recording_status: nextStatus,
          duration_seconds: durSecs,
        })
      );
    }
  }, []);

  const {
    isRecording,
    recordingStatus,
    recordingDuration,
    recordingError,
    recordingWarning,
    recordingMode,
    isTabHidden,
    recordedBlobUrl,
    audioLevels,
    startRecording,
    stopRecording,
    uploadRecording,
    clearRecordingError,
    clearRecordingWarning,
  } = useRecording({
    liveSessionId,
    isTeacher,
    localStreamRef,
    remoteCameraStreamRef,
    remoteAudioStreamRef,
    remoteScreenStreamRef,
    screenShareStreamRef,
    sharedAudioCtxRef,
    onRecordingStateChange: notifyRecordingState,
    mainTab,
    whiteboardRef,
  });

  const resumeAudioContext = useCallback(() => {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return null;
      let ctx = sharedAudioCtxRef.current;
      if (!ctx || ctx.state === "closed") {
        ctx = new AudioCtx();
        sharedAudioCtxRef.current = ctx;
      }
      if (ctx.state === "suspended") {
        ctx.resume().catch(() => {});
      }
      return ctx;
    } catch {
      return null;
    }
  }, []);

  // Global user-gesture audio unlock: clicking anywhere resumes suspended AudioContext
  useEffect(() => {
    const unlock = () => {
      if (sharedAudioCtxRef.current && sharedAudioCtxRef.current.state === "suspended") {
        sharedAudioCtxRef.current.resume().catch(() => {});
      }
    };
    window.addEventListener("click", unlock, { passive: true });
    window.addEventListener("keydown", unlock, { passive: true });
    return () => {
      window.removeEventListener("click", unlock);
      window.removeEventListener("keydown", unlock);
    };
  }, []);

  // Live mic and tab level measurement via shared AudioContext
  useEffect(() => {
    if (!inCall) {
      setMicLevel(0);
      setTabLevel(0);
      return;
    }

    const ctx = resumeAudioContext();
    if (!ctx) return;

    let micSource = null;
    let micAnalyser = null;
    let micData = null;

    let tabSource = null;
    let tabAnalyser = null;
    let tabData = null;

    const micTrack = localStreamRef.current?.getAudioTracks?.()[0];
    if (micTrack && micTrack.readyState === "live" && !audioMuted) {
      try {
        micSource = ctx.createMediaStreamSource(new MediaStream([micTrack]));
        micAnalyser = ctx.createAnalyser();
        micAnalyser.fftSize = 256;
        micSource.connect(micAnalyser);
        micData = new Uint8Array(micAnalyser.fftSize);
      } catch (err) {
        console.warn("[AudioMeter] mic setup error:", err);
      }
    }

    const tabTrack = screenAudioTrackRef.current || screenShareStreamRef.current?.getAudioTracks?.()[0];
    if (tabTrack && tabTrack.readyState === "live") {
      try {
        tabSource = ctx.createMediaStreamSource(new MediaStream([tabTrack]));
        tabAnalyser = ctx.createAnalyser();
        tabAnalyser.fftSize = 256;
        tabSource.connect(tabAnalyser);
        tabData = new Uint8Array(tabAnalyser.fftSize);
      } catch (err) {
        console.warn("[AudioMeter] tab setup error:", err);
      }
    }

    const timer = setInterval(() => {
      if (micAnalyser && micData && !audioMuted) {
        micAnalyser.getByteTimeDomainData(micData);
        const lvl = computeRmsLevel(micData, 4);
        setMicLevel((prev) => (Math.abs(prev - lvl) < 0.02 ? prev : lvl));
      } else {
        setMicLevel(0);
      }

      if (tabAnalyser && tabData) {
        tabAnalyser.getByteTimeDomainData(tabData);
        const lvl = computeRmsLevel(tabData, 4);
        setTabLevel((prev) => (Math.abs(prev - lvl) < 0.02 ? prev : lvl));
      } else {
        setTabLevel(0);
      }
    }, 150);

    return () => {
      clearInterval(timer);
      try { micSource?.disconnect(); } catch {}
      try { micAnalyser?.disconnect(); } catch {}
      try { tabSource?.disconnect(); } catch {}
      try { tabAnalyser?.disconnect(); } catch {}
    };
  }, [inCall, audioMuted, screenSharing, selectedAudioDeviceId, resumeAudioContext]);

  // Stale mic watchdog: alert if unmuted with active track for > 5s with zero sound
  useEffect(() => {
    if (!inCall || audioMuted) {
      setMicSilentWarning(false);
      return;
    }
    const track = localStreamRef.current?.getAudioTracks?.()[0];
    if (!track || track.readyState !== "live") {
      setMicSilentWarning(false);
      return;
    }
    if (micLevel > 0.03) {
      setMicSilentWarning(false);
      return;
    }
    const timer = setTimeout(() => {
      setMicSilentWarning(true);
    }, 5000);
    return () => clearTimeout(timer);
  }, [inCall, audioMuted, micLevel]);

  // WebRTC Audio stats polling every 2s
  useEffect(() => {
    if (!inCall) return;
    const interval = setInterval(async () => {
      const pc = pcRef.current;
      if (!pc || pc.connectionState === "closed") return;
      try {
        const stats = await pc.getStats();
        let bytesSent = 0;
        let bytesReceived = 0;
        stats.forEach((report) => {
          if (report.type === "outbound-rtp" && report.kind === "audio") {
            bytesSent += report.bytesSent || 0;
          } else if (report.type === "inbound-rtp" && report.kind === "audio") {
            bytesReceived += report.bytesReceived || 0;
          }
        });
        setAudioStats({ bytesSent, bytesReceived });
      } catch {}
    }, 2000);
    return () => clearInterval(interval);
  }, [inCall]);

  async function switchAudioDevice(deviceId) {
    setSelectedAudioDeviceId(deviceId);
    if (!inCall) return;
    try {
      const res = await acquireMediaStream({
        mediaDevices: navigator.mediaDevices,
        audioDeviceId: deviceId,
        audioOnly: true,
      });
      if (res.error || !res.audioTrack) {
        showError(res.warning || "Failed to switch audio device.");
        return;
      }
      const newTrack = res.audioTrack;
      const oldStream = localStreamRef.current;
      const oldTrack = oldStream?.getAudioTracks?.()[0];
      if (oldTrack) {
        try { oldTrack.stop(); } catch {}
        try { oldStream.removeTrack(oldTrack); } catch {}
      }
      if (oldStream) {
        oldStream.addTrack(newTrack);
      } else {
        localStreamRef.current = new MediaStream([newTrack]);
      }
      newTrack.enabled = !audioMuted;

      const pc = pcRef.current;
      if (pc && pc.connectionState !== "closed") {
        const senders = pc.getSenders() || [];
        const audioSender = senders.find(
          (s) => s.track?.kind === "audio" && !screenSendersRef.current.includes(s)
        );
        if (audioSender) {
          await audioSender.replaceTrack(newTrack);
        } else {
          pc.addTrack(newTrack, localStreamRef.current);
          renegotiate();
        }
      }
      showToast(`Switched microphone to ${newTrack.label || "new device"}`, { type: "success" });
    } catch (err) {
      showError(err.message || "Could not switch microphone.");
    }
  }

  const sessionIsLive = classStarted || session?.status === "live";
  const snapshotIntervalSeconds = Math.max(
    5,
    Number(
      session?.capture_config?.snapshot_interval_seconds
      || import.meta.env.VITE_SNAPSHOT_INTERVAL_SECONDS
      || 10
    ) || 10
  );
  const snapshotIntervalMs = snapshotIntervalSeconds * 1000;
  const snapshotSkipUnchanged = (
    session?.capture_config?.snapshot_skip_unchanged ??
    (import.meta.env.VITE_SNAPSHOT_SKIP_UNCHANGED !== "false")
  );

  useEffect(() => {
    if (!isTeacher || !sessionIsLive) return;
    if (sessionEndedRef.current || endingClass) return;
    if (autoStartedRecRef.current || recordingStatus !== "idle") return;
    autoStartedRecRef.current = true;
    if (!classStartedAtRef.current) classStartedAtRef.current = Date.now();
    debugLog("[Recording] auto-starting for live classroom session");
    startRecording().then((ok) => {
      if (!ok) console.warn("[Recording] auto-start failed; recording remains off");
    });
  }, [sessionIsLive, isTeacher, endingClass, recordingStatus, startRecording]);

  useEffect(() => {
    if (isSharing) setMainTab("screen");
  }, [isSharing]);

  // Keep visible video elements playing cleanly whenever layout or screen share toggles
  useEffect(() => {
    if (!inCall) return;
    remoteScreenVideoRef.current?.play?.().catch(() => {});
    localScreenVideoRef.current?.play?.().catch(() => {});
    remoteVideoRef.current?.play?.().catch(() => {});
    localVideoRef.current?.play?.().catch(() => {});
    remoteAudioRef.current?.play?.().catch(() => {});
  }, [inCall, showScreenMain, screenSharing, remoteScreenSharing, peerConnected]);

  useEffect(() => {
    sessionRef.current = session;
  }, [session]);

  useEffect(() => {
    loadSession();
    return () => {
      hangup();
    };
  }, [liveSessionId]);

  useEffect(() => {
    if (!session || session.status !== "scheduled" || sessionEndedRef.current) return;
    let cancelled = false;
    const id = setInterval(async () => {
      try {
        const data = await api.getLiveSession(liveSessionId);
        if (cancelled) return;
        setSession(data);
        if (data.status === "live") {
          setClassStarted(true);
          setClassNotStartedReason(null);
          if (data.class_started_at) {
            const startedMs = Date.parse(data.class_started_at);
            if (!Number.isNaN(startedMs)) classStartedAtRef.current = startedMs;
          }
        } else if (data.status === "completed" || data.status === "cancelled" || data.status === "expired") {
          sessionEndedRef.current = true;
          setEndedMessage(
            data.status === "cancelled"
              ? "This session was cancelled."
              : "This session has already ended."
          );
        }
      } catch {
        // Keep waiting; the next poll may recover.
      }
    }, 5000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [liveSessionId, session?.status]);

  async function loadSession() {
    setLoading(true);
    try {
      const data = await api.getLiveSession(liveSessionId);
      setSession(data);
      setTitle(`${data.skill} — Live Classroom`);
      setClassStarted(data.status === "live");
      if (data.status === "live") setClassNotStartedReason(null);
      if (data.class_started_at) {
        const startedMs = Date.parse(data.class_started_at);
        if (!Number.isNaN(startedMs)) classStartedAtRef.current = startedMs;
      }
      setSnapshotCount(data.snapshot_count || 0);
      setShareRecordingWithStudent(data.recording_shared_with_student !== false);
      setRemoteRecordingStatus(data.recording_status || "idle");
      if (data.status === "completed" || data.status === "cancelled" || data.status === "expired") {
        sessionEndedRef.current = true;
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

  function clearSnapshotTimers() {
    if (snapshotInitialTimerRef.current) {
      clearTimeout(snapshotInitialTimerRef.current);
      snapshotInitialTimerRef.current = null;
    }
    if (snapshotTimerRef.current) {
      clearTimeout(snapshotTimerRef.current);
      snapshotTimerRef.current = null;
    }
  }

  function clearReconnectTimer() {
    if (reconnectTimerRef.current) {
      clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
  }
  function hardCleanupAll(reason = "") {
    intentionalHangupRef.current = true;
    clearReconnectTimer();
    clearSnapshotTimers();
    if (snapshotTimerRef.current) { clearTimeout(snapshotTimerRef.current); snapshotTimerRef.current = null; }
    if (whiteboardTimerRef.current) { clearTimeout(whiteboardTimerRef.current); whiteboardTimerRef.current = null; }
    try { wsRef.current?.close(); } catch {}
    wsRef.current = null;
    try { screenTrackRef.current?.stop(); } catch {}
    screenTrackRef.current = null;
    screenAudioTrackRef.current = null;
    screenSendersRef.current = [];
    try { screenShareStreamRef.current?.getTracks?.().forEach((t) => t.stop()); } catch {}
    screenShareStreamRef.current = null;
    setScreenSharing(false);
    try { localStreamRef.current?.getTracks?.().forEach((t) => t.stop()); } catch {}
    localStreamRef.current = null;
    try { pcRef.current?.close(); } catch {}
    pcRef.current = null;
    if (localVideoRef.current) localVideoRef.current.srcObject = null;
    if (remoteVideoRef.current) remoteVideoRef.current.srcObject = null;
    if (remoteScreenVideoRef.current) remoteScreenVideoRef.current.srcObject = null;
    if (localScreenVideoRef.current) localScreenVideoRef.current.srcObject = null;
    if (remoteAudioRef.current) remoteAudioRef.current.srcObject = null;
    remoteCameraStreamRef.current = null;
    remoteScreenStreamRef.current = null;
    remoteAudioStreamRef.current = null;
    inCallRef.current = false;
    setInCall(false);
    setPeerConnected(false);
    setWsStatus("disconnected");
    if (reason) console.debug("hardCleanupAll:", reason);
  }

  function reconcileRemoteVideoTracks() {
    const camStream = remoteCameraStreamRef.current;
    const scrStream = remoteScreenStreamRef.current;
    if (!camStream || !scrStream) return;

    const targetScreenId = remoteScreenStreamIdRef.current;
    const targetTrackId = remoteScreenTrackIdRef.current;
    const knownCamId = remoteCameraStreamIdRef.current;

    if (!remoteScreenActiveRef.current) return;

    const camVideos = camStream.getVideoTracks();
    for (const vt of camVideos) {
      const srcId = vt._sourceStreamId || "";
      const isMatch =
        (targetTrackId && vt.id === targetTrackId) ||
        (targetScreenId && srcId === targetScreenId) ||
        (knownCamId && srcId && srcId !== knownCamId);
      if (isMatch) {
        camStream.removeTrack(vt);
        if (!scrStream.getVideoTracks().some((t) => t.id === vt.id)) {
          scrStream.addTrack(vt);
        }
      }
    }
    attachRemoteCameraStream();
    attachRemoteScreenStream();
  }

  function signalingStreamPayload() {
    return {
      camera_stream_id: localStreamRef.current?.id || null,
      screen_stream_id: screenShareStreamRef.current?.id || null,
      screen_track_id: screenTrackRef.current?.id || null,
    };
  }

  function flushPendingCandidates() {
    if (!pcRef.current) return;
    while (pendingCandidatesRef.current.length > 0) {
      const c = pendingCandidatesRef.current.shift();
      pcRef.current.addIceCandidate(new RTCIceCandidate(c)).catch((err) => {
        console.warn("[WebRTC] addIceCandidate warning:", err);
      });
    }
  }

  function flushOutgoingCandidates() {
    if (!remotePeerIdRef.current || wsRef.current?.readyState !== WebSocket.OPEN) return;
    while (pendingOutgoingCandidatesRef.current.length > 0) {
      const c = pendingOutgoingCandidatesRef.current.shift();
      debugLog("[Signal] flush ice-candidate", { to: remotePeerIdRef.current, type: c?.type });
      wsRef.current.send(JSON.stringify({ type: "ice-candidate", candidate: c, to: remotePeerIdRef.current }));
    }
  }

  async function createOfferTo(peerId) {
    const pc = pcRef.current;
    if (!pc || wsRef.current?.readyState !== WebSocket.OPEN) return;
    remotePeerIdRef.current = peerId;
    flushOutgoingCandidates();
    if (pc.signalingState !== "stable" || makingOfferRef.current) {
      pendingRenegotiationRef.current = true;
      return;
    }
    makingOfferRef.current = true;
    renegotiatingRef.current = true;
    pendingRenegotiationRef.current = false;
    try {
      debugLog("[WebRTC] creating offer for", peerId);
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      debugLog("[Signal] sending offer via signaling to", peerId, signalingStreamPayload());
      wsRef.current.send(
        JSON.stringify({
          type: "offer",
          sdp: pc.localDescription,
          to: peerId,
          ...signalingStreamPayload(),
        })
      );
    } catch (err) {
      console.error("[WebRTC] createOffer failed:", err);
      if (pcRef.current && pcRef.current.signalingState !== "stable" && pcRef.current.connectionState !== "closed") {
        pendingRenegotiationRef.current = true;
      }
    } finally {
      makingOfferRef.current = false;
      renegotiatingRef.current = false;
    }
  }

  async function renegotiate() {
    const pc = pcRef.current;
    if (!pc || wsRef.current?.readyState !== WebSocket.OPEN || !remotePeerIdRef.current) {
      pendingRenegotiationRef.current = true;
      return;
    }
    if (makingOfferRef.current || renegotiatingRef.current || pc.signalingState !== "stable") {
      pendingRenegotiationRef.current = true;
      return;
    }
    makingOfferRef.current = true;
    renegotiatingRef.current = true;
    pendingRenegotiationRef.current = false;
    try {
      debugLog("[WebRTC] renegotiating with", remotePeerIdRef.current, signalingStreamPayload());
      const offer = await pc.createOffer();
      await pc.setLocalDescription(offer);
      wsRef.current.send(
        JSON.stringify({
          type: "offer",
          sdp: pc.localDescription,
          to: remotePeerIdRef.current,
          ...signalingStreamPayload(),
        })
      );
    } catch (err) {
      console.error("[WebRTC] renegotiation failed:", err);
      if (pcRef.current && pcRef.current.signalingState !== "stable" && pcRef.current.connectionState !== "closed") {
        pendingRenegotiationRef.current = true;
      }
    } finally {
      makingOfferRef.current = false;
      renegotiatingRef.current = false;
      if (
        !handlingOfferRef.current &&
        pendingRenegotiationRef.current &&
        pcRef.current?.signalingState === "stable"
      ) {
        pendingRenegotiationRef.current = false;
        renegotiate();
      }
    }
  }

  function flushPendingRenegotiation() {
    if (!pendingRenegotiationRef.current) return;
    const pc = pcRef.current;
    if (!pc || !remotePeerIdRef.current || pc.signalingState !== "stable") return;
    pendingRenegotiationRef.current = false;
    renegotiate();
  }

  // Screen content is text-heavy; keep sharpness and cap bitrate/frame-rate so
  // phones (often on cellular) can decode it without stalling.
  function applyScreenSenderParams(pc, track) {
    try {
      const sender = pc?.getSenders?.().find((s) => s.track === track);
      const params = sender?.getParameters?.();
      if (!sender || !params) return;
      if ("degradationPreference" in params) params.degradationPreference = "maintain-resolution";
      const encodings = params.encodings && params.encodings.length ? params.encodings : [{}];
      encodings.forEach((enc) => {
        enc.maxBitrate = 2_500_000;
        enc.maxFramerate = 15;
      });
      params.encodings = encodings;
      Promise.resolve(sender.setParameters(params)).catch(() => {});
    } catch {}
  }

  function ensureReceiveTransceivers(pc) {
    const kinds = new Set();
    try {
      pc.getTransceivers().forEach((transceiver) => {
        const kind = transceiver.receiver?.track?.kind || transceiver.sender?.track?.kind;
        if (kind) kinds.add(kind);
      });
    } catch {}
    ["audio", "video"].forEach((kind) => {
      if (kinds.has(kind)) return;
      try {
        pc.addTransceiver(kind, { direction: "recvonly" });
      } catch {}
    });
  }

  function countLiveRemoteTracks() {
    return [remoteCameraStreamRef.current, remoteScreenStreamRef.current, remoteAudioStreamRef.current]
      .filter(Boolean)
      .reduce(
        (total, stream) => total + stream.getTracks().filter((track) => track.readyState === "live").length,
        0
      );
  }

  function createPeerConnection() {
    if (pcRef.current) {
      try {
        pcRef.current.onicecandidate = null;
        pcRef.current.ontrack = null;
        pcRef.current.onnegotiationneeded = null;
        pcRef.current.onsignalingstatechange = null;
        pcRef.current.oniceconnectionstatechange = null;
        pcRef.current.close();
      } catch {}
      pcRef.current = null;
    }

    const pc = new RTCPeerConnection(ICE_SERVERS);
    pcRef.current = pc;
    remoteCameraStreamRef.current = new MediaStream();
    remoteScreenStreamRef.current = new MediaStream();
    remoteAudioStreamRef.current = new MediaStream();
    setRemoteAudioStream(remoteAudioStreamRef.current);
    setRemoteAudioVersion((v) => v + 1);
    // The <video>/<audio> elements stay mounted across reconnects, so point them
    // at the freshly created MediaStream objects immediately instead of leaving
    // them bound to the previous (now empty) ones.
    attachRemoteCameraStream();
    attachRemoteScreenStream();
    renegotiatingRef.current = false;
    makingOfferRef.current = false;
    ignoreOfferRef.current = false;
    handlingOfferRef.current = false;
    pendingRenegotiationRef.current = false;
    pendingCandidatesRef.current = [];
    screenSendersRef.current = [];
    updateDebug({
      pc: true,
      signaling: pc.signalingState,
      ice: pc.iceConnectionState,
      connection: pc.connectionState,
      remoteTracks: 0,
      lastError: "",
    });

    if (localStreamRef.current) {
      localStreamRef.current.getTracks().forEach((track) => {
        pc.addTrack(track, localStreamRef.current);
      });
    }
    // A learner with only a mic still needs a receive-only video transceiver;
    // otherwise their initial offer has no video m-line and the teacher camera
    // cannot be attached until a later screen-share renegotiation.
    ensureReceiveTransceivers(pc);

    if (screenShareStreamRef.current && screenTrackRef.current && screenTrackRef.current.readyState === "live") {
      const sVideo = pc.addTrack(screenTrackRef.current, screenShareStreamRef.current);
      screenSendersRef.current.push(sVideo);
      try { screenTrackRef.current.contentHint = "detail"; } catch {}
      applyScreenSenderParams(pc, screenTrackRef.current);
      if (screenAudioTrackRef.current && screenAudioTrackRef.current.readyState === "live") {
        const sAudio = pc.addTrack(screenAudioTrackRef.current, screenShareStreamRef.current);
        screenSendersRef.current.push(sAudio);
      }
    }

    pc.ontrack = (ev) => {
      const track = ev.track;
      const incomingStreamId = ev.streams?.[0]?.id || "";
      track._sourceStreamId = incomingStreamId;

      const cameraStream = remoteCameraStreamRef.current;
      const screenStream = remoteScreenStreamRef.current;
      const audioStream = remoteAudioStreamRef.current;

      const liveCamVideos = cameraStream
        .getVideoTracks()
        .filter((t) => t.readyState === "live").length;

      const target = classifyRemoteTrack({
        trackKind: track.kind,
        trackId: track.id,
        streamId: incomingStreamId,
        remoteCameraStreamId: remoteCameraStreamIdRef.current,
        remoteScreenStreamId: remoteScreenStreamIdRef.current,
        remoteScreenTrackId: remoteScreenTrackIdRef.current,
        remoteScreenActive: remoteScreenActiveRef.current,
        existingCameraVideoCount: liveCamVideos,
      });

      debugLog("[WebRTC] ontrack", {
        kind: track.kind,
        trackId: track.id,
        streamId: incomingStreamId,
        label: track.label,
        target,
        remoteCameraStreamId: remoteCameraStreamIdRef.current,
        remoteScreenStreamId: remoteScreenStreamIdRef.current,
        remoteScreenTrackId: remoteScreenTrackIdRef.current,
        remoteScreenActive: remoteScreenActiveRef.current,
      });

      if (target === "audio") {
        if (!audioStream.getAudioTracks().some((t) => t.id === track.id)) {
          audioStream.addTrack(track);
        }
        if (!cameraStream.getAudioTracks().some((t) => t.id === track.id)) {
          cameraStream.addTrack(track);
        }
        track.onended = () => {
          try { audioStream.removeTrack(track); } catch {}
          try { cameraStream.removeTrack(track); } catch {}
          setRemoteAudioVersion((v) => v + 1);
        };
        track.onmute = () => debugLog("[WebRTC] remote audio track muted", track.id);
        track.onunmute = () => debugLog("[WebRTC] remote audio track unmuted", track.id);
        setRemoteAudioStream(audioStream);
        setRemoteAudioVersion((v) => v + 1);
        if (remoteAudioRef.current) {
          remoteAudioRef.current.srcObject = audioStream;
          remoteAudioRef.current.play?.().catch(() => {});
        }
      } else if (target === "screen") {
        screenStream
          .getVideoTracks()
          .filter((t) => t.id !== track.id && t.readyState !== "live")
          .forEach((dead) => screenStream.removeTrack(dead));
        if (!screenStream.getVideoTracks().some((t) => t.id === track.id)) {
          screenStream.addTrack(track);
        }
        track.onended = () => {
          debugLog("[WebRTC] remote screen track ended", track.id);
          if (remoteScreenStreamRef.current) {
            remoteScreenStreamRef.current.removeTrack(track);
          }
          const stillLive = remoteScreenStreamRef.current
            ?.getVideoTracks()
            .some((t) => t.id !== track.id && t.readyState === "live");
          attachRemoteScreenStream();
          if (stillLive) {
            updateDebug({ remoteTracks: countLiveRemoteTracks() });
            return;
          }
          remoteScreenActiveRef.current = false;
          remoteScreenStreamIdRef.current = null;
          remoteScreenTrackIdRef.current = null;
          setRemoteScreenSharing(false);
          updateDebug({ remoteTracks: countLiveRemoteTracks(), screenActive: false });
        };
        // `mute` is transient (packet loss / temporary encoder pause) and must
        // not tear the layout down; re-attach when frames resume.
        track.onmute = () => debugLog("[WebRTC] remote screen track muted", track.id);
        track.onunmute = () => {
          debugLog("[WebRTC] remote screen track unmuted", track.id);
          remoteScreenActiveRef.current = true;
          attachRemoteScreenStream();
          setRemoteScreenSharing(true);
        };
        attachRemoteScreenStream();
        setRemoteScreenSharing(true);
      } else {
        cameraStream
          .getVideoTracks()
          .filter((t) => t.id !== track.id && t.readyState !== "live")
          .forEach((dead) => cameraStream.removeTrack(dead));
        if (!cameraStream.getVideoTracks().some((t) => t.id === track.id)) {
          cameraStream.addTrack(track);
        }
        if (!remoteCameraStreamIdRef.current && incomingStreamId) {
          remoteCameraStreamIdRef.current = incomingStreamId;
        }
        track.onended = () => {
          if (remoteCameraStreamRef.current) {
            remoteCameraStreamRef.current.removeTrack(track);
          }
          attachRemoteCameraStream();
          updateDebug({ remoteTracks: countLiveRemoteTracks() });
        };
        attachRemoteCameraStream();
      }

      updateDebug({
        remoteTracks: countLiveRemoteTracks(),
        screenActive: remoteScreenActiveRef.current,
      });
      setPeerConnected(true);
    };

    pc.onicecandidateerror = (ev) => {
      if (ev?.errorCode === 701) return;
      const message = `${ev?.errorCode || "ICE"} ${ev?.errorText || ""}`.trim();
      updateDebug({ lastError: message });
      debugLog("[WebRTC] ICE candidate error:", message, ev?.url);
    };

    pc.onicecandidate = (ev) => {
      if (!ev.candidate || wsRef.current?.readyState !== WebSocket.OPEN) return;
      if (remotePeerIdRef.current) {
        debugLog("[Signal] send ice-candidate", { to: remotePeerIdRef.current, type: ev.candidate.type });
        wsRef.current.send(
          JSON.stringify({ type: "ice-candidate", candidate: ev.candidate, to: remotePeerIdRef.current })
        );
      } else {
        debugLog("[Signal] queue ice-candidate (no peer yet)", { type: ev.candidate.type });
        pendingOutgoingCandidatesRef.current.push(ev.candidate);
      }
    };

    pc.onsignalingstatechange = () => {
      updateDebug({ signaling: pc.signalingState });
      if (
        !handlingOfferRef.current &&
        pc.signalingState === "stable" &&
        pendingRenegotiationRef.current &&
        remotePeerIdRef.current
      ) {
        pendingRenegotiationRef.current = false;
        renegotiate();
      }
    };

    pc.onnegotiationneeded = () => {
      // An offer is already being prepared and will include the local change
      // that triggered this event, so do not queue a duplicate offer.
      if (makingOfferRef.current) return;
      // Never start an offer while an incoming offer is being applied: doing so
      // flips the signaling state and makes setRemoteDescription() throw, which
      // used to drop the renegotiation that carries the screen track.
      if (handlingOfferRef.current) {
        pendingRenegotiationRef.current = true;
        return;
      }
      if (remotePeerIdRef.current && pc.signalingState === "stable") {
        renegotiate();
      } else if (remotePeerIdRef.current) {
        pendingRenegotiationRef.current = true;
      }
    };

    pc.onconnectionstatechange = () => {
      debugLog("[WebRTC] connection state:", pc.connectionState, "(peer:", remotePeerIdRef.current, ")");
      updateDebug({ connection: pc.connectionState, signaling: pc.signalingState });
      if (pc.connectionState === "failed" && remotePeerIdRef.current && wsRef.current?.readyState === WebSocket.OPEN) {
        try {
          pc.restartIce?.();
        } catch {}
        renegotiate();
      }
    };

    pc.oniceconnectionstatechange = () => {
      debugLog("[WebRTC] ICE connection state:", pc.iceConnectionState, "(peer:", remotePeerIdRef.current, ")");
      updateDebug({ ice: pc.iceConnectionState });
      if (pc.iceConnectionState === "connected" || pc.iceConnectionState === "completed") {
        setPeerConnected(true);
      } else if (pc.iceConnectionState === "disconnected" || pc.iceConnectionState === "failed") {
        setPeerConnected(false);
      }
    };

    return pc;
  }

  // ── WebSocket ──
  function connectWs() {
    clearReconnectTimer();
    if (wsRef.current && wsRef.current.readyState <= WebSocket.OPEN) {
      const oldWs = wsRef.current;
      oldWs.onclose = null;
      try { oldWs.close(); } catch {}
      wsRef.current = null;
    }

    const token = localStorage.getItem("token");
    setWsStatus(reconnectAttemptRef.current > 0 ? "reconnecting" : "connecting");
    const ws = new WebSocket(api.classroomWsUrl(liveSessionId, token));
    wsRef.current = ws;

    ws.onopen = () => {
      debugLog("[WS] open", { url: ws.url, attempt: reconnectAttemptRef.current });
      reconnectAttemptRef.current = 0;
      setWsStatus("connected");
      if (localStreamRef.current) {
        ws.send(
          JSON.stringify({
            type: "camera_info",
            stream_id: localStreamRef.current.id,
            audio_enabled: !audioMuted,
            video_enabled: !videoMuted,
          })
        );
      }
      if (screenShareStreamRef.current && screenTrackRef.current?.readyState === "live") {
        ws.send(
          JSON.stringify({
            type: "screen_share_started",
            active: true,
            streamId: screenShareStreamRef.current.id,
            stream_id: screenShareStreamRef.current.id,
            track_id: screenTrackRef.current.id,
          })
        );
      }
    };

    ws.onmessage = async (e) => {
      const data = JSON.parse(e.data);

      if (data.type === "joined") {
        debugLog("[Signal] joined room:", data.room_id, "peers:", data.peers);
        const curSession = sessionRef.current;
        if (curSession?.status === "live") setClassStarted(true);
        if (data.class_started_at) {
          const startedMs = Date.parse(data.class_started_at);
          if (!Number.isNaN(startedMs)) classStartedAtRef.current = startedMs;
        }
        setRemoteRecordingStatus(data.recording_status || "idle");
        if (typeof data.snapshot_count === "number") setSnapshotCount(data.snapshot_count);

        const peers = (data.peers || []).filter((p) => p !== data.user_id);
        const peerId = peers[0] || null;

        if (peerId && data.camera_streams?.[peerId]) {
          remoteCameraStreamIdRef.current = data.camera_streams[peerId];
        }
        const activeShare = (data.screen_shares || []).find(
          (s) => s.active && s.from && s.from !== data.user_id
        );
        if (activeShare) {
          remoteScreenActiveRef.current = true;
          remoteScreenStreamIdRef.current = activeShare.stream_id || null;
          remoteScreenTrackIdRef.current = activeShare.track_id || null;
          setRemoteScreenSharing(true);
          updateDebug({ screenActive: true });
        } else {
          remoteScreenActiveRef.current = false;
          setRemoteScreenSharing(false);
          updateDebug({ screenActive: false });
        }

        if (pcRef.current && peerId) {
          if (pcRef.current.connectionState !== "connected" && pcRef.current.connectionState !== "completed") {
            if (remotePeerIdRef.current) {
              createPeerConnection();
            }
            createOfferTo(peerId);
          } else {
            remotePeerIdRef.current = peerId;
            flushPendingRenegotiation();
          }
        }
      } else if (data.type === "peer_joined") {
        debugLog("[Signal] peer_joined:", data.peer_id, data.peer_name);
        if (
          pcRef.current &&
          remotePeerIdRef.current &&
          (remotePeerIdRef.current !== data.peer_id || pcRef.current.connectionState === "failed")
        ) {
          createPeerConnection();
        }
        remotePeerIdRef.current = data.peer_id;
        flushOutgoingCandidates();
        if (localStreamRef.current) {
          ws.send(
            JSON.stringify({
              type: "camera_info",
              stream_id: localStreamRef.current.id,
            })
          );
        }
        if (screenShareStreamRef.current && screenTrackRef.current?.readyState === "live") {
          ws.send(
            JSON.stringify({
              type: "screen_share_started",
              active: true,
              streamId: screenShareStreamRef.current.id,
              stream_id: screenShareStreamRef.current.id,
              track_id: screenTrackRef.current.id,
            })
          );
        }
        // The existing peer must offer so a late joiner receives every local
        // m-line (camera plus an already-active screen share), not just the
        // tracks present when the learner created its own offer.
        if (!pcRef.current && inCallRef.current) createPeerConnection();
        if (pcRef.current) createOfferTo(data.peer_id);
      } else if (data.type === "peer_left") {
        debugLog("[Signal] peer_left:", data.peer_id);
        setPeerConnected(false);
        setRemoteScreenSharing(false);
        setScreenPlayBlocked(false);
        setCameraPlayBlocked(false);
        updateDebug({ remoteTracks: 0, screenActive: false, connection: "closed" });
        remotePeerIdRef.current = null;
        remoteCameraStreamIdRef.current = null;
        remoteScreenStreamIdRef.current = null;
        remoteScreenTrackIdRef.current = null;
        remoteScreenActiveRef.current = false;
        pendingCandidatesRef.current = [];
        pendingOutgoingCandidatesRef.current = [];
        if (inCallRef.current && !intentionalHangupRef.current) {
          createPeerConnection();
        }
      } else if (data.type === "camera_info") {
        if (data.stream_id) {
          remoteCameraStreamIdRef.current = data.stream_id;
          reconcileRemoteVideoTracks();
        }
      } else if (data.type === "offer") {
        const pc = pcRef.current;
        debugLog("[Signal] received offer from", data.from, {
          camera_stream_id: data.camera_stream_id,
          screen_stream_id: data.screen_stream_id,
          screen_track_id: data.screen_track_id,
        });
        if (!pc) return;

        // "Polite peer" pattern: if both sides happen to create an offer at the
        // same time (glare), the impolite peer ignores the incoming offer and
        // keeps its own, while the polite peer rolls back and answers.
        const polite = String(user?.id || "") < String(data.from || "");
        const offerCollision = makingOfferRef.current || pc.signalingState !== "stable";
        ignoreOfferRef.current = !polite && offerCollision;
        if (ignoreOfferRef.current) {
          console.warn("[WebRTC] ignoring colliding offer (impolite peer)");
          return;
        }

        const screenStreamId = data.screen_stream_id || data.streamId || null;
        if (data.camera_stream_id) remoteCameraStreamIdRef.current = data.camera_stream_id;
        if (screenStreamId) {
          remoteScreenStreamIdRef.current = screenStreamId;
          remoteScreenTrackIdRef.current = data.screen_track_id || data.track_id || null;
          remoteScreenActiveRef.current = true;
          setRemoteScreenSharing(true);
        }
        remotePeerIdRef.current = data.from;
        flushOutgoingCandidates();
        handlingOfferRef.current = true;
        // If we had to roll back our own offer, the local changes it carried
        // (e.g. a newly added screen track) still need to be negotiated, so
        // re-offer them once this answer/offer exchange settles.
        if (offerCollision) pendingRenegotiationRef.current = true;
        try {
          if (pc.signalingState === "have-local-offer") {
            await pc.setLocalDescription({ type: "rollback" });
          }
          await pc.setRemoteDescription(new RTCSessionDescription(data.sdp));
          flushPendingCandidates();
          const answer = await pc.createAnswer();
          await pc.setLocalDescription(answer);
          debugLog("[Signal] sending answer to", data.from, signalingStreamPayload());
          ws.send(
            JSON.stringify({
              type: "answer",
              sdp: pc.localDescription,
              to: data.from,
              ...signalingStreamPayload(),
            })
          );
          reconcileRemoteVideoTracks();
        } catch (err) {
          console.error("[WebRTC] failed to handle offer:", err);
        } finally {
          handlingOfferRef.current = false;
          flushPendingRenegotiation();
        }
      } else if (data.type === "answer") {
        debugLog("[Signal] received answer from", data.from, {
          camera_stream_id: data.camera_stream_id,
          screen_stream_id: data.screen_stream_id,
          screen_track_id: data.screen_track_id,
        });
        if (data.camera_stream_id) remoteCameraStreamIdRef.current = data.camera_stream_id;
        const screenStreamId = data.screen_stream_id || data.streamId || null;
        if (screenStreamId) {
          remoteScreenStreamIdRef.current = screenStreamId;
          remoteScreenTrackIdRef.current = data.screen_track_id || data.track_id || null;
          remoteScreenActiveRef.current = true;
          setRemoteScreenSharing(true);
        }
        if (pcRef.current && pcRef.current.signalingState === "have-local-offer") {
          try {
            await pcRef.current.setRemoteDescription(new RTCSessionDescription(data.sdp));
            flushPendingCandidates();
            reconcileRemoteVideoTracks();
          } catch (err) {
            console.error("[WebRTC] failed to handle answer:", err);
          }
        }
        flushPendingRenegotiation();
      } else if (data.type === "ice-candidate" && data.candidate) {
        debugLog("[Signal] received ice-candidate", {
          from: data.from,
          type: data.candidate?.type || data.candidate?.candidate?.split(" ")?.[7],
        });
        if (pcRef.current && pcRef.current.remoteDescription) {
          await pcRef.current.addIceCandidate(new RTCIceCandidate(data.candidate)).catch((err) => {
            debugLog("[WebRTC] addIceCandidate failed", err?.name, err?.message);
          });
        } else {
          debugLog("[Signal] queue remote ice-candidate (no remoteDescription yet)");
          pendingCandidatesRef.current.push(data.candidate);
        }
      } else if (data.type === "chat_message") {
        setChatMessages((prev) => {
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
          if (data.raised) {
            if (prev.some((h) => h.id === data.from)) return prev;
            return [...prev, { id: data.from, name: data.from_name }];
          }
          return prev.filter((h) => h.id !== data.from);
        });
      } else if (
        data.type === "screen_share" ||
        data.type === "screen_share_started" ||
        data.type === "screen_share_stopped"
      ) {
        if (!remotePeerIdRef.current || data.from === remotePeerIdRef.current) {
          const active =
            data.type === "screen_share_started"
              ? true
              : data.type === "screen_share_stopped"
              ? false
              : !!data.active;
          const streamId = data.stream_id || data.streamId || null;
          const trackId = data.track_id || data.trackId || null;
          debugLog("[Signal] remote screen state:", { active, streamId, trackId, type: data.type });
          remoteScreenActiveRef.current = active;
          updateDebug({ screenActive: active });
          if (active) {
            if (streamId) remoteScreenStreamIdRef.current = streamId;
            if (trackId) remoteScreenTrackIdRef.current = trackId;
            setRemoteScreenSharing(true);
            reconcileRemoteVideoTracks();
          } else {
            remoteScreenStreamIdRef.current = null;
            remoteScreenTrackIdRef.current = null;
            setRemoteScreenSharing(false);
            setScreenPlayBlocked(false);
            if (remoteScreenStreamRef.current) {
              remoteScreenStreamRef.current.getVideoTracks().forEach((t) => {
                remoteScreenStreamRef.current.removeTrack(t);
              });
            }
            if (remoteScreenVideoRef.current) {
              remoteScreenVideoRef.current.srcObject = null;
            }
          }
        }
      } else if (data.type === "snapshot_captured") {
        lastIncomingSnapshotAtRef.current = Date.now();
        if (typeof data.snapshot_count === "number") {
          setSnapshotCount(data.snapshot_count);
        } else {
          setSnapshotCount((c) => c + 1);
        }
      } else if (data.type === "class_started") {
        setClassStarted(true);
        setClassNotStartedReason(null);
      } else if (data.type === "teacher_disconnected") {
        setMediaNotice({
          type: "info",
          text: data.message || "The teacher disconnected. Waiting for them to return.",
        });
      } else if (data.type === "teacher_reconnected") {
        setMediaNotice({ type: "success", text: "The teacher is back online." });
      } else if (data.type === "class_ended" || data.type === "session_ended") {
        if (sessionEndedRef.current) return;
        sessionEndedRef.current = true;
        setClassStarted(false);
        const message = data.message || (data.type === "session_ended" ? "Class ended by teacher. Your notes are being prepared." : "The teacher has ended this class.");
        const curSession = sessionRef.current;
        hardCleanupAll("session_ended");
        showToast(message);
        const isStudent = curSession?.my_role === "student";
        navigate("/live-sessions", {
          state: isStudent
            ? {
                rateSession: {
                  id: liveSessionId,
                  skill: curSession?.skill,
                  teacherName: curSession?.other_user?.name,
                },
              }
            : undefined,
        });
      } else if (data.type === "recording_status") {
        setRemoteRecordingStatus(data.recording_status || "idle");
        if (data.has_recording) {
          setSession((s) => (s ? { ...s, has_recording: true } : s));
        }
      } else if (data.type === "wb_draw" || data.type === "wb_erase" || data.type === "wb_clear" || data.type === "wb_undo") {
        if (window.__wb_handler) window.__wb_handler(data);
      }
    };

    ws.onerror = (ev) => {
      debugLog("[WS] error", ev?.message || ev?.type || "unknown");
    };

    ws.onclose = (ev) => {
      if (wsRef.current !== ws) return;
      setPeerConnected(false);
      // 4001 = missing/invalid/expired token or unknown user. Retrying with the
      // same token can never succeed, so treat it as terminal like 4000/4003/4004.
      const terminal = ev.code === 4000 || ev.code === 4001 || ev.code === 4003 || ev.code === 4004;
      debugLog("[WS] closed", {
        code: ev.code,
        reason: ev.reason,
        wasClean: ev.wasClean,
        terminal,
        intentional: intentionalHangupRef.current,
        inCall: inCallRef.current,
      });
      if (ev.code === 4409) {
        setClassStarted(false);
        setClassNotStartedReason(ev.reason || "Class has not started");
        setMediaNotice({ type: "info", text: ev.reason || "Class has not started" });
        hangup();
        return;
      }
      if (terminal || ev.code === 4410) {
        if (sessionEndedRef.current) { setWsStatus("disconnected"); return; }
        sessionEndedRef.current = true;
        setWsStatus("disconnected");
        hardCleanupAll("ws_closed_terminal");
        showToast(ev.code === 4410 ? "Class ended by teacher. Your notes are being prepared." : "Class ended.");
        navigate("/live-sessions");
        return;
      }
      if (!intentionalHangupRef.current && !sessionEndedRef.current && inCallRef.current) {
        const attempt = reconnectAttemptRef.current + 1;
        reconnectAttemptRef.current = attempt;
        const delay = Math.min(10000, 1500 * Math.pow(1.6, attempt - 1));
        debugLog("[WS] reconnecting", { attempt, delay });
        setWsStatus("reconnecting");
        showError("Live classroom connection interrupted. Trying to reconnect…", { category: "websocket" });
        reconnectTimerRef.current = setTimeout(() => {
          if (!intentionalHangupRef.current && !sessionEndedRef.current && inCallRef.current) {
            connectWs();
          }
        }, delay);
      } else {
        setWsStatus("disconnected");
      }
    };
  }

  // ── WebRTC ──
  async function joinCall() {
    if (inCallRef.current) return;
    const currentSession = sessionRef.current || session;
    if (!classStarted && currentSession?.status !== "live") {
      setClassNotStartedReason("Class has not started");
      setMediaNotice({ type: "info", text: "Class has not started. Waiting for the teacher to start it." });
      return;
    }
    if (typeof RTCPeerConnection === "undefined") {
      setMediaNotice({
        type: "error",
        text: "This browser cannot join the live video session. Please use a recent Chrome, Edge, or Safari build.",
      });
      return;
    }

    intentionalHangupRef.current = false;
    setMediaNotice(null);

    const secureContext = Boolean(window.isSecureContext);
    const canCaptureMedia = Boolean(secureContext && navigator.mediaDevices?.getUserMedia);
    let stream = null;

    if (canCaptureMedia) {
      resumeAudioContext();
      const res = await acquireMediaStream({
        mediaDevices: navigator.mediaDevices,
        audioDeviceId: selectedAudioDeviceId,
        videoDeviceId: selectedVideoDeviceId,
      });
      stream = res.stream;
      if (res.warning) {
        setMediaNotice({ type: res.stream ? "info" : "warning", text: res.warning });
        showToast(res.warning, { type: res.stream ? "info" : "warning" });
      }
      if (res.error && !res.stream) {
        const msg = mapMediaErrorToMessage(res.error);
        setMediaNotice({ type: "error", text: msg });
        showError(msg);
      }
    } else {
      setMediaNotice({
        type: "info",
        text: secureContext
          ? "Camera/microphone access is unavailable in this browser — joined in view-only mode."
          : "Camera/microphone requires HTTPS or localhost. Joined in view-only mode so you can still watch the shared screen.",
      });
    }

    localStreamRef.current = stream;
    setAudioMuted(!stream || stream.getAudioTracks().length === 0);
    setVideoMuted(!stream || stream.getVideoTracks().length === 0);
    updateDebug({
      secure: secureContext,
      mediaDevices: Boolean(navigator.mediaDevices?.getUserMedia),
      inCall: true,
      lastError: "",
    });

    inCallRef.current = true;
    createPeerConnection();
    connectWs();
    setInCall(true);
  }

  function hangup() {
    intentionalHangupRef.current = true;
    inCallRef.current = false;
    clearReconnectTimer();
    clearSnapshotTimers();

    if (wsRef.current) {
      const ws = wsRef.current;
      ws.onclose = null;
      try { ws.send(JSON.stringify({ type: "end_call" })); } catch {}
      try { ws.close(); } catch {}
      wsRef.current = null;
    }
    if (pcRef.current) { pcRef.current.close(); pcRef.current = null; }
    if (localStreamRef.current) { localStreamRef.current.getTracks().forEach((t) => t.stop()); localStreamRef.current = null; }
    if (screenShareStreamRef.current) { screenShareStreamRef.current.getTracks().forEach((t) => t.stop()); screenShareStreamRef.current = null; }
    if (screenTrackRef.current) screenTrackRef.current.onended = null;
    screenTrackRef.current = null;
    screenAudioTrackRef.current = null;
    screenSendersRef.current = [];
    remoteCameraStreamRef.current = null;
    remoteScreenStreamRef.current = null;
    remoteAudioStreamRef.current = null;
    remoteCameraStreamIdRef.current = null;
    remoteScreenStreamIdRef.current = null;
    remoteScreenTrackIdRef.current = null;
    remoteScreenActiveRef.current = false;
    if (localVideoRef.current) localVideoRef.current.srcObject = null;
    if (remoteVideoRef.current) remoteVideoRef.current.srcObject = null;
    if (remoteScreenVideoRef.current) remoteScreenVideoRef.current.srcObject = null;
    if (localScreenVideoRef.current) localScreenVideoRef.current.srcObject = null;
    if (remoteAudioRef.current) remoteAudioRef.current.srcObject = null;
    setRemoteAudioStream(null);
    setRemoteAudioVersion(0);
    setAudioPlayBlocked(false);
    setMicLevel(0);
    setTabLevel(0);
    setMicSilentWarning(false);
    remotePeerIdRef.current = null;
    pendingCandidatesRef.current = [];
    pendingOutgoingCandidatesRef.current = [];
    renegotiatingRef.current = false;
    pendingRenegotiationRef.current = false;
    setWsStatus("disconnected");
    setScreenSharing(false);
    setRemoteScreenSharing(false);
    setScreenPlayBlocked(false);
    setCameraPlayBlocked(false);
    setInCall(false);
    setPeerConnected(false);
    updateDebug({
      inCall: false,
      pc: false,
      signaling: "closed",
      ice: "new",
      connection: "new",
      remoteTracks: 0,
      screenActive: false,
    });
  }

  function toggleAudio() {
    if (!localStreamRef.current) return;
    const tracks = localStreamRef.current.getAudioTracks();
    if (!tracks.length) return;
    const nextMuted = !audioMuted;
    tracks.forEach((t) => { t.enabled = !nextMuted; });
    setAudioMuted(nextMuted);
  }

  function toggleVideo() {
    if (!localStreamRef.current) return;
    const tracks = localStreamRef.current.getVideoTracks();
    if (!tracks.length) return;
    const nextMuted = !videoMuted;
    tracks.forEach((t) => { t.enabled = !nextMuted; });
    setVideoMuted(nextMuted);
  }

  const captureScreenSnapshot = useCallback(
    async (source = "manual", customLabel = "") => {
      if (!isTeacher && !remoteScreenSharing) return null;
      if (screenSnapshotBusyRef.current) {
        if (source === "manual") {
          setMediaNotice({ type: "info", text: "A snapshot is already being captured — try again in a moment." });
        }
        return null;
      }

      const videoEl = isTeacher && screenSharing
        ? localScreenVideoRef.current
        : remoteScreenVideoRef.current;
      const remoteActive = Boolean(
        remoteScreenActiveRef.current
        && remoteScreenStreamRef.current?.getVideoTracks().some((t) => t.readyState === "live")
      );
      if (!videoEl || !videoEl.srcObject || videoEl.readyState < 2 || !videoEl.videoWidth || !videoEl.videoHeight) {
        if (source === "manual") {
          setMediaNotice({ type: "info", text: "Shared screen video is still initializing — try snapshot again in a moment." });
        }
        return null;
      }
      if (!isTeacher && !remoteActive) {
        debugLog("[Snapshot] remote teacher screen track is not active; skipping tick");
        return null;
      }

      // Pause when tab is hidden ONLY if capture would fail
      if (typeof document !== "undefined" && document.hidden) {
        if (!videoEl || !videoEl.videoWidth || !videoEl.videoHeight || videoEl.readyState < 2) {
          debugLog("[Snapshot] tab is hidden and video is not ready for capture; skipping tick");
          return null;
        }
      }

      screenSnapshotBusyRef.current = true;
      setCapturingSnapshot(true);
      try {
        const maxW = 1280;
        const scale = videoEl.videoWidth > maxW ? maxW / videoEl.videoWidth : 1;
        const canvas = document.createElement("canvas");
        canvas.width = Math.max(1, Math.round(videoEl.videoWidth * scale));
        canvas.height = Math.max(1, Math.round(videoEl.videoHeight * scale));
        const ctx = canvas.getContext("2d");
        ctx.drawImage(videoEl, 0, 0, canvas.width, canvas.height);

        let signature = null;
        if (source !== "manual" && snapshotSkipUnchanged) {
          const sample = document.createElement("canvas");
          sample.width = 32;
          sample.height = 18;
          const sampleCtx = sample.getContext("2d");
          sampleCtx.drawImage(videoEl, 0, 0, sample.width, sample.height);
          signature = computeFrameSignature(sampleCtx.getImageData(0, 0, sample.width, sample.height).data);
          if (framesAreNearlyIdentical(lastScreenSignatureRef.current, signature)) {
            debugLog("[Snapshot] skipping near-identical screen frame");
            return null;
          }
        }

        const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
        if (!blob) return null;
        if (signature) lastScreenSignatureRef.current = signature;

        const offsetMs = classStartedAtRef.current
          ? Math.max(0, Date.now() - classStartedAtRef.current)
          : null;
        const offset = offsetMs !== null ? Math.round(offsetMs / 1000) : null;

        const clientId = snapshotClientId();
        const sequence = snapshotSequenceRef.current + 1;
        const fd = new FormData();
        fd.append("file", blob, `snapshot_${Date.now()}.jpg`);
        fd.append("source", "screen");
        fd.append("capture_source", source);
        fd.append("type", "screen");
        fd.append("client_snapshot_id", clientId);
        fd.append("sequence", String(sequence));
        fd.append("capture_role", isTeacher ? "teacher" : "student");
        if (offset !== null) fd.append("offset_seconds", String(offset));
        if (offsetMs !== null) fd.append("t_offset_ms", String(offsetMs));
        if (customLabel) fd.append("label", customLabel);

        const res = await api.uploadScreenSnapshot(liveSessionId, fd, { silent: source === "auto" });
        debugLog("[Snapshot] screen snapshot saved:", {
          offset_seconds: offset,
          bytes: blob.size,
          count: res?.snapshot_count,
        });
        if (typeof res?.snapshot?.sequence === "number") {
          snapshotSequenceRef.current = res.snapshot.sequence;
        } else if (!res?.duplicate) {
          snapshotSequenceRef.current = sequence;
        }
        if (typeof res?.snapshot_count === "number") {
          setSnapshotCount(res.snapshot_count);
        } else {
          setSnapshotCount((c) => c + 1);
        }
        if (source === "manual") {
          setMediaNotice({ type: "success", text: "Shared screen snapshot saved for Session Notes PDF." });
        }
        return res;
      } catch (err) {
        console.error("[Snapshot] screen snapshot failed:", err);
        if (source === "manual") {
          setMediaNotice({ type: "error", text: err.message || "Could not capture screen snapshot." });
        }
        return null;
      } finally {
        screenSnapshotBusyRef.current = false;
        setCapturingSnapshot(false);
      }
    },
    [isTeacher, liveSessionId, screenSharing, remoteScreenSharing, snapshotClientId, snapshotSkipUnchanged]
  );

  const captureWhiteboardSnapshot = useCallback(
    async (source = "auto") => {
      if (!isTeacher) return null;
      const whiteboard = whiteboardRef.current;
      if (!whiteboard || typeof whiteboard.capturePng !== "function") return null;
      if (!whiteboard.hasStrokes()) {
        if (source === "manual") {
          setMediaNotice({ type: "info", text: "Draw on the whiteboard before saving a snapshot." });
        }
        return null;
      }

      try {
        const blob = await whiteboard.capturePng();
        if (!blob) return null;

        const offsetMs = classStartedAtRef.current
          ? Math.max(0, Date.now() - classStartedAtRef.current)
          : null;
        const offset = offsetMs !== null ? Math.round(offsetMs / 1000) : null;

        const clientId = snapshotClientId();
        const sequence = snapshotSequenceRef.current + 1;
        const fd = new FormData();
        fd.append("file", blob, `whiteboard_${Date.now()}.png`);
        fd.append("source", "whiteboard");
        fd.append("capture_source", source);
        fd.append("type", "whiteboard");
        fd.append("client_snapshot_id", clientId);
        fd.append("sequence", String(sequence));
        fd.append("label", "Whiteboard");
        if (offset !== null) fd.append("offset_seconds", String(offset));
        if (offsetMs !== null) fd.append("t_offset_ms", String(offsetMs));

        const res = await api.uploadScreenSnapshot(liveSessionId, fd, { silent: source === "auto" });
        if (typeof res?.snapshot?.sequence === "number") {
          snapshotSequenceRef.current = res.snapshot.sequence;
        } else if (!res?.duplicate) {
          snapshotSequenceRef.current = sequence;
        }
        lastWhiteboardStrokeCountRef.current = whiteboard.getStrokeCount();
        debugLog("[Snapshot] whiteboard snapshot saved:", {
          offset_seconds: offset,
          bytes: blob.size,
          count: res?.snapshot_count,
        });
        if (typeof res?.snapshot_count === "number") {
          setSnapshotCount(res.snapshot_count);
        }
        return res;
      } catch (err) {
        console.error("[Snapshot] whiteboard snapshot failed:", err);
        return null;
      }
    },
    [isTeacher, liveSessionId, snapshotClientId]
  );

  async function handlePresentationUpload(event) {
    const file = event?.target?.files?.[0];
    if (!file) return;
    setUploadingPresentation(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const result = await api.uploadPresentation(liveSessionId, fd);
      setMediaNotice({
        type: "success",
        text: `Presentation uploaded (${result.slide_count} ${result.kind === "pdf" ? "pages" : "slides"}). It will be used for AI notes.`,
      });
    } catch (err) {
      console.error("[Presentation] upload failed:", err);
      setMediaNotice({ type: "error", text: err.message || "Could not upload the presentation." });
    } finally {
      setUploadingPresentation(false);
      if (presentationInputRef.current) presentationInputRef.current.value = "";
    }
  }

  useEffect(() => {
    if (!sessionIsLive) {
      clearSnapshotTimers();
      return undefined;
    }
    const canCaptureTeacherScreen = isTeacher && (screenSharing || remoteScreenSharing);
    const canCaptureRemoteScreen = !isTeacher && remoteScreenSharing;
    if (!canCaptureTeacherScreen && !canCaptureRemoteScreen) {
      clearSnapshotTimers();
      return undefined;
    }
    clearSnapshotTimers();
    lastScreenSignatureRef.current = null;
    lastIncomingSnapshotAtRef.current = 0;
    let cancelled = false;

    const shouldCaptureTick = () => {
      if (isTeacher) return true;
      return Date.now() - lastIncomingSnapshotAtRef.current > 15000;
    };

    // Initial capture shortly after sharing starts
    snapshotInitialTimerRef.current = setTimeout(() => {
      if (!cancelled && shouldCaptureTick()) {
        captureScreenSnapshot("auto", isTeacher ? "Screen Share Snapshot" : "Shared Screen Snapshot");
      }
    }, 1500);

    // Drift-free recursive scheduler aligned to elapsed time
    const startTime = Date.now();
    let tickCount = 0;

    const scheduleNextTick = () => {
      if (cancelled) return;
      tickCount += 1;
      const targetTime = startTime + tickCount * snapshotIntervalMs;
      const delay = Math.max(0, targetTime - Date.now());

      snapshotTimerRef.current = setTimeout(async () => {
        if (cancelled) return;
        try {
          if (shouldCaptureTick()) {
            await captureScreenSnapshot("auto", "Screen Share Snapshot");
          }
        } catch (err) {
          console.error("[Snapshot] error during scheduled screen capture:", err);
        }
        scheduleNextTick();
      }, delay);
    };

    scheduleNextTick();

    return () => {
      cancelled = true;
      clearSnapshotTimers();
    };
  }, [isTeacher, sessionIsLive, screenSharing, remoteScreenSharing, captureScreenSnapshot, snapshotIntervalMs]);

  useEffect(() => {
    if (!isTeacher || !sessionIsLive) {
      if (whiteboardTimerRef.current) {
        clearTimeout(whiteboardTimerRef.current);
        whiteboardTimerRef.current = null;
      }
      return undefined;
    }
    if (whiteboardTimerRef.current) {
      clearTimeout(whiteboardTimerRef.current);
      whiteboardTimerRef.current = null;
    }
    let cancelled = false;
    const startTime = Date.now();
    let tickCount = 0;

    // Drift-free whiteboard capture on the exact same snapshot cadence
    const scheduleNextWbTick = () => {
      if (cancelled) return;
      tickCount += 1;
      const targetTime = startTime + tickCount * snapshotIntervalMs;
      const delay = Math.max(0, targetTime - Date.now());

      whiteboardTimerRef.current = setTimeout(async () => {
        if (cancelled) return;
        try {
          const whiteboard = whiteboardRef.current;
          if (whiteboard) {
            const strokeCount = whiteboard.getStrokeCount();
            if (strokeCount > 0 && strokeCount !== lastWhiteboardStrokeCountRef.current) {
              await captureWhiteboardSnapshot("auto");
            }
          }
        } catch (err) {
          console.error("[Snapshot] error during scheduled whiteboard capture:", err);
        }
        scheduleNextWbTick();
      }, delay);
    };

    scheduleNextWbTick();

    return () => {
      cancelled = true;
      if (whiteboardTimerRef.current) {
        clearTimeout(whiteboardTimerRef.current);
        whiteboardTimerRef.current = null;
      }
    };
  }, [isTeacher, sessionIsLive, captureWhiteboardSnapshot, snapshotIntervalMs]);

  async function handleScreenShare() {
    if (screenSharing) {
      stopScreenShare();
      return;
    }
    if (!canShareScreen) {
      setMediaNotice({ type: "info", text: "Screen sharing is available on desktop browsers." });
      return;
    }

    setMediaNotice(null);
    let stream = null;
    try {
      const preferredConstraints = {
        video: { cursor: "always" },
        audio: {
          systemAudio: "include",
          suppressLocalAudioPlayback: true,
          echoCancellation: false,
          noiseSuppression: false,
          autoGainControl: false,
        },
      };
      try {
        stream = await navigator.mediaDevices.getDisplayMedia(preferredConstraints);
      } catch (constraintErr) {
        if (constraintErr.name === "NotAllowedError" || constraintErr.name === "AbortError") {
          throw constraintErr;
        }
        stream = await navigator.mediaDevices.getDisplayMedia({ video: { cursor: "always" }, audio: true });
      }

      const videoTrack = stream.getVideoTracks()[0];
      if (!videoTrack) {
        stream.getTracks().forEach((t) => t.stop());
        setMediaNotice({ type: "error", text: "No screen video track was provided by the browser." });
        return;
      }

      // Slides/code are text-heavy; "detail" disables motion-optimized
      // downscaling so the learner can actually read the shared screen.
      try { videoTrack.contentHint = "detail"; } catch {}

      const audioTrack = stream.getAudioTracks()[0] || null;
      screenShareStreamRef.current = stream;
      screenTrackRef.current = videoTrack;
      screenAudioTrackRef.current = audioTrack;
      if (!audioTrack) {
        setMediaNotice({
          type: "warning",
          text: "Tab audio not shared. Share a Chrome Tab and tick 'Also share tab audio'",
        });
      }

      if (localScreenVideoRef.current) {
        localScreenVideoRef.current.srcObject = stream;
        localScreenVideoRef.current.play?.().catch(() => {});
      }

      videoTrack.onended = () => stopScreenShare();

      if (pcRef.current) {
        screenSendersRef.current = [];
        screenSendersRef.current.push(pcRef.current.addTrack(videoTrack, stream));
        applyScreenSenderParams(pcRef.current, videoTrack);
        if (audioTrack) {
          screenSendersRef.current.push(pcRef.current.addTrack(audioTrack, stream));
        }
        renegotiate();
      }

      setScreenSharing(true);
      setMainTab("screen");
      updateDebug({ screenActive: true });

      debugLog("[Signal] screen share started", { streamId: stream.id, trackId: videoTrack.id });
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        wsRef.current.send(
          JSON.stringify({
            type: "screen_share_started",
            active: true,
            streamId: stream.id,
            stream_id: stream.id,
            track_id: videoTrack.id,
          })
        );
      }

    } catch (err) {
      if (err.name === "NotAllowedError") {
        setMediaNotice({ type: "info", text: "Screen sharing permission was denied or cancelled." });
      } else if (err.name !== "AbortError") {
        setMediaNotice({ type: "error", text: `Could not start screen sharing: ${err.message}` });
      }
    }
  }

  function stopScreenShare() {
    clearSnapshotTimers();
    const track = screenTrackRef.current;
    const audioTrack = screenAudioTrackRef.current;
    if (track) track.onended = null;
    const stream = screenShareStreamRef.current;
    if (stream) stream.getTracks().forEach((t) => t.stop());
    screenTrackRef.current = null;
    screenAudioTrackRef.current = null;
    screenShareStreamRef.current = null;

    if (pcRef.current) {
      const sendersToRemove = [...screenSendersRef.current];
      if (sendersToRemove.length === 0 && (track || audioTrack)) {
        pcRef.current.getSenders().forEach((s) => {
          if (s.track === track || s.track === audioTrack) sendersToRemove.push(s);
        });
      }
      sendersToRemove.forEach((sender) => {
        try { pcRef.current.removeTrack(sender); } catch {}
      });
      screenSendersRef.current = [];
      renegotiate();
    } else {
      screenSendersRef.current = [];
    }

    if (localScreenVideoRef.current) localScreenVideoRef.current.srcObject = null;
    setScreenSharing(false);
    updateDebug({ screenActive: remoteScreenActiveRef.current });

    debugLog("[Signal] screen share stopped");
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ type: "screen_share_stopped", active: false }));
    }
  }

  async function handleToggleRecording() {
    if (!isTeacher) return;
    if (isRecording) {
      await stopRecording();
      const result = await uploadRecording(shareRecordingWithStudent);
      if (result?.has_recording) {
        setSession((s) => (s ? { ...s, has_recording: true } : s));
        setMediaNotice({ type: "success", text: "Session recording stopped and saved." });
      }
    } else {
      resumeAudioContext();
      const ok = await startRecording();
      if (ok) {
        setMediaNotice({ type: "info", text: "Recording started (mixed classroom audio: microphone, participant, and shared screen)." });
      }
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
      resumeAudioContext();
      await api.updateLiveSessionStatus(liveSessionId, "live");
      if (!classStartedAtRef.current) classStartedAtRef.current = Date.now();
      setSession((s) => (s ? { ...s, status: "live" } : s));
      setClassStarted(true);
      setClassNotStartedReason(null);
      autoStartedRecRef.current = true;
      const ok = await startRecording();
      debugLog("[Recording] start-class recording result:", ok);
      if (!ok) {
        setMediaNotice({ type: "error", text: "Class started, but recording could not start." });
      }
    } catch (err) {
      setMediaNotice({ type: "error", text: err.message || "Could not start class." });
    }
  }

  async function handleEndClass() {
    if (!session || !isTeacher) return;
    const ok = window.confirm("End class for everyone? Notes will be generated automatically.");
    if (!ok) return;
    setEndingClass(true);
    setMediaNotice({ type: "info", text: "Saving recording..." });
    clearSnapshotTimers();
    if (whiteboardTimerRef.current) {
      clearTimeout(whiteboardTimerRef.current);
      whiteboardTimerRef.current = null;
    }
    sessionEndedRef.current = true;
    try {
      try {
        await stopRecording();
        const result = await uploadRecording(shareRecordingWithStudent);
        if (result?.has_recording) {
          setSession((s) => (s ? { ...s, has_recording: true } : s));
        }
      } catch (recErr) {
        console.error("[Recording] failed to save recording:", recErr);
      }

      try {
        if (whiteboardRef.current?.hasStrokes()) {
          const wbResult = await captureWhiteboardSnapshot("auto");
          if (wbResult) debugLog("[Snapshot] final whiteboard snapshot uploaded before ending class");
        }
      } catch (wbErr) {
        console.error("[Snapshot] final whiteboard capture failed:", wbErr);
      }

      try {
        if (screenSharing || remoteScreenSharing) {
          const screenResult = await captureScreenSnapshot("auto", "Final Screen Share Snapshot");
          if (screenResult) debugLog("[Snapshot] final screen snapshot uploaded before ending class");
        }
      } catch (screenErr) {
        console.error("[Snapshot] final screen capture failed:", screenErr);
      }

      await api.updateLiveSessionStatus(liveSessionId, "completed");
      hardCleanupAll("teacher_end");
      navigate("/live-sessions");
    } catch (err) {
      sessionEndedRef.current = false;
      setMediaNotice({ type: "error", text: err.message || "Could not end class." });
    } finally {
      setEndingClass(false);
      setMediaNotice((m) => (m?.text === "Saving recording..." ? null : m));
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
      <div className="max-w-md mx-auto py-16 text-center space-y-5">
        <div>
          <p className="section-title mb-2">{endedMessage}</p>
          <p className="text-sm text-stone-500 dark:text-stone-400">This classroom is closed and cannot be re-entered.</p>
        </div>

        <div className="p-4 rounded-2xl bg-stone-50 dark:bg-stone-800/60 border border-stone-200 dark:border-stone-700 text-left space-y-3">
          <p className="text-xs font-semibold uppercase tracking-wider text-stone-500 dark:text-stone-400">
            Session Notes & PDF
          </p>
          <NotesDownloadButton
            liveSessionId={liveSessionId}
            skill={session?.skill}
            variant="primary"
            className="w-full justify-center"
          />
        </div>

        <div className="flex items-center justify-center gap-3">
          <Link
            to={`/classroom/${liveSessionId}/notes`}
            className="px-4 py-2 text-sm font-medium rounded-xl border border-brand-200 dark:border-brand-700 text-brand-600 dark:text-brand-400 hover:bg-brand-50 dark:hover:bg-brand-900/20"
          >
            View Notes & PDF
          </Link>
          <Link
            to="/hub"
            className="px-4 py-2 text-sm font-medium rounded-xl border border-stone-200 dark:border-stone-700 text-stone-700 dark:text-stone-300 hover:bg-stone-100 dark:hover:bg-stone-800"
          >
            Back to Hub
          </Link>
        </div>
      </div>
    );
  }

  const showRecIndicator = isRecording || remoteRecordingStatus === "recording";

  return (
    <div className="space-y-4">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5 min-w-0">
            <h1 className="section-title truncate">{session.title || session.skill}</h1>
            <span className={`text-xs font-medium px-2.5 py-1 rounded-full ${
              classStarted
                ? "bg-mint-100 dark:bg-mint-900/30 text-mint-700 dark:text-mint-400"
                : "bg-stone-100 dark:bg-stone-800 text-stone-500 dark:text-stone-400"
            }`}>
              {classStarted ? "Live" : session.status}
            </span>
            {showRecIndicator && (
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded-full bg-rose-100 dark:bg-rose-900/40 text-rose-700 dark:text-rose-300">
                <span className="w-2 h-2 rounded-full bg-rose-500 animate-pulse" />
                {isRecording
                  ? `REC ${formatRecordingDuration(recordingDuration)} • ${recordingMode === "audio_fallback" ? "Audio only (fallback)" : "Video + Audio"}`
                  : "Recording"}
              </span>
            )}
            {inCall && (
              <span
                className="inline-flex items-center gap-2 text-[10px] font-medium px-2 py-1 rounded-full bg-stone-100 dark:bg-stone-800 text-stone-600 dark:text-stone-300"
                title={`Mic ${Math.round(micLevel * 100)}%, tab ${Math.round(tabLevel * 100)}%`}
              >
                <span className="flex items-center gap-1">
                  <span>Mic</span>
                  {audioMuted && <span className="text-[9px] text-rose-500 font-semibold">(muted)</span>}
                </span>
                <span className="h-1.5 w-10 overflow-hidden rounded-full bg-stone-300 dark:bg-stone-600">
                  <span
                    className={`block h-full rounded-full transition-[width] duration-150 ${
                      audioMuted ? "bg-rose-400" : "bg-mint-500"
                    }`}
                    style={{ width: `${audioMuted ? 0 : Math.round(micLevel * 100)}%` }}
                  />
                </span>
                {(screenSharing || isRecording || tabLevel > 0) && (
                  <>
                    <span>Tab</span>
                    <span className="h-1.5 w-10 overflow-hidden rounded-full bg-stone-300 dark:bg-stone-600">
                      <span
                        className="block h-full rounded-full bg-brand-500 transition-[width] duration-150"
                        style={{ width: `${Math.round(tabLevel * 100)}%` }}
                      />
                    </span>
                  </>
                )}
                <button
                  type="button"
                  onClick={() => setTestMicModalOpen(true)}
                  title="Test & Configure Microphone"
                  className="hover:text-brand-500 transition ml-0.5 text-stone-400 hover:text-stone-700 dark:hover:text-stone-200"
                >
                  <Sliders size={12} />
                </button>
              </span>
            )}
            {recordingStatus === "uploading" && (
              <span className="text-xs font-medium px-2.5 py-1 rounded-full bg-amber-100 dark:bg-amber-900/30 text-amber-700 dark:text-amber-300">
                Saving Recording...
              </span>
            )}
            {wsStatus === "reconnecting" && (
              <span className="inline-flex items-center gap-1 text-xs font-medium px-2.5 py-1 rounded-full bg-amber-100 dark:bg-amber-900/30 text-amber-700 dark:text-amber-300">
                <RefreshCw size={12} className="animate-spin" />
                Reconnecting...
              </span>
            )}
            <span
              data-testid="snapshot-capture-status"
              className="text-xs font-medium px-2.5 py-1 rounded-full bg-stone-100 dark:bg-stone-800 text-stone-600 dark:text-stone-300"
            >
              {snapshotStatus} &middot; {snapshotCount}
            </span>
            <span className="hidden sm:inline text-xs text-stone-400 dark:text-stone-500">
              with {session.other_user?.name}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setDebugOpen((open) => !open)}
              className="text-xs font-medium px-3 py-1.5 rounded-lg border border-stone-300 dark:border-stone-600 text-stone-600 dark:text-stone-300 hover:bg-stone-100 dark:hover:bg-stone-800 transition"
            >
              {debugOpen ? "Hide Debug" : "Debug"}
            </button>
            {isTeacher && !classStarted && session.status === "scheduled" && (
              <Button variant="success" size="sm" onClick={handleStartClass}>Start Class</Button>
            )}
            {isTeacher && classStarted && (
              <Button variant="danger" size="sm" onClick={handleEndClass} loading={endingClass}>{endingClass ? "Ending..." : "End Class"}</Button>
            )}
            {!classStarted && session.status === "completed" && (
              <>
                <NotesDownloadButton
                  liveSessionId={liveSessionId}
                  skill={session.skill}
                  variant="secondary"
                  size="sm"
                />
                <Link
                  to={`/classroom/${liveSessionId}/notes`}
                  className="text-xs font-medium text-brand-600 dark:text-brand-400 hover:text-brand-700 dark:hover:text-brand-300 px-3 py-1.5 rounded-lg border border-brand-200 dark:border-brand-700"
                >
                  {session.has_notes ? "View Notes & PDF" : "Session Notes"}
                </Link>
              </>
            )}
            <Link to="/hub" className="text-xs text-stone-500 dark:text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 font-medium">
              Back to Hub
            </Link>
          </div>
        </div>

        {isTeacher && isRecording && isTabHidden && (
          <div className="flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs border bg-amber-50 dark:bg-amber-900/20 border-amber-200 dark:border-amber-800 text-amber-800 dark:text-amber-300">
            <AlertCircle size={15} className="shrink-0" />
            <span>Keep this tab visible while recording for best quality</span>
          </div>
        )}

        {recordingWarning && (
          <div className="flex items-center justify-between gap-2 px-4 py-2.5 rounded-xl text-xs border bg-amber-50 dark:bg-amber-900/20 border-amber-200 dark:border-amber-800 text-amber-800 dark:text-amber-300">
            <div className="flex items-center gap-2">
              <AlertCircle size={15} className="shrink-0" />
              <span>{recordingWarning}</span>
            </div>
            <button
              onClick={clearRecordingWarning}
              className="font-medium opacity-75 hover:opacity-100"
            >
              Dismiss
            </button>
          </div>
        )}

        {(mediaNotice || recordingError) && (
          <div
            className={`flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 rounded-xl text-xs border ${
              (mediaNotice?.type === "error" || recordingError)
                  ? "border border-[#F2D28B] bg-[#FFF4D6] text-[#72521D]"

                : mediaNotice?.type === "success"
                ? "bg-mint-50 dark:bg-mint-900/20 border-mint-200 dark:border-mint-800 text-mint-700 dark:text-mint-300"
                : "bg-amber-50 dark:bg-amber-900/20 border-amber-200 dark:border-amber-800 text-amber-800 dark:text-amber-300"
            }`}
          >
            <div className="flex items-center gap-2">
              <AlertCircle size={15} className="shrink-0" />
              <span>{recordingError || mediaNotice?.text}</span>
              {recordedBlobUrl && (
                <a
                  href={recordedBlobUrl}
                  download={`SkillSphere_Recording_${liveSessionId}.webm`}
                  className="underline font-semibold ml-1"
                >
                  Download Backup
                </a>
              )}
            </div>
            <button
              onClick={() => {
                setMediaNotice(null);
                clearRecordingError();
              }}
              className="font-medium opacity-75 hover:opacity-100"
            >
              Dismiss
            </button>
          </div>
        )}

        {debugOpen && (
          <div className="fixed top-16 right-3 z-[70] w-72 max-h-[85vh] overflow-y-auto rounded-xl border border-stone-300 bg-white/95 p-3 text-[11px] shadow-xl backdrop-blur dark:border-stone-600 dark:bg-stone-900/95 dark:text-stone-200">
            <div className="mb-1.5 flex items-center justify-between font-semibold border-b border-stone-200 dark:border-stone-700 pb-1">
              <span>WebRTC & Audio Debug</span>
              <button type="button" onClick={() => setDebugOpen(false)} className="text-stone-400 hover:text-stone-600 dark:hover:text-stone-200">
                Close
              </button>
            </div>
            <dl className="grid grid-cols-[auto_1fr] gap-x-2 gap-y-1">
              <dt className="text-stone-500 dark:text-stone-400">Secure</dt>
              <dd>{String(debugInfo.secure)}</dd>
              <dt className="text-stone-500 dark:text-stone-400">mediaDevices</dt>
              <dd>{String(debugInfo.mediaDevices)}</dd>
              <dt className="text-stone-500 dark:text-stone-400">In call</dt>
              <dd>{String(debugInfo.inCall)}</dd>
              <dt className="text-stone-500 dark:text-stone-400">AudioContext</dt>
              <dd>{sharedAudioCtxRef.current?.state || "none"}</dd>
              <dt className="text-stone-500 dark:text-stone-400">Mic track</dt>
              <dd className="truncate">
                {(() => {
                  const t = localStreamRef.current?.getAudioTracks?.()[0];
                  if (!t) return "none";
                  return `${t.readyState}, ${t.enabled ? "enabled" : "muted"}, ${t.muted ? "OS-MUTED" : "active"}`;
                })()}
              </dd>
              <dt className="text-stone-500 dark:text-stone-400">Mic level</dt>
              <dd>{Math.round(micLevel * 100)}%</dd>
              <dt className="text-stone-500 dark:text-stone-400">Audio sender</dt>
              <dd>{pcRef.current ? hasAudioSender(pcRef.current) ? "Active (live)" : "None" : "No PC"}</dd>
              <dt className="text-stone-500 dark:text-stone-400">Remote audio</dt>
              <dd>
                {remoteAudioStream?.getAudioTracks().length || 0} track(s)
                {audioPlayBlocked && " (BLOCKED)"}
              </dd>
              <dt className="text-stone-500 dark:text-stone-400">RTP Audio</dt>
              <dd className="font-mono text-[10px]">
                ↑{Math.round(audioStats.bytesSent / 1024)}KB ↓{Math.round(audioStats.bytesReceived / 1024)}KB
              </dd>
              <dt className="text-stone-500 dark:text-stone-400">Signaling</dt>
              <dd>{debugInfo.signaling}</dd>
              <dt className="text-stone-500 dark:text-stone-400">ICE</dt>
              <dd>{debugInfo.ice}</dd>
              <dt className="text-stone-500 dark:text-stone-400">Connection</dt>
              <dd>{debugInfo.connection}</dd>
              <dt className="text-stone-500 dark:text-stone-400">Remote tracks</dt>
              <dd>{debugInfo.remoteTracks}</dd>
              <dt className="text-stone-500 dark:text-stone-400">Screen active</dt>
              <dd>{String(debugInfo.screenActive)}</dd>
              {debugInfo.lastError && (
                <>
                  <dt className="text-stone-500 dark:text-stone-400">Last error</dt>
                  <dd className="break-words text-rose-600 dark:text-rose-400">{debugInfo.lastError}</dd>
                </>
              )}
            </dl>
          </div>
        )}

        {/* Main layout: video + sidebar */}
        <div className="flex flex-col gap-4 lg:grid lg:grid-cols-3 lg:gap-4 lg:h-[calc(100dvh-180px)]">
          {/* Left: Video + Whiteboard */}
          <div className="lg:col-span-2 flex flex-col gap-4 lg:min-h-0">
            {/* Video area */}
            <div
              ref={videoStageRef}
              className={`bg-stone-900 rounded-2xl overflow-hidden relative min-h-[220px] ${
                showScreenMain
                  ? "flex-1 h-[50dvh] lg:h-auto lg:min-h-0"
                  : "flex-shrink-0 aspect-video lg:aspect-auto lg:h-[260px]"
              }`}
              style={{ touchAction: showScreenMain && zoom > 1 ? "none" : "manipulation" }}
            >
              <RemoteAudio
                stream={remoteAudioStream}
                version={remoteAudioVersion}
                audioRef={remoteAudioRef}
                onBlockedChange={setAudioPlayBlocked}
              />

              {!inCall ? (
                <div className="flex flex-col items-center justify-center gap-3 h-full py-8 px-4 text-center">
                  {classStarted ? (
                    <>
                      <Button variant="success" onClick={joinCall}>
                        <Video size={18} />
                        Join Video
                      </Button>
                      <p className="text-xs text-stone-400">
                        Connect audio, camera, and real-time screen sharing
                      </p>
                    </>
                  ) : (
                    <>
                      <p className="text-sm font-medium text-stone-200">
                        {classNotStartedReason || "Class has not started"}
                      </p>
                      <p className="text-xs text-stone-400">
                        Waiting for the teacher to start the class...
                      </p>
                    </>
                  )}
                </div>
              ) : (
                <>
                  {/* Remote screen share — kept mounted without display:none so frames never freeze */}
                  <video
                    ref={attachRemoteScreenVideo}
                    autoPlay
                    playsInline
                    muted
                    className={
                      showScreenMain && remoteScreenSharing
                        ? "absolute inset-0 w-full h-full bg-black z-10 opacity-100"
                        : "absolute inset-0 w-full h-full opacity-0 pointer-events-none -z-10"
                    }
                    style={{
                      objectFit: "contain",
                      transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
                      transformOrigin: "center center",
                    }}
                  />

                  {showScreenMain && remoteScreenSharing && screenPlayBlocked && (
                    <button
                      type="button"
                      onClick={resumeRemoteScreenPlayback}
                      className="absolute inset-0 z-30 flex flex-col items-center justify-center gap-2 bg-black/60 text-white text-sm font-medium"
                    >
                      <Maximize size={22} />
                      Tap to view shared screen
                    </button>
                  )}

                  {/* Local screen share preview — main view while I am sharing */}
                  <video
                    ref={attachLocalScreenVideo}
                    autoPlay
                    playsInline
                    muted
                    className={
                      showScreenMain && screenSharing
                        ? "absolute inset-0 w-full h-full bg-black z-10 opacity-100"
                        : "absolute inset-0 w-full h-full opacity-0 pointer-events-none -z-10"
                    }
                    style={{
                      objectFit: "contain",
                      transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
                      transformOrigin: "center center",
                    }}
                  />

                  {/* Remote camera — fills area normally, corner thumbnail while sharing */}
                  <video
                    ref={attachRemoteCameraVideo}
                    autoPlay
                    playsInline
                    muted
                    className={showScreenMain
                      ? "absolute top-3 left-3 rounded-xl border-2 border-white/25 bg-black w-24 h-16 sm:w-[140px] sm:h-[105px] z-20 shadow-lg"
                      : "absolute inset-0 w-full h-full bg-black z-0"}
                    style={{ objectFit: showScreenMain ? "cover" : "contain" }}
                  />

                  {!showScreenMain && cameraPlayBlocked && peerConnected && (
                    <button
                      type="button"
                      onClick={resumeRemoteCameraPlayback}
                      className="absolute inset-0 z-30 flex flex-col items-center justify-center gap-2 bg-black/60 text-white text-sm font-medium"
                    >
                      <Video size={22} />
                      Tap to view camera
                    </button>
                  )}

                  {!peerConnected && !screenSharing && !remoteScreenSharing && (
                    <div className="absolute inset-0 flex items-center justify-center z-10 pointer-events-none">
                      <div className="text-center">
                        <Spinner size="lg" className="mx-auto mb-2" />
                        <span className="text-sm text-stone-400">Waiting for {session.other_user?.name}...</span>
                      </div>
                    </div>
                  )}

                  {showScreenMain && (screenSharing || remoteScreenSharing) && (
                    <div className="absolute top-3 left-1/2 -translate-x-1/2 z-20 pointer-events-none">
                      <span className="bg-black/70 backdrop-blur-sm text-white text-[11px] font-medium px-3 py-1 rounded-full border border-white/15">
                        {screenSharing
                          ? "You are sharing your screen"
                          : `Viewing ${session.other_user?.name || "Teacher"}'s shared screen`}
                      </span>
                    </div>
                  )}

                  {showScreenMain && (screenSharing || remoteScreenSharing) && (
                    <div className="absolute top-3 right-3 z-30 flex items-center gap-1.5">
                      <button
                        onClick={zoomOut}
                        disabled={zoom <= 1}
                        title="Zoom out"
                        className="min-w-[44px] min-h-[44px] sm:min-w-0 sm:min-h-0 flex items-center justify-center rounded-xl bg-black/60 hover:bg-black/75 text-white transition disabled:opacity-40"
                      >
                        <ZoomOut size={16} />
                      </button>
                      <button
                        onClick={zoomIn}
                        disabled={zoom >= 4}
                        title="Zoom in"
                        className="min-w-[44px] min-h-[44px] sm:min-w-0 sm:min-h-0 flex items-center justify-center rounded-xl bg-black/60 hover:bg-black/75 text-white transition disabled:opacity-40"
                      >
                        <ZoomIn size={16} />
                      </button>
                      {zoom > 1 && (
                        <button
                          onClick={resetZoom}
                          title="Reset zoom"
                          className="min-w-[44px] min-h-[44px] sm:min-w-0 sm:min-h-0 flex items-center justify-center rounded-xl bg-black/60 hover:bg-black/75 text-white transition"
                        >
                          <RotateCcw size={16} />
                        </button>
                      )}
                      <button
                        onClick={toggleScreenFullscreen}
                        title={isFullscreen ? "Exit fullscreen" : "View fullscreen"}
                        className="min-w-[44px] min-h-[44px] sm:min-w-0 sm:min-h-0 flex items-center justify-center gap-1.5 rounded-xl bg-black/60 hover:bg-black/75 text-white text-xs font-medium px-3 transition"
                      >
                        {isFullscreen ? <Minimize size={16} /> : <Maximize size={16} />}
                        <span className="hidden sm:inline">{isFullscreen ? "Exit" : "Fullscreen"}</span>
                      </button>
                    </div>
                  )}

                  <video
                    ref={attachLocalVideo}
                    autoPlay
                    playsInline
                    muted
                    className="absolute bottom-3 right-3 rounded-xl border-2 border-white/20 bg-black w-24 h-16 sm:w-[140px] sm:h-[105px] z-20 shadow-lg"
                    style={{ objectFit: "cover" }}
                  />

                  {/* Controls overlay */}
                  <div className="absolute bottom-3 left-3 right-28 sm:right-40 flex flex-wrap items-center gap-1.5 z-30 [&>button]:min-h-[44px] [&>button]:min-w-[44px] sm:[&>button]:min-h-0 sm:[&>button]:min-w-0">
                    <button
                      onClick={toggleAudio}
                      title={audioMuted ? "Unmute microphone" : "Mute microphone"}
                      className={`rounded-xl px-2.5 py-1.5 text-xs transition flex items-center gap-1 ${
                        audioMuted
                          ? "bg-rose-600/90 hover:bg-rose-600 text-white"
                          : "bg-white/20 hover:bg-white/30 text-white"
                      }`}
                    >
                      {audioMuted ? <MicOff size={16} /> : <Mic size={16} />}
                    </button>
                    <button
                      type="button"
                      onClick={() => setTestMicModalOpen(true)}
                      title="Test & Configure Microphone"
                      className="rounded-xl px-2.5 py-1.5 text-xs transition flex items-center gap-1 bg-white/20 hover:bg-white/30 text-white"
                    >
                      <Sliders size={16} />
                      <span className="hidden md:inline">Test Mic</span>
                    </button>
                    <button
                      onClick={toggleVideo}
                      title={videoMuted ? "Turn camera on" : "Turn camera off"}
                      className={`rounded-xl px-2.5 py-1.5 text-xs transition flex items-center gap-1 ${
                        videoMuted
                          ? "bg-rose-600/90 hover:bg-rose-600 text-white"
                          : "bg-white/20 hover:bg-white/30 text-white"
                      }`}
                    >
                      {videoMuted ? <VideoOff size={16} /> : <Video size={16} />}
                    </button>
                    {canShareScreen ? (
                      <button
                        onClick={handleScreenShare}
                        title={screenSharing ? "Stop sharing your screen" : "Share entire screen, window, or tab"}
                        className={`rounded-xl px-3 py-1.5 text-xs transition font-medium flex items-center gap-1.5 ${
                          screenSharing ? "bg-brand-500 hover:bg-brand-600 text-white" : "bg-white/20 hover:bg-white/30 text-white"
                        }`}
                      >
                        <ScreenShare size={16} />
                        <span className="hidden sm:inline">{screenSharing ? "Stop Sharing" : "Share Screen"}</span>
                      </button>
                    ) : (
                      <span
                        title="Screen sharing is available on desktop browsers."
                        className="inline-flex items-center gap-1.5 rounded-xl px-2.5 py-1.5 text-[11px] font-medium bg-white/10 text-white/70"
                      >
                        <Info size={15} className="shrink-0" />
                        <span className="sm:hidden">Desktop only</span>
                        <span className="hidden sm:inline">Screen sharing is available on desktop browsers.</span>
                      </span>
                    )}
                    {isTeacher && screenSharing && (
                      <button
                        onClick={() => captureScreenSnapshot("manual")}
                        disabled={capturingSnapshot}
                        title="Capture screenshot of shared screen for Session Notes PDF"
                        className="rounded-xl px-2.5 py-1.5 text-xs transition font-medium flex items-center gap-1.5 bg-emerald-600/90 hover:bg-emerald-600 text-white disabled:opacity-60"
                      >
                        <Camera size={16} />
                        <span className="hidden sm:inline">
                          {capturingSnapshot ? "Saving..." : "Snapshot"}
                        </span>
                      </button>
                    )}
                    {isTeacher && (
                      <button
                        type="button"
                        onClick={() => presentationInputRef.current?.click()}
                        disabled={uploadingPresentation}
                        title="Upload the PPTX/PDF so AI notes use the exact slide content"
                        className="rounded-xl px-2.5 py-1.5 text-xs transition font-medium flex items-center gap-1.5 bg-white/20 hover:bg-white/30 text-white disabled:opacity-60"
                      >
                        <FileText size={16} />
                        <span className="hidden sm:inline">
                          {uploadingPresentation ? "Uploading..." : "Upload Slides"}
                        </span>
                      </button>
                    )}
                    <input
                      ref={presentationInputRef}
                      type="file"
                      accept=".pptx,.pdf"
                      className="hidden"
                      onChange={handlePresentationUpload}
                    />
                    {isTeacher && (
                      <button
                        onClick={handleToggleRecording}
                        disabled={recordingStatus === "stopping" || recordingStatus === "uploading"}
                        title={isRecording ? "Stop and save recording" : "Start session recording"}
                        className={`rounded-xl px-2.5 py-1.5 text-xs transition font-medium flex items-center gap-1.5 disabled:opacity-60 ${
                          isRecording
                            ? "bg-rose-600 hover:bg-rose-700 text-white"
                            : "bg-white/20 hover:bg-white/30 text-white"
                        }`}
                      >
                        {isRecording ? <Square size={14} /> : <Circle size={14} className="fill-rose-400 text-rose-400" />}
                        <span className="hidden md:inline">
                          {isRecording ? "Stop Rec" : "Record"}
                        </span>
                      </button>
                    )}
                    {isTeacher && (
                      <label
                        title="Allow learner to view saved session recording"
                        className="hidden xl:inline-flex items-center gap-1 bg-black/50 text-white/90 text-[11px] px-2 py-1.5 rounded-xl cursor-pointer select-none"
                      >
                        <input
                          type="checkbox"
                          checked={shareRecordingWithStudent}
                          onChange={(e) => setShareRecordingWithStudent(e.target.checked)}
                          className="accent-brand-500 rounded"
                        />
                        Share rec
                      </label>
                    )}
                    <button
                      onClick={toggleHand}
                      className={`rounded-xl px-2.5 py-1.5 text-xs transition font-medium flex items-center gap-1 ${
                        handRaised ? "bg-amber-500 text-white" : "bg-white/20 hover:bg-white/30 text-white"
                      }`}
                    >
                      <Hand size={16} />
                      <span className="hidden sm:inline">{handRaised ? "Lower" : "Hand"}</span>
                    </button>
                    <button onClick={hangup} className="bg-rose-600 hover:bg-rose-700 text-white rounded-xl px-3 py-1.5 text-xs transition font-medium">
                      Leave
                    </button>
                  </div>
                  {peerConnected && !showScreenMain && (
                    <div className="absolute top-3 right-3 z-20">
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
                    className={`inline-flex items-center px-3 py-1.5 min-h-[44px] text-xs font-medium rounded-lg transition-colors ${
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
                  className={`flex-1 inline-flex items-center justify-center px-3 py-2 min-h-[44px] text-xs font-medium rounded-lg transition-colors ${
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
              <Whiteboard
                ref={whiteboardRef}
                wsRef={wsRef}
                isTeacher={isTeacher}
                onBeforeClear={() => captureWhiteboardSnapshot("auto")}
              />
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

        {/* Stale mic watchdog floating banner */}
        {micSilentWarning && !testMicModalOpen && (
          <div className="fixed bottom-20 left-1/2 -translate-x-1/2 z-50 bg-amber-500 text-stone-900 font-semibold text-xs px-4 py-2.5 rounded-xl shadow-xl flex items-center gap-3 animate-fade-in border border-amber-600">
            <AlertCircle size={16} className="shrink-0" />
            <span>We can't hear you. Check your microphone.</span>
            <button
              type="button"
              onClick={() => setTestMicModalOpen(true)}
              className="bg-stone-900 text-white px-2.5 py-1 rounded-lg hover:bg-stone-800 transition font-medium shadow"
            >
              Test Microphone
            </button>
            <button
              type="button"
              onClick={() => setMicSilentWarning(false)}
              className="text-stone-900/70 hover:text-stone-900 ml-1"
            >
              <X size={14} />
            </button>
          </div>
        )}

        {/* Test Microphone Diagnostic Modal */}
        <TestMicrophoneModal
          open={testMicModalOpen}
          onClose={() => setTestMicModalOpen(false)}
          inCall={inCall}
          audioMuted={audioMuted}
          micLevel={micLevel}
          selectedAudioDeviceId={selectedAudioDeviceId}
          onSelectDevice={switchAudioDevice}
          localTrack={localStreamRef.current?.getAudioTracks?.()[0]}
          audioContextState={sharedAudioCtxRef.current?.state}
        />
      </div>
  );
}
