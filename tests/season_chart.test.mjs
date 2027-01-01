import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

// The season chart (#1191): its numbers, its one sentence and its HTML, from data handed to it.
// No server, no account: the modules must load and draw without js/api.js. Synthetic data only.
const memory = new Map();
const heard = {};
globalThis.localStorage = { getItem: (k) => memory.get(k) ?? null, setItem: (k, v) => memory.set(k, String(v)), removeItem: (k) => memory.delete(k) };
globalThis.navigator ??= { language: "en" };
globalThis.document ??= { addEventListener: (name, run) => { heard[name] = run; }, querySelectorAll: () => [], querySelector: () => null };

const JS = "../src/vibesynergy/portal/static/js";
const D = await import(`${JS}/season_data.js`);
const { seasonChartHtml, showWeek, tableHtml } = await import(`${JS}/season_chart.js`);
const { setLocalisation } = await import(`${JS}/format.js`);

const DAY = 86400000;
const monday = (n) => new Date(Date.parse("2026-11-02T00:00:00Z") + n * 7 * DAY).toISOString().slice(0, 10);
const row = (s, m, load, more = {}) => ({ s, m, load, no_load: 0, no_distance: 0, ...more });
const week = (n, more = {}) => ({ start: monday(n), n: n + 1, phase: "base", kind: "load", races: [], planned: {}, done: {}, sessions: [], ...more });
const session = (more) => ({ id: "x", date: monday(0), family: "run", title: "Easy run", status: "upcoming", optional: false, key: false, hard: false, planned: { s: 3600, m: 10000, load: 50 }, done: null, ...more });
const season = () => ({
  today: "2026-11-11",
  weeks: [
    week(0, { planned: { run: row(7200, 20000, 100), ride: row(3600, null, 60, { no_distance: 1 }) }, done: { run: row(6000, 17000, 90), coaching: row(1800, 4000, 20) } }),
    week(1, { kind: "recovery", planned: { run: row(3600, 10000, 50) }, done: { strength: row(1800, null, null, { no_load: 1 }) } }),
    week(2, { phase: "taper", kind: "taper", planned: { run: row(9000, 25000, 130) }, sessions: [session({ date: monday(2), key: true }), session({ date: monday(2), title: "Long <run>", planned: { s: 5400, m: null, load: null } })] }),
    week(3, { phase: "taper", kind: "race", races: [{ name: "Harbour 10K", date: "2026-11-29", priority: "A" }] }),
  ],
});
const columns = (html) => html.split('data-sc-week="').slice(1);

test("a total leaves the coaching out and knows what it does not know", () => {
  const [first, second] = season().weeks;
  assert.equal(D.total(first.done, "load"), 90);
  assert.equal(D.total(first.planned, "distance"), 20000);
  assert.equal(D.total(second.done, "load"), null, "not known is no zero");
  assert.equal(D.missing(second.done, "load"), 1);
  assert.equal(D.missing(second.done, "hours"), 0);
});

test("the scale covers the highest bar with round steps, in the shown unit", () => {
  const { max, ticks } = D.scale(season(), "load");
  assert.equal(max, 200, "160 planned in week 1");
  assert.deepEqual(ticks, [0, 100, 200]);
  const hours = D.scale(season(), "hours");
  assert.ok(hours.max >= 10800 && hours.max % 1800 === 0);
  assert.deepEqual(D.scale({ today: "", weeks: [week(0)] }, "load"), { max: 1, ticks: [] });
});

