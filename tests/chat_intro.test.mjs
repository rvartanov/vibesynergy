import assert from "node:assert/strict";
import test from "node:test";

import { introContent, pickExample } from "../src/vibesynergy/portal/static/js/chat_intro.js";

test("the intro has a lead, five groups with examples and a closing line", () => {
  const content = introContent((text) => text);
  assert.ok(content.lead && content.closing);
  assert.equal(content.groups.length, 5);
  for (const group of content.groups) {
    assert.ok(group.heading);
    assert.ok(group.examples.length >= 1 && group.examples.length <= 3);
  }
});

test("every text goes through the translator", () => {
  const content = introContent((text) => `<${text}>`);
  const all = [content.lead, content.closing, ...content.groups.flatMap((g) => [g.heading, ...g.examples])];
  assert.ok(all.every((text) => text.startsWith("<") && text.endsWith(">")));
});

test("an example fills an empty field and never replaces typed text", () => {
  assert.deepEqual(pickExample("", "Hoe sta ik ervoor?"), { value: "Hoe sta ik ervoor?", filled: true });
  assert.deepEqual(pickExample("  \n", "A"), { value: "A", filled: true });
  assert.deepEqual(pickExample(undefined, "A"), { value: "A", filled: true });
  assert.deepEqual(pickExample("mijn tekst", "A"), { value: "mijn tekst", filled: false });
});
