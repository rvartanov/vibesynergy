import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { changeEntryHtml } from "../src/vibesynergy/portal/static/js/change_entry.js";

const field = (name) => ({ field: name, type: "text", lines: [{ op: "add", text: "TEST-01" }] });
const entry = (name) => ({ subject: "kb_change", id: 1, title: "Note", diff: { kind: "lines", fields: [field(name)] } });

test("a changed departure marker has a label, not the name of its database field", () => {
  const html = changeEntryHtml(entry("departs_from"));
  assert.match(html, /<p class="sub">Departs from<\/p>/);
  assert.doesNotMatch(html, /departs_from/);
});

test("every field a note change can hold has a label", () => {
  const source = readFileSync(new URL("../src/vibesynergy/query/kb_notes.py", import.meta.url), "utf8");
  const names = [...source.matchAll(/"field": "(\w+)"/g)].map((found) => found[1]);
  assert.ok(names.length >= 2);
  for (const name of names) assert.doesNotMatch(changeEntryHtml(entry(name)), new RegExp(`>${name}<`));
});
