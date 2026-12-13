import test from "node:test";
import assert from "node:assert/strict";
import { activityChatRequest, activityTalkButtonHtml } from "../src/vibesynergy/portal/static/js/activity_chat.js";

const meta = { today: "2030-03-04", coach_chat: true };
const activity = { group_id: "garmin:example", local_date: "2030-03-03", subject_id: 1 };

test("a completed workout opens feedback with its canonical id", () => {
  assert.match(activityTalkButtonHtml(activity, meta), /type="button" data-activity-talk/);
  assert.deepEqual(activityChatRequest(activity).form, { function: "activity", answers: { activity_id: activity.group_id } });
});

test("only own completed workouts in the private portal with chat set up have a button", () => {
  for (const change of [{ subject_id: 2 }, { kind: "coaching" }, { group_id: "" }, { local_date: "2030-03-05" }]) {
    assert.equal(activityTalkButtonHtml({ ...activity, ...change }, meta), "");
  }
  assert.equal(activityTalkButtonHtml(activity, { ...meta, share: {} }), "");
  // Without a working coach the button stays, greyed, with the way to set it up.
  const off = activityTalkButtonHtml(activity, { ...meta, coach_chat: false });
  assert.match(off, /aria-disabled="true"/);
  assert.doesNotMatch(off, /data-activity-talk/);
});
