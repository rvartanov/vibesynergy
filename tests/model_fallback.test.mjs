import assert from "node:assert/strict";
import test from "node:test";

import { fallbackHtml, fallbackText } from "../src/vibesynergy/portal/static/js/model_fallback.js";

test("a fallback says who failed, why, and who took over", () => {
  const over = { from: { provider: "anthropic", model: "made-up-1" }, to: { provider: "openai", model: "made-up-2" }, why: "busy" };
  assert.equal(fallbackText(over), "made-up-1 gave an error (too busy, or over its limit). made-up-2 took over.");
  assert.match(fallbackText({ ...over, why: "new kind" }), /something went wrong there/);
  // The names are behind a tap.
  const [line, more] = fallbackHtml(over, "a").split("</summary>");
  assert.match(line, /too busy, or over its limit/);
  assert.doesNotMatch(line, /made-up|OpenAI|Anthropic/);
  assert.match(more, /made-up-1.*made-up-2/);
});

test("behind the tap: the code, the limit of the app, and that the fallback costs money", () => {
  const over = { from: { provider: "openai", model: "a" }, to: { provider: "anthropic", model: "b" }, why: "limit", code: "subscription_sharing_usage_limit_exceeded", paid: true };
  const [line, more] = fallbackHtml(over, "a").split("</summary>");
  assert.match(line, /the usage limit is reached/);
  assert.match(more, /each linked app.*paid per use.*subscription_sharing_usage_limit_exceeded/);
  // A run from before keeps its plain line.
  assert.doesNotMatch(fallbackHtml({ ...over, code: undefined, paid: undefined, why: "busy" }, "a"), /undefined|code:/);
});
