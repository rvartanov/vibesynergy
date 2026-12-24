// Which collapsibles are open is kept per screen (#960): the page and its tab, never the day,
// activity or article shown in it.
import assert from "node:assert/strict";
import test from "node:test";

import { asksForPart, screenOf } from "../src/vibesynergy/portal/static/js/open_parts.js";

test("a screen is the page and its tab", () => {
  const screen = (path) => screenOf({ name: path.split("/")[0], args: path.split("/").slice(1) });
  assert.equal(screen("dashboard"), "dashboard");
  assert.equal(screen("dashboard/2026-01-05"), "dashboard");
  assert.equal(screen("activity/strava:1234567"), "activity");
  assert.equal(screen("activity/example"), "activity");
  assert.equal(screen("planning/builder"), "planning/builder");
  assert.equal(screen("kb/article/easy-running"), "kb/article");
  assert.equal(screen("settings/data/sync"), "settings/data/sync");
});

test("a link to one part of the page is recognised", () => {
  assert.equal(asksForPart(new URLSearchParams("section=about")), true);
  assert.equal(asksForPart(new URLSearchParams("view=week&date=2026-01-05")), false);
  assert.equal(asksForPart(undefined), false);
});
