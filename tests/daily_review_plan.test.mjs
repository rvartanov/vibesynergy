// Which of the AI coach's advices Today shows, from the one answer it asks for.
import assert from "node:assert/strict";
import test from "node:test";
import { dashboardCoachingPlan } from "../src/vibesynergy/portal/static/js/daily_review.js";

const saved = (id) => ({ advice: { id } });
const none = { advice: null };

test("today's advice goes before last evening's", () => {
  const plan = dashboardCoachingPlan({ morning: saved(2), evening: none, evening_previous: null });
  assert.equal(plan.primary.entry.advice.id, 2);
});

test("last evening's review shows while today has none", () => {
  const plan = dashboardCoachingPlan({ morning: none, evening: none, evening_previous: saved(1) });
  assert.equal(plan.primary.kind, "evening");
  assert.equal(plan.primary.entry.advice.id, 1);
});

test("nothing saved is an empty plan", () => {
  assert.equal(dashboardCoachingPlan({ morning: none, evening: none, evening_previous: null }).empty, true);
});
