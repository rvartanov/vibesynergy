import assert from "node:assert/strict";
import { test } from "node:test";
import { blockedHtml, firstPick, goalsHtml, kindsHtml, makeHtml, methodsHtml, offerHtml, pickMethod, planAnswers, shortHtml } from "../src/vibesynergy/portal/static/js/plan_form.js";
import { bodyHtml, SEASON_CHART, templateHtml } from "../src/vibesynergy/portal/static/js/plan_preview.js";

// Made-up races.
const METHODS = [{ id: "friel", name: "Friel", reason: "method", under_way: null }, { id: "pyramidal", name: "Pyramidal", reason: null, under_way: null }];
const race = (id, more = {}) => ({ id, name: `Race ${id}`, date: "2027-06-06", sport: "run", distance: "half", reason: null, lacks: null, methods: METHODS, ...more });
const DATA = {
  goals: [race("m", { distance: "marathon", reason: "goal", methods: [] }), race("a"), race("b")],
  goal: "b", method: "friel", coach: null, start: "2027-01-11", today: "2027-01-06",
  ready: [{ id: "ride-base", name: "Ride base", summary: "Made-up." }], preferences: { swim_days: [1], run_days: [2] },
};
const OUTCOME = { starting_point: { day: "2027-01-06", run: { quality: 15 } }, training_days: [1, 3, 6], hours_max: 5, long_days: { run: [6] } };
const PICKED = { goal: "a", method: "pyramidal" };

test("it begins with the goal of the settings, and with a method that has a template", () => {
  assert.deepEqual(firstPick(DATA), { goal: "b", method: "pyramidal" });
  assert.deepEqual(firstPick({ ...DATA, goal: "m" }), { goal: "a", method: "pyramidal" });
  assert.deepEqual(firstPick({ ...DATA, goals: [DATA.goals[0]] }), { goal: null, method: null });
});

test("a goal or method without a template is grey, with the reason; plans without a race are goals", () => {
  const html = goalsHtml(DATA, PICKED);
  assert.match(html, /value="m" disabled/);
  assert.match(html, /no plan template for this distance yet/);
  assert.match(html, /value="ready:ride-base"/);
  const methods = methodsHtml(DATA, PICKED);
  assert.match(methods, /value="pyramidal" aria-describedby="plan-method-pyramidal" checked>.*id="plan-method-pyramidal">Mostly easy, some work around your threshold.*<details name="plan-methods"><summary>Other methods \(1\).*id="plan-method-method">These methods have no.*value="friel" disabled aria-describedby="plan-method-method".*<\/details>/s);
  assert.match(methodsHtml({ ...DATA, goals: [race("a", { lacks: "core sessions" })] }, PICKED), /cannot: core sessions/);
});

test("a ride asks what kind of race it is, and each kind has its own methods", () => {
  const method = (id, reason = null) => ({ id, name: id, reason, under_way: null });
  const kinds = [
    { id: "time_trial", distance: "time_trial", reason: null, lacks: null, method: "coggan", methods: [method("coggan"), method("friel", "method")] },
    { id: "gran_fondo", distance: "gran_fondo", reason: null, lacks: null, method: "friel", methods: [method("coggan"), method("friel")] },
  ];
  const data = { ...DATA, goals: [race("r", { ...kinds[1], id: "r", sport: "ride", kind: "gran_fondo", kinds })] };
  const first = { goal: "r", method: "friel" };
  assert.match(goalsHtml(data, first), /value="r" checked/);
  assert.match(kindsHtml(data, first), /What kind of race is it\?.*value="time_trial" aria-describedby="plan-kind-time_trial">.*value="gran_fondo" aria-describedby="plan-kind-gran_fondo" checked>/s);
  assert.match(methodsHtml(data, first), /value="friel" aria-describedby="plan-method-friel" checked/);
  assert.match(methodsHtml(data, { ...first, kind: "time_trial", method: "coggan" }), /value="friel" disabled/);
  assert.equal(planAnswers(data, first, OUTCOME).details.settings.distance, "gran_fondo");
  assert.equal(planAnswers(data, { ...first, kind: "time_trial" }, OUTCOME, { goOn: true }).details.settings.distance, "time_trial");
  assert.equal(kindsHtml(DATA, PICKED), "");
  assert.ok(!("distance" in planAnswers(DATA, PICKED, OUTCOME).details.settings));
});

