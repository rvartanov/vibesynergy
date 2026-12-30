// Vandaag's tiles (#247): a new record in the week tile, the Form tile, the check-in.
import assert from "node:assert/strict";
import test from "node:test";

// The Form tile's module draws charts: give it the little of a browser it reads on load.
globalThis.window ??= { addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) };
const { weekRecords } = await import("../src/vibesynergy/portal/static/js/bests_block.js");
const { formTileEmpty, formTileHtml, formTileLine, zoneChipHtml } = await import("../src/vibesynergy/portal/static/js/form_block.js");
const { checkinComplete, checkinLine } = await import("../src/vibesynergy/portal/static/js/quicklog.js");

const ref = (date) => ({ activity: "a1", date, name: "Made-up run", sport: "running" });

test("only bests set on or after Monday are a new record this week", () => {
  const data = {
    run: { fastest: [{ distance_m: 5000, seconds: 1300, ...ref("2026-11-30") }, { distance_m: 10000, seconds: 2700, ...ref("2026-10-01") }] },
    bike: { power: [{ seconds: 300, watts: 280, ...ref("2026-12-01") }] },
    swim: {},
  };
  const found = weekRecords(data, "2026-11-30");
  assert.equal(found.length, 2);
  assert.ok(found[0].label.includes("5 km"));
  assert.ok(found[1].value.includes("280"));
  assert.deepEqual(weekRecords(data, "2026-12-07"), []);
  assert.deepEqual(weekRecords(null, "2026-12-07"), []);
});

test("the Form tile names the zone with a word: closed one line, open the details", () => {
  const load = { ctl: 50, atl: 60, tsb: -10, form_zone: "optimal", ctl_7d_ago: 48, atl_7d_ago: 60, ctl_ramp_7d: 2, week_by_sport: [{ family: "run", load: 120 }] };
  // Closed: form and its zone as a word in a chip, nothing else.
  const line = formTileLine(load);
  assert.ok(line.startsWith("Form -10"), line);
  assert.ok(line.includes('data-form-zone="optimal"') && line.includes("Optimal"), line);
  assert.ok(!line.includes("<p") && !line.includes("Fitness"), line);
  // The zone comes from the server: an unknown or missing one gives the number only.
  assert.equal(formTileLine({ ...load, form_zone: null }), "Form -10");
  assert.equal(formTileLine({ ...load, tsb: 4, form_zone: "made-up" }), "Form +4");
  // Open: fitness, fatigue and form with the change on a week ago, the chart host, the link.
  const html = formTileHtml(load);
  assert.ok(!html.includes("dash-keep-line"));
  assert.ok(html.includes("Fitness") && html.includes("Fatigue") && html.includes("data-form-chart-host"));
  assert.ok(html.includes('data-form-zone="optimal"'));
  assert.ok(html.includes("+2"));
  assert.ok(html.includes("#/zones/form"));
  assert.ok(!formTileHtml(load, { linkForm: false }).includes("#/zones/form"));
  // No zone (no bounds in the knowledge base): the number without a chip.
  assert.ok(!formTileHtml({ ...load, form_zone: null }).includes("data-form-zone"));
  assert.equal(zoneChipHtml("nonsense"), "");
  assert.equal(formTileEmpty({ ctl: 0, atl: 0 }), true);
  assert.equal(formTileEmpty(load), false);
  assert.equal(formTileEmpty({ error: "x" }), true);
});

test("the check-in counts as filled in once every question has an answer", () => {
  assert.equal(checkinComplete(null), false);
  assert.equal(checkinComplete({ sleep_quality: 3, soreness: 2, mood: 4, stress: 2 }), false);
  assert.equal(checkinComplete({ sleep_quality: 3, soreness: 2, mood: 4, stress: 2, motivation: 5 }), true);
  // Filled in, the closed tile's line gives the answers.
  assert.equal(checkinLine({ sleep_quality: 3, soreness: 2, mood: 4, stress: 2, motivation: 5 }), "Checked in · Sleep 3 · Muscle soreness 2 · Mood 4 · Stress 2 · Motivation 5");
});

test("under four weeks of training the Form tile gives numbers and one sentence, no judgement", () => {
  const load = { ctl: 5, atl: 20, tsb: -15, form_zone: null, ctl_ramp_7d: null, history: { days: 7, needed_days: 28, enough: false } };
  const html = formTileHtml(load);
  assert.equal(html.split("data-short-history").length, 2);
  assert.ok(html.includes("after four weeks of training") && !html.includes("data-form-zone"));
  assert.ok(!formTileHtml({ ...load, history: { enough: true } }).includes("data-short-history"));
});
