import assert from "node:assert/strict";
import test from "node:test";

import { cleanSpeech, pieces, speakable, speechTag } from "../src/vibesynergy/portal/static/js/speech.js";

test("speech is off by default and an unknown value is the default", () => {
  const plain = { on: false, listen: "device", read: "device", auto: true, language: "auto", pace: "1", voice: "", serviceVoice: "marin", listenModel: "", captionModel: "", readModel: "" };
  assert.deepEqual(cleanSpeech(null), plain);
  assert.deepEqual(cleanSpeech({ on: "yes", read: "someone", pace: 9, language: "xx", voice: 3 }), plain);
  assert.equal(cleanSpeech({ on: true, auto: false }).auto, false);
  const chosen = cleanSpeech({ listenModel: "model-b", captionModel: "off", readModel: "<b>" });
  assert.deepEqual([chosen.listenModel, chosen.captionModel, chosen.readModel], ["model-b", "off", ""]);
});

test("an answer is read as sentences, without the marks of the card", () => {
  const text = "# Today\nA **quiet** day.\n\n## Do\n- Ride 1 hour\n- ! Drink [enough](#/x)";
  assert.equal(speakable(text), "Today. A quiet day. Do. Ride 1 hour. Drink enough.");
  assert.equal(speakable(""), "");
});

test("a long answer is read in pieces of whole sentences and loses nothing", () => {
  const text = "Ride 1.5 hours today. ".repeat(30).trim();
  const parts = pieces(text, 100);
  assert.ok(parts.length > 1 && parts.every((part) => part.length <= 100 && part.endsWith("today.")));
  assert.equal(parts.join(" "), text);
  const long = "word ".repeat(80).trim();
  assert.equal(pieces(long, 100).join(" "), long);
  assert.equal(pieces("x".repeat(250), 100).join(""), "x".repeat(250));
});

test("the spoken language follows the app unless it is chosen", () => {
  assert.equal(speechTag("auto", "nl"), "nl-NL");
  assert.equal(speechTag("en", "nl"), "en-GB");
});
