// The week view (#424 phase c): the conclusion first, plan against done per sport with the
// tick where the plan says you should be, behind not by colour alone, icons with names.
import assert from "node:assert/strict";
import test from "node:test";

import { dayViewHtml } from "../src/vibesynergy/portal/static/js/day_view.js";
import { bars, dayBodyHtml, weekSummaryHtml } from "../src/vibesynergy/portal/static/js/pages/schedule.js";
import { phaseText } from "../src/vibesynergy/portal/static/js/plan_phase.js";
import { conclusionParts, conclusionText, dayItems, planWeekWords, weekBarHtml, weekViewHtml } from "../src/vibesynergy/portal/static/js/week_view.js";

const progress = {
  has_plan: true,
  totals: { goal_s: 34200, done_s: 12600, expected_s: 14400, state: "on_track", behind_s: 1800 },
  sports: [
    { family: "run", goal_s: 16200, done_s: 7200, expected_s: 7200, state: "on_track", behind_s: 0 },
    { family: "ride", goal_s: 12600, done_s: 1800, expected_s: 3600, state: "behind", behind_s: 1800 },
    { family: "swim", goal_s: 0, done_s: 0, expected_s: 0, state: null, behind_s: 0 },
  ],
};
const day = (date, extra = {}) => ({ date, planned: [], done: [], skipped: [], ...extra });
const week = {
  start: "2026-12-07",
  progress,
  planning: { horizon: { missing: [{ session_id: "s2", cause: "no_steps", title: "Strength A", date: "2026-12-10" }] } },
  data: {
    today: "2026-12-10",
    editable: true,
    weeks: [],
    week_planned: {},
    races: [],
    events: [
      { date: "2026-12-12", title: "Run group", id: "ev1", kind: "group_training", start_time: "09:00", runsynergy: true, rs_role: "athlete", origin: "runsynergy" },
      { date: "2026-12-08", title: "Coaching", id: "ev2", kind: "coaching_session", runsynergy: true, rs_role: "trainer", origin: "runsynergy" },
    ],
    days: [
      day("2026-12-07", { planned: [{ title: "Long run", sport: "running", status: "done", planned_s: 3600, done: [{ id: "a1", moving_s: 3600 }] }] }),
      day("2026-12-08"),
      day("2026-12-09"),
      day("2026-12-10", { planned: [{ title: "Strength A", sport: "strength", status: "today", planned_s: 1800, session_id: "s2" }] }),
      day("2026-12-11"),
      day("2026-12-12"),
      day("2026-12-13"),
    ],
  },
};

test("the conclusion comes first and names the sport that is behind", () => {
  const text = conclusionText(progress);
  assert.match(text, /^Almost on schedule\./);
  assert.match(text, /Only [^ ]+ is 30 min behind\./);
  assert.equal(conclusionText({ has_plan: false }), "");
});

test("the conclusion has a status in a few words and the figures after it", () => {
  const { headline, detail } = conclusionParts(progress);
  assert.equal(headline, "Almost on schedule.");
  assert.match(detail, /^You did .* planned so far\. Only /);
  assert.equal(conclusionText(progress), `${headline} ${detail}`);
  assert.deepEqual(conclusionParts({ has_plan: false }), { headline: "", detail: "" });
});

test("more done than planned so far says so, with figures that add up", () => {
  const sport = (over) => ({ family: "run", goal_s: 16200, done_s: 8640, expected_s: 2520, state: "ahead", behind_s: 0, ...over });
  const ahead = { has_plan: true, totals: { goal_s: 16200, done_s: 8640, expected_s: 2520, state: "ahead" }, sports: [sport()] };
  assert.equal(conclusionText(ahead), "Ahead of schedule. 2.4 h done, 0.7 h planned so far.");
  // The same figures once rounded: nothing is ahead that you can see.
  const even = { ...ahead, totals: { ...ahead.totals, done_s: 2530 } };
  assert.equal(conclusionText(even), "On schedule. You did 0.7 h of the 0.7 h planned so far.");
  // One sport behind while the whole is ahead.
  const mixed = { ...ahead, sports: [sport(), sport({ family: "ride", state: "behind", behind_s: 1800 })] };
  assert.match(conclusionText(mixed), /^Almost on schedule\. 2\.4 h done, 0\.7 h planned so far\. Only [^ ]+ is 30 min behind\.$/);
});

