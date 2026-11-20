import test from "node:test";
import assert from "node:assert/strict";
import {
  computeAspectFitRect,
  computePipRect,
  estimateRecordingBitrate,
  selectSupportedRecordingMimeType,
  selectSupportedAudioRecordingMimeType,
} from "../liveClassroomUtils.mjs";

test("computeAspectFitRect preserves aspect ratio and centers correctly", () => {
  // 16:9 source in 16:9 canvas
  const exact = computeAspectFitRect(1920, 1080, 0, 0, 1280, 720);
  assert.equal(exact.x, 0);
  assert.equal(exact.y, 0);
  assert.equal(exact.width, 1280);
  assert.equal(exact.height, 720);

  // 4:3 source in 16:9 canvas (pillarbox / bars on left and right)
  const pillarbox = computeAspectFitRect(800, 600, 0, 0, 1280, 720);
  assert.equal(pillarbox.height, 720);
  assert.equal(pillarbox.width, 960);
  assert.equal(pillarbox.x, 160); // (1280 - 960) / 2
  assert.equal(pillarbox.y, 0);

  // Ultra-wide 21:9 source in 16:9 canvas (letterbox / bars on top and bottom)
  const letterbox = computeAspectFitRect(2560, 1080, 0, 0, 1280, 720);
  assert.equal(letterbox.width, 1280);
  assert.ok(Math.abs(letterbox.height - 540) <= 1);
  assert.equal(letterbox.x, 0);
  assert.ok(Math.abs(letterbox.y - 90) <= 1);

  // Degenerate / zero dimensions
  const invalid = computeAspectFitRect(0, 0, 0, 0, 1280, 720);
  assert.equal(invalid.width, 1280);
  assert.equal(invalid.height, 720);
});

test("computePipRect places picture-in-picture in corner with margin and clamps bounds", () => {
  // Default bottom-right in 1280x720 canvas
  const br = computePipRect(1280, 720, 280, 158, 20, "bottom-right");
  assert.equal(br.x, 980); // 1280 - 280 - 20
  assert.equal(br.y, 542); // 720 - 158 - 20
  assert.equal(br.width, 280);
  assert.equal(br.height, 158);

  // Bottom-left
  const bl = computePipRect(1280, 720, 280, 158, 20, "bottom-left");
  assert.equal(bl.x, 20);
  assert.equal(bl.y, 542);
  assert.equal(bl.width, 280);
  assert.equal(bl.height, 158);

  // Top-right
  const tr = computePipRect(1280, 720, 280, 158, 20, "top-right");
  assert.equal(tr.x, 980);
  assert.equal(tr.y, 20);

  // Top-left
  const tl = computePipRect(1280, 720, 280, 158, 20, "top-left");
  assert.equal(tl.x, 20);
  assert.equal(tl.y, 20);

  // Oversized pip dimensions clamp to canvas
  const clamped = computePipRect(300, 200, 400, 300, 10, "bottom-right");
  assert.ok(clamped.width <= 280);
  assert.ok(clamped.height <= 180);
  assert.ok(clamped.x >= 0);
  assert.ok(clamped.y >= 0);
});

test("estimateRecordingBitrate computes accurate rate in bytes/sec and MB/min", () => {
  const est = estimateRecordingBitrate(800000, 64000);
  assert.equal(est.totalBps, 864000);
  assert.equal(est.bytesPerSecond, 108000);
  // 108000 * 60 / (1024 * 1024) = 6.17989 -> 6.18 MB/min
  assert.equal(est.mbPerMinute, 6.18);
});

test("selectSupportedRecordingMimeType follows codec precedence order", () => {
  // Mock MediaRecorder supporting VP9
  const mockVp9 = {
    isTypeSupported: (type) => type.includes("vp9"),
  };
  assert.equal(selectSupportedRecordingMimeType(mockVp9), "video/webm;codecs=vp9,opus");

  // Mock MediaRecorder supporting only VP8
  const mockVp8 = {
    isTypeSupported: (type) => type.includes("vp8"),
  };
  assert.equal(selectSupportedRecordingMimeType(mockVp8), "video/webm;codecs=vp8,opus");

  // Mock MediaRecorder supporting only MP4 (Safari)
  const mockSafari = {
    isTypeSupported: (type) => type === "video/mp4",
  };
  assert.equal(selectSupportedRecordingMimeType(mockSafari), "video/mp4");

  // Unsupported MediaRecorder
  assert.equal(selectSupportedRecordingMimeType(null), "");
  assert.equal(selectSupportedRecordingMimeType({ isTypeSupported: () => false }), "");
});

test("selectSupportedAudioRecordingMimeType prefers opus then mp4", () => {
  const mockOpus = {
    isTypeSupported: (type) => type.startsWith("audio/webm"),
  };
  assert.equal(selectSupportedAudioRecordingMimeType(mockOpus), "audio/webm;codecs=opus");

  const mockSafariAudio = {
    isTypeSupported: (type) => type === "audio/mp4",
  };
  assert.equal(selectSupportedAudioRecordingMimeType(mockSafariAudio), "audio/mp4");
});
