import test from "node:test";
import assert from "node:assert/strict";

import {
  buildIceServers,
  classifyRemoteTrack,
  selectSupportedRecordingMimeType,
  PREFERRED_AUDIO_RECORDING_MIME_TYPES,
  selectSupportedAudioRecordingMimeType,
  computeFrameSignature,
  framesAreNearlyIdentical,
  computeAspectFitRect,
  formatRecordingDuration,
  resolveSessionNotesPdfFilename,
  isScreenShareSupported,
  clampZoom,
  stepZoom,
  computeRmsLevel,
  mapMediaErrorToMessage,
  hasAudioSender,
  mergeRemoteStreams,
  buildMediaConstraints,
  acquireMediaStream,
} from "../liveClassroomUtils.mjs";

test("classifyRemoteTrack distinguishes screen share vs camera deterministically even without camera video", () => {
  // Teacher shared screen without turning camera on -> must classify as "screen"
  assert.equal(
    classifyRemoteTrack({
      trackKind: "video",
      trackId: "scr-track-1",
      streamId: "scr-stream-1",
      remoteCameraStreamId: null,
      remoteScreenStreamId: "scr-stream-1",
      remoteScreenTrackId: "scr-track-1",
      remoteScreenActive: true,
      existingCameraVideoCount: 0,
    }),
    "screen"
  );

  // Camera stream matching remoteCameraStreamId goes to camera
  assert.equal(
    classifyRemoteTrack({
      trackKind: "video",
      trackId: "cam-track-1",
      streamId: "cam-stream-1",
      remoteCameraStreamId: "cam-stream-1",
      remoteScreenStreamId: "scr-stream-1",
      remoteScreenTrackId: "scr-track-1",
      remoteScreenActive: true,
      existingCameraVideoCount: 0,
    }),
    "camera"
  );

  // Second video stream from unknown screen stream ID while active & different from camera
  assert.equal(
    classifyRemoteTrack({
      trackKind: "video",
      trackId: "scr-track-2",
      streamId: "scr-stream-2",
      remoteCameraStreamId: "cam-stream-1",
      remoteScreenStreamId: null,
      remoteScreenTrackId: null,
      remoteScreenActive: true,
      existingCameraVideoCount: 1,
    }),
    "screen"
  );

  assert.equal(
    classifyRemoteTrack({ trackKind: "audio", trackId: "a1", streamId: "cam-stream-1" }),
    "audio"
  );
});

test("selectSupportedRecordingMimeType chooses best codec and handles unsupported environments", () => {
  assert.equal(selectSupportedRecordingMimeType(undefined), "");
  const vp8Only = { isTypeSupported: (t) => t === "video/webm;codecs=vp8,opus" || t === "video/webm" };
  assert.equal(selectSupportedRecordingMimeType(vp8Only), "video/webm;codecs=vp8,opus");
  const fallbackOnly = { isTypeSupported: () => false };
  assert.equal(selectSupportedRecordingMimeType(fallbackOnly), "");
});

test("selectSupportedAudioRecordingMimeType prefers opus audio-only mime", () => {
  assert.equal(selectSupportedAudioRecordingMimeType(undefined), "");
  const opusOnly = { isTypeSupported: (t) => t === "audio/webm;codecs=opus" };
  assert.equal(selectSupportedAudioRecordingMimeType(opusOnly), "audio/webm;codecs=opus");
  const noAudio = { isTypeSupported: () => false };
  assert.equal(selectSupportedAudioRecordingMimeType(noAudio), "");
});

test("framesAreNearlyIdentical skips unchanged frames but detects real changes", () => {
  const white = new Uint8ClampedArray(4 * 16).fill(255);
  const white2 = new Uint8ClampedArray(4 * 16).fill(254);
  const dark = new Uint8ClampedArray(4 * 16).fill(10);

  const sigA = computeFrameSignature(white);
  const sigB = computeFrameSignature(white2);
  const sigC = computeFrameSignature(dark);

  assert.equal(framesAreNearlyIdentical(sigA, sigB), true);
  assert.equal(framesAreNearlyIdentical(sigA, sigC), false);
  assert.equal(framesAreNearlyIdentical(null, sigA), false);
});

