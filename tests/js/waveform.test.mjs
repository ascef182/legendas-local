import test from "node:test";
import assert from "node:assert/strict";
import { peakColumns, timeAtX, zoomWindow } from "../../legendas/web/static/waveform.js";

test("peakColumns takes the max of each column", () => assert.deepEqual(peakColumns([0.1, 0.9, 0.2, 0.4], 1, 0, 4, 2), [0.9, 0.4]));
test("peakColumns of silence is zeros", () => assert.deepEqual(peakColumns([0, 0, 0, 0], 1, 0, 4, 4), [0, 0, 0, 0]));
test("peakColumns outside the audio is zero", () => assert.deepEqual(peakColumns([0.5, 0.5], 1, 10, 14, 2), [0, 0]));
test("peakColumns never loses a loud peak when zoomed out", () => {
  const peaks = new Array(1000).fill(0.1);
  peaks[437] = 1;
  assert.equal(Math.max(...peakColumns(peaks, 0.1, 0, 100, 7)), 1);
});
test("timeAtX maps pixels to seconds", () => {
  assert.equal(timeAtX(0, 100, 60, 160), 60);
  assert.equal(timeAtX(50, 100, 60, 160), 110);
});
test("zoomWindow keeps the span and stays inside the film", () => {
  assert.deepEqual(zoomWindow(1000, 180, 5661), { start: 910, end: 1090 });
  assert.deepEqual(zoomWindow(10, 180, 5661), { start: 0, end: 180 });
  assert.deepEqual(zoomWindow(5650, 180, 5661), { start: 5481, end: 5661 });
});
test("zoomWindow of a film shorter than the span is the whole film", () => assert.deepEqual(zoomWindow(30, 180, 60), { start: 0, end: 60 }));
