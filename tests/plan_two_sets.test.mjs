// A plan that would put the sessions of two plans in one week is refused in the reader's words.
import assert from "node:assert/strict";
import test from "node:test";

import { changeProblem, summaryText } from "../src/vibesynergy/portal/static/js/plan_preview.js";

const SAID = /^Nothing was changed: the week of .*18-01-2027 would get the sessions of two plans\. Your plan stays as it is\.$/;

test("the refusal names the week, with the date as the reader writes it", () => {
  const error = "nothing stored, the plan stays as it was: the week of 2027-01-18 would have the sessions of two plans";
  assert.match(summaryText({ plan: true, error, broken: true, broken_week: "2027-01-18" }), SAID);
  assert.match(changeProblem({ code: "plan_broken", message: error, english: error, values: { week: "2027-01-18" } }), SAID);
});
