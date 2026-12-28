// What the chat shows under the question whether an activity may be published (#995).
import assert from "node:assert/strict";
import { test } from "node:test";
import { offerOpen, publishView } from "../src/vibesynergy/portal/static/js/publish_card.js";

const offer = { preview_version: "v1" };

test("the exact text shows only for the version the question is about", () => {
  assert.equal(publishView(offer, { state: "ready", preview_version: "v1", description: "10 km" }).text, "10 km");
  assert.equal(publishView(offer, { state: "ready", preview_version: "v2", description: "11 km" }).text, null);
  assert.equal(publishView(offer, { state: "blocked" }).text, null);
  assert.equal(publishView(offer, { state: "ready", already_published: true, preview_version: "v1" }).text, null);
  const along = { version: "a1", texts: { public: "Nice loop" } };
  const now = { state: "ready", preview_version: "v1", description: "10 km" };
  assert.equal(publishView(offer, { ...now, along }).text, null); // his own text joined later
  assert.deepEqual(publishView({ ...offer, along: "a1" }, { ...now, along }).along, along.texts);
});

test("no text is read for an answer whose yes no longer counts", () => {
  const now = Date.parse("2030-01-02T12:00:00Z");
  const message = { role: "assistant", status: "done", updated_at: "2030-01-02T11:00:00+00:00" };
  assert.equal(offerOpen(message, now), true);
  assert.equal(offerOpen({ ...message, updated_at: "2030-01-01T23:00:00+00:00" }, now), false);
  assert.equal(offerOpen({ ...message, status: "stopped" }, now), false);
  assert.equal(offerOpen({ ...message, role: "user" }, now), false);
});