test("a goal begins with the method that is recommended first, not the first of the list", () => {
  const both = [{ id: "p", name: "P", reason: null }, { id: "best", name: "Best", reason: null }, { id: "no", name: "No", reason: "method" }];
  const goal = race("a", { methods: both, method: "best" });
  assert.equal(pickMethod({ goal: "b", method: "p" }, goal), "best");
  assert.equal(pickMethod({ goal: "a", method: "p" }, goal), "p", "the plan he has");
  assert.equal(pickMethod({ goal: "b", method: null }, goal, "p"), "p", "his own choice here");
  assert.equal(pickMethod({ goal: "b", method: null }, goal, "no"), "best");
  assert.equal(pickMethod({ goal: "b", method: null }, { ...goal, method: "no" }), "p");
});

test("what a plan cannot take into account is the athlete's choice", () => {
  const leave = { goal: "run:half:road:pyramidal:2027-06-06", what: ["race_after"] };
  const stays = { blocked: { what: ["another <race>"], leave_out: leave, calendar: true, settings: false } };
  const html = blockedHtml(DATA, PICKED, stays);
  assert.match(html, /<li>another &lt;race&gt;<\/li>.*nothing is made yet.*stays in your calendar.*data-leave.*does not follow your answers.*data-former/s);
  assert.ok(!/Your setting stays/.test(html) && !/btn primary/.test(html));
  // A plan that goes on is not replaced; without a way to leave it out that is not offered.
  assert.ok(!/data-former/.test(blockedHtml(DATA, PICKED, stays, { goOn: true })));
  assert.ok(!/data-leave/.test(blockedHtml(DATA, PICKED, { blocked: { ...stays.blocked, leave_out: null } })));
});

const NO_TIME = {
  short_of_goal: "run:half:road:pyramidal:2027-06-06",
  no_time: {
    lacks: ["longest run 70 of 100 minutes"], from: "2027-08-01", short: "time",
    shorter: { name: "10 km", race: { distance_m: 10000 } },
    first_steps: { plan: "ride-base", name: "Ride base", minutes: 15 },
  },
};

test("without enough time the form says why and what does work, and makes nothing by itself", () => {
  const html = shortHtml(DATA, PICKED, NO_TIME);
  assert.match(html, /not enough time.*longest run 70 of 100 minutes.*nothing is made yet/s);
  assert.match(html, /15 minutes without stopping.*data-first-steps>Go to &quot;Ride base&quot;/s);
  assert.match(html, /From [^<]*2027 there is enough time.*data-later.*this: 10 km\..*data-shorter.*this plan only.*data-anyway/s);
  assert.ok(!/btn primary/.test(html), "no way is put before the others");
  // Only what the server found to work is offered; the athlete's own choice always is.
  const bare = shortHtml({ ...DATA, ready: [] }, PICKED, { ...NO_TIME, no_time: { lacks: ["x"] } });
  assert.ok(!/data-first-steps|data-later|data-shorter/.test(bare) && /data-anyway/.test(bare));
  const running = { ...DATA, goals: [race("a", { methods: [{ ...METHODS[1], under_way: { since: "2026-12-07" } }] })] };
  assert.match(shortHtml(running, PICKED, NO_TIME), /your plan stays as it is/);
});

