import assert from "node:assert/strict";
import test from "node:test";

import { hardestFeel, plainName, readHtml, readLine, readWorkout, setReading } from "../src/vibesynergy/portal/static/js/workout_read.js";
import { workoutHtml } from "../src/vibesynergy/portal/static/js/workout_text.js";

const FEEL = {
  effort: [2, 3, 5, 7, 8, 9, 10],
  other_from_s: 180,
  words: { en: ["easy", "easy", "brisk", "firm", "hard", "very hard", "all out"] },
  talk: { en: ["easy talk", "full sentences", "short sentences", "a few words", "no talk", "no talk", "no talk"] },
};
const UPPER = {
  pct_lthr: { run: [85, 89, 94, 99, 102, 106] },
  pct_ftp: { bike: [55, 75, 90, 105, 120, 150] },
  pct_pace: { run: [77.5, 87.7, 94.3, 99, 103.1, 111.1] },
};
const HR = [[null, 135], [136, 143], [144, 151], [152, 159], [160, 164], [165, 171], [172, null]].map(([low, high]) => ({ low, high }));
const PACE = [[null, 390], [390, 340], [340, 320], [320, 300], [300, 290], [290, 270], [270, null]].map(([slow, fast]) => ({ slow, fast }));
const OWN = { run: { lthr: 160, pace: 303, zones: { hr: HR, pace: PACE } } };
const RUN = `Only when recovered.

Warmup
- 15m Z1 HR intensity=warmup

Main set 4x
- 8m 95-100% LTHR
- 2m Z1 HR intensity=recovery

Cooldown
- 10m Z1 HR intensity=cooldown`;
const text = (html) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
const set = (own = {}) => setReading({ feel: FEEL, upper_pct: UPPER, own });

test("a workout reads as what to do, how it feels and your own numbers", () => {
  set(OWN);
  const html = readHtml(RUN, "Run");
  assert.match(text(html), /15 min Easy running to warm up Feel 2 of 10, easy talk · under 136 beats a minute/);
  assert.match(text(html), /4 times 8 min firm, then 2 min easy jogging Feel 7 of 10, a few words · 152 to 160 beats a minute · 5:00 to 5:20 per km/);
  assert.equal((html.match(/<i class="wr-z/g) || []).length, 10);
  assert.match(html, /<i class="wr-z4" style="flex:480">/);
  assert.equal(readLine(RUN, "Run"), "15 min easy running to warm up · 4 times 8 min firm · 10 min easy running to cool down");
  assert.equal(hardestFeel(RUN, "Run"), "Feel 7 of 10");
});

test("without zones only the feel shows, and the plan's own notation stays behind a tap", () => {
  set();
  assert.doesNotMatch(readHtml(RUN, "Run"), /beats|per km|LTHR/);
  assert.match(workoutHtml(RUN, "Run"), /<details class="wr-plan"><summary>Zones and percentages<\/summary>.*LTHR/s);
});

test("a step's own effort goes before its zone's", () => {
  set();
  assert.match(text(readHtml("- 32m Z2 HR\n\n6x\n- Stride (RPE 8-9) 20s free\n- 1m free intensity=recovery", "Run")), /6 times 20 s Stride, then 1 min easy jogging Feel 8 to 9 of 10, no talk/);
  const swim = "Moderate = RPE 5-6, steady.\n\nMain set 4x\n- Moderate 300mtr Z2 Pace\n- 30s intensity=rest";
  assert.match(text(readHtml(swim, "Swim")), /4 times 300 m Moderate, then 30 s rest Feel 5 to 6 of 10, short sentences/);
});

test("the same step and rest written out several times becomes one line", () => {
  const lap = "- Drill 50mtr Z2 Pace\n- 20s intensity=rest\n";
  assert.deepEqual(readWorkout(lap.repeat(3)).parts.map((p) => p.times), [3]);
});

test("nothing is claimed about a step that does not say how hard it is", () => {
  set(OWN);
  const all = "- 15m Z1 HR\n- All-out 20m free";
  assert.equal(hardestFeel(all, "Run"), "");
  assert.match(text(readHtml(all, "Run")), /20 min All-out/);
});

test("what cannot be read shows as it is written", () => {
  set(OWN);
  for (const other of ["[garmin]\nPLANK/SIDE_PLANK sets=3 time=30s\n\n- 40m free", "An easy run.", "- 10m Z1 something else", ""]) assert.equal(readHtml(other, "Run"), "");
  setReading(null);
  assert.equal(readHtml(RUN, "Run"), "");
  assert.match(workoutHtml(RUN, "Run"), /<ul class="workout-steps">/);
});

test("text from a workout is escaped", () => {
  set(OWN);
  assert.doesNotMatch(readHtml("<img src=x>\n\n- <b>go</b> 10m Z4 HR", "Run"), /<img|<b>go/);
});

test("names without shorthand", () => {
  assert.equal(plainName("Intervals 4x8'"), "Intervals, 4 times 8 minutes");
  assert.equal(plainName("Swim CSS 8x100"), "Swim CSS, 8 times 100 metres");
  assert.equal(plainName("Long run 90'"), "Long run 90 min");
  assert.equal(plainName("Hip stability 20 min"), "Hip stability 20 min");
  assert.equal(plainName(null), "");
});