test("computeAspectFitRect preserves aspect ratio inside canvas bounds", () => {
  const wideOn16x9 = computeAspectFitRect(1920, 1080, 0, 0, 1280, 720);
  assert.deepEqual(wideOn16x9, { x: 0, y: 0, width: 1280, height: 720 });

  const portrait = computeAspectFitRect(600, 1200, 0, 0, 1280, 720);
  assert.equal(portrait.height, 720);
  assert.equal(portrait.width, 360);
  assert.equal(portrait.x, 460);
});

test("formatRecordingDuration formats seconds as MM:SS and HH:MM:SS", () => {
  assert.equal(formatRecordingDuration(0), "00:00");
  assert.equal(formatRecordingDuration(65), "01:05");
  assert.equal(formatRecordingDuration(3661), "01:01:01");
});

test("resolveSessionNotesPdfFilename builds meaningful SkillSphere PDF filenames", () => {
  assert.equal(
    resolveSessionNotesPdfFilename("Python", "SkillSphere_Python_Session_Notes.pdf"),
    "SkillSphere_Python_Session_Notes.pdf"
  );
  assert.equal(
    resolveSessionNotesPdfFilename("Python & Asyncio", ""),
    "SkillSphere_Python_Asyncio_Session_Notes.pdf"
  );
  assert.equal(
    resolveSessionNotesPdfFilename("", null),
    "SkillSphere_Session_Notes.pdf"
  );
});

test("isScreenShareSupported only true when getDisplayMedia exists", () => {
  assert.equal(isScreenShareSupported(undefined), false);
  assert.equal(isScreenShareSupported({}), false);
  assert.equal(isScreenShareSupported({ mediaDevices: {} }), false);
  assert.equal(
    isScreenShareSupported({ mediaDevices: { getDisplayMedia: () => {} } }),
    true
  );
});

test("clampZoom keeps zoom within bounds and ignores invalid values", () => {
  assert.equal(clampZoom(1), 1);
  assert.equal(clampZoom(0.2), 1);
  assert.equal(clampZoom(9), 4);
  assert.equal(clampZoom(2.5), 2.5);
  assert.equal(clampZoom("nope"), 1);
});

test("stepZoom zooms in/out by a step and clamps to [1, 4]", () => {
  assert.equal(stepZoom(1, 1), 1.75);
  assert.equal(stepZoom(1, -1), 1);
  assert.equal(stepZoom(3.5, 1), 4);
  assert.equal(stepZoom(4, 1, 0.75, 1, 4), 4);
});

test("buildIceServers uses STUN by default and appends configured TURN", () => {
  assert.deepEqual(buildIceServers(), {
    iceServers: [{ urls: "stun:stun.l.google.com:19302" }],
  });

  assert.deepEqual(
    buildIceServers({
      VITE_TURN_URL: "turn:turn.example.com:3478?transport=udp,turns:turn.example.com:5349",
      VITE_TURN_USER: "classroom",
      VITE_TURN_PASS: "secret",
    }),
    {
      iceServers: [
        { urls: "stun:stun.l.google.com:19302" },
        {
          urls: [
            "turn:turn.example.com:3478?transport=udp",
            "turns:turn.example.com:5349",
          ],
          username: "classroom",
          credential: "secret",
        },
      ],
    }
  );
});

test("buildIceServers honors a custom STUN URL", () => {
  assert.deepEqual(buildIceServers({ VITE_STUN_URL: "stun:stun.example.com:3478" }), {
    iceServers: [{ urls: "stun:stun.example.com:3478" }],
  });
});

test("computeRmsLevel computes normalized audio levels from byte time-domain data", () => {
  assert.equal(computeRmsLevel(null), 0);
  assert.equal(computeRmsLevel(new Uint8Array([])), 0);

  // Digital silence: all 128 (DC offset midpoint) -> RMS is 0
  const silence = new Uint8Array(256).fill(128);
  assert.equal(computeRmsLevel(silence), 0);

  // Quiet speech: values oscillating slightly around 128 (e.g. 124 to 132)
  const quiet = new Uint8Array(256);
  for (let i = 0; i < 256; i++) {
    quiet[i] = i % 2 === 0 ? 124 : 132;
  }
  const quietLevel = computeRmsLevel(quiet);
  assert.ok(quietLevel > 0 && quietLevel < 0.2, `Expected quiet level ~0.12, got ${quietLevel}`);

  // Full-scale loud square wave (0 and 255 alternating) -> clamped to 1.0
  const loud = new Uint8Array(256);
  for (let i = 0; i < 256; i++) {
    loud[i] = i % 2 === 0 ? 0 : 255;
  }
  assert.equal(computeRmsLevel(loud), 1.0);
});

