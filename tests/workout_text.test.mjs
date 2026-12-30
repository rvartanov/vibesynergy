import assert from "node:assert/strict";
import test from "node:test";

import { parseExercise, parseWorkout, workoutHtml } from "../src/vibesynergy/portal/static/js/workout_text.js";

const SWIM = `Techniek, rustig. Licht = RPE 3-4.

Warmup
- Licht 300mtr Z1 Pace

Main set
8x
- Middel drill 50mtr Z2 Pace
- 20s intensity=rest

Cooldown
- Licht 200mtr Z1 Pace`;

const STRENGTH = `Sessie A: 3 sets van 10-12 op RPE 7-8.

[garmin]
warmup time=5m "5' rustig fietsen"
SQUAT/BARBELL_BACK_SQUAT sets=3 reps=10 rest=120s weight=60kg "Back squat 60 kg"
ROW/INVERTED_ROW sets=3 reps=10 rest=75s weight=bw
PLANK/SIDE_PLANK sets=3 time=30s side=both rest=30s "Zijplank"

- 40m free`;

test("sections, repeats and steps come apart; the intro stays text", () => {
  const types = parseWorkout(SWIM).filter((b) => b.type !== "gap").map((b) => b.type);
  assert.deepEqual(types, ["text", "head", "steps", "head", "head", "steps", "head", "steps"]);
  const html = workoutHtml(SWIM);
  assert.match(html, /^<div class="plan-note workout-text"><p>Techniek, rustig\. Licht = RPE 3-4\.<\/p>/);
  assert.match(html, /<b>8× repeat<\/b>/);
  // zone: swatch + label, the name for screen readers; rest in words
  assert.match(html, /Licht 300mtr <span class="zone-badge"><i class="zone-swatch"[^>]*aria-hidden="true"><\/i>/);
  assert.match(html, /<span class="visually-hidden">Zone 2<\/span><\/span> Pace/);
  assert.match(html, /<li>20 s rest<\/li>/);
});

test("a step's length and kind read as words, not as plan syntax", () => {
  const plan = workoutHtml("Main set\n8x\n- Easy run (RPE 3-4) 1m free\n- Walk (RPE 1-2) 2m free intensity=recovery\n- Walk 90s intensity=recovery\n\nCooldown\n- 5m Z1 HR intensity=cooldown\n- Easy walk (RPE 1-2) 5m\n- Sprint 50m, hard");
  assert.match(plan, /<li>Easy run \(RPE 3-4\) 1 min free<\/li>/);
  assert.match(plan, /<li>Walk \(RPE 1-2\) 2 min, recovery<\/li>/);
  assert.match(plan, /<li>Walk 90 s, recovery<\/li>/);
  assert.match(plan, /<li>Easy walk \(RPE 1-2\) 5 min<\/li>/);
  assert.match(plan, /<li>5 min .* HR, cool down<\/li>/);
  assert.match(plan, /Sprint 50m, hard/); // the coach's own words stay
  assert.doesNotMatch(plan, /intensity=/);
});

test("the strength block reads as exercises", () => {
  assert.deepEqual(parseExercise('SQUAT/BARBELL_BACK_SQUAT sets=3 reps=10 weight=60kg "Back squat"'), {
    name: "SQUAT/BARBELL_BACK_SQUAT",
    label: "Back squat",
    options: { sets: "3", reps: "10", weight: "60kg" },
  });
  const html = workoutHtml(STRENGTH);
  assert.match(html, /<li class="exercise-card is-plain"><p class="exercise-title"><span class="exercise-name">5&#39; rustig fietsen<\/span><\/p><p class="exercise-dose">5 min<\/p><\/li>/);
  // Each exercise is a numbered closed row (#300): its name with a place for the symbols of
  // what it holds, and what to do; it opens in place to its explanation, one open at a time
  // within the workout.
  const card = (code, label, facts) =>
    `<li class="exercise-card"><details class="collapsible exercise-info" name="exercises-\\d+" data-exercise-code="${code}" data-exercise-label="${label}"><summary><span class="exercise-title"><span class="exercise-name">${label}</span> <span class="exercise-marks" data-exercise-marks></span></span><span class="exercise-dose">${facts}</span></summary><div class="exercise-explain" data-exercise-body></div></details></li>`;
  assert.match(html, new RegExp(card("SQUAT/BARBELL_BACK_SQUAT", "Back squat 60 kg", "3 × 10 · 60 kg · rest 2 min")));
  assert.match(html, new RegExp(card("ROW/INVERTED_ROW", "inverted row", "3 × 10 · bodyweight · rest 75 s")));
  assert.match(html, new RegExp(card("PLANK/SIDE_PLANK", "Zijplank", "3 × 30 s · both sides · rest 30 s")));
  const groups = [...html.matchAll(/name="(exercises-\d+)"/g)].map((m) => m[1]);
  assert.equal(groups.length, 3);
  assert.equal(new Set(groups).size, 1);
  const other = [...workoutHtml(STRENGTH).matchAll(/name="(exercises-\d+)"/g)].map((m) => m[1]);
  assert.notEqual(other[0], groups[0], "another workout is another group");
  // The length for intervals.icu ("- 40m free") is not shown: the athlete reads the exercises.
  assert.doesNotMatch(html, /40 min free|workout-steps/);
  assert.doesNotMatch(workoutHtml(`Main set\n- 40m free\n\n${STRENGTH}`), /Main set|40 min free/);
});

test("free text stays as written and everything is escaped", () => {
  assert.equal(workoutHtml("Rustig <b>los</b>\nmet vrienden"), '<div class="plan-note">Rustig &lt;b&gt;los&lt;/b&gt;<br>met vrienden</div>');
  assert.doesNotMatch(workoutHtml('- 10m <img src=x> Z2\n[garmin]\nX sets=1 "<script>"'), /<img|<script>/);
});

test("a free step reads as a duration, and a known section name goes through t()", () => {
  const html = workoutHtml("Main set\n- 15m free");
  assert.match(html, /<b>Main set<\/b>/);
  assert.match(html, /<li>15 min free<\/li>/);
});

test("a weight's source (#448) sits inside the exercise row, never in its closed line", () => {
  const sources = ["recent", "older", "related", "baseline", "test", "basic"];
  for (const src of sources) {
    const html = workoutHtml(`[garmin]\nSQUAT/BARBELL_BACK_SQUAT sets=3 reps=8 weight=60kg src=${src} "Back squat"`);
    const row = /<details[^>]*>(.*)<\/details>/s.exec(html)[1];
    const summary = /<summary>(.*?)<\/summary>/s.exec(row)[1];
    assert.match(row, /<\/summary><p class="sub exercise-source">Weight: [^<]+<\/p>/, src);
    assert.doesNotMatch(summary, /exercise-source|src=/, src);
  }
  const text = (src) => /exercise-source">([^<]*)</.exec(workoutHtml(`[garmin]\nSQUAT/GOBLET_SQUAT sets=3 reps=8 weight=20kg src=${src} "Goblet"`))[1];
  assert.equal(new Set(sources.map(text)).size, 6); // six different plain sentences
  // no source (an older plan), an unknown one, or no weight: no source line
  for (const line of ['SQUAT/GOBLET_SQUAT sets=3 reps=8 weight=20kg "Goblet"', 'SQUAT/GOBLET_SQUAT sets=3 reps=8 weight=20kg src=x "Goblet"', 'SQUAT/GOBLET_SQUAT sets=3 reps=8 src=recent "Goblet"']) {
    assert.doesNotMatch(workoutHtml(`[garmin]\n${line}`), /exercise-source/);
  }
});