test("a week that is over is not said to start", () => {
  const past = { has_plan: true, end: "2026-12-06", today: "2026-12-10", totals: { goal_s: 16200, done_s: 0, expected_s: 0 }, sports: [{ family: "run", goal_s: 16200, done_s: 0, expected_s: 0, state: "on_track", behind_s: 0 }] };
  assert.equal(conclusionText(past), "None of the 4.5 h planned was done.");
  assert.equal(conclusionText({ ...past, totals: { ...past.totals, done_s: 7200 } }), "2.0 h done, 4.5 h planned.");
  const short = { ...past, totals: { ...past.totals, done_s: 7200, expected_s: 16200 }, sports: [{ ...past.sports[0], done_s: 7200, expected_s: 16200, state: "behind", behind_s: 9000 }] };
  assert.match(conclusionText(short), /^2\.0 h done, 4\.5 h planned\. Less than planned: [^ ]+ 2 h 30 min\.$/);
  // On its last day the week still runs; a coming week starts.
  for (const today of ["2026-12-06", "2026-11-29"]) assert.equal(conclusionText({ ...past, today }), "The week starts: 4.5 h planned.");
});

test("a phase the builder stored reads as a word; a phase with its own name stays", () => {
  assert.equal(phaseText("base"), "Base");
  assert.equal(phaseText("race"), "Race week");
  assert.equal(phaseText("Base 1"), "Base 1");
  assert.equal(phaseText(null), "");
  const data = { weeks: [], week_planned: {}, week_goal_s: {} };
  assert.match(weekBarHtml("2026-12-07", data, { number: 1, phase: "base", kind: "load" }), /Base · Load week/);
});

test("the day view says what is done today when nothing else is planned", () => {
  const view = (planned, date = "2026-12-10") => dayViewHtml(
    { date, timezone: "Europe/Amsterdam", planning: null, data: { ...week.data, events: [], days: [day(date, { planned })] } },
    { today: "2026-12-10" },
  );
  const done = { title: "Easy run", sport: "running", status: "done", planned_s: 1800, done: [{ id: "a1", moving_s: 1800 }] };
  const open = { title: "Strength A", sport: "strength", status: "today", planned_s: 1800, session_id: "s2" };
  assert.match(view([done]), /Done: Easy run\. Nothing else planned\./);
  assert.match(view([done, open]), /Planned: Strength A\./);
  assert.match(view([]), /Nothing planned\./);
});

