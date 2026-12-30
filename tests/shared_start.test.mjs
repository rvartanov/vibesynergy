// Where a share link opens (#1177): on its own content, and without tabs that cannot load.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { HOMES, REDIRECTS, sharedStart, startHasContent } from "../src/vibesynergy/portal/static/js/nav.js";

test("a link opens on what it shares", () => {
  assert.equal(sharedStart(["diary"]), "diary");
  assert.equal(sharedStart(["calendar"]), "dashboard"); // its races and events are there
  assert.equal(sharedStart(["calendar", "schedule"]), "schedule");
  assert.equal(sharedStart(["diary", "today"]), "dashboard");
  assert.equal(sharedStart(["activities", "diary"]), "activities");
});

test("the start page is offered only where it has something to show", () => {
  assert.equal(startHasContent(["diary"]), false);
  assert.equal(startHasContent(["diary"], true), true); // the check-in
  assert.equal(startHasContent(["calendar"]), true);
  assert.equal(startHasContent(["calendar", "schedule"]), false);
  assert.equal(startHasContent(["today"]), true);
});

test("Build a plan is on no share link", () => {
  const plan = HOMES.find((home) => home.id === "plan").tabs;
  assert.deepEqual(plan.find((tab) => tab.id === "builder").shares, []);
  assert.ok(plan.find((tab) => tab.id === "events").shares.includes("planning"));
});

test("a day link compares with the reader's own date, not the UTC date", (t) => {
  const zone = process.env.TZ;
  t.after(() => { if (zone === undefined) delete process.env.TZ; else process.env.TZ = zone; });
  t.mock.timers.enable({ apis: ["Date"], now: new Date("2027-03-10T23:30:00Z") });
  process.env.TZ = "Asia/Tokyo"; // there it is the 11th already
  assert.equal(REDIRECTS.day("", ["2027-03-11"]), "dashboard/2027-03-11");
  assert.equal(REDIRECTS.day("", ["2027-03-12"]), "schedule?view=day&date=2027-03-12");
});

test("the start page takes Monday from format.js", () => {
  const source = readFileSync(new URL("../src/vibesynergy/portal/static/js/pages/dashboard.js", import.meta.url), "utf8");
  assert.ok(!source.includes("getUTCDay"));
});
