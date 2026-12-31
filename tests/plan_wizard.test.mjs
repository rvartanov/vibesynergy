import assert from "node:assert/strict";
import { test } from "node:test";
import { answer, confirm, difference, fromNothing, leftSteps, openSteps, outcome, sourceText, stepHtml, STEPS, summaryHtml, typedMinutes } from "../src/vibesynergy/portal/static/js/plan_wizard.js";

// Made-up answers, in the shape of GET plan/start-answers.
const NONE = { value: null, from: "unknown" };
const known = (value, more = {}) => ({ value, from: "known", basis: "recorded", start: "2027-01-01", end: "2027-01-28", sessions: 8, ...more });
const set = (value) => ({ value, from: "known", basis: "setting" });
const sport = (more = {}) => ({
  longest: NONE, week: NONE, quality: NONE, long_days: NONE,
  thresholds: { lthr: { ...NONE, unit: "bpm" }, threshold_pace: { ...NONE, unit: "s/km" } },
  faster: { never: 0, sometimes: 15, weekly: 20 },
  steps: { longest: [0.1, 5], week: [0.1, 15], quality: [0, 15] },
  ...more,
});
const start = (run = {}, more = {}) => ({ sport: "run", day: "2027-01-06", sports: { run: sport(run) }, training_days: NONE, hours_max: NONE, strength: NONE, limits: NONE, ...more });
const FULL = start(
  { longest: known(80, { on: "2027-01-03" }), week: known(120), quality: { value: 32, from: "estimated", basis: "recordings", often: "sometimes" } },
  { training_days: set([1, 3, 6]), hours_max: set(5) },
);

test("without any data every question is asked, and no answer at all is a careful start", () => {
  const empty = start();
  assert.deepEqual(openSteps(empty), STEPS);
  let given = {};
  for (const key of ["week.run", "longest.run", "faster.run"]) given = answer(empty, given, key, null);
  assert.deepEqual(outcome(empty, given), { starting_point: { day: "2027-01-06", run: { longest: null, week: null, quality: null } } });
});

test("who has every answer is asked nothing; a threshold or strength alone is no reason to ask", () => {
  assert.deepEqual(openSteps(FULL), []);
  assert.deepEqual(openSteps({ ...FULL, hours_max: NONE }), ["threshold", "days", "strength"]);
});

test("what was recorded is left to the server; an estimate that stands goes along as one, as precise as it was seen", () => {
  assert.deepEqual(outcome(FULL, {}), { starting_point: { day: "2027-01-06", run: { quality: 32, estimated: ["quality"] } } });
  assert.deepEqual(outcome(FULL, answer(FULL, {}, "faster.run", "never")).starting_point.run, { quality: 0 });
  assert.deepEqual(outcome(FULL, answer(FULL, {}, "faster.run", "weekly")).starting_point.run, { quality: 20 });
  // Pressing on the same answer changes nothing.
  assert.deepEqual(answer(FULL, {}, "faster.run", "sometimes"), {});
});

test("an estimate the athlete keeps becomes their own answer, with the minutes that were seen", () => {
  const given = confirm(FULL, {}, ["faster.run"]);
  assert.deepEqual(outcome(FULL, given).starting_point.run, { quality: 32 });
  assert.equal(difference(FULL, given, "faster.run"), null);
  // What was recorded or answered is no estimate to confirm.
  assert.deepEqual(confirm(FULL, {}, ["week.run", "days"]), {});
});

test("what is cleared is taken away, what was never there is not sent", () => {
  const all = { ...FULL, strength: set(true) };
  let given = {};
  for (const key of ["days", "hours", "strength"]) given = answer(all, given, key, null);
  const { starting_point: _, ...rest } = outcome(all, given);
  assert.deepEqual(rest, { training_days: null, hours_max: null, strength: null });
  const empty = start();
  for (const key of ["days", "hours", "strength"]) given = answer(empty, given, key, null);
  assert.deepEqual(Object.keys(outcome(empty, given)), ["starting_point"]);
});

test("half an hour more or less a week is a new answer, a minute the screen does not show is not", () => {
  const half = { ...FULL, hours_max: set(7.5) };
  assert.equal(outcome(half, answer(half, {}, "hours", 8)).hours_max, 8);
  assert.deepEqual(answer(half, {}, "hours", 7.5), {});
  const seen = structuredClone(FULL);
  seen.sports.run.week.value = 119.7;
  assert.deepEqual(answer(seen, {}, "week.run", 120), {});
});

