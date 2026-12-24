// The small form "What you can use" in the chat (#256): one change in the stored choice.
import assert from "node:assert/strict";
import test from "node:test";

import { applyChange, isStored } from "../src/vibesynergy/portal/static/js/equipment_card.js";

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
