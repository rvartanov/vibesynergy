import assert from "node:assert/strict";
import test from "node:test";

import { modelNote, reasoningSpec, resolveLevel } from "../src/vibesynergy/portal/static/js/model_picker.js";

const LEVELS = ["off", "low", "medium", "high", "xhigh", "max"];
const HINTS = [
  { provider: "anthropic", pattern: "^claude-haiku-4-5", kind: "budget", values: ["off", "low", "medium", "high"] },
  { provider: "anthropic", pattern: "^claude", kind: "effort", values: ["low", "medium", "high", "xhigh", "max"] },
  { provider: "openai", pattern: "^(o\\d|gpt-5)(?!.*-chat)", kind: "effort", values: ["low", "medium", "high"] },
];
const CATALOG = {
  anthropic: {
    source: "provider",
    models: [{ id: "claude-test-big-2", name: "Claude Test Big 2", reasoning: { kind: "effort", values: ["low", "high"] } }],
  },
  openai: { source: "fallback", models: [{ id: "gpt-5", name: "" }] },
};

test("the list decides, else the hints", () => {
  assert.deepEqual(reasoningSpec(CATALOG, HINTS, "anthropic", "claude-test-big-2").values, ["low", "high"]);
  assert.equal(reasoningSpec(CATALOG, HINTS, "anthropic", "claude-haiku-4-5-x").kind, "budget");
  assert.deepEqual(reasoningSpec(CATALOG, HINTS, "openai", "o9-mini").values, ["low", "medium", "high"]);
  assert.equal(reasoningSpec(CATALOG, HINTS, "openai", "gpt-5-chat-latest").kind, "none");
  assert.equal(reasoningSpec(CATALOG, HINTS, "local", "llama3.1").kind, "none");
});

test("a level is fitted like the server does", () => {
  const spec = { kind: "effort", values: ["low", "high"] };
  assert.equal(resolveLevel(spec, "medium", LEVELS), "low");
  assert.equal(resolveLevel(spec, "max", LEVELS), "high");
  assert.equal(resolveLevel(spec, "off", LEVELS), "low");
  assert.equal(resolveLevel({ kind: "none", values: [] }, "high", LEVELS), null);
});

test("the note names the model or says it left the list", () => {
  assert.deepEqual(modelNote(CATALOG, "anthropic", "claude-test-big-2"), { kind: "name", name: "Claude Test Big 2" });
  assert.equal(modelNote(CATALOG, "anthropic", "claude-gone-1").kind, "missing");
  assert.equal(modelNote(CATALOG, "openai", "gpt-typed").kind, ""); // the known list is no reference
});
