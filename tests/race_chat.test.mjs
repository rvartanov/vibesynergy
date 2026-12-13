import test from "node:test";
import assert from "node:assert/strict";
import { raceChatRequest, raceTalkButtonHtml } from "../src/vibesynergy/portal/static/js/race_chat.js";

const meta = { today: "2030-03-06", coach_chat: true };
const race = { id: "race:example", date: "2030-04-07", kind: "race" };

test("a coming race gets a button that opens the race function with its id", () => {
  assert.match(raceTalkButtonHtml(race, meta), /type="button" data-race-talk>/);
  assert.deepEqual(raceChatRequest(race).form, { function: "race", answers: { race_id: race.id } });
});

test("greyed with its reason and the setting link without a working coach", () => {
  const html = raceTalkButtonHtml(race, { ...meta, coach_chat: false });
  assert.match(html, /data-coach-talk-off[\s\S]*href="#\/coach\/settings"/);
  assert.doesNotMatch(html, /data-race-talk/);
});

test("nothing in a share link, for a past, repeating, linked or unsaved item", () => {
  assert.equal(raceTalkButtonHtml(race, { ...meta, share: {} }), "");
  assert.equal(raceTalkButtonHtml({ ...race, date: "2030-03-01" }, meta), "");
  assert.equal(raceTalkButtonHtml({ ...race, repeat: { freq: "weekly" } }, meta), "");
  assert.equal(raceTalkButtonHtml({ ...race, series_id: "s" }, meta), "");
  assert.equal(raceTalkButtonHtml({ ...race, runsynergy: { role: "x" } }, meta), "");
  assert.equal(raceTalkButtonHtml({ ...race, id: "" }, meta), "");
  assert.equal(raceTalkButtonHtml(race, null), "");
});
