import assert from "node:assert/strict";
import test from "node:test";

import { glanceText } from "../src/vibesynergy/portal/static/js/plan_preview.js";

const GLANCE = { weeks: 29, race_date: "2027-07-25", first_hours: 5.5, peak_hours: 8, longest: { ride: 180, run: 75 }, over_max: null };
const said = (glance, start_point = null) => glanceText({ glance: { ...GLANCE, ...glance }, start_point }).join(" ");

test("a first plan in three sentences", () => {
  assert.match(
    said({}, { used: true, average: 5.6 }),
    /^29 weeks to your race on .*25-07-2027\. You start with 5\.5 hours a week, which is about what you do now, and grow to 8\. Your longest ride gets to 3 h, your longest run to 1 h 15 min\.$/,
  );
});

test("it says when the start differs from what you do now, and nothing about history without any", () => {
  assert.match(said({}, { used: true, average: 3 }), /You start with 5\.5 hours a week; lately you did 3, and grow to 8\./);
  assert.match(said({}, { used: false, reason: "no_history" }), /You start with 5\.5 hours a week, and grow to 8\./);
  assert.match(said({ peak_hours: 5.7, longest: { run: 60 } }), /You start with 5\.5 hours a week\. Your longest run gets to 1 h\.$/);
});

test("one week, and a plan without a race", () => {
  assert.match(said({ weeks: 1 }), /^1 week to your race on /);
  assert.match(said({ race_date: null }), /^Your plan takes 29 weeks\. /);
});

test("no plan without a race: the way to the ready-made plans, and no builder's log text", async () => {
  const { bodyHtml, cannotApply, changeProblem } = await import("../src/vibesynergy/portal/static/js/plan_preview.js");
  const none = { new_plan: true, no_race: true, error: "no main race: ask the AI coach", weeks: [], warnings: [], races: [] };
  assert.match(bodyHtml(none), /ready=1/);
  assert.ok(!bodyHtml(none).includes("no main race"));
  assert.equal(cannotApply(none), true);
  assert.equal(cannotApply({ new_plan: true, error: "x" }), true);
  assert.equal(cannotApply({ new_plan: false, error: "x" }), false);
  assert.ok(!changeProblem({ message: "plan_builder: friel needs a race", english: "plan_builder: friel needs a race" }).includes("plan_builder"));
});

test("the preview says how many agreed trainings stay, also for a plan that is made again", async () => {
  const { agreedText, bodyHtml } = await import("../src/vibesynergy/portal/static/js/plan_preview.js");
  const none = { weeks: 0, targets: 0, sessions: 0 };
  const data = { plan: true, agreed: 3, counts: none, sessions: {}, weeks: [], warnings: [], races: [], blocks: [], new_sports: [] };
  assert.equal(agreedText({ agreed: 0 }), "");
  assert.match(agreedText(data), /^3 trainings you agreed to or changed stay as they are\. Ask your AI coach/);
  assert.match(agreedText({ agreed: 1 }), /^1 training you agreed to or changed stays as it is\./);
  assert.match(bodyHtml(data), /3 trainings you agreed/);
  assert.match(bodyHtml({ ...data, glance: GLANCE }), /3 trainings you agreed/);
  assert.ok(!bodyHtml({ ...data, agreed: 0 }).includes("you agreed"));
});