test("one sentence says what the chart shows, for every kind of season", () => {
  assert.equal(D.sentence(season(), "load"), "A plan of 3 weeks with Harbour 10K on 29-11-2026; the heaviest week, from 02-11-2026, has load 160 planned.");
  const plain = season();
  plain.weeks[3].races = [];
  assert.equal(D.sentence(plain, "hours"), "A plan of 3 weeks from 02-11-2026; the heaviest week, from 02-11-2026, has 3 h 00 min planned.");
  assert.equal(D.sentence({ today: monday(0), weeks: [season().weeks[0]] }, "load"), "A plan of one week, from 02-11-2026, with load 160 planned.");
  // A week off in the middle is a week of the plan too.
  const off = { today: monday(0), weeks: [0, 1, 2].map((n) => week(n, n === 1 ? {} : { planned: { run: row(3600, 9000, 60) } })) };
  assert.match(D.sentence(off, "hours"), /^A plan of 3 weeks/);
  const without = { today: monday(1), weeks: [week(0, { done: { run: row(3600, 9000, 60) } }), week(1)] };
  assert.equal(D.sentence(without, "load"), "No plan in these weeks; in a week with training you did load 60 on average.");
  assert.equal(D.sentence({ today: monday(0), weeks: [week(0)] }, "load"), "Nothing planned or done in these weeks.");
  assert.equal(D.sentence(season(), "load", { view: "near", index: 0 }), "Week of 02-11-2026: load 90 done, load 160 planned.");
  assert.equal(D.sentence(season(), "load", { view: "near", index: 2 }), "Week of 16-11-2026: load 130 planned.");
});

test("a preview says how many weeks change and what becomes of the heaviest", () => {
  const data = season();
  data.weeks[2].was = { ...data.weeks[2], planned: { run: row(7000, null, 170) } };
  assert.equal(D.sentence({ ...data, has_plan: true }, "load", { view: "compare" }), "1 of 4 weeks change; the heaviest week goes from load 170 to load 160.");
  assert.equal(D.sentence({ ...season(), has_plan: true }, "load", { view: "compare" }), "The weeks of your plan stay the same.");
  // A first plan has nothing to compare with: it says what the new season holds.
  assert.equal(D.sentence({ ...season(), has_plan: false }, "load", { view: "compare" }), D.sentence(season(), "load"));
});

test("what is not known is named with its sports", () => {
  // Without a catalogue a sport's name is its key.
  assert.equal(D.missingText(season(), "load"), "Without a known load, so not in the bars: 0 planned and 1 done (sport.strength).");
  assert.match(D.missingText(season(), "distance"), /1 planned and 0 done \(sport\.bike\)/);
  assert.equal(D.missingText(season(), "hours"), "");
});

test("without any load the bars start with hours; a kept choice wins when it has numbers", () => {
  const data = { today: monday(0), weeks: [week(0, { planned: { run: row(3600, null, null) } })] };
  assert.equal(D.firstMetric(data, ""), "hours");
  assert.equal(D.firstMetric(data, "distance"), "hours");
  assert.equal(D.firstMetric(season(), "distance"), "distance");
});

