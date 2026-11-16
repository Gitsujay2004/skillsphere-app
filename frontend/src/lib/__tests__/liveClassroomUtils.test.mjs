import test from "node:test";
import assert from "node:assert/strict";

import {
  PREFERRED_AUDIO_RECORDING_MIME_TYPES,
  computeFrameSignature,
  framesAreNearlyIdentical,
  selectSupportedAudioRecordingMimeType,
} from "../liveClassroomUtils.mjs";

function fakeMediaRecorder(supported) {
  return {
    isTypeSupported(type) {
      return supported.includes(type);
    },
  };
}

test("audio MIME prefers Opus WebM, then MP4 for Safari", () => {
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
