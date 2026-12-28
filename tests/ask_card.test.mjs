// The card under a question of the chat shows every value the yes carries out.
import assert from "node:assert/strict";
import test from "node:test";

import { askLines } from "../src/vibesynergy/portal/static/js/ask_card.js";

test("every value stands on its own line with its path", () => {
  assert.deepEqual(askLines({ rule_id: "X-1", change: { active: false, tags: ["a", "b"] }, note: "", none: {} }), [
    "rule_id: X-1",
    "change.active: false",
    'change.tags: ["a","b"]',
    "note: ",
    "none: {}",
  ]);
  assert.deepEqual(askLines(undefined), []);
});
