// Plan home (#247, phase 3; #424 phase b): a race card says what it is in one line,
// and a workout of the plan opens the item sheet (#424 phase d2).
import assert from "node:assert/strict";
import test from "node:test";

globalThis.window ??= { addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) };
const { raceLine, KIND_LABELS, ITEM_KINDS } = await import("../src/vibesynergy/portal/static/js/calendar_item.js");
const { planItemId, dayItems, carriersOn } = await import("../src/vibesynergy/portal/static/js/week_view.js");
const { planOriginText } = await import("../src/vibesynergy/portal/static/js/plan_item.js");

test("a race card sums up date, place or distance and goal time (#424 phase b)", () => {
  const line = raceLine({ kind: "race", date: "2027-04-11", distance_m: 10000, goal_time: "0:45:00" });
  assert.match(line, /11/);
  assert.match(line, /10 km/);
  assert.match(line, /0:45:00$/);
  assert.equal(line.split(" · ").length, 3);
});

test("a race without a goal time says so", () => {
  assert.match(raceLine({ kind: "race", date: "2027-04-11" }), /no goal time$/);
});

test("the stored kind other is called a Note and is the last kind to pick", () => {
  assert.equal(KIND_LABELS.other, "Note");
  assert.equal(ITEM_KINDS.at(-1), "other");
  assert.ok(!ITEM_KINDS.includes("race"));
});

test("a planned session opens as a plan item, or as the item that carries it (#424 phase d2)", () => {
  const data = { editable: true };
  assert.equal(planItemId({ session_id: "s1", status: "upcoming" }, data), "plan:s1");
  assert.equal(planItemId({ session_id: "s1", status: "done" }, data), "");
  assert.equal(planItemId({ session_id: "s1", status: "upcoming" }, { editable: false }), "");
  const carriers = carriersOn([{ id: "ev-1", workout_id: "s1" }, { id: "ev-2" }]);
  assert.equal(planItemId({ session_id: "s1", status: "upcoming" }, data, carriers), "ev-1");
});

test("a session an item of the day carries shows once, as that item", () => {
  const day = { date: "2026-12-10", planned: [{ session_id: "s1", title: "Ride", sport: "cycling", status: "upcoming", planned_s: 3600 }, { session_id: "s2", title: "Run", sport: "running", status: "upcoming", planned_s: 1800 }], done: [] };
  const data = { editable: true, races: [], events: [{ id: "ev-1", date: "2026-12-10", title: "Group ride", kind: "group_training", workout_id: "s1" }] };
  const items = dayItems(day, data, { today: "2026-12-10" });
  assert.deepEqual(items.map((i) => i.id), ["ev-1", "plan:s2"]);
  assert.equal(items[0].seconds, 3600);
  assert.equal(items[1].origin, "plan");
});

test("a plan item says where it comes from, with its week", () => {
  assert.equal(planOriginText({ plan_week: 50 }), "From your plan, week 50");
  assert.equal(planOriginText({ plan_week: null }), "From your plan");
});
