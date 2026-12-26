import assert from "node:assert/strict";
import test from "node:test";

import { fallbackHtml, fallbackText } from "../src/vibesynergy/portal/static/js/model_fallback.js";

test("a fallback says who failed, why, and who took over", () => {
  const over = { from: { provider: "anthropic", model: "made-up-1" }, to: { provider: "openai", model: "made-up-2" }, why: "busy" };
  assert.equal(fallbackText(over), "Anthropic (Claude) · made-up-1 gave an error (too busy, or over its limit). OpenAI · made-up-2 took over.");
  assert.match(fallbackText({ ...over, why: "new kind" }), /something went wrong there/);
  // The names are behind a tap.
  const [line, more] = fallbackHtml(over, "a").split("</summary>");
  assert.match(line, /too busy, or over its limit/);
  assert.doesNotMatch(line, /made-up|OpenAI|Anthropic/);
  assert.match(more, /made-up-1.*made-up-2/);
});
