// Where a share link opens (#1177): on its own content, and without tabs that cannot load.
import assert from "node:assert/strict";
import { test } from "node:test";
import { HOMES, sharedStart, startHasContent } from "../src/vibesynergy/portal/static/js/nav.js";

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
