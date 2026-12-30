// The sentences that depend on what is there: a goal, a plan, an earlier sport.
import assert from "node:assert/strict";
import test from "node:test";

// The page modules ask for the window when they load.
globalThis.window ??= { addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) };
const JS = "../src/vibesynergy/portal/static/js/";
const { limitItemHtml } = await import(`${JS}pages/limits.js`);
const { bodyHtml } = await import(`${JS}plan_preview.js`);
const { planDoneHtml } = await import(`${JS}plan_done.js`);
const { sportRowHtml } = await import(`${JS}calendar_sport.js`);

const NO_GOAL = "Choose a race in the future first. For a plan without a race, ask your AI coach or take a ready-made plan.";
const EMPTY = { new_plan: true, warnings: [], blocks: [], weeks: [], races: [], sessions: {} };
const text = (html) => html.replace(/<[^>]*>/g, " ").replaceAll("&#39;", "'").replace(/\s+/g, " ").trim();

test("a preview without a goal says what to choose, and nothing about a coach", () => {
  const said = text(bodyHtml({ ...EMPTY, error: NO_GOAL }));
  assert.ok(said.includes(NO_GOAL), said);
  assert.doesNotMatch(said, /cannot build|fine-tune/);
  assert.match(text(bodyHtml({ ...EMPTY, error: "something else" })), /cannot build a season with this: something else/);
});

test("without weeks to compare: the day the plan starts, or the way to a plan", () => {
  const coming = planDoneHtml({ weeks: [] }, { starts: "2027-01-04" });
  assert.match(text(coming), /Your plan starts on .*04-01-2027\. After that you see here how each week went\./);
  assert.doesNotMatch(coming, /planning\/builder/);
  assert.match(planDoneHtml({ weeks: [] }), /Once you have a plan.*planning\/builder/s);
});

test("a limit that reads as a pause names the sports it asks about", () => {
  const item = { id: 1, status: "active", text: "No running", started_on: "2026-12-01", reading: { suggested_sports: ["run", "strength"] } };
  assert.match(text(limitItemHtml(item, { canWrite: true })), /Do you want to skip these sports for now: \S*run, \S*strength\? Confirm it; until then those sessions stay in your plan\./i);
});

test("the sport row speaks of a last sport only when there is one", () => {
  const saved = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const kept = {};
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: { getItem: (k) => kept[k] ?? null, setItem: () => {} } });
  try {
    const row = () => text(sportRowHtml({ sport: "run" }, { race: true, fromSource: false, suggested: true }));
    assert.match(row(), /Running is filled in\. Tap another sport to switch\./);
    kept["vs-last-race-sport"] = "ride";
    assert.match(row(), /Suggested: the sport of your last race\./);
  } finally {
    if (saved) Object.defineProperty(globalThis, "localStorage", saved);
    else delete globalThis.localStorage;
  }
});
