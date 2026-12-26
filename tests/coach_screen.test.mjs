import assert from "node:assert/strict";
import test from "node:test";

import { ahead, facts, statusLine, suggestions } from "../src/vibesynergy/portal/static/js/coach_screen.js";

const today = "2030-03-06"; // a Wednesday
const run = (status = "planned") => ({ kind: "workout", title: "Easy run", sport: "running", status });
const days = (items) => [{ date: today, items }, { date: "2030-03-07", items: [{ kind: "workout", title: "Swim" }] }];
const ids = (more) => suggestions({ days: days([run()]), today, hour: 8, ...more }).map((x) => x.id);

test("the overview works with nothing measured and with a load alone", () => {
  assert.deepEqual(facts({}).map((x) => x.value), ["–", "–", "–"]);
  assert.equal(facts({ load: { ctl: 44, ctl_7d_ago: 41 } })[1].value, "Rising");
  assert.equal(facts({ load: { ctl: 41.5, ctl_7d_ago: 41 } })[1].value, "Steady");
  assert.equal(facts({ load: { error: "unavailable" }, recovery: { error: "unavailable" } })[1].value, "–");
  assert.equal(facts({ recovery: { "hr.resting": { value: 60, baseline_mean: 50, baseline_std: 2 } } })[0].value, "Pay attention");
});

test("the status is the first sentence of the advice", () => {
  assert.equal(statusLine({ advice: { advice: "Train as planned. Drink enough." } }), "Train as planned.");
  assert.equal(statusLine({ advice: { error: "unavailable" } }), "Today");
});

test("today and the next day with something on it", () => {
  assert.deepEqual(ahead(days([run("done")]), today).map((x) => [x.label, x.value]), [["Today", "Easy run: done"], ["Tomorrow", "Swim"]]);
  assert.deepEqual(ahead([{ date: today, items: [] }], today).map((x) => x.value), ["Nothing planned", "Nothing planned"]);
});

test("the buttons follow the moment", () => {
  assert.deepEqual(ids().slice(0, 3), ["checkin", "session", "week"]);
  assert.deepEqual(ids({ checkin: true }).slice(0, 2), ["session", "week"]);
  const done = { completed: { activities: [{ id: 7, name: "Easy run" }] } };
  assert.equal(ids({ d: done, days: days([run("done")]), checkin: true, hour: 13 })[0], "done-7");
  assert.equal(ids({ d: { advice: { level: "red" } }, checkin: true })[0], "easier");
  assert.equal(ids({ days: days([]), checkin: true, hour: 19 })[0], "tomorrow");
  assert.ok(!ids({ asked: ["week"] }).includes("week"));
  assert.ok(ids({ d: { plan: { next_event: { date: "2030-03-16", title: "Race" } } } }).includes("race"));
  assert.ok(!ids({ d: { plan: { next_event: { date: "2030-05-16", title: "Race" } } } }).includes("race"));
});

test("a first step that is open has its button, before the usual questions", () => {
  assert.ok(ids({ steps: true }).indexOf("setup") < ids({ steps: true }).indexOf("week"));
  assert.ok(ids({ steps: true }).includes("setup"));
  assert.ok(!ids({}).includes("setup"));
});
