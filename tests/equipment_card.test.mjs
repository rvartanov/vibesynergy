// The small form "What you can use" in the chat (#256): one change in the stored choice.
import assert from "node:assert/strict";
import test from "node:test";

import { applyChange, isStored, supersedes } from "../src/vibesynergy/portal/static/js/equipment_card.js";

const stored = { off: ["fins"], away: [{ item: "band", from: "2027-01-01", to: "2027-01-02" }], pool_m: 25 };
const week = { items: ["pool"], from: "2027-01-04", to: "2027-01-10" };

test("a period, for good, and back again", () => {
  const next = applyChange(stored, week);
  assert.deepEqual(next.away.at(-1), { item: "pool", from: "2027-01-04", to: "2027-01-10" });
  assert.deepEqual(next.off, ["fins"]);
  assert.deepEqual(applyChange(next, week), next);
  assert.deepEqual(applyChange(stored, { items: ["pool", "fins"] }).off, ["fins", "pool"]);
  assert.deepEqual(applyChange(stored, { items: ["fins", "band"], available: true }), { off: [], away: [] });
});

test("what is stored already", () => {
  assert.equal(isStored(stored, week), false);
  assert.equal(isStored({ ...stored, ...applyChange(stored, week) }, week), true);
  assert.equal(isStored(stored, { items: [], pool_m: 25 }), true);
  assert.equal(isStored(stored, { items: [], pool_m: 50 }), false);
});

test("a period takes the place of an overlapping one, so an absence can end sooner", () => {
  const long = { ...stored, ...applyChange(stored, week) };
  const shorter = { items: ["pool"], from: "2027-01-04", to: "2027-01-06" };
  assert.deepEqual(applyChange(long, shorter).away.filter((p) => p.item === "pool"), [{ item: "pool", from: "2027-01-04", to: "2027-01-06" }]);
  assert.equal(isStored(long, shorter), false);
  assert.deepEqual(applyChange(stored, { ...week, items: ["fins"] }).off, []);
  const later = { items: ["pool"], from: "2027-01-18", to: "2027-01-24" };
  assert.equal(applyChange(long, later).away.length, 3);
  assert.equal(supersedes(later, week), false); // two separate weeks are two forms
  assert.equal(supersedes(shorter, week), true);
  assert.equal(supersedes({ items: ["pool"], available: true }, week), true);
});
