import assert from "node:assert/strict";
import test from "node:test";
import { fromInput, inputText, inputUnit, setLocalisation, toInput } from "../src/vibesynergy/portal/static/js/format.js";
import { raceLine } from "../src/vibesynergy/portal/static/js/calendar_item.js";
import { distanceText, raceSportHtml, readLegs } from "../src/vibesynergy/portal/static/js/calendar_sport.js";
import { skippedHtml } from "../src/vibesynergy/portal/static/js/session_edit.js";
import { loadText } from "../src/vibesynergy/portal/static/js/strength_source.js";
import { gearSummary } from "../src/vibesynergy/portal/static/js/pages/gear.js";
import { predictionsHtml } from "../src/vibesynergy/portal/static/js/race_predictions.js";
import { valueText } from "../src/vibesynergy/portal/static/js/zones_notice.js";

// The thresholds page imports charts, which register a resize listener on load.
globalThis.window = { addEventListener() {} };
const { parseValue } = await import("../src/vibesynergy/portal/static/js/zones_notice.js");

for (const region of ["nl", "us"]) {
  test(`${region}: cards, gear, strength and predictions use active display units`, () => {
    setLocalisation({ region });
    try {
      const imperial = region === "us";
      assert.match(raceLine({ date: "2026-03-01", distance_m: 12500 }), imperial ? /7\.8 mi/ : /12,5 km/);
      assert.equal(distanceText(12500, "run"), imperial ? "7.8 mi" : "12,5 km");
      assert.equal(distanceText(400, "swim"), "400 m");
      assert.match(skippedHtml({ distance_m: 12500, duration_s: 3600 }), imperial ? /7\.8 mi/ : /12,5 km/);
      assert.equal(loadText(60), imperial ? "132 lb" : "60 kg");
      assert.equal(gearSummary({ total_km: 200, life_km: 400 }), imperial ? "124 of 249 mi" : "200 of 400 km");
      assert.equal(valueText("threshold_pace", 300), imperial ? "8:03 /mi" : "5:00 /km");
      assert.equal(valueText("css", 120), "2:00 /100 m");
      const html = predictionsHtml({ predictions: [{ key: "10k", seconds: 3000, pace_s_per_km: 300, certainty: "high", from: { kind: "race", distance_m: 10000, date: "2026-03-01" } }] });
      assert.match(html, imperial ? /6\.2 mi/ : /10,0 km/);
      assert.match(html, imperial ? /8:03\/mi/ : /5:00\/km/);
      assert.match(html, /10 km<\/th>/, "the fixed race category retains its name");
    } finally {
      setLocalisation({ region: "nl", chosen: false });
    }
  });
}

test("typed measurements honour each unit choice and preserve unchanged prefills", () => {
  for (const [region, kind, unit, si] of [
    ["us", "distance", "mi", 1609.344], ["us", "weight", "lb", 0.45359237],
    ["us", "height", "in", 2.54], ["us", "elevation", "ft", 0.3048],
    ["uk", "distance", "mi", 1609.344], ["uk", "weight", "kg", 1],
    ["nl", "distance", "km", 1000], ["nl", "weight", "kg", 1],
    ["nl", "height", "cm", 1], ["nl", "elevation", "m", 1],
  ]) {
    setLocalisation({ region });
    assert.equal(inputUnit(kind), unit);
    assert.equal(toInput(kind, si * 2.5), 2.5);
    assert.equal(inputText(kind, si * 2.5), region === "nl" ? "2,5" : "2.5");
    assert.equal(fromInput(kind, "2,5"), si * 2.5);
    assert.equal(fromInput(kind, "2.5"), si * 2.5);
    assert.equal(fromInput(kind, toInput(kind, 123.4567), 123.4567), 123.4567);
    assert.equal(toInput(kind, null), null);
    assert.equal(fromInput(kind, ""), null);
    assert.equal(fromInput(kind, "0"), 0);
    assert.ok(Number.isNaN(fromInput(kind, "abc")));
  }
});

test("custom units reach calendar inputs and threshold parsing", () => {
  setLocalisation({ region: "nl", distance: "mi", elevation: "ft" });
  try {
    const html = raceSportHtml({ sport: "run", distance_m: 1609.344, elevation_m: 30.48 }, { sports: { run: { elevation: true } } });
    assert.match(html, /Distance \(mi\)/);
    assert.match(html, /name="distance_km"[^>]+value="1"/);
    assert.match(html, /Elevation gain \(ft\)/);
    assert.match(html, /name="elevation_m"[^>]+value="100"/);
    assert.equal(parseValue("threshold_pace", "8:00"), 480 * 1000 / 1609.344);
    assert.equal(parseValue("css", "2:00"), 120);
    const state = { legs: [{ sport: "swim", distance_m: 750 }, { sport: "ride" }] };
    const inputs = [{ dataset: { legDistance: "0" }, value: String(toInput("swimLeg", 750)) }, { dataset: { legDistance: "1" }, value: "2,5" }];
    readLegs({ querySelector: () => null, querySelectorAll: (s) => s === "[data-leg-distance]" ? inputs : [] }, state);
    assert.deepEqual(state.legs.map((l) => l.distance_m), [750, 2.5 * 1609.344]);
  } finally {
    setLocalisation({ region: "nl", chosen: false });
  }
});
