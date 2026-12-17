// Rodar com: node --test tests/js
import test from "node:test";
import assert from "node:assert/strict";
import { findCueIndex } from "../../legendas/web/static/cues.js";

const cues = [{ start: 1, end: 3 }, { start: 4, end: 6 }, { start: 6, end: 8 }];

test("inside a cue", () => assert.equal(findCueIndex(cues, 2), 0));
test("boundaries: start inclusive, end exclusive", () => {
  assert.equal(findCueIndex(cues, 4), 1);
  assert.equal(findCueIndex(cues, 3), -1);
  assert.equal(findCueIndex(cues, 6), 2);
});
test("before first and after last", () => {
  assert.equal(findCueIndex(cues, 0.5), -1);
  assert.equal(findCueIndex(cues, 9), -1);
});
test("empty list", () => assert.equal(findCueIndex([], 1), -1));
test("a long list is searched correctly", () => {
  const many = Array.from({ length: 5000 }, (_, i) => ({ start: i * 2, end: i * 2 + 1.5 }));
  assert.equal(findCueIndex(many, 4000.5), 2000);
  assert.equal(findCueIndex(many, 4001.7), -1);
});
