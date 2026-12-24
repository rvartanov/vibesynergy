// What the chat shows under the question whether an activity may be published (#995).
import assert from "node:assert/strict";
import { test } from "node:test";
import { publishView } from "../src/vibesynergy/portal/static/js/publish_card.js";

const offer = { preview_version: "v1" };

test("the exact text shows only for the version the question is about", () => {
  assert.equal(publishView(offer, { state: "ready", preview_version: "v1", description: "10 km" }).text, "10 km");
  assert.equal(publishView(offer, { state: "ready", preview_version: "v2", description: "11 km" }).text, null);
  assert.equal(publishView(offer, { state: "blocked" }).text, null);
  assert.equal(publishView(offer, { state: "ready", already_published: true, preview_version: "v1" }).text, null);
});
