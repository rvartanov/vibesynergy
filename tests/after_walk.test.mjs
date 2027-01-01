// What a walk through a plan with a club training found: a training that was missed, skipped
// or moved says so, a notice stays with its own page, and words are said once.
import assert from "node:assert/strict";
import test from "node:test";

const store = new Map();
globalThis.localStorage ??= { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) };
globalThis.location ??= { hash: "#/schedule?view=week" };
const JS = "../src/vibesynergy/portal/static/js";
const { dayViewHtml } = await import(`${JS}/day_view.js`);
const { dayItems, planWeekWords, weekViewHtml } = await import(`${JS}/week_view.js`);
const { filled, goalFor, mountNotice, outcomeLine, setNotice } = await import(`${JS}/calendar_item.js`);
const { changeText } = await import(`${JS}/plan_preview.js`);
const { ahead } = await import(`${JS}/coach_screen.js`);

const TUESDAY = "2030-03-05";
const club = (more) => ({ date: TUESDAY, title: "Club training", id: "ev1", kind: "group_training", origin: "own", ...more });
const session = (status) => ({ session_id: "s1", title: "Club", sport: "running", status, planned_s: 4500 });
function week(event, planned = []) {
  const days = ["2030-03-04", TUESDAY, "2030-03-06", "2030-03-07", "2030-03-08", "2030-03-09", "2030-03-10"];
  return {
    today: "2030-03-07", editable: true, weeks: [], week_planned: {}, races: [], events: [event],
    days: days.map((date) => ({ date, planned: date === TUESDAY ? planned : [], done: [], skipped: [] })),
  };
}
const statuses = (data, today = data.today) => dayItems(data.days[1], data, { today }).map((i) => i.status);

test("a missed club training is missed, without a tick", () => {
  const data = week(club({ workout_id: "s1" }), [session("missed")]);
  assert.deepEqual(statuses(data), ["missed"]);
  const html = weekViewHtml({ start: "2030-03-04", data, timezone: "UTC" }, { today: data.today, canEdit: true, list: true });
  const days = html.slice(html.indexOf('data-day="2030-03-04"'), html.indexOf('data-day="2030-03-10"'));
  assert.match(days, /data-icon="missed"/);
  assert.match(days, /role="img" aria-label="Missed" title="Missed"/);
  assert.doesNotMatch(days, />[^<]*Missed[^<]*</); // the icon says it, no text beside it
  assert.doesNotMatch(days, /data-icon="done"/);
});

test("a club training that is skipped or moved is not planned any more", () => {
  const skipped = week(club({ away: { state: "skipped" } }));
  assert.deepEqual(statuses(skipped, "2030-03-04"), ["skipped"]);
  assert.deepEqual(statuses(week(club({ away: { state: "moved", date: "2030-03-06" } })), "2030-03-04"), ["moved"]);
  const head = (data) => dayViewHtml({ date: TUESDAY, data, timezone: "UTC" }, { today: TUESDAY, canEdit: true }).match(/dv-sentence">([^<]*)</)[1];
  assert.equal(head(skipped), "Skipped: Club training.");
  assert.equal(head(week(club({ away: { state: "moved", date: "2030-03-06" } }))), "The workout of Club training is on another day.");
  assert.equal(head(week(club())), "Planned: Club training.");
});

test("Today says where the workout of a club training went", () => {
  const items = [{ kind: "event", title: "Club training", training_on: "2030-03-06" }];
  assert.match(ahead([{ date: TUESDAY, items }], TUESDAY)[0].value, /^Club training \(workout moved to /);
});

test("a race week is said once, and a new week has nothing before it", () => {
  assert.equal(planWeekWords({ phase: "race", kind: "race" }).meta, "Race week");
  assert.equal(planWeekWords({ phase: "base", kind: "load" }).meta, "Base · Load week");
  const now = { phase: "race", kind: "race", hours: null };
  assert.equal(changeText({ before: null, after: now }), "Race week");
  assert.equal(changeText({ before: now, after: null }), "Race week → none");
});

test("an estimate that was learned says where it comes from", () => {
  const outcome = { state: "estimate", level: "hard" };
  assert.equal(outcomeLine({ outcome, load_source: "kind" }), "Estimate: load level: hard.");
  assert.match(outcomeLine({ outcome, load_source: "series", learned_from: 4 }), /from what you did here before \(4 times\); the steps of the workout are a guide\.$/);
  assert.match(outcomeLine({ outcome: { ...outcome, state: "not_recorded" }, load_source: "series", learned_from: 4 }), /^Not recorded.*before \(4 times\)/);
});

test("a goal time goes with the distance it was set for", () => {
  const race = { date: "2030-06-02", distance_m: 42195, goal_time: "3:45:00" };
  assert.equal(filled(race, { distance_m: 10000 }).goal_time, null);
  assert.equal(filled(race, { date: "2030-07-07" }).goal_time, "3:45:00");
  assert.equal(filled(race, { distance_m: 10000, goal_time: "0:50:00" }).goal_time, "0:50:00");
  assert.equal(goalFor(race, 10000, "3:45:00"), "");
  assert.equal(goalFor(race, 10000, "0:50:00"), "0:50:00");
  assert.equal(goalFor(race, 42195, ""), "3:45:00");
});

test("a notice is shown on the page it was made on, and nowhere else", () => {
  const line = () => ({ innerHTML: "", dataset: {}, addEventListener() {} });
  const show = () => { const el = line(); mountNotice(el, { reload() {} }); return el.innerHTML; };
  location.hash = "#/schedule?view=day";
  setNotice("Saved");
  location.hash = "#/schedule?view=week";
  assert.equal(show(), "Saved");
  setNotice("Saved");
  location.hash = "#/planning";
  assert.equal(show(), "");
  location.hash = "#/schedule";
  assert.equal(show(), "");
});