test("when a later race is not enough the form says what is, or that nothing is yet", () => {
  const found = (no_time) => shortHtml(DATA, PICKED, { ...NO_TIME, no_time: { lacks: ["x"], ...no_time } });
  const days = found({ more: { days: 4, from: "2027-08-01" } });
  assert.match(days, /A later race alone is not enough\. With 4 training days a week there is enough time from [^<]*2027\..*data-more-time>Change my training days/s);
  assert.ok(!/data-later/.test(days));
  assert.match(found({ more: { hours: 7.5 } }), /With at most 7\.5 hours a week you do get there\..*data-more-time>Change my hours/s);
  assert.match(found({ more: { days: 4, hours: 8 } }), /With 4 training days and at most 8 hours a week you do get there/);
  // Said only when the server found that the start is why; an event or a limit can be it too.
  assert.match(found({ too_far: true }), /A later race is not enough either/);
  for (const other of [{}, { from: "2027-08-01" }]) assert.ok(!/A later race is not enough either/.test(found(other)));
});

test("a way that gives a plan which a holiday makes tight says so", () => {
  const found = (no_time) => shortHtml(DATA, PICKED, { ...NO_TIME, no_time: { lacks: ["x"], ...no_time } });
  const tight = /The plan is then tight because of your holiday\./;
  assert.match(found({ from: "2027-06-06", from_tight: true }), tight);
  assert.doesNotMatch(found({ from: "2027-06-06" }), tight);
  assert.match(found({ more: { hours: 7, tight: true } }), tight);
  const stays = (more) => ({ blocked: { what: ["x"], leave_out: null, more, max: 6.5 } });
  assert.match(blockedHtml(DATA, PICKED, stays({ hours: 7.5, tight: true })), tight);
  assert.doesNotMatch(blockedHtml(DATA, PICKED, stays({ hours: 7.5 })), tight);
});

test("the heading and its sentence name what there is too little of", () => {
  const head = (short) => shortHtml(DATA, PICKED, { ...NO_TIME, no_time: { lacks: ["x"], short } });
  assert.match(head("time"), /There is not enough time for this goal<\/h2>.*In this time you do not/s);
  assert.match(head("days"), /too few training days for this goal<\/h2>.*With your training days you do not/s);
  assert.match(head("hours"), /too few hours a week for this goal<\/h2>.*With your hours you do not/s);
  assert.match(head("mix"), /This plan does not reach your goal yet<\/h2>.*>[^<]*You do not safely/s);
  for (const short of ["days", "hours", "mix"]) assert.ok(!/enough time|[Ii]n this time/.test(head(short)));
});

test("a ride of another kind that does work can be chosen there", () => {
  const html = shortHtml(DATA, PICKED, { ...NO_TIME, no_time: { lacks: ["x"], shorter: { name: "a time trial", race: null, kind: "time_trial" } } });
  assert.match(html, /Another kind of race.*this: Time trial\. Choose it only when your race is of that kind\..*data-other-kind>Show my plan/s);
  assert.ok(!/A shorter distance|data-shorter/.test(html));
});

test("too few hours say how many the goal needs, and the answer can be changed there", () => {
  const stays = { blocked: { what: ["x"], leave_out: null, calendar: false, settings: false, more: { hours: 7.5 }, max: 6 } };
  const html = blockedHtml(DATA, PICKED, stays);
  assert.match(html, /up to 7\.5 hours.*You gave at most 6\..*data-hours>Show my plan with at most 7\.5 hours a week.*data-former/s);
  assert.ok(!/data-former/.test(blockedHtml(DATA, PICKED, stays, { goOn: true })));
});

test("both ways get the same answers, and a season that starts next Monday", () => {
  const direct = planAnswers(DATA, PICKED, OUTCOME);
  const { request, ...coach } = planAnswers(DATA, PICKED, OUTCOME, { request: " no Fridays " });
  assert.equal(request, "no Fridays");
  assert.deepEqual(coach, direct);
  assert.deepEqual(direct, {
    goal: "a", method: "pyramidal", period: "race", days: ["1", "3", "6"],
    details: { settings: { builder: "template", starting_point: { ...OUTCOME.starting_point, again: "2027-01-11" }, hours_max: 5 }, long_days: { run: [6] } },
  });
});

test("a plan that goes on gets no answers about the start, so nothing is saved in silence", () => {
  const { details } = planAnswers(DATA, PICKED, OUTCOME, { goOn: true });
  assert.deepEqual(details, { settings: { hours_max: 5 }, long_days: { run: [6] } });
});

