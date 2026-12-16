import assert from "node:assert/strict";
import test from "node:test";

import { icuRidesHtml } from "../src/vibesynergy/portal/static/js/settings_sources.js";
import { sendMissingHtml } from "../src/vibesynergy/portal/static/js/settings_sync.js";

// #559: "Send missing activities" on the publication card, and its one line on the
// intervals.icu card.

const BASE = {
  target: "garmin", on: false, since: null, ready: true, sent: 0, skipped: 0, failure: null, items: [],
};

test("Garmin is shown, off by default, the list behind a tap", () => {
  const html = sendMissingHtml([BASE]);
  assert.match(html, /name="sync_target" value="garmin"/);
  assert.doesNotMatch(html, /checked/);
  assert.match(html, /<details><summary>/);
  assert.equal(sendMissingHtml([]), "");
});

test("disabled with its reason while Garmin is not linked", () => {
  const html = sendMissingHtml([{ ...BASE, ready: false }]);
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

// Step 2: Strava as a target.
const STRAVA = {
  target: "strava", on: false, since: null, ready: true, blocked: null, sent: 0, skipped: 0, failure: null, items: [],
};

test("Strava is its own row with its own switch, off by default", () => {
  const html = sendMissingHtml([BASE, STRAVA]);
  assert.match(html, /name="sync_target" value="strava"/);
  assert.match(html, /Send activities that are missing on Strava/);
  assert.equal((html.match(/data-send-missing data-target=/g) || []).length, 2);
  assert.doesNotMatch(sendMissingHtml([STRAVA]), /sync_target_strava/);
  assert.doesNotMatch(sendMissingHtml([STRAVA]), /checked|disabled/);
});

test("Strava greyed with its reason: not connected, or no permission with the button", () => {
  const none = sendMissingHtml([{ ...STRAVA, ready: false, blocked: "not_connected" }]);
  assert.match(none, /disabled/);
  assert.match(none, /Connect Strava first/);
  assert.doesNotMatch(none, /data-grant-strava/);
  const noWrite = sendMissingHtml([{ ...STRAVA, ready: false, blocked: "no_write" }]);
  assert.match(noWrite, /disabled/);
  assert.match(noWrite, /Strava needs permission to add activities/);
  assert.match(noWrite, /<button[^>]*data-grant-strava[^>]*>Allow adding activities<\/button>/);
});

test("Strava list: its own state words, Undo only for what was sent", () => {
  const html = sendMissingHtml([{
    ...STRAVA,
    on: true,
    since: "2026-12-09T08:00:00Z",
    sent: 1,
    skipped: 1,
    items: [
      { id: "garmin:9001", name: "Example ride", source: "garmin", state: "sent", at: "2026-12-09T19:30:00Z", removable: true },
      { id: "files:2", name: "Example run", source: "files", state: "skipped", at: "2026-12-10T07:00:00Z", removable: false },
    ],
  }]);
  assert.match(html, /data-ride-remove="garmin:9001" data-target="strava">Undo</);
  assert.doesNotMatch(html, /data-ride-remove="files:2"/);
  assert.match(html, /Strava already has it/);
  assert.doesNotMatch(html, /Remove from Garmin/);
});

// Step 3: intervals.icu as a target.
const ICU = {
  target: "intervals", on: false, since: null, ready: true, blocked: null, sent: 0, skipped: 0, failure: null, items: [],
};

test("intervals.icu is its own row, greyed with its reason, Undo deletes there", () => {
  const html = sendMissingHtml([BASE, STRAVA, ICU]);
  assert.match(html, /name="sync_target" value="intervals"/);
  assert.match(html, /Send activities that are missing on intervals\.icu/);
  assert.equal((html.match(/data-send-missing data-target=/g) || []).length, 3);
  const none = sendMissingHtml([{ ...ICU, ready: false, blocked: "not_connected" }]);
  assert.match(none, /disabled/);
  assert.match(none, /Connect intervals\.icu first/);
  const list = sendMissingHtml([{
    ...ICU, on: true, since: "2026-12-09T08:00:00Z", sent: 1,
    items: [{ id: "garmin:9001", name: "Example ride", source: "garmin", state: "sent", at: "2026-12-09T19:30:00Z", removable: true }],
  }]);
  assert.match(list, /data-ride-remove="garmin:9001" data-target="intervals">Remove from intervals\.icu</);
});
