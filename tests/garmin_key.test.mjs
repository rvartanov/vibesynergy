import assert from "node:assert/strict";
import test from "node:test";

import { garminKeyHtml, trialHtml } from "../src/vibesynergy/portal/static/js/garmin_key.js";

test("without a key the card has the form and no test button", () => {
  const html = garminKeyHtml({ set: false, expires: null, days_left: null, trial: null });
  assert.match(html, /Not set/);
  assert.match(html, /name="garmin_key" type="password"/);
  assert.doesNotMatch(html, /data-test-garmin-key/);
});

test("a key that ends within a week asks for a new one", () => {
  const key = { set: true, expires: "2031-06-14", trial: null };
  assert.match(garminKeyHtml({ ...key, days_left: 7 }), /ends on 14-06-2031/);
  assert.match(garminKeyHtml({ ...key, days_left: -1 }), /has expired/);
  assert.doesNotMatch(garminKeyHtml({ ...key, days_left: 8 }), /ends on/);
});

test("the trial groups the kinds and says how far back", () => {
  const html = trialHtml({
    state: "done",
    results: {
      sleep: { state: "available", years: 5 },
      hrv: { state: "available", years: 1 },
      readiness: { state: "missing" },
      other_kind: { state: "unclear" },
    },
  });
  assert.match(html, /Sleep \(at least 5 years back\), HRV \(at least 1 year back\)/);
  assert.match(html, /Not found with this key:<\/strong> Training readiness/);
  assert.match(html, /other_kind/);
});

test("a stopped trial says why", () => {
  assert.match(trialHtml({ state: "stopped", reason: "rate_limit", results: {} }), /slow down/);
  assert.match(trialHtml({ state: "stopped", reason: "interrupted", results: {} }), /did not finish/);
  assert.equal(trialHtml(null), "");
});
