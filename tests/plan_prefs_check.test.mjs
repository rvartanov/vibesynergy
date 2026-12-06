// #290 F19, #335: the builder form warns when a day choice contradicts the rest days. Made-up
// choices.
import assert from "node:assert/strict";
import test from "node:test";

const { prefConflicts } = await import("../src/vibesynergy/portal/static/js/plan_prefs_check.js");

test("no choices, or choices that fit, give no warning", () => {
  assert.deepEqual(prefConflicts({}), []);
  const fine = { swim_days: [1, 3], long_ride_days: [5], long_run_days: [6], max_per_day: 2 };
  assert.deepEqual(prefConflicts(fine, { sports: ["swim", "ride", "run"], rest: [0] }), []);
});

test("a long-session day or a swim day that is a rest day", () => {
  const found = prefConflicts({ long_ride_days: [5, 6], long_run_days: [6], swim_days: [0, 2] }, { sports: ["swim", "ride", "run"], rest: [0, 6] });
  assert.deepEqual(found, [
    { kind: "swim_rest", sport: "swim", days: [0] },
    { kind: "long_rest", sport: "ride", days: [6] },
    { kind: "long_rest", sport: "run", days: [6] },
  ]);
});

test("only the plan's own sports, and the choices of before #335 are not checked", () => {
  assert.deepEqual(prefConflicts({ long_ride_days: [0], swim_days: [0] }, { sports: ["run"], rest: [0] }), []);
  const old = { key_run_days: [0], easy_days: [0], run_days: [0], test_days: [0] };
  assert.deepEqual(prefConflicts(old, { sports: ["run"], rest: [0] }), []);
});
