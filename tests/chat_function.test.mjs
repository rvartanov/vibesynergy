// #382 step 3b: the choices of a function's form follow from earlier answers. "Up to the
// race" waits for a race; a method that does not fit the sports, needs a race or is not
// complete is greyed with its reason, never hidden; "let the AI coach choose" always fits.
// Made-up methods.
import assert from "node:assert/strict";
import test from "node:test";

const { optionState, fallback } = await import("../src/vibesynergy/portal/static/js/chat_function.js");

const PERIOD = [
  { value: "race", needs: { goal: "race" } },
  { value: "4" },
  { value: "12" },
];
const METHODS = [
  { value: "coach" },
  { value: "runner", sports: ["run"], no_race: false },
  { value: "tri", sports: ["triathlon"], no_race: false },
  { value: "stayfit", sports: ["run", "ride"], no_race: true },
  { value: "partial", sports: ["run"], no_race: true, incomplete: true },
];

test("up to the race needs a race", () => {
  assert.equal(optionState("period", PERIOD[0], { goal: "none" }).disabled, true);
  assert.equal(optionState("period", PERIOD[0], { goal: "none" }).reason, "Pick a race first.");
  assert.equal(optionState("period", PERIOD[0], { goal: "example-race" }).disabled, false);
  assert.equal(fallback("period", PERIOD, { goal: "none" }), "4");
});

test("methods follow the sports and the goal, with the reason", () => {
  const run = { goal: "example-race", sports: ["run", "strength"] };
  assert.deepEqual(
    METHODS.map((m) => optionState("method", m, run).disabled),
    [false, false, true, false, true],
  );
  assert.equal(optionState("method", METHODS[2], run).reason, "Does not fit the sports you picked.");
  // Two endurance sports or more count as a triathlon.
  const tri = { goal: "example-race", sports: ["run", "ride", "swim"] };
  assert.equal(optionState("method", METHODS[2], tri).disabled, false);
  // No race: only a method that works without one.
  const fit = { goal: "none", sports: ["run"] };
  assert.equal(optionState("method", METHODS[1], fit).reason, "Needs a race.");
  assert.equal(optionState("method", METHODS[3], fit).disabled, false);
  assert.equal(optionState("method", METHODS[0], fit).disabled, false);
  assert.equal(optionState("method", METHODS[4], fit).reason, "Not complete in the knowledge base yet.");
});
