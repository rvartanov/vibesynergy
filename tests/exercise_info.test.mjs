import assert from "node:assert/strict";
import test from "node:test";

import { explanationHtml, marksHtml, normalize, picturesHtml, resolveExercise } from "../src/vibesynergy/portal/static/js/exercise_info.js";

// The shape /api/exercises/library sends (exercise_library.portal), made up.
const ENTRY = {
  id: "plank",
  name: "Forearm plank",
  summary: "A firm trunk.",
  cue: "Line from head to heels <b>",
  steps: ["Lie on your front.", "Lift."],
  mistakes: ["Sagging hips."],
  lighter: "On your knees.",
  harder: "Lift a foot.",
  careful: "Back pain: shorter holds.",
  area: "trunk",
  equipment: "mat",
};
const LIBRARY = {
  entries: { plank: ENTRY, single_leg_balance: { ...ENTRY, id: "single_leg_balance" } },
  codes: { "PLANK/PLANK": "plank" },
  names: [
    ["op een been staan", "single_leg_balance"],
    ["plank", "plank"],
  ],
  no_code: ["cooldown", "rest", "timed", "warmup"],
};

test("names compare without case, accents or extra spaces, as the server does", () => {
  assert.equal(normalize("  Op  één Been staan "), "op een been staan");
});

test("a line resolves by its Garmin code, else by the start of its label at a word boundary", () => {
  assert.equal(resolveExercise(LIBRARY, "PLANK/PLANK", "whatever")?.id, "plank");
  assert.equal(resolveExercise(LIBRARY, "timed", "Op één been staan: knie licht gebogen")?.id, "single_leg_balance");
  assert.equal(resolveExercise(LIBRARY, "timed", "Planken op een bal"), null);
  assert.equal(resolveExercise(LIBRARY, "timed", "Plank"), LIBRARY.entries.plank);
  assert.equal(resolveExercise(LIBRARY, "UNKNOWN/CODE", ""), null);
  assert.equal(resolveExercise(null, "PLANK/PLANK", "Plank"), null);
});

test("the explanation puts the cue first and escapes everything", () => {
  const html = explanationHtml(ENTRY);
  assert.ok(html.startsWith('<p class="exercise-cue"><b>Key point:</b> Line from head to heels &lt;b&gt;</p>'));
  assert.match(html, /<ol><li>Lie on your front\.<\/li><li>Lift\.<\/li><\/ol>/);
  assert.match(html, /<dt>Easier<\/dt><dd>On your knees\.<\/dd><dt>Harder<\/dt><dd>Lift a foot\.<\/dd><dt>Take care<\/dt>/);
  assert.doesNotMatch(html, /<b>$|<script/);
});

test("pictures wait for the row to open, in a fixed box, with alt text and one credit line with the licence", () => {
  const set = { id: "example", licence: "CC BY-SA 4.0", licence_url: "https://example.test/licence" };
  const pictures = [
    { src: "exercises/pictures/example/plank-1.svg", alt: "Start <position>", credit: "Drawing: A" },
    { src: "exercises/pictures/example/plank-2.svg", alt: "End", credit: "Drawing: A" },
  ];
  const html = explanationHtml({ ...ENTRY, pictures }, set);
  assert.ok(html.startsWith('<p class="exercise-cue">'), "the cue stays first");
  assert.equal((html.match(/<img /g) || []).length, 2);
  assert.match(html, / data-src="api\/exercises\/pictures\/example\/plank-1\.svg" alt="Start &lt;position&gt;" width="160" height="160">/);
  assert.doesNotMatch(html, / src=|loading=/, "nothing is fetched for a closed row");
  assert.match(html, /data-count="2"/);
  assert.match(html, /<figcaption class="sub">Pictures: Drawing: A · <a href="https:\/\/example\.test\/licence" target="_blank" rel="noopener noreferrer">CC BY-SA 4\.0<\/a><\/figcaption>/);
  assert.ok(html.indexOf("exercise-pictures") < html.indexOf("<ol>"), "pictures come before the steps");
});

test("without pictures there is no figure", () => {
  assert.doesNotMatch(explanationHtml({ ...ENTRY, pictures: [] }, null), /<figure|<img/);
  assert.equal(picturesHtml(undefined, null), "");
  assert.match(picturesHtml([{ src: "x.svg", alt: "x", credit: "C" }], { licence: "CC0" }), /Picture: C · CC0<\/figcaption>/);
});

test("a closed row shows a symbol for the explanation and, when there are any, for the pictures", () => {
  assert.equal(marksHtml(null), "");
  const plain = marksHtml({ cue: "c", steps: [], mistakes: [] });
  assert.match(plain, /data-mark="explain"/);
  assert.doesNotMatch(plain, /data-mark="pictures"/);
  assert.match(plain, /<span class="visually-hidden">Explanation<\/span>/);
  assert.match(plain, /aria-hidden="true"/);
  const both = marksHtml({ cue: "c", pictures: [{ src: "x", alt: "y" }] });
  assert.match(both, /data-mark="pictures"[^>]*title="Pictures"/);
});