test("what was cleared goes along as taken back", () => {
  const { days, details } = planAnswers(DATA, PICKED, { training_days: null, hours_max: null, strength: false }, { goOn: true });
  assert.equal(days, undefined);
  assert.deepEqual(details, { settings: { strength: false }, cleared: ["training_days", "hours_max"] });
});

test("on a plan under way the form says that answers change nothing, and offers to start again", () => {
  const running = { ...DATA, goals: [race("a", { methods: [{ ...METHODS[1], under_way: { since: "2026-12-07", template: true } }] })] };
  const html = makeHtml(running, PICKED, { how: "direct", run: "again" });
  assert.match(html, /change nothing in it, unless you start again/);
  assert.match(html, /name="run" value="again" checked/);
  assert.ok(!/name="run"[^>]* checked/.test(makeHtml(running, PICKED, { how: "direct", run: "" })), "neither is chosen beforehand");
  assert.ok(!makeHtml(DATA, PICKED, { how: "direct" }).includes('name="run"'));
});

test("without an AI coach the plan is made directly, and there is no other choice", () => {
  assert.match(makeHtml(DATA, PICKED, { how: "coach" }), /Go to the AI coach/);
  const html = makeHtml({ ...DATA, coach: "off" }, PICKED, { how: "coach" });
  assert.ok(!html.includes('name="how"'));
  assert.match(html, /Show my plan/);
});

const PREVIEW = {
  plan: false, new_plan: true, weeks: [{ monday: "2027-01-11", week: 1, before: null, after: { phase: "base", kind: "load", hours: 2 }, sessions: { added: 1, moved: 0, changed: 0, removed: 0 }, list: { added: [{ name: "Easy run", date: "2027-01-12" }], moved: [], changed: [], removed: [] } }],
  races: [], warnings: [], blocks: [], new_sports: [], counts: { weeks: 1, targets: 0, sessions: 1 }, sessions: { added: 1 }, from_day: "2027-01-11", start_point: null,
  glance: { weeks: 21, race_date: "2027-06-06", first_hours: 2, peak_hours: 5, longest: { run: 100 }, over_max: null },
};
const FIRST = [{ monday: "2027-01-11", sessions: [{ date: "2027-01-12", name: "Easy run", sport: "run", seconds: 2700 }] }];
const template = (more = {}) => ({ kind: "template", first: "2027-01-11", fresh: true, starts: { run: { longest: 90, week: 150, quality: 15, said: ["quality"] } }, asks: { run: 96 }, outlook: { state: "on_course", text: null }, why: null, ...more });

test("the preview says where you start, the outlook and the first weeks, with one place for the chart", () => {
  const html = bodyHtml({ ...PREVIEW, first_weeks: FIRST, template: template() });
  assert.match(html, /2 h 30 min in a usual week, longest session 1 h 30 min/);
  assert.match(html, /on course/);
  // The rows of the calendar's week, with the sport's symbol, and no list in a list.
  assert.match(html, /The first weeks.*<h4>Week 1<\/h4><ul class="plain wv-items"><li class="wv-item"[^>]*data-sport="run".*<svg.*Easy run.*45 min/s);
  assert.ok(!/<li[^>]*>(?:(?!<\/li>).)*<ul/s.test(html.slice(html.indexOf("The first weeks"), html.indexOf("<details"))));
  assert.equal(html.split(SEASON_CHART).length, 2);
  // The length once: behind the day, not in the name too.
  const named = [{ ...FIRST[0], sessions: [{ ...FIRST[0].sessions[0], name: "Easy run 45 min" }] }];
  assert.equal(bodyHtml({ ...PREVIEW, first_weeks: named, template: template() }).match(/45 min/g).length, 1);
  assert.match(html, /longest run of at least 1 h 36 min/);
  // Counted as the chart above it does, with what comes on top.
  const glance = { ...PREVIEW.glance, first_hours: 1.95, fixed_min: 75 };
  assert.match(bodyHtml({ ...PREVIEW, glance, template: template() }), /start with 1 h 57 min a week, and grow to 5 h 00 min\..*fixed trainings come on top of that: up to 1 h 15 min a week/s);
  const above = { ...PREVIEW.glance, on_top: { minutes: 40, what: ["core", "mobility"] } };
  assert.match(bodyHtml({ ...PREVIEW, glance: above, template: template() }), /On top of that: core and mobility, up to 40 min a week\./);
  assert.match(bodyHtml({ ...PREVIEW, template: template({ asks: { swim: 42 } }) }), /longest swim of at least 42 min/);
  assert.match(html, /, 15 min of hard work/);
  assert.match(templateHtml({ template: template({ starts: { run: { quality: 25 } } }), new_plan: true }), />an estimated 25 min of hard work/);
  const tight = templateHtml({ ...PREVIEW, template: template({ outlook: { state: "tight", text: "Made-up tight." } }) });
  assert.match(tight, /Made-up tight\./);
  assert.ok(!tight.includes("at least"));
});