test("mapMediaErrorToMessage provides actionable diagnostics for common browser/OS issues", () => {
  assert.ok(mapMediaErrorToMessage(new DOMException("Permission denied", "NotAllowedError")).includes("denied"));
  assert.ok(mapMediaErrorToMessage(new DOMException("No device", "NotFoundError")).includes("detected"));
  assert.ok(mapMediaErrorToMessage(new DOMException("Busy", "NotReadableError")).includes("in use by another application"));
  assert.ok(mapMediaErrorToMessage(new DOMException("Bad settings", "OverconstrainedError")).includes("settings"));
  assert.ok(mapMediaErrorToMessage(new Error("Generic mic failure")).includes("Generic mic failure"));
  assert.equal(mapMediaErrorToMessage(null), "Unknown media error.");
});

test("hasAudioSender checks for active audio sender on peer connection", () => {
  assert.equal(hasAudioSender(null), false);
  assert.equal(hasAudioSender({}), false);

  const pcNoSenders = { getSenders: () => [] };
  assert.equal(hasAudioSender(pcNoSenders), false);

  const pcVideoOnly = {
    getSenders: () => [{ track: { kind: "video", readyState: "live" } }],
  };
  assert.equal(hasAudioSender(pcVideoOnly), false);

  const pcAudioEnded = {
    getSenders: () => [{ track: { kind: "audio", readyState: "ended" } }],
  };
  assert.equal(hasAudioSender(pcAudioEnded), false);

  const pcAudioLive = {
    getSenders: () => [
      { track: { kind: "video", readyState: "live" } },
      { track: { kind: "audio", readyState: "live" } },
    ],
  };
  assert.equal(hasAudioSender(pcAudioLive), true);
});

test("mergeRemoteStreams safely appends tracks without duplicate IDs", () => {
  assert.equal(mergeRemoteStreams(null, null), false);

  const audioTracks = [];
  const videoTracks = [];
  const mockStream = {
    getAudioTracks: () => audioTracks,
    getVideoTracks: () => videoTracks,
    addTrack: (track) => {
      if (track.kind === "audio") audioTracks.push(track);
      else videoTracks.push(track);
    },
  };

  const t1 = { id: "a1", kind: "audio" };
  assert.equal(mergeRemoteStreams(mockStream, t1), true);
  assert.equal(audioTracks.length, 1);

  // Attempting to re-add same track ID returns false
  assert.equal(mergeRemoteStreams(mockStream, t1), false);
  assert.equal(audioTracks.length, 1);

  const v1 = { id: "v1", kind: "video" };
  assert.equal(mergeRemoteStreams(mockStream, v1), true);
  assert.equal(videoTracks.length, 1);
});

test("buildMediaConstraints creates proper audio processing and device constraints", () => {
  const full = buildMediaConstraints({ audioDeviceId: "mic-123", videoDeviceId: "cam-456" });
  assert.equal(full.audio.echoCancellation, true);
  assert.equal(full.audio.noiseSuppression, true);
  assert.equal(full.audio.autoGainControl, true);
  assert.deepEqual(full.audio.deviceId, { exact: "mic-123" });
  assert.deepEqual(full.video.deviceId, { exact: "cam-456" });

  const audioOnly = buildMediaConstraints({ audioOnly: true });
  assert.equal(audioOnly.video, false);
  assert.equal(audioOnly.audio.echoCancellation, true);

  const videoOnly = buildMediaConstraints({ videoOnly: true });
  assert.equal(videoOnly.audio, false);
  assert.deepEqual(videoOnly.video.width, { ideal: 640 });
});

