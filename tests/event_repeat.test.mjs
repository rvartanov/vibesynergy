import assert from "node:assert/strict";
import test from "node:test";

import { askCoachText, repeatText, sessionText, workoutDraft } from "../src/vibesynergy/portal/static/js/event_repeat.js";

// #424: the Repeat row's summary says the pattern in plain words, dates as dd-mm-yyyy.
test("the repeat pattern in words", () => {
  assert.equal(repeatText(null), "Does not repeat");
  assert.equal(repeatText({ byday: [] }), "Does not repeat");
  assert.equal(repeatText({ byday: ["TU"], interval: 1 }), "Every Tuesday");
  assert.equal(repeatText({ byday: ["TU", "TH"], interval: 1 }), "Every week on Tue, Thu");
  assert.equal(repeatText({ byday: ["SA"], interval: 2, until: "2027-06-26" }), "Every 2 weeks on Sat until 26-06-2027");
});

test("the workout's state and the words for the AI coach", () => {
  assert.equal(sessionText(null), "None");
  assert.equal(sessionText({ sport: "run", duration_min: 60, state: "empty" }), "Running · 60 min · not made yet");
  assert.equal(sessionText({ sport: "ride", duration_min: 90, state: "filled" }), "Cycling · 90 min · made");
  const item = { name: "Run group training", date: "2027-01-05", session: { sport: "run", duration_min: 60 } };
  assert.equal(askCoachText(item), "Make the workout for Run group training on Tue 05-01-2027: Running, 60 minutes.");
  assert.equal(workoutDraft(item), "Run group training\n\n- 60m");
});
