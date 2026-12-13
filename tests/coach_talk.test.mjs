import test from "node:test";
import assert from "node:assert/strict";
import { coachTalkHtml } from "../src/vibesynergy/portal/static/js/coach_talk.js";

test("with a working AI coach: the plain button with the page's own attribute", () => {
  const html = coachTalkHtml({ coach_chat: true }, "Talk", "data-x-talk");
  assert.match(html, /^<button class="linkish" type="button" data-x-talk>Talk<\/button>$/);
});

test("without one: greyed button, the reason and the link, no way in", () => {
  const html = coachTalkHtml({ coach_chat: false }, "Talk", "data-x-talk");
  assert.match(html, /data-coach-talk-off/);
  assert.match(html, /aria-disabled="true" aria-describedby="coach-talk-off-\d+"/);
  assert.match(html, /<a href="#\/coach\/settings">/);
  assert.doesNotMatch(html, /data-x-talk/);
});

test("each greyed button points at its own reason", () => {
  const ids = [1, 2].map(() => coachTalkHtml({}, "Talk", "x").match(/aria-describedby="([^"]+)"/)[1]);
  assert.notEqual(ids[0], ids[1]);
});

test("nothing in a share link or without page data; the label is escaped", () => {
  assert.equal(coachTalkHtml({ coach_chat: true, share: {} }, "Talk", "x"), "");
  assert.equal(coachTalkHtml(null, "Talk", "x"), "");
  assert.match(coachTalkHtml({ coach_chat: true }, "<b>", "x"), /&lt;b&gt;/);
});
