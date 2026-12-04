// #290 F19: the builder form warns when day choices contradict each other. Made-up choices.
import assert from "node:assert/strict";
import test from "node:test";

const { prefConflicts } = await import("../src/vibesynergy/portal/static/js/plan_prefs_check.js");

test("no choices, or choices that fit, give no warning", () => {
  assert.deepEqual(prefConflicts({}), []);
  const fine = { ride_days: [2, 5], long_ride_days: [5], key_ride_days: [2], easy_days: [4] };
  assert.deepEqual(prefConflicts(fine, { sports: ["ride"], rest: [0] }), []);
});

test("a key day that stays easy, or is a rest day", () => {
  const found = prefConflicts({ key_ride_days: [1, 4], easy_days: [4] }, { sports: ["ride"], rest: [1] });
  assert.deepEqual(found, [
    { kind: "key_easy", sport: "ride", days: [4] },
    { kind: "key_rest", sport: "ride", days: [1] },
  ]);
});

test("a key or long day outside the sport's own days", () => {
  const found = prefConflicts({ run_days: [1, 3, 6], key_run_days: [5], long_run_days: [0] }, { sports: ["run"] });
  assert.deepEqual(found, [
    { kind: "key_outside", sport: "run", days: [5] },
    { kind: "long_outside", sport: "run", days: [0] },
  ]);
});

test("a sport whose only days all go to its long session", () => {
  const found = prefConflicts({ ride_days: [5, 6], long_ride_days: [5, 6] }, { sports: ["ride"] });
  assert.deepEqual(found, [{ kind: "only_long", sport: "ride", days: [5, 6] }]);
  // Swimming has no long-session day of its own.
  assert.deepEqual(prefConflicts({ swim_days: [1], long_ride_days: [1] }, { sports: ["swim"] }), []);
});
