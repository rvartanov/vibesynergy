import assert from "node:assert/strict";
import { test } from "node:test";
import { flagIsSaid } from "../src/vibesynergy/portal/static/js/plan_flags.js";

test("the notes about the whole season are shown with their own sentence (#969)", () => {
  for (const kind of ["minima", "recent_floor", "race_rhythm", "setting", "template_outlook", "template_unfit", "template_hours", "template_lighter_own", "template_threshold", "template_aim"]) {
    assert.equal(flagIsSaid({ kind, text: "Made-up line." }), true, kind);
    assert.equal(flagIsSaid({ kind }), false, `${kind} without a sentence`);
  }
});

test("the line about the goal is shown for a custom distance only", () => {
  const line = { kind: "goal_build", text: "Made-up line." };
  assert.equal(flagIsSaid({ ...line, custom_km: null }), false);
  assert.equal(flagIsSaid({ ...line, custom_km: { run: 12 } }), true);
});
