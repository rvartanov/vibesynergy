import assert from "node:assert/strict";
import { test } from "node:test";
import { answer, difference, openSteps, outcome, sourceText, stepHtml, STEPS, summaryHtml, typedMinutes } from "../src/vibesynergy/portal/static/js/plan_wizard.js";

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

test("what was recorded is left to the server; an estimate that stands is sent, by the knowledge base's minutes", () => {
  assert.deepEqual(outcome(FULL, {}), { starting_point: { day: "2027-01-06", run: { quality: 15 } } });
  const often = structuredClone(FULL);
  often.sports.run.quality.often = "weekly";
  assert.equal(outcome(often, {}).starting_point.run.quality, 32);
  assert.equal(outcome(often, answer(often, {}, "faster.run", "never")).starting_point.run.quality, 0);
  assert.equal(outcome(FULL, answer(FULL, {}, "faster.run", "weekly")).starting_point.run.quality, 20);
});

test("an earlier answer goes along again, since the starting point is replaced as a whole", () => {
  const before = structuredClone(FULL);
  before.sports.run.week = { value: 200, from: "answered", day: "2027-01-02" };
  assert.equal(outcome(before, {}).starting_point.run.week, 200);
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
  assert.match(summaryHtml(FULL, { "threshold.run.threshold_pace": 250, estimated: true }), /4:10 \/km<\/strong> <span class="sub">an estimate, not measured/);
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
