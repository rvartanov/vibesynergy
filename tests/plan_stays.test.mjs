import assert from "node:assert/strict";
import { test } from "node:test";
import { changeProblem } from "../src/vibesynergy/portal/static/js/plan_preview.js";

test("a change the plan template cannot hold is refused in the athlete's own words", () => {
  const error = { code: "template_stays", message: "English", values: { text: "Made-up sentence." } };
  assert.equal(changeProblem(error), "Made-up sentence.");
});
