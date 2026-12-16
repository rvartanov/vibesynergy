import assert from "node:assert/strict";
import test from "node:test";

// plan_bars.js (#518): the bars count time or distance. Synthetic data only.
const noop = () => {};
const memory = new Map();
globalThis.localStorage = { getItem: (k) => (memory.has(k) ? memory.get(k) : null), setItem: (k, v) => memory.set(k, String(v)), removeItem: (k) => memory.delete(k) };
globalThis.navigator ??= { language: "en" };
globalThis.document ??= { addEventListener: noop, querySelectorAll: () => [], querySelector: () => null };

const { planBarsHtml, barsKeyHtml, barsMode, sportsWithPlan, keptMode } = await import("../src/vibesynergy/portal/static/js/plan_bars.js");

const run = { family: "run", goal_s: 7200, done_s: 3600, expected_s: 3600, state: "on_track", goal_distance_m: 40000, done_distance_m: 12000, expected_distance_m: 20000, distance_state: "behind", behind_m: 8000 };
const strength = { family: "strength", goal_s: 1800, done_s: 0, expected_s: 0, state: "on_track", goal_distance_m: null };
const withDistance = {
  has_plan: true,
  totals: { goal_s: 9000, done_s: 3600, expected_s: 3600, state: "on_track", goal_distance_m: 40000, done_distance_m: 12000, expected_distance_m: 20000, distance_state: "behind" },
  sports: [run, strength],
};
const timeOnly = { has_plan: true, totals: { goal_s: 1800, done_s: 0, expected_s: 0, state: null }, sports: [{ ...strength }] };

test("default is distance when the plan sets one, else time", () => {
  memory.clear();
  assert.equal(barsMode(withDistance), "distance");
  assert.equal(barsMode(timeOnly), "time");
  assert.equal(barsMode([timeOnly, withDistance]), "distance");
});

test("a kept choice wins, and a kept distance falls back to time without any distance", () => {
  memory.set("vibesynergy-bars-unit", "time");
  assert.equal(keptMode(), "time");
  assert.equal(barsMode(withDistance), "time");
  memory.set("vibesynergy-bars-unit", "distance");
  assert.equal(barsMode(withDistance), "distance");
  assert.equal(barsMode(timeOnly), "time");
  memory.set("vibesynergy-bars-unit", "nonsense");
  assert.equal(keptMode(), "");
});

test("distance mode: km figures, same encoding, behind is hatched", () => {
  memory.clear();
  const html = planBarsHtml(withDistance, { mode: "distance", key: false });
  assert.match(html, /data-bars-mode="distance"/);
  // fill 12/40 = 30 %, tick 20/40 = 50 %
  assert.match(html, /width:30\.0%/);
  assert.match(html, /left:50\.0%/);
  assert.match(html, /data-state="behind"[^>]*data-unit="distance"/);
  assert.match(html, /12\.0 \/ 40\.0 km|12,0 \/ 40,0 km/);
  assert.match(html, /: 12\.0 of 40\.0 km done, 20\.0 km expected by now, behind schedule"/);
  assert.match(html, /behind schedule/);
});

test("a sport without distance stays in time, marked, with its reason in the sentence", () => {
  memory.clear();
  const html = planBarsHtml(withDistance, { mode: "distance", key: false });
  const row = html.split("<li>").find((x) => x.includes('data-sport="strength"')) || "";
  assert.match(row, /data-unit="time"/);
  assert.match(row, /wv-timemark/);
  assert.match(row, /0\.0 \/ 0\.5 h/);
  assert.match(row, /shown in time, no distance planned/);
});

test("time mode is unchanged: hours, no clock mark", () => {
  const html = planBarsHtml(withDistance, { mode: "time", key: false });
  assert.match(html, /1\.0 \/ 2\.0 h/);
  assert.doesNotMatch(html, /wv-timemark/);
  assert.match(html, /: 1\.0 of 2\.0 h done, 1\.0 h expected by now, on schedule"/);
});

test("distance mode in a week without distance shows time; sportsWithPlan counts distance-only sports", () => {
  const html = planBarsHtml(timeOnly, { mode: "distance", key: false });
  assert.match(html, /data-bars-mode="time"/);
  assert.doesNotMatch(html, /wv-timemark/);
  const only = { sports: [{ family: "ride", goal_s: null, goal_distance_m: 50000 }] };
  assert.equal(sportsWithPlan(only, "time").length, 0);
  assert.equal(sportsWithPlan(only, "distance").length, 1);
});

test("the key line holds the Time / Distance chips; Distance is greyed with its reason when there is none", () => {
  memory.clear();
  const key = barsKeyHtml(withDistance);
  assert.match(key, /data-chips="bars-unit"/);
  assert.match(key, /data-chip-value="distance" aria-pressed="true"/);
  assert.doesNotMatch(key, /aria-disabled/);
  const greyed = barsKeyHtml(timeOnly);
  assert.match(greyed, /data-chip-value="distance" aria-disabled="true" data-why="This plan sets no distance\."/);
  assert.match(greyed, /data-chip-value="time" aria-pressed="true"/);
});

test("a distance-only week counted in Time keeps its list and the unit switch, with the reason", () => {
  const only = { has_plan: true, totals: { goal_s: 0, goal_distance_m: 50000, done_distance_m: 0 }, sports: [{ family: "ride", goal_s: null, goal_distance_m: 50000, done_distance_m: 0, expected_distance_m: null }] };
  const html = planBarsHtml(only, { mode: "time" });
  assert.match(html, /data-bars="\d+"/);
  assert.match(html, /wv-none/);
  assert.match(html, /data-chips="bars-unit"/);
  assert.equal(planBarsHtml({ has_plan: false, sports: [] }, { mode: "time" }), "");
});

test("a core row is named Core with its own icon, apart from the strength row (#637)", async () => {
  const core = { family: "core", goal_s: 1800, done_s: 0, expected_s: 1800, state: "behind", behind_s: 1800, goal_distance_m: null };
  const html = planBarsHtml({ has_plan: true, totals: { goal_s: 3600, done_s: 0, expected_s: 1800 }, sports: [strength, core] });
  assert.match(html, /data-sport="core"/);
  assert.match(html, /aria-label="sport: Core: /);
  assert.equal((html.match(/aria-label="sport\.strength: /g) || []).length, 1);
  const { sportIcon } = await import("../src/vibesynergy/portal/static/js/symbols.js");
  assert.ok(html.includes(sportIcon("core")) && html.includes(sportIcon("strength")));
});
