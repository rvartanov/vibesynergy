import test from "node:test";
import assert from "node:assert/strict";
import { thresholdChatRequest, thresholdTalkButtonHtml } from "../src/vibesynergy/portal/static/js/threshold_chat.js";

test("the button opens the threshold function without answers", () => {
  assert.match(thresholdTalkButtonHtml({ coach_chat: true }), /type="button" data-threshold-talk/);
  assert.deepEqual(thresholdChatRequest().form, { function: "threshold", answers: {} });
});

test("no button in a share link; greyed with a way to set up the coach without one", () => {
  assert.equal(thresholdTalkButtonHtml({ coach_chat: true, share: {} }), "");
  assert.match(thresholdTalkButtonHtml({ coach_chat: false }), /aria-disabled="true"/); // greyed, not hidden
  assert.doesNotMatch(thresholdTalkButtonHtml({ coach_chat: false }), /data-threshold-talk/);
  assert.equal(thresholdTalkButtonHtml(null), "");
});