test("the number of sessions stands next to the time, and is no reason to ask", () => {
  const some = structuredClone(FULL);
  some.sports.run.sessions = known(3);
  assert.match(summaryHtml(some, {}), /<strong>2 h 00 min, 3 sessions<\/strong> <span class="sub">from your last four weeks/);
  assert.match(summaryHtml(some, { "sessions.run": 1 }), /2 h 00 min<\/strong> .*from your last four weeks.*<strong>1 session<\/strong> <span class="sub">your answer/);
  assert.deepEqual(outcome(some, answer(some, {}, "sessions.run", 5)).starting_point.run, { sessions: 5, quality: 32, estimated: ["quality"] });
  assert.deepEqual(openSteps(FULL), []);
  assert.match(stepHtml(some, {}, "days"), /In a usual week you now do: 3 sessions\./);
});

test("a result for a ride or a swim is only asked where the app can work with it", () => {
  const ride = { ftp: { ...NONE, unit: "W" } };
  const two = start({}, { sports: { ride: sport({ thresholds: ride, result: { minutes: 20 } }), swim: sport({ thresholds: { css: NONE }, result: null }) } });
  const html = stepHtml(two, {}, "threshold", { canWork: true });
  assert.match(html, /data-result="ride"[^]*Ride 20 minutes/);
  assert.ok(!html.includes('data-result="swim"') && !html.includes('data-result="run"'));
});

test("one hour is not said as hours", () => {
  assert.match(summaryHtml({ ...FULL, hours_max: set(1) }, {}), /<strong>1 hour<\/strong>/);
});

test("an earlier answer goes along again with its own day, so it still gets old", () => {
  const before = structuredClone(FULL);
  before.sports.run.week = { value: 200, from: "answered", day: "2027-01-02" };
  assert.equal(outcome(before, {}).starting_point.run.week, 200);
  assert.deepEqual(outcome(before, {}).starting_point.run.days, { week: "2027-01-02" });
  assert.equal(outcome(before, answer(before, {}, "week.run", 90)).starting_point.run.days, undefined);
  assert.equal(outcome(before, {}).starting_point.run.longest, undefined);
});

test("an answer equal to what it started with is no answer of the athlete's own", () => {
  const given = answer(FULL, {}, "week.run", 60);
  assert.deepEqual(given, { "week.run": 60 });
  assert.deepEqual(answer(FULL, given, "week.run", 120), {});
});

test("a big difference with what was recorded is shown, a small one is not", () => {
  assert.equal(difference(FULL, { "week.run": 130 }, "week.run"), null);
  assert.equal(difference(FULL, { "week.run": 240 }, "week.run").value, 120);
  assert.equal(difference(FULL, { "longest.run": null }, "longest.run").value, 80);
  assert.equal(difference(FULL, { "faster.run": "never" }, "faster.run").value, 32);
  assert.match(summaryHtml(FULL, { "week.run": 240 }), /differs a lot from what was recorded: 2 h 00 min \(from your last four weeks\)\. Your answer counts\./);
  assert.ok(!summaryHtml(FULL, {}).includes("differs a lot"));
});

test("a value says where it comes from, and an estimate that it is one", () => {
  assert.equal(sourceText(FULL.sports.run.week, "week.run"), "from your last four weeks");
  assert.match(sourceText(FULL.sports.run.quality, "faster.run"), /^estimated from/);
  assert.match(sourceText({ value: 240, from: "estimated", basis: "race", on: "2027-01-03", distance_m: 10000 }), /^estimated from your race over .* on 03-01-2027$/);
  assert.match(sourceText({ value: 240, from: "estimated", basis: "threshold", on: "2027-01-03" }), /estimate of 03-01-2027, not measured/);
  assert.match(sourceText({ value: 240, from: "known", basis: "threshold", on: "2027-01-03" }), /^set on 03-01-2027$/);
  assert.match(summaryHtml(FULL, { "threshold.run.threshold_pace": 250, estimated: ["threshold.run.threshold_pace"] }), /4:10 \/km<\/strong> <span class="sub">an estimate, not measured/);
});