test("acquireMediaStream handles multi-stage fallbacks seamlessly", async () => {
  // Test unsupported environment
  const unsupp = await acquireMediaStream({ mediaDevices: null });
  assert.equal(unsupp.stage, "unsupported");
  assert.equal(unsupp.stream, null);

  // Test full success
  const mockAudioTrack = { id: "a1", kind: "audio" };
  const mockVideoTrack = { id: "v1", kind: "video" };
  const mockStream = {
    getAudioTracks: () => [mockAudioTrack],
    getVideoTracks: () => [mockVideoTrack],
  };

  const successMediaDevices = {
    getUserMedia: async () => mockStream,
  };
  const resSuccess = await acquireMediaStream({ mediaDevices: successMediaDevices });
  assert.equal(resSuccess.stage, "full");
  assert.equal(resSuccess.audioTrack, mockAudioTrack);
  assert.equal(resSuccess.videoTrack, mockVideoTrack);

  // Test camera failure falling back to audio-only
  const fallbackMediaDevices = {
    getUserMedia: async (constraints) => {
      if (constraints.video) {
        const err = new Error("Device not found");
        err.name = "NotFoundError";
        throw err;
      }
      return {
        getAudioTracks: () => [mockAudioTrack],
        getVideoTracks: () => [],
      };
    },
  };
  const resFallback = await acquireMediaStream({ mediaDevices: fallbackMediaDevices });
  assert.equal(resFallback.stage, "audio-only");
  assert.equal(resFallback.audioTrack, mockAudioTrack);
  assert.equal(resFallback.videoTrack, null);
  assert.ok(resFallback.warning.includes("No camera detected"));

  // Test audio contention (NotReadableError) falling back to video-only
  const contentionMediaDevices = {
    getUserMedia: async (constraints) => {
      if (constraints.audio && constraints.video) {
        const err = new Error("Could not start audio source");
        err.name = "NotReadableError";
        throw err;
      }
      if (constraints.audio) {
        const err = new Error("Microphone in use");
        err.name = "NotReadableError";
        throw err;
      }
      return {
        getAudioTracks: () => [],
        getVideoTracks: () => [mockVideoTrack],
      };
    },
  };
  const resContention = await acquireMediaStream({ mediaDevices: contentionMediaDevices });
  assert.equal(resContention.stage, "video-only");
  assert.equal(resContention.videoTrack, mockVideoTrack);
  assert.equal(resContention.audioTrack, null);
  assert.ok(resContention.warning.includes("ChatGPT"));
});
test("audio MIME prefers Opus WebM, then MP4 for Safari", () => {
  const fakeMediaRecorder = (supported) => ({
    isTypeSupported(type) {
      return supported.includes(type);
    },
  });
  assert.equal(PREFERRED_AUDIO_RECORDING_MIME_TYPES[0], "audio/webm;codecs=opus");
  assert.ok(PREFERRED_AUDIO_RECORDING_MIME_TYPES.includes("audio/mp4"));

  const chrome = fakeMediaRecorder(["audio/webm;codecs=opus", "audio/mp4"]);
  assert.equal(selectSupportedAudioRecordingMimeType(chrome), "audio/webm;codecs=opus");

  const safari = fakeMediaRecorder(["audio/mp4"]);
  assert.equal(selectSupportedAudioRecordingMimeType(safari), "audio/mp4");

  const unsupported = fakeMediaRecorder([]);
  assert.equal(selectSupportedAudioRecordingMimeType(unsupported), "");
});

test("frame signatures detect identical and changed downscaled frames", () => {
  const first = new Uint8ClampedArray(64 * 4).fill(100);
  const second = new Uint8ClampedArray(64 * 4).fill(100);
  const changed = new Uint8ClampedArray(64 * 4).fill(240);

  const firstSignature = computeFrameSignature(first, 24);
  const secondSignature = computeFrameSignature(second, 24);
  const changedSignature = computeFrameSignature(changed, 24);

  assert.ok(firstSignature.length > 0);
  assert.equal(framesAreNearlyIdentical(firstSignature, secondSignature), true);
  assert.equal(framesAreNearlyIdentical(firstSignature, changedSignature), false);
});

test("frame diff threshold is configurable and rejects mismatched sizes", () => {
  assert.equal(framesAreNearlyIdentical([100, 100], [105, 105], 4), false);
  assert.equal(framesAreNearlyIdentical([100, 100], [105, 105], 5), true);
  assert.equal(framesAreNearlyIdentical([100], [100, 100]), false);
  assert.equal(framesAreNearlyIdentical(null, [100]), false);
});