test("without a template it says why, and that the answers are not followed", () => {
  const html = templateHtml({ ...PREVIEW, template: template({ kind: "weeks", starts: {}, asks: {}, outlook: null, why: "core sessions" }) });
  assert.match(html, /cannot hold this: core sessions\. .*do not follow your answers/);
});

test("a plan that is replaced says so, a plan that goes on too, and without a template nothing changes", () => {
  assert.match(templateHtml({ ...PREVIEW, new_plan: false, template: template() }), /takes the place of your plan/);
  assert.match(templateHtml({ ...PREVIEW, new_plan: false, template: template({ fresh: false }) }), /do not change it/);
  assert.equal(templateHtml(PREVIEW), "");
  assert.ok(!bodyHtml(PREVIEW).includes("data-season-chart"));
});

test("a plan that is made again does not call that a large change, nor a week that only moves 'none'", () => {
  const moved = { monday: "2027-01-11", week: 1, before: null, after: null, sessions: { added: 0, moved: 2, changed: 0, removed: 0 }, list: null };
  const large = { kind: "large_beyond_horizon", weeks: 14, sessions: 67 };
  const data = { ...PREVIEW, new_plan: false, weeks: [moved], warnings: [large] };
  const again = bodyHtml({ ...data, template: template() });
  assert.ok(!again.includes("horizon"));
  assert.match(again, /<td>stays the same<\/td><td>2 moved/);
  assert.match(bodyHtml({ ...data, template: template({ fresh: false }) }), /weeks further ahead too: 14 weeks and 67 workouts/);
  assert.match(bodyHtml(data), /Large change beyond the horizon.*<td>none<\/td>/s, "as it was without a template");
});

test("a plan that stays short of its goal says so first, and a start from nothing leads to the first steps", () => {
  const outlook = { state: "not_enough", text: "There is not enough time left." };
  const steps = { plan: "run-start", name: "Walk and run", minutes: 15 };
  const html = templateHtml({ template: template({ outlook, first_steps: steps }), new_plan: true, first_steps: true });
  assert.match(html, /<p class="notice warning" data-outlook="not_enough"><b>This plan stays short of your goal\.<\/b>/);
  assert.match(html, /data-first-steps>Go to &quot;Walk and run&quot;/);
  // Another page than the plan form cannot go there.
  assert.ok(!/data-first-steps/.test(templateHtml({ template: template({ outlook, first_steps: steps }), new_plan: true })));
  assert.ok(!/stays short/.test(templateHtml({ template: template(), new_plan: true })));
});

// Without a race: blocks of some weeks with a test at the end (#1226).
const BLOCK_METHODS = [{ id: "stayfit", name: "Stay fit", reason: null, under_way: null }, { id: "friel", name: "Friel", reason: "no_fit", under_way: null }];
const inSport = (sport, more = {}) => ({ id: sport, sport, name: `Stay fit: ${sport}`, date: "2027-04-04", method: "stayfit", methods: BLOCK_METHODS, reason: null, lacks: null, ...more });
const KINDS = [inSport("run"), inSport("swim")];
const WITH_BLOCKS = { ...DATA, goal: null, blocks: [{ ...KINDS[0], id: "block:fit", block: "fit", kind: "run", kinds: KINDS, weeks: 12 }] };
const FIT = { goal: "block:fit", kind: "swim", method: "stayfit" };