test("only the settings that were answered are part of the outcome", () => {
  let given = answer(FULL, {}, "days", [0, 2, 5]);
  given = answer(FULL, given, "long.run", [5]);
  given = answer(FULL, given, "strength", false);
  given["threshold.run.lthr"] = 165;
  const { starting_point: _, ...rest } = outcome(FULL, given);
  assert.deepEqual(rest, { training_days: [0, 2, 5], strength: false, long_days: { run: [5] }, thresholds: [{ sport: "run", metric: "lthr", value: 165, method: "manual" }] });
});

test("typed hours and minutes", () => {
  assert.equal(typedMinutes("", " ", 1440), null);
  assert.equal(typedMinutes("1", "30", 1440), 90);
  assert.equal(typedMinutes("", "90", 1440), 90);
  assert.equal(typedMinutes("1,5", "", 1440), 90);
  assert.ok(Number.isNaN(typedMinutes("25", "", 1440)));
  assert.ok(Number.isNaN(typedMinutes("one", "", 1440)));
  assert.ok(Number.isNaN(typedMinutes("-1", "", 1440)));
});

test("each question has a way to say that you don't know, and text of others is escaped", () => {
  for (const step of ["week", "longest", "faster", "strength"]) assert.match(stepHtml(start(), {}, step, { place: 0, count: 6 }), /I don&#39;t know/);
  const limit = start({}, { limits: { value: [{ id: 1, text: "<b>no hills</b>" }], from: "known", basis: "limits" } });
  assert.ok(!stepHtml(limit, {}, "strength").includes("<b>"));
  assert.match(summaryHtml(limit, {}), /&lt;b&gt;no hills/);
});

test("the module needs no account and no archive: nothing it loads asks the server", async () => {
  const { readFile } = await import("node:fs/promises");
  const base = new URL("../src/vibesynergy/portal/static/js/", import.meta.url);
  const seen = new Set();
  const visit = async (name) => {
    if (seen.has(name)) return;
    seen.add(name);
    const source = await readFile(new URL(name, base), "utf8");
    for (const [, next] of source.matchAll(/from "\.\/([^"]+)"/g)) await visit(next);
  };
  await visit("plan_wizard.js");
  assert.ok(!seen.has("api.js"), [...seen].join(", "));
});

test("no preference for the long day is only sent where there was one", () => {
  const known = { value: [6], from: "known", basis: "setting" };
  const none = { value: null, from: "unknown" };
  const start = (long_days) => ({ day: "2027-01-06", sports: { run: { longest: none, week: none, quality: none, long_days, thresholds: {}, faster: {}, steps: {} } }, training_days: none, hours_max: none, strength: none });
  assert.equal(outcome(start(none), { "long.run": [] }).long_days, undefined);
  assert.deepEqual(outcome(start(known), { "long.run": [] }).long_days, { run: [] });
});

test("who does nothing in a usual week is not asked for the longest, faster work or a threshold", () => {
  const NONE_YET = { ...FULL, sports: { run: { ...FULL.sports.run, week: NONE, longest: NONE, quality: NONE } } };
  const steps = ["week", "longest", "faster", "threshold", "days", "strength"];
  const week = { "week.run": 0 };
  assert.deepEqual(leftSteps(NONE_YET, week, steps), ["week", "days", "strength"]);
  const all = fromNothing(NONE_YET, {}, week, steps);
  assert.deepEqual(all, { "week.run": 0, "longest.run": 0, "faster.run": "never" });
  // Taken back with it, and an answer given after it stays.
  assert.deepEqual(fromNothing(NONE_YET, all, { ...all, "week.run": 60 }, steps), { "week.run": 60 });
  assert.deepEqual(fromNothing(NONE_YET, all, { ...all, "longest.run": 20 }, steps)["longest.run"], 20);
  assert.deepEqual(fromNothing(NONE_YET, all, { ...all, "longest.run": 20, "week.run": 60 }, steps), { "week.run": 60, "longest.run": 20 });
  assert.deepEqual(leftSteps(NONE_YET, { "week.run": 60 }, steps), steps);
});

test("without one threshold the summary has one line for all of them", () => {
  const { thresholds } = FULL.sports.run;
  const none = Object.fromEntries([...Object.keys(thresholds), "made_up"].map((metric) => [metric, NONE]));
  const html = summaryHtml({ ...FULL, sports: { run: { ...FULL.sports.run, thresholds: none } } }, {});
  assert.equal(html.match(/not known/g).length, 1);
  assert.match(html, /your plan goes by feel/);
});
