// Plan home (#247, phase 3): the closed row of a race or event says what it is in one line,
// and the shared Move / Skip control.
import assert from "node:assert/strict";
import test from "node:test";

globalThis.window ??= { addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) };
const { raceSummary } = await import("../src/vibesynergy/portal/static/js/race_events.js");
const { sessionEditHtml } = await import("../src/vibesynergy/portal/static/js/session_edit.js");

test("a race row sums up date, sport and distance", () => {
  const line = raceSummary({ kind: "race", date: "2027-04-11", sport: "run", distance_m: 10000 });
  assert.match(line, /11/);
  assert.match(line, /Running/);
  assert.match(line, /10 km$/);
  assert.equal(line.split(" · ").length, 3);
});

test("a race without sport or distance keeps only what it has", () => {
  assert.equal(raceSummary({ kind: "race", date: "2027-04-11" }).split(" · ").length, 1);
});

test("an event row names its kind and its days", () => {
  const line = raceSummary({ kind: "camp", date: "2027-05-03", end_date: "2027-05-09" });
  assert.match(line, /^Training camp · /);
  assert.match(line, / – /);
  assert.doesNotMatch(raceSummary({ kind: "holiday", date: "2027-05-03", end_date: "2027-05-03" }), / – /);
});

test("the Move / Skip control carries the session and never a day before today", () => {
  const html = sessionEditHtml("s<1>", "2026-12-05", "2026-12-03");
  assert.match(html, /data-move="s&lt;1&gt;"/);
  assert.match(html, /data-skip="s&lt;1&gt;"/);
  assert.match(html, /min="2026-12-03"/);
  assert.match(html, /value="2026-12-05"/);
});
