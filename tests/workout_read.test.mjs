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
  assert.match(text(readHtml("- 32m Z2 HR\n\n6x\n- Stride (RPE 8-9) 20s free\n- 1m free intensity=recovery", "Run")), /6 times 20 s hard: Stride, then 1 min easy jogging Feel 8 to 9 of 10, no talk/);
  const swim = "Moderate = RPE 5-6, steady.\n\nMain set 4x\n- Moderate 300mtr Z2 Pace\n- 30s intensity=rest";
  assert.match(text(readHtml(swim, "Swim")), /4 times 300 m Moderate, then 30 s rest Feel 5 to 6 of 10, short sentences/);
});

test("the same step and rest written out several times becomes one line", () => {
  const lap = "- Drill 50mtr Z2 Pace\n- 20s intensity=rest\n";
  assert.deepEqual(readWorkout(lap.repeat(3)).parts.map((p) => p.times), [3]);
});

test("a few accelerations do not make an easy run a hard one", () => {
  set();
  const text = (times, effort = "RPE 8-9", seconds = 20) => `- 32m Z2 HR\n\n${times}x\n- Fast (${effort}) ${seconds}s free\n- 1m free intensity=recovery`;
  assert.equal(hardestFeel(text(6), "Run", { strides: true }), "Feel 3 of 10");
  // Only what the plan says is an easy run with strides: short intervals stay what they are.
  assert.equal(hardestFeel(text(6), "Run"), "Feel 8 to 9 of 10");
  assert.equal(hardestFeel(text(8, "RPE 10"), "Run"), "Feel 10 of 10");
  assert.equal(hardestFeel(text(8, "RPE 9", 30), "Ride"), "Feel 9 of 10");
  assert.equal(hardestFeel("6x\n- Fast (RPE 8-9) 20s free\n- 1m free intensity=recovery", "Run", { strides: true }), "Feel 8 to 9 of 10");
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

test("a hard step in a warm-up, or a recovery with a target, is not called easy", () => {
  set();
  const warm = text(readHtml("Warmup\n- 10m Z1 HR\n- Strides 20s free\n- Stride (RPE 8-9) 20s", "Run"));
  assert.match(warm, /20 s Strides/);
  assert.match(warm, /20 s Hard: Stride Feel 8 to 9 of 10/);
  assert.match(text(readHtml("3x\n- 10m 100%\n- 5m 88% intensity=recovery", "Ride")), /3 times 10 min firm, then 5 min brisk/);
  assert.match(text(readHtml("- 30m Z1 HR", "Walk")), /30 min Easy Feel 2 of 10/);
});

test("a ride's power as heart rate follows the method's own points", () => {
  setReading({ feel: FEEL, upper_pct: UPPER, own: { bike: { lthr: 160, power: 200, zones: {} } }, ride_power: { heart_rate: [[45, 55], [55, 68], [75, 83], [90, 94], [105, 105]], above: 105, band: 5 } });
  assert.match(text(readHtml("- 60m 60%", "Ride")), /120 watts · 109 to 115 beats a minute/);
  assert.doesNotMatch(readHtml("- 5m 110%", "Ride"), /beats/);
  assert.doesNotMatch(readHtml("- 60m Z2 HR", "Ride"), /watts/);
});

test("lengths and efforts keep their exact value", () => {
  set();
  assert.equal(readLine("- 3m20s Z4 HR\n- 1h59m40s Z2 HR", "Run"), "3 min 20 s firm · 2 h easy running");
  assert.match(text(readHtml("- Build (steady, RPE 5–6.5) 5m\n- Tempo RPE 7/10 10m", "Run")), /Build \(steady\) Feel 5 to 6.5 of 10.*Tempo Feel 7 of 10/);
});

test("a swim that names its CSS pace gets no other pace beside it", () => {
  set();
  const swim = text(readHtml("Main set 8x\n- Hard (CSS pace) 100mtr Z3 Pace\n- 15s intensity=rest", "Swim"));
  assert.equal(swim.trim(), "8 times 100 m Hard (CSS pace), then 15 s rest");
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
  assert.equal(plainName("Run (4x8')"), "Run (4 times 8 minutes)");
  assert.equal(plainName("Hills 8x1'"), "Hills, 8 times 1 minute");
  for (const kept of ["VO2max 10x30/30", 'Sprints 6x30"', "Ride 2x45", "Squats 5x30 KB", "Intervals 6x1'30\""]) assert.equal(plainName(kept), kept);
  assert.equal(plainName(null), "");
});

test("a walk is said as a walk, not as easy running", () => {
  set();
  const walk = "Warmup\n- Brisk walk (RPE 1-2) 5m free intensity=warmup\n\nMain set 8x\n- Easy run (RPE 3-4) 1m free\n- Walk (RPE 1-2) 2m free intensity=recovery\n\nCooldown\n- Easy walk (RPE 1-2) 5m free intensity=cooldown";
  assert.equal(readLine(walk, "Run"), "5 min brisk walk · 8 times 1 min easy running · 5 min easy walk");
  assert.doesNotMatch(readHtml(walk, "Run"), /running to|: Easy/);
  // Inside a sentence without a capital; at the start of a row with one.
  assert.match(text(readHtml(walk, "Run")), /1 min easy running, then 2 min walk/);
  assert.match(text(readHtml(walk, "Run")), /5 min Brisk walk/);
});
