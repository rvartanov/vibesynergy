// Vandaag's tiles (#247): a new record in the week tile, the Form tile, the check-in.
import assert from "node:assert/strict";
import test from "node:test";

// The Form tile's module draws charts: give it the little of a browser it reads on load.
globalThis.window ??= { addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) };
const { weekRecords } = await import("../src/vibesynergy/portal/static/js/bests_block.js");
const { formTileEmpty, formTileHtml, zoneChipHtml } = await import("../src/vibesynergy/portal/static/js/form_block.js");
const { checkinComplete } = await import("../src/vibesynergy/portal/static/js/quicklog.js");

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

test("the Form tile names the zone with a word and keeps two key lines when folded", () => {
  const load = { ctl: 50, atl: 60, tsb: -10, form_zone: "optimal", ctl_7d_ago: 48, atl_7d_ago: 60, ctl_ramp_7d: 2, week_by_sport: [{ family: "run", load: 120 }] };
  const html = formTileHtml(load);
  assert.equal((html.match(/dash-keep-line/g) || []).length, 2);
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
});
