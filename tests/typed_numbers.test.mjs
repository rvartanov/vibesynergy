// Numbers as people type them (#1179): the region's thousands separator, decimals either way, and
// a question where a number can mean two things.
import assert from "node:assert/strict";
import test from "node:test";

import { fromInput, inputQuestion, numberQuestion, setLocalisation, typedNumber } from "../src/vibesynergy/portal/static/js/format.js";

const GEAR = { min: 50000, max: 99999000 };

test("a thousands separator of the region is read as thousands where the field can hold it", () => {
  setLocalisation({ region: "nl" });
  assert.equal(fromInput("distance", "5.000", null, GEAR), 5000000);
  assert.equal(fromInput("swimLeg", "1.500"), 1500);
  assert.equal(fromInput("elevation", "1.200"), 1200);
  assert.equal(typedNumber("1.234.567"), 1234567);
  assert.equal(typedNumber("1.234,5"), 1234.5);
  setLocalisation({ region: "us" });
  assert.equal(typedNumber("1,234.5"), 1234.5);
  assert.equal(typedNumber("1.234"), 1.234);
});

test("decimals keep working with both separators", () => {
  setLocalisation({ region: "nl" });
  for (const [text, value] of [["5,25", 5.25], ["72.5", 72.5], ["5,000", 5], ["0.500", 0.5], ["21,0975", 21.0975], ["", null]]) assert.equal(typedNumber(text), value, text);
  assert.equal(fromInput("weight", "72.500"), 72.5); // no one weighs 72500 kg
  assert.equal(fromInput("distance", "42.195"), 42195);
  assert.ok(Number.isNaN(typedNumber("abc")));
});

test("a number that can mean both is asked about, never guessed", () => {
  setLocalisation({ region: "nl" });
  assert.ok(Number.isNaN(typedNumber("1.234")));
  assert.match(numberQuestion("1.234"), /1234 .*1,234/);
  assert.ok(Number.isNaN(fromInput("distance", "1.500")));
  assert.match(inputQuestion("distance", "1.500"), /1500 .*1,5\?/);
  // Typed like the question says, it is clear.
  assert.equal(typedNumber("1234"), 1234);
  assert.equal(typedNumber("1,234"), 1.234);
  assert.equal(numberQuestion("1234"), "");
});
