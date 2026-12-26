import test from "node:test";
import assert from "node:assert/strict";
import { fieldLines, isTyped, subject, summaryText } from "../src/vibesynergy/portal/static/js/chat_changes.js";

const entry = {
  kind: "activity",
  action: "change",
  name: "Synthetic run",
  date: "2030-03-03",
  fields: [{ field: "purpose", to: "coached_by_me" }, { field: "rpe", to: 6 }, { field: "insight", to: "rewrite" }],
};

test("an activity change names the activity and shows a new value without an old one", () => {
  assert.equal(subject(entry), "Synthetic run, 03-03-2030");
  assert.deepEqual(fieldLines(entry), ["purpose: Coached by me", "effort (RPE): 6", "public insight: being written again"]);
  assert.equal(subject({ kind: "activity" }), "An activity");
  assert.deepEqual(fieldLines({ fields: [{ field: "purpose", to: "auto" }] }), ["purpose: Automatic"]);
});

test("a route is called by its name", () => {
  assert.equal(subject({ kind: "route", name: "Sunday loop" }), "Route: Sunday loop");
  assert.equal(subject({ kind: "route" }), "A route");
  assert.equal(summaryText({ total: 2, counts: { route: 1, note: 1 } }), "2 changes made (routes: 1, diary notes: 1)");
});

test("a field with an old value still reads from and to", () => {
  assert.deepEqual(fieldLines({ fields: [{ field: "name", from: "A", to: "B" }] }), ["name: A → B"]);
  assert.equal(summaryText({ total: 2, counts: { activity: 1, note: 1 } }), "2 changes made (activities: 1, diary notes: 1)");
});

test("limits, settings, the season plan, a check-in and a comment read as themselves", () => {
  assert.equal(subject({ kind: "limit", text: "no jumping for now" }), "“no jumping for now”");
  assert.equal(subject({ kind: "limit" }), "A limit");
  assert.equal(subject({ kind: "settings" }), "The plan settings");
  assert.equal(subject({ kind: "plan" }), "The season plan");
  assert.equal(subject({ kind: "checkin", date: "2030-03-04" }), "Check-in, 04-03-2030");
  assert.equal(subject({ kind: "night" }), "Sleep measurement");
  assert.equal(subject({ kind: "comment" }), "A comment");
});

test("a measurement and an activity from his own words show their values", () => {
  const measured = { kind: "measurement", date: "2030-03-04", fields: [
    { field: "weight_kg", to: 75.2 }, { field: "blood_pressure", to: "122/78" }, { field: "pulse", to: 52 }, { field: "body.girth.waist", to: 81.5 },
  ] };
  assert.equal(subject(measured), "Measurement, 04-03-2030");
  assert.deepEqual(fieldLines(measured).map((l) => l.replace(",", ".")), ["Weight: 75.2 kg", "Blood pressure: 122/78 mmHg", "Pulse: 52 bpm", "Waist: 81.5 cm"]);
  assert.deepEqual(fieldLines({ fields: [{ field: "minutes", to: 40 }] }), ["Duration: 40 min"]);
  assert.ok(isTyped("manual-1") && !isTyped(12));
});
