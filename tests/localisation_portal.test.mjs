import assert from "node:assert/strict";
import test from "node:test";
import { setLocalisation } from "../src/vibesynergy/portal/static/js/format.js";
import { raceLine } from "../src/vibesynergy/portal/static/js/calendar_item.js";
import { distanceText } from "../src/vibesynergy/portal/static/js/calendar_sport.js";
import { skippedHtml } from "../src/vibesynergy/portal/static/js/session_edit.js";
import { loadText } from "../src/vibesynergy/portal/static/js/strength_source.js";
import { gearSummary } from "../src/vibesynergy/portal/static/js/pages/gear.js";
import { predictionsHtml } from "../src/vibesynergy/portal/static/js/race_predictions.js";
import { valueText } from "../src/vibesynergy/portal/static/js/zones_notice.js";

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
