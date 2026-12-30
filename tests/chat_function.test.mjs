// #382 step 3b, #417: the plan form is one form; the server says which options fit (fit).
// The page only shows it: a greyed option's reason in the athlete's words, a closed group's
// one-line summary, and after his own change one plain line by a field whose choice moved
// (never "no longer fits and is cleared"). The sports are asked only without a race; a race brings its own facts.
// Made-up races and methods.
import assert from "node:assert/strict";
import test from "node:test";

const { ApiError } = await import("../src/vibesynergy/portal/static/js/api.js");
const { asked, changeLine, errorText, formSummary, groupSummary, raceOf, reasonText, settled } = await import("../src/vibesynergy/portal/static/js/chat_function.js");

const DATA = {
  groups: [{ id: "goal", title: "Goal" }, { id: "time", title: "Days and time" }, { id: "method", title: "Method" }],
  fields: [
    { id: "goal", kind: "one", group: "goal", options: [{ value: "example-race", name: "Example lake tri", date: "2030-06-02", sport: "triathlon", sports: ["run", "ride", "swim"], distance_km: 51.5 }, { value: "none", label: "No race: stay fit" }] },
    { id: "period", kind: "one", group: "goal", options: [{ value: "race", label: "Up to the race" }, { value: "12", label: "{n} weeks", n: 12 }] },
    { id: "days", kind: "many", group: "time", options: [] },
    { id: "hours", kind: "one", group: "time", options: [{ value: "8", label: "6–8 h" }] },
    { id: "method", kind: "one", group: "method", options: [{ value: "coach", label: "Let the AI coach choose" }, { value: "runner", name: "Runner method" }] },
    { id: "request", kind: "text", group: "" },
  ],
};

test("the sports are asked only without a race; a race brings its own facts", () => {
  const sports = { id: "sports", when: { goal: "none" } };
  assert.equal(asked(sports, { goal: "none" }), true);
  assert.equal(asked(sports, { goal: "example-race" }), false);
  assert.equal(asked(sports, {}), false); // nothing chosen yet: not asked
  assert.equal(asked({ id: "days" }, {}), true);
  assert.deepEqual(raceOf(DATA, { goal: "example-race" }).sports, ["run", "ride", "swim"]);
  assert.equal(raceOf(DATA, { goal: "none" }), null);
  assert.equal(raceOf(DATA, {}), null);
});

test("a reason is the server's words with their values", () => {
  assert.equal(reasonText({ text: "Asks for at least {n} hours a week.", n: 8 }), "Asks for at least 8 hours a week.");
  assert.equal(reasonText(null), "");
  // A fixed moment on a day left out names the day in words.
  const fixed = { text: "{name} is a fixed moment on {day}: it stays in your week, also on a rest day.", name: "Club run", weekday: 3 };
  assert.equal(reasonText(fixed), "Club run is a fixed moment on Thursday: it stays in your week, also on a rest day.");
});

test("a refused form names the choice that did not fit, with its reason", () => {
  const error = new ApiError("These choices do not fit together", "form", {
    cleared: [{ field: "method", value: "runner", label: "Runner method", reason: { text: "Not made for a triathlon." } }],
  });
  assert.equal(errorText(error), "These choices do not fit: Runner method (Not made for a triathlon.).");
  assert.equal(errorText(new ApiError("x", "form")), "These choices could not be taken. Check them and send again.");
});

test("a send waits for the option state of the last choice", async () => {
  let release;
  const root = { fnPending: new Promise((resolve) => { release = resolve; }) };
  let waited = false;
  const waiting = settled(root).then(() => { waited = true; });
  await Promise.resolve();
  assert.equal(waited, false);
  root.fnPending = null;
  release();
  await waiting;
  assert.equal(waited, true);
  await settled({}); // nothing pending: at once
});

test("a closed group sums up its answers, or says it is left open", () => {
  const answers = { goal: "example-race", period: "race", days: ["0", "2", "4"], hours: "8" };
  assert.match(groupSummary(DATA, "goal", answers), /^Example lake tri · .* · Up to the race$/);
  assert.equal(groupSummary(DATA, "time", answers), "3 days a week · 6–8 h");
  assert.equal(groupSummary(DATA, "method", answers), "Open: your AI coach works it out");
  assert.equal(groupSummary(DATA, "method", { method: "coach" }), "AI coach chooses the method");
  // A field that is not asked does not count.
  assert.equal(groupSummary(DATA, "time", answers, (f) => f.id !== "days"), "6–8 h");
  assert.match(formSummary(DATA, answers), /Example lake tri .* 3 days a week · 6–8 h$/);
  assert.equal(formSummary(DATA, {}), "Nothing chosen: your AI coach works it out");
  // Without an AI coach nobody works it out; at the monthly limit there still is one.
  const off = { ...DATA, state: "off" };
  assert.equal(groupSummary(off, "method", answers), "Nothing chosen yet");
  assert.equal(formSummary(off, {}), "Nothing chosen yet");
  assert.equal(formSummary({ ...DATA, state: "budget" }, {}), "Nothing chosen: your AI coach works it out");
});

test("a choice moved by his own change is said in one plain line by its field", () => {
  const race = { text: "Only with a race.", because: "no race is chosen" };
  assert.equal(changeLine(DATA, { field: "period", from: "race", to: "12", reason: race }), "Period is now 12 weeks, because no race is chosen.");
  assert.equal(changeLine(DATA, { field: "method", from: "runner", to: "coach", reason: race }), "Method: your AI coach chooses now, because no race is chosen.");
  const sport = { text: "Not made for a triathlon.", because: "{choice} is not made for this race" };
  assert.equal(changeLine(DATA, { field: "period", from: "12", to: null, reason: sport }), "Period: your AI coach works it out now, because 12 weeks is not made for this race.");
  for (const line of [changeLine(DATA, { field: "method", from: "runner", to: "coach", reason: sport })]) {
    assert.equal(line, "Method: your AI coach chooses now, because Runner method is not made for this race.");
    assert.doesNotMatch(line, /no longer fits|cleared/);
  }
});
