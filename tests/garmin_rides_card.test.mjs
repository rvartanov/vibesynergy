import assert from "node:assert/strict";
import test from "node:test";

import { icuRidesHtml } from "../src/vibesynergy/portal/static/js/settings_sources.js";
import { sendMissingHtml } from "../src/vibesynergy/portal/static/js/settings_sync.js";

// #559: "Send missing activities" on the publication card, and its one line on the
// intervals.icu card.

const BASE = {
  target: "garmin", on: false, since: null, garmin_ready: true, sent: 0, skipped: 0, failure: null, items: [],
};

test("only Garmin is shown, off by default, the list behind a tap", () => {
  const html = sendMissingHtml([BASE]);
  assert.match(html, /name="sync_target" value="garmin"/);
  assert.doesNotMatch(html, /checked/);
  assert.match(html, /<details><summary>/);
  assert.equal(sendMissingHtml([]), "");
});

test("disabled with its reason while Garmin is not linked", () => {
  const html = sendMissingHtml([{ ...BASE, garmin_ready: false }]);
  assert.match(html, /disabled/);
  assert.match(html, /Connect Garmin first/);
});

test("on: the quiet line has the since date and the counts; the list has state and undo", () => {
  const html = sendMissingHtml([{
    ...BASE,
    on: true,
    since: "2026-12-09T08:00:00Z",
    sent: 3,
    skipped: 2,
    failure: { id: "a2", error: "Garmin is down" },
    items: [
      { id: "a1", name: "Example ride", source: "intervals_icu", state: "sent", at: "2026-12-09T19:30:00Z", removable: true },
      { id: "strava:1", name: "Example run", source: "strava", state: "no_file", at: "2026-12-10T07:00:00Z", removable: false },
    ],
  }]);
  assert.match(html, /checked/);
  assert.match(html, /09-12-2026 · 3 sent · 2 skipped/);
  assert.match(html, /data-ride-remove="a1"/);
  assert.doesNotMatch(html, /data-ride-remove="strava:1"/);
  assert.match(html, /No original file/);
  assert.match(html, /role="img" aria-label="Last upload failed"/);
  assert.match(html, /Garmin is down/);
});

test("the intervals.icu card has one line that links to the new place", () => {
  assert.match(icuRidesHtml(true), /Missing activities go to Garmin: on[\s\S]*href="#\/settings\/sync"/);
  assert.match(icuRidesHtml(false), /Garmin: off/);
  assert.equal(icuRidesHtml(undefined), "");
});

test("Strava-only activities: a second box, off by default, only with the switch on", () => {
  const off = sendMissingHtml([BASE]);
  assert.match(off, /name="sync_target_strava" value="garmin"[^>]*disabled/);
  assert.match(off, /Strava&#39;s API terms limit passing its data on/);
  const on = sendMissingHtml([{ ...BASE, on: true, since: "2026-12-09T08:00:00Z" }]);
  assert.doesNotMatch(on, /name="sync_target_strava"[^>]*(checked|disabled)/);
  const both = sendMissingHtml([{ ...BASE, on: true, strava: true, since: "2026-12-09T08:00:00Z" }]);
  assert.match(both, /name="sync_target_strava"[^>]* checked/);
});
