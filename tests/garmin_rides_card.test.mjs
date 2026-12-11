import assert from "node:assert/strict";
import test from "node:test";

import { icuRidesHtml } from "../src/vibesynergy/portal/static/js/settings_sources.js";

// #477: the indoor-rides switch on the intervals.icu card.

const BASE = { on: false, garmin_ready: true, sent: 0, skipped: 0, last: null, failure: null };

test("off by default, one line, details behind a tap", () => {
  const html = icuRidesHtml(BASE);
  assert.match(html, /name="garmin_rides"/);
  assert.doesNotMatch(html, /checked/);
  assert.match(html, /<details><summary>/);
  assert.doesNotMatch(html, /data-ride-remove/);
});

test("disabled with its reason while Garmin is not linked", () => {
  const html = icuRidesHtml({ ...BASE, garmin_ready: false });
  assert.match(html, /disabled/);
  assert.match(html, /Connect Garmin first/);
});

test("a failure is a quiet icon with a name, and the last ride can be removed", () => {
  const html = icuRidesHtml({
    ...BASE,
    on: true,
    sent: 3,
    skipped: 1,
    last: { id: "a1", name: "Example ride", at: "2026-12-09T19:30:00Z", removable: true },
    failure: { id: "a2", name: "x", at: null, error: "Garmin is down", removable: false },
  });
  assert.match(html, /checked/);
  assert.match(html, /role="img" aria-label="Last upload failed"/);
  assert.match(html, /Garmin is down/);
  assert.match(html, /data-ride-remove="a1"/);
});
