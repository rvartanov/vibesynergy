// The week view (#424 phase c): the conclusion first, plan against done per sport with the
// tick where the plan says you should be, behind not by colour alone, icons with names.
import assert from "node:assert/strict";
import test from "node:test";

import { conclusionParts, conclusionText, dayItems, weekBarHtml, weekViewHtml } from "../src/vibesynergy/portal/static/js/week_view.js";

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
