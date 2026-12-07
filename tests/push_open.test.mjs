// The page side of a tapped push notification (#262) and the data time of the header (#271).
import assert from "node:assert/strict";
import test from "node:test";

import { dataFreshness } from "../src/vibesynergy/portal/static/js/data_freshness.js";
import { openPushTarget, pushRoute } from "../src/vibesynergy/portal/static/js/push_open.js";

const ORIGIN = "https://portal.example";

test("only the portal's own #/ pages are push targets", () => {
  assert.equal(pushRoute(`${ORIGIN}/#/coach/methods/evidence-recovery`, ORIGIN), "#/coach/methods/evidence-recovery");
  assert.equal(pushRoute("/#/inbox", ORIGIN), "#/inbox");
  assert.equal(pushRoute("https://elsewhere.example/#/inbox", ORIGIN), null);
  assert.equal(pushRoute(`${ORIGIN}/other#/inbox`, ORIGIN), null);
  assert.equal(pushRoute(`${ORIGIN}/`, ORIGIN), null);
  assert.equal(pushRoute("javascript:alert(1)", ORIGIN), null);
});

test("opening a target sets the hash, once", () => {
  const win = { location: { origin: ORIGIN, hash: "#/dashboard" } };
  assert.equal(openPushTarget(`${ORIGIN}/#/coach/report/12`, win), true);
  assert.equal(win.location.hash, "#/coach/report/12");
  assert.equal(openPushTarget("https://elsewhere.example/#/x", win), false);
  assert.equal(win.location.hash, "#/coach/report/12");
});

const HOUR = 3_600_000;
const now = Date.parse("2026-12-05T20:00:00Z");
const ago = (hours) => new Date(now - hours * HOUR).toISOString();

test("the data time is the newest sync; a live source far behind is named", () => {
  const fresh = dataFreshness({ garmin: ago(1), withings: ago(30) }, now);
  assert.equal(fresh.newest, ago(1));
  assert.equal(fresh.stale?.source, "withings");
  const none = dataFreshness({ garmin: ago(2), strava: ago(5) }, now);
  assert.equal(none.stale, null);
  const worst = dataFreshness({ garmin: ago(7), strava: ago(9), files: ago(500) }, now);
  assert.deepEqual(worst.stale, { source: "strava", hours: 9 });
  assert.deepEqual(dataFreshness({}, now), { newest: null, stale: null });
  assert.deepEqual(dataFreshness(undefined, now), { newest: null, stale: null });
});
