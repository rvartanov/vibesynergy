import test from "node:test";
import assert from "node:assert/strict";
import { thresholdChatRequest, thresholdTalkButtonHtml } from "../src/vibesynergy/portal/static/js/threshold_chat.js";

test("the button opens the threshold function without answers", () => {
  assert.match(thresholdTalkButtonHtml({ coach_chat: true }), /type="button" data-threshold-talk/);
  assert.deepEqual(thresholdChatRequest().form, { function: "threshold", answers: {} });
});

test("no button in a share link or without a working coach", () => {
  assert.equal(thresholdTalkButtonHtml({ coach_chat: true, share: {} }), "");
  assert.equal(thresholdTalkButtonHtml({ coach_chat: false }), "");
  assert.equal(thresholdTalkButtonHtml(null), "");
});
