// The small form "What you can use" in the chat (#256): one change in the stored choice.
import assert from "node:assert/strict";
import test from "node:test";

import { applyChange, isStored, sameEffect, standing, supersedes } from "../src/vibesynergy/portal/static/js/equipment_card.js";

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

test("available again ends the absence it names and leaves a separate later one", () => {
  const now = { item: "pool", from: "2027-01-04", to: "2027-01-10" };
  const holiday = { item: "pool", from: "2027-02-01", to: "2027-02-07" };
  const again = { items: ["pool"], available: true, ends: [now] };
  assert.deepEqual(applyChange({ off: ["pool"], away: [now, holiday] }, again), { off: [], away: [holiday] });
  assert.equal(isStored({ off: [], away: [holiday] }, again), true);
  // Made longer elsewhere since: still the same absence.
  assert.deepEqual(applyChange({ off: [], away: [{ ...now, to: "2027-01-17" }, holiday] }, again).away, [holiday]);
});

test("a period stored elsewhere since the form was drawn is noticed", () => {
  const change = { items: ["pool"], from: "2027-01-08", to: "2027-01-10" };
  const drawn = { off: [], away: [] };
  const longer = { off: [], away: [{ item: "pool", from: "2027-01-08", to: "2027-01-17" }] };
  assert.equal(sameEffect(drawn, longer, change), false);
  assert.equal(sameEffect(drawn, { off: ["fins"], away: [{ item: "band", from: "2027-01-08", to: "2027-01-17" }] }, change), true);
});

test("a newer form without the pool's length leaves that of the older one", () => {
  const both = { ...week, pool_m: 50 };
  const dates = { ...week, to: "2027-01-08" };
  assert.deepEqual(standing(both, [dates]), { items: [], pool_m: 50 });
  assert.equal(standing(both, [{ ...dates, pool_m: 50 }]), null);
  assert.equal(standing(week, [dates]), null);
  assert.equal(standing(both, []), both);
});

test("a later form with only the length of the pool has the last word on that length", () => {
  const both = { ...week, pool_m: 50 };
  const shorter = { ...week, to: "2027-01-08" };
  const length = { items: [], pool_m: 25 };
  assert.equal(standing(both, [shorter, length]), null);
  assert.deepEqual(standing(both, [length]), week);
  assert.equal(standing({ items: [], pool_m: 50 }, [length]), null);
  assert.deepEqual(standing(length, [week]), length);
});
