import test from "node:test";
import assert from "node:assert/strict";

const { ILLNESSES, sayBoxHtml } = await import("../src/vibesynergy/portal/static/js/say_box.js");

const box = sayBoxHtml({ id: "say", attr: "data-say-box", today: "2030-03-04", label: "Say it", placeholder: "e.g. x", submit: "Add" });

test("the say-it box is one text field with the two chips and a live status", () => {
  assert.equal((box.match(/<textarea/g) || []).length, 1);
  assert.match(box, /data-ill-open/);
  assert.match(box, /data-hurts/);
  assert.match(box, /role="status" aria-live="polite" data-say-status/);
  assert.match(box, /for="say-text"/);
});

test("every illness is a choice behind the I'm ill chip, with a since date that is not in the future", () => {
  for (const [key] of ILLNESSES) assert.match(box, new RegExp(`data-ill-choice="${key}"`));
  assert.match(box, /name="since" value="2030-03-04" max="2030-03-04"/);
});

test("the box escapes what it is given", () => {
  const html = sayBoxHtml({ id: "x", attr: "data-x", today: "2030-03-04", label: 'a"b', placeholder: "<i>", submit: "Go" });
  assert.doesNotMatch(html, /<i>/);
  assert.match(html, /aria-label="a&quot;b"/);
});

test("without chips the box is the text field and Send alone, as in Quick add", () => {
  const html = sayBoxHtml({ id: "qa", attr: "data-say-box", today: "2030-03-04", label: "Say it", placeholder: "e.g. x", submit: "Send", chips: false });
  assert.equal((html.match(/<textarea/g) || []).length, 1);
  assert.doesNotMatch(html, /data-ill|data-hurts|name="since"/);
  assert.match(html, /for="qa-text"/);
  assert.match(html, /role="status" aria-live="polite" data-say-status/);
});
