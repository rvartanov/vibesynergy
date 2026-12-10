import assert from "node:assert/strict";
import test from "node:test";

import { ADJUST_KINDS, adjustLine, adjustText, askCoachText, isoWeek, repeatText, sessionText } from "../src/vibesynergy/portal/static/js/event_repeat.js";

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
});

// The maintainer's rule of 07-12-2026: after saving a camp, a challenge, a group training or a
// time not available, the AI coach can fit the weeks around it, on request.
test("the line and the request to fit the weeks around an event", () => {
  assert.equal(isoWeek("2027-01-04"), 1);
  assert.equal(isoWeek("2027-01-03"), 53);
  assert.equal(isoWeek("2026-12-31"), 53);
  assert.equal(isoWeek("2027-03-10"), 10);
  const camp = { id: "c1", kind: "camp", name: "Spring camp", date: "2027-03-10", end_date: "2027-03-16" };
  assert.equal(adjustLine(camp), "Your plan for week 10–11 can absorb this better.");
  assert.equal(
    adjustText(camp, "Training camp"),
    "Training camp \"Spring camp\" on Wed 10-03-2027 – Tue 16-03-2027. Please revise only week 10–11 of my plan for it, through a plan concept with a preview, and spread the load as evenly as possible within the method's rules.",
  );
  const walk = { id: "t1", kind: "tocht", name: "Long walk", date: "2027-05-08" };
  assert.equal(adjustLine(walk), "Your plan for week 18 can absorb this better.");
  const weekly = {
    id: "g1", kind: "group_training", name: "Track night", date: "2027-01-05", repeat: { byday: ["TU"] }, next: "2027-01-12",
    occurrences: ["2027-01-05", "2027-01-12", "2027-01-19", "2027-01-26", "2027-02-02", "2027-02-09"].map((date) => ({ id: `g1@${date}`, date })),
  };
  assert.match(adjustText(weekly, "Group training"), /on Tue 12-01-2027, Tue 19-01-2027, Tue 26-01-2027, Tue 02-02-2027\. Please revise only week 2–5 /);
  assert.deepEqual(ADJUST_KINDS, ["race", "camp", "tocht", "group_training", "unavailable"]);
});

// #424 part 2: a race saves at once too; the line names the weeks of its taper and recovery
// (``weeks``, from the KB on the server), and the request its date and priority.
test("the line and the request after a race", () => {
  const race = { id: "r1", kind: "race", name: "Spring 10K", date: "2027-04-11", priority: "B", weeks: { first: "2027-03-29", last: "2027-04-18" } };
  assert.equal(adjustLine(race), "Your plan for week 13–15 can absorb this better.");
  assert.equal(
    adjustText(race, "Race"),
    "Race \"Spring 10K\" on Sun 11-04-2027, priority B. Please revise only week 13–15 of my plan for it: the taper before it and the recovery after it, as the method gives them, through a plan concept with a preview.",
  );
  assert.match(adjustText({ ...race, priority: null, weeks: null }, "Race"), /priority not set\. Please revise only week 14 /);
});
