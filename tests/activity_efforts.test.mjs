import assert from "node:assert/strict";
import test from "node:test";

const { effortsHtml } = await import("../src/vibesynergy/portal/static/js/activity_efforts.js");

const splits = [{ distance_m: 400, seconds: 112, s_per_km: 280 }, { distance_m: 1609.34, seconds: 480, s_per_km: 298.3 }];
const curve = [{ seconds: 30, watts: 312.4 }, { seconds: 300, watts: 245.6 }];

test("a run shows its times with the pace first, then power", () => {
  const html = effortsHtml({ fastest_splits: splits, power_curve: curve }, "running");
  assert.match(html, /<summary>Best efforts .*Pace · Power/);
  assert.match(html, /400 m<\/th><td class="num">1:52<\/td><td class="num">4:40/);
  assert.match(html, /Mile<\/th><td class="num">8:00/);
  assert.match(html, /30 s<\/th><td class="num">312 W/);
  assert.match(html, /5 min<\/th><td class="num">246 W/);
  assert.ok(html.indexOf("400 m") < html.indexOf("312 W"));
});

test("only what the activity has is named, and nothing gives no row", () => {
  const ride = effortsHtml({ fastest_splits: [], power_curve: curve }, "cycling");
  assert.ok(!ride.includes("Fastest"));
  assert.equal(effortsHtml({ fastest_splits: [], power_curve: [{ seconds: 5, watts: 0 }] }, "cycling"), "");
  assert.equal(effortsHtml(null, "strength_training"), "");
});

test("next to each value stands the best before, and a new best is marked and named", () => {
  const before = { days: 90, fastest_splits: [{ distance_m: 400, seconds: 115 }], power_curve: [{ seconds: 30, watts: 312.1 }, { seconds: 300, watts: 260 }] };
  const html = effortsHtml({ fastest_splits: splits, power_curve: curve }, "running", before);
  assert.match(html, /<summary>Best efforts <[^>]*>New best: 400 m · Pace · Power/);
  assert.equal(html.match(/effort-best/g).length, 1, "312.4 against 312.1 W shows as the same number");
  assert.match(html, /<\/span>1:52<\/td><td class="num">4:40[^<]*<\/td><td class="num">1:55/);
  assert.match(html, /Mile<\/th>.*<td class="num">—<\/td>/);
  assert.match(html, /246 W<\/td><td class="num">260 W/);
  assert.match(html, /in the 90 days before/);
});

test("without anything to compare there is no column and no new best", () => {
  const html = effortsHtml({ fastest_splits: splits, power_curve: curve }, "running", { days: 90, fastest_splits: [], power_curve: [] });
  assert.equal(html, effortsHtml({ fastest_splits: splits, power_curve: curve }, "running"));
  assert.ok(!html.includes("effort-best"));
});

test("a trail or treadmill run has a pace too", () => {
  for (const sport of ["trail", "treadmill"]) {
    const html = effortsHtml({ fastest_splits: [{ distance_m: 1000, seconds: 300 }], power_curve: [] }, sport);
    assert.match(html, /5:00<\/td><td class="num">5:00\/km/);
  }
});