test("done is filled, a week to come is planned, and a plan so far is an outline", () => {
  const cols = columns(seasonChartHtml(season()));
  assert.equal(cols.length, 4);
  assert.match(cols[0], /is-done/);
  assert.match(cols[0], /sc-outline" style="height:80\.00%"/, "160 of 200");
  assert.match(cols[0], /data-sport="coaching"/);
  assert.match(cols[1], /sc-unknown/, "the missing load is marked, not drawn as zero");
  assert.match(cols[2], /is-plan/);
  assert.doesNotMatch(cols[2], /is-done|sc-outline/);
  assert.doesNotMatch(cols[3].split("</div>")[0], /sc-stack|sc-outline|sc-unknown/, "a week without a plan is empty");
});

test("a run of taper weeks has its narrow mark at the start only", () => {
  const html = seasonChartHtml({ today: monday(0), weeks: [0, 1, 2].map((n) => week(n, { kind: n ? "taper" : "load", planned: { run: row(3600, 9000, 50) } })) });
  assert.equal(html.split("sc-mark is-taper").length - 1, 2);
  assert.equal(html.split("sc-mark is-taper is-again").length - 1, 1);
});

test("this week is the plan until something is done in it", () => {
  const plan = { run: row(3600, 10000, 50) };
  const fresh = seasonChartHtml({ today: monday(0), weeks: [week(0, { planned: plan })] });
  assert.match(columns(fresh)[0], /is-plan/);
  assert.doesNotMatch(columns(fresh)[0], /sc-outline/);
  assert.ok(!fresh.includes("Plan of a week so far"));
  const missed = columns(seasonChartHtml({ today: monday(1), weeks: [week(0, { planned: plan }), week(1, { planned: plan })] }));
  assert.match(missed[0], /sc-outline/, "a week that passed without training is no plan any more");
});

test("recovery, taper, race, phases and today are marked", () => {
  const html = seasonChartHtml(season());
  for (const cls of ["is-recovery", "is-taper", "is-race"]) assert.match(html, new RegExp(`sc-mark ${cls}`));
  assert.match(html, /<b>A<\/b>/);
  assert.match(html, /grid-column:1 \/ span 2"[^>]*><span>Base/);
  assert.match(html, /grid-column:3 \/ span 2"[^>]*><span>Taper/);
  assert.match(html, /sc-today/);
  const past = season();
  past.today = "2027-05-01";
  assert.doesNotMatch(seasonChartHtml(past), /sc-today|is-now/);
});

test("the bars are a slider that says each week in words", () => {
  const html = seasonChartHtml(season());
  assert.match(html, /role="slider" tabindex="0"/);
  assert.match(html, /aria-valuemax="4" aria-valuenow="2"/);
  assert.match(html, /aria-valuetext="Week 2, 09-11-2026, this week, Recovery week, Base, planned load 50, done, but not known how much"/);
  const half = season();
  half.weeks[1].done.run = row(1200, 4000, 20);
  assert.match(seasonChartHtml(half), /planned load 50, done load 20, part of it not known"/);
  half.weeks[1].done = {};
  assert.match(seasonChartHtml(half), /planned load 50, done load 0"/, "nothing done is a zero");
});

test("a load nobody knows is never said as zero", () => {
  assert.equal(D.sentence(season(), "load", { view: "near", index: 1 }), "Week of 09-11-2026: done, but not known how much, load 50 planned.");
  const data = season();
  data.weeks[1].planned = { run: row(3600, null, null, { no_load: 1 }) };
  data.weeks[1].done = {};
  assert.equal(D.sentence(data, "load", { view: "near", index: 1 }), "Week of 09-11-2026: load 0 done, planned, but not known how much.");
  data.weeks[1].planned = {};
  assert.equal(D.sentence(data, "load", { view: "near", index: 1 }), "Week of 09-11-2026: load 0 done, without a plan.");
  assert.equal(D.sentence(data, "load", { view: "near", index: 3 }), "Week of 23-11-2026: nothing planned.");
  const gym = week(0, { done: { strength: row(1800, null, null, { no_load: 1 }) } });
  const without = { today: monday(1), weeks: [gym, week(1, { done: { run: row(3600, 9000, 60) } })] };
  assert.equal(D.sentence(without, "load"), "No plan in these weeks; in a week with training you did load 60 on average.");
  without.weeks[1].done = { coaching: row(3600, 9000, 60) };
  assert.equal(D.sentence(without, "load"), "No load is known for these weeks.");
  const change = season();
  change.has_plan = true;
  change.weeks[1].was = { ...change.weeks[1], planned: { run: row(3600, null, null, { no_load: 1 }) } };
  assert.match(seasonChartHtml(change, { view: "compare" }), /new load 50, now not known/);
});

test("coaching with an unknown load is no gap in a total that leaves it out", () => {
  const data = season();
  data.weeks[0].done.coaching = row(1800, 4000, null, { no_load: 1 });
  assert.equal(D.missing(data.weeks[0].done, "load"), 0);
  assert.equal(D.missingText(data, "load"), "Without a known load, so not in the bars: 0 planned and 1 done (sport.strength).");
  const { parts, at } = drawnChart(seasonChartHtml(data));
  heard.click({ target: at("[data-sc-week]", { scWeek: "0" }) });
  assert.match(parts["[data-sc-overview]"].innerHTML, /Coaching, not in the totals: 30 min, 4\.0 km, load not known/);
});

test("a load from the week's target is marked as an estimate, in shape and in words", () => {
  const data = season();
  data.weeks[2] = week(2, { planned: { run: row(14400, null, 248, { estimate: true }) } });
  const html = seasonChartHtml(data);
  assert.match(columns(html)[2], /is-plan"><i data-sport="run" class="is-estimate"/);
  assert.match(html, /sc-key is-estimate/);
  assert.doesNotMatch(seasonChartHtml(season()), /is-estimate/);
  assert.match(tableHtml(data, "load"), /248 <span class="sub">estimate/);
  assert.doesNotMatch(tableHtml(data, "hours"), /estimate/);
  data.today = monday(2);
  assert.match(seasonChartHtml(data), /planned load 248, an estimate from the week&#39;s target/);
  data.today = monday(3);
  assert.match(columns(seasonChartHtml(data))[2], /sc-outline is-estimate/);
});

test("a preview puts the plan as it is as an outline and names both", () => {
  const data = season();
  data.has_plan = true;
  data.weeks[2].was = { ...data.weeks[2], planned: { run: row(7000, null, 65) } };
  const html = seasonChartHtml(data, { view: "compare" });
  const cols = columns(html);
  assert.match(cols[2], /is-plan[\s\S]*sc-outline/);
  assert.match(cols[0], /is-plan/, "also this week: a preview is about the plan");
  assert.match(html, /Plan as it is now/);
  assert.match(tableHtml(data, "load", { view: "compare" }), /<th scope="col">New<\/th><th scope="col">Now<\/th>/);
  // A first plan has nothing beside it.
  const first = seasonChartHtml({ ...season(), has_plan: false }, { view: "compare" });
  assert.doesNotMatch(first, /sc-outline|Plan as it is now/);
});

test("the table has every week and says not known, in the shown metric", () => {
  const html = tableHtml(season(), "load");
  assert.equal(html.match(/<th scope="row">/g).length, 4);
  assert.match(html, /<td>not known<\/td>/);
  assert.match(html, /Harbour 10K/);
});

test("miles where the athlete reads miles", () => {
  setLocalisation({ region: "us" });
  try {
    assert.match(seasonChartHtml(season()), /data-sc-metric="distance"[^>]*>Miles</);
    assert.equal(D.figure("distance", 16093.44), "10.0");
  } finally {
    setLocalisation({ region: "nl" });
  }
});

test("one week and two years give one column a week", () => {
  const one = { today: monday(0), weeks: [season().weeks[0]] };
  assert.equal(columns(seasonChartHtml(one)).length, 1);
  const long = { today: monday(50), weeks: Array.from({ length: 104 }, (_, i) => week(i, { planned: { run: row(3600, 9000, 50) } })) };
  const html = seasonChartHtml(long);
  assert.equal(columns(html).length, 104);
  assert.ok(html.split('class="plain sc-legend"')[0].match(/grid-column:\d+">/g).length <= 13, "at most a dozen months");
  assert.equal(seasonChartHtml({ today: "", weeks: [] }), "");
});

// A stand-in for the drawn chart: just what a click and a key press touch.
function drawnChart(html) {
  const id = html.match(/data-season-chart="(\d+)"/)[1];
  const parts = {};
  const part = (name) => (parts[name] ??= { innerHTML: "", hidden: true, attributes: {}, setAttribute(k, v) { this.attributes[k] = v; }, focus() { parts.focused = name; }, scrollWidth: 1, clientWidth: 1, querySelector: part });
  const el = { dataset: { seasonChart: id }, innerHTML: "", isConnected: true, querySelectorAll: () => [], querySelector: part };
  const at = (selector, dataset = {}) => ({ dataset, matches: (q) => q === selector, getAttribute: () => null, closest: (q) => (q === "[data-season-chart]" ? el : q === selector ? { dataset, getAttribute: () => null } : null) });
  return { el, parts, at };
}

test("a tap opens the week: numbers, longest, hard days, workouts and the calendar", () => {
  const { parts, at } = drawnChart(seasonChartHtml(season(), { calendar: true }));
  heard.click({ target: at("[data-sc-week]", { scWeek: "2" }) });
  const box = parts["[data-sc-overview]"];
  assert.equal(box.hidden, false);
  for (const text of ["Week 3", "Taper week", "load", "2 h 30 min", "25 km", "Longest: Long &lt;run&gt;, 1 h 30 min", "Days with a key or hard workout: 1", "Key workout", "load not known", "#/schedule?view=week&amp;date=2026-11-16"]) {
    assert.ok(box.innerHTML.includes(text) || box.innerHTML.includes(text.replace("&amp;", "&")), text);
  }
  heard.click({ target: at("[data-sc-week]", { scWeek: "2" }) });
  assert.equal(box.hidden, true, "a second tap closes it");
});

test("how a workout went is an icon with its name, and its second recording says so", () => {
  const data = season();
  data.weeks[0].sessions = [
    session({ status: "missed" }),
    session({ status: "changed", done: { s: 3000, m: 9000, load: 40 } }),
    session({ title: "Swim (optional)", optional: true }),
    session({ status: "extra", planned: null, done: { s: 3000, m: 9000, load: null, twin: true } }),
  ];
  const { parts, at } = drawnChart(seasonChartHtml(data));
  heard.click({ target: at("[data-sc-week]", { scWeek: "0" }) });
  const html = parts["[data-sc-overview]"].innerHTML;
  for (const name of ["Missed", "Changed", "Optional", "Not in the plan"]) assert.match(html, new RegExp(`role="img" aria-label="${name}"`));
  assert.doesNotMatch(html, /class="chip"/);
  assert.match(html, /Recorded twice, counted once/);
  assert.doesNotMatch(html, /load not known/);
});

test("the step buttons announce the week they come to", () => {
  const { parts, at } = drawnChart(seasonChartHtml(season()));
  heard.click({ target: at("button", { scGo: "1" }) });
  assert.match(parts["[data-sc-live]"].textContent, /^Week 2, 09-11-2026, this week/);
  heard.click({ target: at("button", { scGo: "1" }) });
  assert.match(parts["[data-sc-live]"].textContent, /^Week 3, 16-11-2026/);
});

test("a page that shows the workouts of its week gets only the numbers of that week", () => {
  const html = seasonChartHtml(season(), { view: "near", around: monday(2), calendar: true, open: true });
  assert.match(html, /<div class="sc-week" data-sc-overview>/, "open at once");
  assert.ok(html.includes("2 h 30 min") && !html.includes("sc-days") && !html.includes("#/schedule"));
  assert.match(seasonChartHtml(season(), { view: "near", around: monday(2) }), /data-sc-overview hidden/);
});

test("a season wider than its frame scrolls to this week", () => {
  const col = { offsetLeft: 900 };
  const frame = { scrollWidth: 1200, clientWidth: 300, scrollLeft: 0, querySelector: (q) => (q === ".is-now" ? col : null) };
  showWeek({ querySelector: () => frame });
  assert.equal(frame.scrollLeft, 750);
});

test("arrow keys go week by week and keep to the ends", () => {
  const { parts, at } = drawnChart(seasonChartHtml(season()));
  let stopped = 0;
  const press = (key) => heard.keydown({ key, target: at("[data-sc-plot]"), preventDefault() {}, stopPropagation() { stopped += 1; } });
  const now = () => parts["[data-sc-plot]"].attributes["aria-valuenow"];
  press("ArrowRight");
  assert.equal(now(), "3");
  press("End");
  press("ArrowRight");
  assert.equal(now(), "4");
  press("Home");
  assert.equal(now(), "1");
  assert.equal(stopped, 4, "the page's own arrow keys stay out of it");
});

test("the component asks no server: nothing it imports reaches the api", () => {
  const seen = new Set();
  const walk = (name) => {
    if (seen.has(name)) return;
    seen.add(name);
    const text = readFileSync(new URL(`${JS}/${name}`, import.meta.url), "utf8");
    for (const [, next] of text.matchAll(/^import[^"']*["']\.\/([^"']+)["']/gm)) walk(next);
  };
  walk("season_chart.js");
  assert.ok(seen.has("symbols.js") && seen.has("calendar_icons.js"));
  assert.ok(!seen.has("api.js"), [...seen].join(", "));
});

test("for who starts out the chart begins with hours, and says what load is", () => {
  memory.clear();
  assert.match(seasonChartHtml(season()), /data-sc-metric="load"[^>]*aria-pressed="true"|aria-pressed="true"[^>]*data-sc-metric="load"/);
  const plain = seasonChartHtml(season(), { plain: true });
  assert.match(plain, /data-sc-metric="hours"[^>]*aria-pressed="true"|aria-pressed="true"[^>]*data-sc-metric="hours"/);
  assert.ok(!plain.includes("how long and how hard"));
  memory.set("vibesynergy-season-metric", "load");
  assert.match(seasonChartHtml(season(), { plain: true }), /Load is how long and how hard together/);
  assert.ok(!seasonChartHtml(season()).includes("how long and how hard"));
  memory.clear();
});
