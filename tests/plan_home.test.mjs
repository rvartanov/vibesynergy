// Plan home (#247, phase 3; #424 phase b): a race card says what it is in one line,
// and the shared Move / Skip control.
import assert from "node:assert/strict";
import test from "node:test";

globalThis.window ??= { addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) };
const { raceLine, KIND_LABELS, ITEM_KINDS } = await import("../src/vibesynergy/portal/static/js/calendar_item.js");
const { sessionEditHtml } = await import("../src/vibesynergy/portal/static/js/session_edit.js");

test("a race card sums up date, place or distance and goal time (#424 phase b)", () => {
  const line = raceLine({ kind: "race", date: "2027-04-11", distance_m: 10000, goal_time: "0:45:00" });
  assert.match(line, /11/);
  assert.match(line, /10 km/);
  assert.match(line, /0:45:00$/);
  assert.equal(line.split(" · ").length, 3);
});

test("a race without a goal time says so", () => {
  assert.match(raceLine({ kind: "race", date: "2027-04-11" }), /no goal time$/);
});

test("the stored kind other is called a Note and is the last kind to pick", () => {
  assert.equal(KIND_LABELS.other, "Note");
  assert.equal(ITEM_KINDS.at(-1), "other");
  assert.ok(!ITEM_KINDS.includes("race"));
});

test("the Move / Skip control carries the session and never a day before today", () => {
  const html = sessionEditHtml("s<1>", "2026-12-05", "2026-12-03");
  assert.match(html, /data-move="s&lt;1&gt;"/);
  assert.match(html, /data-skip="s&lt;1&gt;"/);
  assert.match(html, /min="2026-12-03"/);
  assert.match(html, /value="2026-12-05"/);
});
