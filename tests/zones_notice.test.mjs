import assert from "node:assert/strict";
import test from "node:test";

import { mismatchLine, resultsText } from "../src/vibesynergy/portal/static/js/zones_notice.js";

test("the profile's threshold heart rate and pace each get their own line with both values", () => {
  const hr = mismatchLine({ platform: "garmin", metric: "profile_lthr", platform_value: 165, plan_value: 170 });
  const pace = mismatchLine({ platform: "garmin", metric: "profile_pace", platform_value: 416.7, plan_value: 240 });
  assert.equal(hr, "The lactate threshold heart rate in your Garmin profile is 165 bpm, your plan 170 bpm");
  assert.equal(pace, "The lactate threshold pace in your Garmin profile is 6:57 /km, your plan 4:00 /km");
  assert.notEqual(hr, pace);
});

test("heart rate zones name both sides", () => {
  const line = mismatchLine({ platform: "garmin", metric: "hr_zones", platform_value: [120, 135, 150, 165], plan_value: [121, 136, 151, 166] });
  assert.match(line, /^Garmin has heart rate zones 120 \/ 135 \/ 150 \/ 165 bpm, your plan 121 \/ 136 \/ 151 \/ 166 bpm$/);
});

test("a plain value says what the platform has and what your plan has", () => {
  const line = mismatchLine({ platform: "intervals", metric: "threshold_pace", platform_value: 310, plan_value: 300 });
  assert.equal(line, "intervals.icu has Threshold pace 5:10 /km, your plan 5:00 /km");
});

test("a push that was partly kept names exactly the part", () => {
  const text = resultsText([{ platform: "garmin", ok: false, error: "not_applied", not_applied: ["lactate_pace"] }]);
  assert.match(text, /^Garmin: not taken over: lactate threshold pace in the profile\. It kept its own value/);
  assert.equal(resultsText([{ platform: "garmin", ok: true }]), "Garmin: done.");
});

test("other running power zones on a platform get their own line (#327)", () => {
  const line = mismatchLine({ platform: "intervals", metric: "power_zones", platform_value: [55, 75], plan_value: [80, 90] });
  assert.equal(line, "intervals.icu has other running power zones than your plan");
});