test("in the calendar plan against done sits in the week's note; the Overview folds no day", () => {
  const html = weekViewHtml(week, { today: "2026-12-10", canEdit: true, phone: true });
  const note = html.slice(html.indexOf("data-week-text"), html.indexOf("</details>", html.indexOf("data-week-text")));
  assert.ok(html.indexOf("data-week-text") < html.indexOf('class="plain wv-days"'));
  assert.ok(html.indexOf("data-week-text") < html.indexOf("data-bars="));
  assert.match(note, /data-bars=/); // the bars are inside the note, not a separate block
  assert.match(note, /class="wv-conclusion"/); // and so is the conclusion line
  assert.match(note, / \/ .* h/); // the summary says the hours done against the plan
  assert.doesNotMatch(html, /data-wv-more/);
  assert.doesNotMatch(html.slice(0, html.indexOf("data-week-text")), /wv-conclusion/);
  assert.doesNotMatch(html, /data-week-text[^>]* open/);
  // The grid keeps its days in folds (today open); the Overview is a list read at a glance:
  // every day a block, none folded.
  assert.match(html, /<details name="wv-day/);
  const list = weekViewHtml(week, { today: "2026-12-10", canEdit: true, phone: true, list: true });
  assert.doesNotMatch(list.slice(list.indexOf('class="plain wv-days"')), /<details name="wv-day/);
  assert.match(list, /class="wv-day is-flat/);
  const wide = weekViewHtml(week, { today: "2026-12-10", canEdit: true, phone: true, wide: true });
  assert.match(wide.slice(wide.indexOf("data-week-text"), wide.indexOf('class="plain wv-days"')), /wv-detail"/);
  assert.match(wide, /href="#\/planning\/progress"/);
  const shared = weekViewHtml(week, { today: "2026-12-10", phone: true, wide: true });
  assert.doesNotMatch(shared, /#\/planning\/progress/);
  // The tile on Today keeps its folded days, its sentence and bars on top.
  const compact = weekViewHtml(week, { today: "2026-12-10", canEdit: true, phone: true, compact: true });
  assert.doesNotMatch(compact, /data-wv-more/);
  assert.ok(compact.indexOf("wv-conclusion") < compact.indexOf("data-bars="));
  assert.match(compact, /<details name="wv-day/);
});

test("one row per sport with a plan; behind is hatched, has a triangle and a name", () => {
  const html = weekViewHtml(week, { today: "2026-12-10", canEdit: true });
  assert.equal((html.match(/data-wv-filter="/g) || []).length, 2); // run and ride, no swim
  assert.match(html, /data-wv-filter="bike" data-sport="bike" data-state="behind"/);
  assert.match(html, /data-icon="behind" role="img" aria-label="Behind schedule"/);
  assert.match(html, /class="wv-tick" style="left:/);
});

test("the tile folds the days before today into one line and opens today", () => {
  const html = weekViewHtml(week, { today: "2026-12-10", compact: true, canEdit: true });
  assert.equal((html.match(/<li class="wv-day/g) || []).length, 5); // mo-we in one line, th-su
  assert.match(html, /<span class="wv-day-name">[^<]*–[^<]*<\/span>/);
  assert.match(html, /data-day="2026-12-10" aria-current="date">\s*<details name="wv-day" open>/);
});

test("a group training waits only for the athlete, without writing to RunSynergy", () => {
  const html = weekViewHtml(week, { today: "2026-12-10", canEdit: true });
  assert.match(html, /data-wv-group/);
  assert.match(html, /data-item-open="ev1"/);
  assert.doesNotMatch(html.match(/<ul class="plain wv-attn wv-group"[\s\S]*?<\/ul>/)[0], /ev2/);
});

test("items carry kind, origin and status as named icons", () => {
  const items = dayItems(week.data.days[3], week.data, { today: "2026-12-10", missing: new Set(["s2"]) });
  assert.deepEqual(items.map((i) => [i.kind, i.origin, i.status]), [["workout", "plan", "no_watch"]]);
  const html = weekViewHtml(week, { today: "2026-12-10", canEdit: true });
  assert.match(html, /data-icon="plan" role="img" aria-label="From your plan"/);
  assert.match(html, /data-icon="runsynergy" role="img" aria-label="From RunSynergy"/);
  assert.match(html, /data-icon="no_watch"/);
});

test("a key workout shows a key icon with its name, and only a key workout does", () => {
  const keyed = structuredClone(week);
  keyed.data.days[3].planned[0].key = true;
  const rows = (html) => html.match(/<li class="wv-item"[\s\S]*?<\/li>/g) || [];
  const mine = (html) => rows(html).filter((r) => r.includes("Strength A"));
  assert.ok(mine(weekViewHtml(keyed, { today: "2026-12-10", canEdit: true })).length);
  assert.ok(mine(weekViewHtml(keyed, { today: "2026-12-10", canEdit: true })).every((r) => /data-icon="key" role="img" aria-label="Key workout"/.test(r)));
  assert.ok(mine(weekViewHtml(week, { today: "2026-12-10", canEdit: true })).every((r) => !/data-icon="key"/.test(r)));
  assert.equal(dayItems(week.data.days[3], week.data, { today: "2026-12-10" })[0].key, undefined);
});

test("filtering on a sport leaves only that sport's items", () => {
  const html = weekViewHtml(week, { today: "2026-12-10", canEdit: true, filter: "strength" });
  assert.match(html, /Filter: /);
  assert.doesNotMatch(html, /Long run/);
  assert.match(html, /Strength A/);
});

test("the week bar's planned hours come from the query layer's week total", () => {
  const data = { weeks: [{ start: "2026-12-07", targets: [{ family: "ride", time_s: 40000 }] }], week_goal_s: { "2026-12-07": 33420 }, week_planned: { "2026-12-07": { run: { time_s: 3600 } } } };
  const html = weekBarHtml("2026-12-07", data, { number: 3, phase: "Build" });
  assert.match(html, /9 h 17 min planned/);
  assert.doesNotMatch(html, /11 h 07 min planned/);
});

test("the second record of a session is in the day, says so, and is in no sum", () => {
  const ride = { id: "r1", name: "Loop", sport: "cycling", moving_s: 3600 };
  const copy = { id: "r2", name: "Loop copy", sport: "indoor_cycling", moving_s: 3500, recorded_twice: true };
  const data = { ...week.data, days: week.data.days.map((d) => (d.date === "2026-12-09" ? { ...d, done: [ride, copy] } : d)) };
  const html = weekViewHtml(
    { ...week, data },
    { today: "2026-12-10", canEdit: true, phone: true, list: true }
  );
  assert.equal(html.split('aria-label="Recorded twice, counted once"').length - 1, 2, "on the copy, and in the legend");
  assert.ok(html.includes("Loop copy"));
  assert.ok(!html.includes("1:58"), "3600 and 3500 s together");
  assert.deepEqual(dayItems(data.days[2], data, { today: "2026-12-10" }).map((i) => Boolean(i.twice)), [false, true]);
});

test("a week of the plan is said in words, and a holiday is no load week", () => {
  assert.deepEqual(planWeekWords({ number: 9, phase: "base", kind: "load" }), { name: "Week 9", meta: "Base · Load week", hours: "" });
  assert.deepEqual(planWeekWords({ number: 7, phase: "base", kind: "load", away: true }), { name: "Week 7", meta: "Base · Week away", hours: "" });
  assert.deepEqual(planWeekWords({ number: 8, phase: "taper", kind: "taper", away: true }).meta, "Taper · Taper week");
  assert.deepEqual(planWeekWords({ title: "Wk 9 · base · load" }), { name: "", meta: "", hours: "" });
  assert.equal(planWeekWords({ number: 9, hours: 5.75, hours_label: "~5,75u" }).hours, "~5.8 h");
  assert.equal(planWeekWords({ number: 9, hours: null, hours_label: "~6u" }).hours, "~6u");
});

test("the month says the plan's week in words, and a week without a plan keeps its own title", () => {
  const start = "2026-12-07";
  const html = (own) => weekSummaryHtml(start, { weeks: [{ start, title: "Wk 9 · base · load", ...own }] });
  assert.match(html({ number: 9, phase: "base", kind: "load" }), />Week 9 · Base · Load week</);
  assert.match(html({ number: 9, phase: "base", kind: "load", hours: 5.75 }), />Week 9 · Base · Load week · ~5.8 h</);
  assert.match(html({}), />Wk 9 · base · load</);
  // With workouts in it the week has the total of the chart and the week view: all of them.
  const data = { weeks: [{ start, number: 9, phase: "base", kind: "load", hours: 4.05 }], week_goal_s: { [start]: 4 * 3600 + 58 * 60 } };
  assert.match(weekSummaryHtml(start, data), />Week 9 · Base · Load week · 4 h 58 min</);
});

// A weekly club training the plan made a session of: one thing, in the week and in the month.
const clubDay = (session = {}, event = {}) => ({
  day: { date: "2026-12-08", done: [], planned: [{ session_id: "s9", title: "Club run", sport: "Run", status: "upcoming", planned_s: 3600, done: [], ...session }] },
  events: [{ id: "ev9@2026-12-08", date: "2026-12-08", title: "Club", kind: "group_training", sport: "run", workout_id: "s9", ...event }],
});
const clubData = ({ day, events }) => ({ editable: true, today: "2026-12-10", races: [], events, days: [day] });
const DID = { status: "done", done: [{ id: "a1", name: "Evening run", sport: "running", moving_s: 3500 }] };

test("a club training that was done shows once, as done", () => {
  const club = clubDay(DID);
  const items = dayItems(club.day, clubData(club), { today: "2026-12-10" });
  assert.deepEqual(items.map((i) => [i.title, i.kind, i.status, i.activity, i.seconds]), [["Club", "group_training", "done", "a1", 3500]]);
  assert.deepEqual(bars(club.day, [], club.events).map((b) => [b.title, b.state]), [["Club", "done"]]);
  const html = dayBodyHtml(club.day, { data: clubData(club), canEdit: true });
  assert.doesNotMatch(html, /chip cal-item/);
  // The athlete's own moment stays within reach, from what was planned.
  assert.equal(html.split('data-item-open="ev9@2026-12-08"').length - 1, 1);
});

test("a missed club training is one bar that says it was missed", () => {
  const club = clubDay({ status: "missed" });
  assert.deepEqual(bars(club.day, [], club.events).map((b) => [b.title, b.state]), [["Club", "missed"]]);
  const html = dayBodyHtml(club.day, { data: clubData(club), canEdit: true });
  assert.match(html, /Missed/);
  assert.equal(html.split("data-item-open=").length - 1, 1);
});

test("a club training still to do is the athlete's own item, once", () => {
  const club = clubDay();
  assert.deepEqual(bars(club.day, [], club.events).map((b) => [b.title, b.state]), [["Club", "event"]]);
  assert.deepEqual(dayItems(club.day, clubData(club), { today: "2026-12-10" }).map((i) => [i.id, i.title]), [["ev9@2026-12-08", "Club"]]);
});

test("a class without a sport of its own is found under that of its session", () => {
  const club = clubDay({ sport: "Yoga", title: "Pilates class" }, { sport: "other", title: "Pilates" });
  assert.deepEqual(dayItems(club.day, clubData(club), { today: "2026-12-10" }).map((i) => i.sport), ["mobility"]);
});
