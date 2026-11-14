import test from "node:test";
import assert from "node:assert/strict";

import {
  buildIceServers,
  classifyRemoteTrack,
  selectSupportedRecordingMimeType,
  selectSupportedAudioRecordingMimeType,
  computeFrameSignature,
  framesAreNearlyIdentical,
  computeAspectFitRect,
  formatRecordingDuration,
  resolveSessionNotesPdfFilename,
  isScreenShareSupported,
  clampZoom,
  stepZoom,
} from "./liveClassroomUtils.mjs";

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
