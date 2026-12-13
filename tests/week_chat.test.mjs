import test from "node:test";
import assert from "node:assert/strict";
import { weekChatRequest, weekChoice, weekTalkButtonHtml } from "../src/vibesynergy/portal/static/js/week_chat.js";

const meta = { coach_chat: true };
const today = "2030-03-06"; // a Wednesday

test("only this week and last week can be reviewed", () => {
  assert.equal(weekChoice("2030-03-04", today), "this");
  assert.equal(weekChoice("2030-02-25", today), "last");
  assert.equal(weekChoice("2030-02-18", today), "");
  assert.equal(weekChoice("2030-03-11", today), "");
});

test("the button opens the week function with the shown week", () => {
  assert.match(weekTalkButtonHtml("2030-02-25", today, meta), /type="button" data-week-talk="last"/);
  assert.deepEqual(weekChatRequest("last").form, { function: "week", answers: { week: "last" } });
});

test("no button in a share link or for another week; greyed without a working coach", () => {
  assert.equal(weekTalkButtonHtml("2030-03-04", today, { ...meta, share: {} }), "");
  assert.match(weekTalkButtonHtml("2030-03-04", today, { coach_chat: false }), /data-coach-talk-off[\s\S]*href="#\/coach\/settings"/);
  assert.doesNotMatch(weekTalkButtonHtml("2030-03-04", today, { coach_chat: false }), /data-week-talk/);
  assert.equal(weekTalkButtonHtml("2030-01-07", today, meta), "");
});
