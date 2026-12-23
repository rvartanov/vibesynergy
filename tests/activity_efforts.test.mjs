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