test("a plan without a race is a goal with its sports, and the other methods are grey", () => {
  const html = goalsHtml(WITH_BLOCKS, FIT);
  assert.match(html, /Without a race.*value="block:fit" checked.*A block of 12 weeks with a test at the end\..*value="ready:ride-base"/s);
  assert.match(html, /Which sport\?.*value="run">.*value="swim" checked>/s);
  assert.match(methodsHtml(WITH_BLOCKS, FIT), /value="stayfit".*id="plan-method-no_fit">These methods are made to work toward something.*value="friel" disabled/s);
});

test("nobody gets a plan without a race by default", () => {
  assert.deepEqual(firstPick({ ...WITH_BLOCKS, goals: [] }), { goal: null, method: null });
  assert.equal(firstPick(WITH_BLOCKS).goal, "a");
  assert.equal(firstPick({ ...WITH_BLOCKS, goal: "block:fit", method: "stayfit" }).goal, "block:fit");
});

test("the answers of a block name its sport, and hold no distance and no race", () => {
  const found = planAnswers(WITH_BLOCKS, FIT, OUTCOME);
  assert.equal(found.goal, "block:fit:swim");
  assert.ok(!("period" in found) && !("distance" in found.details.settings));
});

test("a block says until when it lasts, and the former way is not offered for it", () => {
  assert.match(makeHtml(WITH_BLOCKS, FIT, { how: "direct" }), /Stay fit: swim, until /);
  const html = blockedHtml(WITH_BLOCKS, FIT, { blocked: { what: ["a race"], leave_out: {}, calendar: true } });
  assert.ok(/data-leave/.test(html) && !/data-former/.test(html));
});

test("what comes after a block is one offer with its reason, and a race says so", () => {
  const offer = { goal: "block:fit", kind: "run", method: "stayfit", name: "Stay <fit>", date: "2027-06-27", first: "2027-04-05", until: "2027-04-04", why: "Your test was better.", ends: true, race: false };
  const html = offerHtml(offer, "2027-04-02");
  assert.match(html, /Your next block.*Your block ends on .*Your test was better\..*data-take-offer>Make my next block/s);
  assert.match(offerHtml(offer, "2027-04-20"), /Your block ended on /);
  assert.ok(!/is in your calendar too/.test(html));
  const short = offerHtml({ ...offer, short_for: { name: "Made-up <42>", date: "2027-07-04" } }, "2027-04-02");
  assert.match(short, /Made-up &lt;42&gt; on [^<]*2027 is in your calendar too, but with the time and the hours/);
  const race = offerHtml({ ...offer, race: true, ends: false, name: "Made-up <10>" }, "2027-02-01");
  assert.match(race, /Go on toward Made-up &lt;10&gt;.*from where you are now/s);
  assert.ok(!/Your test/.test(race));
  assert.equal(offerHtml(null, "2027-02-01"), "");
  assert.match(goalsHtml({ ...WITH_BLOCKS, offer }, FIT), /data-take-offer/);
});

test("the preview of a block says how it ends, and nothing of a goal or a race", () => {
  const template = { kind: "template", first: "2027-01-11", fresh: true, starts: {}, asks: {}, outlook: { state: "not_enough", text: "Your fullest week has 90 minutes." }, block: { until: "2027-04-04", test: true } };
  const html = templateHtml({ template, weeks: [] });
  assert.match(html, /Your block.*ends on .*with a test in the last week.*Your fullest week has 90 minutes/s);
  assert.ok(!/Your goal|stays short/.test(html));
  assert.ok(!/test in the last week/.test(templateHtml({ template: { ...template, block: { until: "2027-04-04", test: false } }, weeks: [] })));
});
