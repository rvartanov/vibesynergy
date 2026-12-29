import test from "node:test";
import assert from "node:assert/strict";

const { clashText } = await import("../src/vibesynergy/portal/static/js/plan_item.js");

test("a moved session says what it now meets, and nothing when it meets nothing", () => {
  assert.equal(clashText([]), "");
  const text = clashText([
    { kind: "same_sport", name: "Easy <run>", date: "2030-03-05" },
    { kind: "hard_near", name: "Hill repeats", date: "2030-03-06" },
  ]);
  assert.match(text, /Easy &lt;run&gt; is on that day too/);
  assert.match(text, /Hill repeats on .*06-03.* is hard too/);
});
