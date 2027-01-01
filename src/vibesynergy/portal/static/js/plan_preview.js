// A preview before your own change of the plan builder settings or a race or event
// reshapes the season plan (#245). The server runs the same engine as a dry run with your
// change applied in memory (query/plan_changes.py, nothing is written) and this dialog shows
// what would change: where the build starts from (#251), per week the phase, kind and hours
// before and after, the sessions added, moved, changed or taken out (listed for the first
// weeks), the taper and recovery around the races, and the warnings. Then you choose:
// - Doorvoeren: carried out at once (one plan revision, with undo and comments), and your AI
//   coach fine-tunes it right after;
// - Opslaan als concept: kept as a draft that changes nothing until you carry it out;
// - Annuleren: nothing happens.
// The dialog is modal (a native <dialog>): focus goes to its heading, Escape cancels, and
// focus returns to the button that opened it.
// A revision already running (#267): Doorvoeren then shows "Er loopt al een herziening
// (gestart om 14:05)" in the dialog, with Wacht en voer daarna uit (saved now, carried out
// when that one ends), Onderbreken en nu uitvoeren (its AI coach stops fine-tuning; the
// builder's part stands, and yours runs next), Opslaan als concept and Annuleren. Focus
// goes to the notice's heading; nothing is saved until you choose.
// Mixed-sport seasons (#254): the race blocks for B and C races in another sport are listed;
// a block that does not fit has its choices (finish, C, more hours, accept the risk) and a
// sport the plan does not train yet asks whether to add it and with which method. Each
// answer runs the preview again with that edit, and Doorvoeren carries out all of it.
import { get, post } from "./api.js";
import { esc, hoursMinutes, isNum, longDate, number, shortDate, shortDay, userDateTime } from "./format.js";
import { N, t } from "./i18n.js";
import { once, phaseText } from "./plan_phase.js";
import { itemHtml } from "./week_view.js";
import { lengthText } from "./workout_read.js";
import { noRaceHtml, openReady } from "./ready_link.js";
import { sportKey, sportLabel } from "./symbols.js";
import { progressLine, refreshRevisionStatus, runningTitle } from "./revision_status.js";

// The one place for the season chart (#1191), in the preview and at the end of the plan form.
export const SEASON_CHART = "<div data-season-chart hidden></div>";

const KINDS = { load: N("Load week"), recovery: N("Recovery week"), race: N("Race week"), taper: N("Taper week") };
let opened = null;

function stateText(state) {
  if (!state) return t("none");
  const bits = once([phaseText(state.phase), state.kind ? t(KINDS[state.kind] || state.kind) : "", isNum(state.hours) ? hoursMinutes(state.hours * 3600) : ""]);
  return bits.join(" · ") || t("none");
}

// What becomes of a week; one that is not in the plan yet has nothing before it.
export const changeText = (w) => (w.before ? `${stateText(w.before)} → ${stateText(w.after)}` : stateText(w.after));

// A week in which only workouts move has nothing to say about itself.
const sameText = (data, week) => (data.template && !week.after ? t("stays the same") : stateText(week.after));

function weekName(week) {
  return week.week != null ? t("Week {n}", { n: week.week }) : t("Week of {date}", { date: shortDate(week.monday) });
}

function sessionItems(list) {
  const out = [];
  for (const s of list.added) out.push(t("Added: {name}, {date}", { name: s.name || "", date: shortDay(s.date) }));
  for (const s of list.moved) out.push(t("Moved: {name}, {from} to {date}", { name: s.name || "", from: shortDay(s.from), date: shortDay(s.date) }));
  for (const s of list.changed) out.push(t("Changed: {name}, {date}", { name: s.name || "", date: shortDay(s.date) }));
  for (const s of list.removed) out.push(t("Taken out: {name}, {date}", { name: s.name || "", date: shortDay(s.date) }));
  return out;
}

function countsText(n) {
  const parts = [];
  if (n.added) parts.push(t("{n} added", { n: n.added }));
  if (n.moved) parts.push(t("{n} moved", { n: n.moved }));
  if (n.changed) parts.push(t("{n} changed", { n: n.changed }));
  if (n.removed) parts.push(t("{n} taken out", { n: n.removed }));
  return parts.join(", ");
}

function weeksHtml(data) {
  if (!data.weeks.length) return "";
  const rows = data.weeks.map((w) => {
    const same = JSON.stringify(w.before) === JSON.stringify(w.after);
    const state = same ? esc(sameText(data, w)) : esc(changeText(w));
    return `<tr><th scope="row">${esc(weekName(w))}<div class="sub">${esc(shortDate(w.monday))}</div></th>
      <td>${state}</td><td>${esc(countsText(w.sessions) || "–")}</td></tr>`;
  }).join("");
  return `<h3 id="plan-preview-weeks">${esc(t("Per week"))}</h3>
    <div class="table-wrap"><table class="plan-preview-weeks" aria-labelledby="plan-preview-weeks">
      <thead><tr><th scope="col">${esc(t("Week"))}</th><th scope="col">${esc(t("Phase, kind and hours: before → after"))}</th><th scope="col">${esc(t("Sessions"))}</th></tr></thead>
      <tbody>${rows}</tbody></table></div>`;
}

function listsHtml(data) {
  const listed = data.weeks.filter((w) => w.list);
  if (!listed.length) return "";
  const more = data.weeks.filter((w) => !w.list && Object.values(w.sessions).some(Boolean)).length;
  return `<h3>${esc(t("Sessions in the first weeks"))}</h3>
    <ul class="plain plan-preview-lists">${listed.map((w) => `<li><b>${esc(weekName(w))}</b><ul>${sessionItems(w.list).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></li>`).join("")}</ul>
    ${more ? `<p class="sub">${esc(t("And sessions in {n} later weeks.", { n: more }))}</p>` : ""}`;
}

function raceHtml(race) {
  const name = race.priority ? `${race.title} (${race.priority})` : race.title;
  const head = race.date
    ? t("{name}, {date}", { name, date: shortDay(race.date) })
    : t("{name}, taken out", { name });
  if (!race.changed) return `<li>${esc(head)}: ${esc(t("taper and recovery stay the same."))}</li>`;
  const weeks = race.weeks
    .filter((w) => JSON.stringify(w.before) !== JSON.stringify(w.after))
    .map((w) => `<li>${esc(shortDate(w.monday))}: ${esc(changeText(w))}</li>`)
    .join("");
  const was = race.priority_before && race.priority_before !== race.priority ? ` ${t("(was {letter})", { letter: race.priority_before })}` : "";
  return `<li>${esc(head + was)}${weeks ? `<ul>${weeks}</ul>` : ""}</li>`;
}

function racesHtml(data) {
  if (!data.races.length) return "";
  return `<h3>${esc(t("Taper and recovery around your races"))}</h3><ul class="plain plan-preview-races">${data.races.map(raceHtml).join("")}</ul>`;
}

// Race blocks (#254): a B or C race in another sport than the season's gets a block of that
// sport. One line per block; the choices when one does not fit; the question whether to add a
// sport the plan does not train yet, and with which sport method.
const BLOCK_NAMES = { run: N("running block"), ride: N("cycling block"), swim: N("swimming block") };
const SPORT_WORDS = { run: N("sport.running"), ride: N("sport.cycling"), swim: N("sport.swimming") };

/** A race block in one line: "Half (B): running block from week 18, 2→3 sessions a week, …". */
export function blockText(b) {
  const race = b.race || {};
  const name = race.priority ? `${race.title} (${race.priority})` : race.title || "";
  const bits = [t("{name}: {block} from week {n}", { name, block: t(BLOCK_NAMES[b.sport] || b.sport), n: b.from_week })];
  if (b.sessions_sharpen) {
    bits.push(t("{before}→{after} sessions a week", { before: b.sessions_before, after: b.sessions_sharpen }));
    if (b.long_to_minutes) bits.push(t("long session up to {time}", { time: hoursMinutes(b.long_to_minutes * 60) }));
  } else {
    bits.push(t("{n} sessions a week", { n: b.sessions_before }));
  }
  if (b.taper_weeks) bits.push(t("{n} week(s) taper", { n: b.taper_weeks }));
  if (b.borrowed_hours) bits.push(t("borrows up to {hours} h a week from your main sport", { hours: hoursText(b.borrowed_hours) }));
  if (b.goal === "finish") bits.push(t("goal: finish"));
  if (b.goal === "accept") bits.push(t("risk accepted"));
  return bits.join(", ");
}

function blocksHtml(data) {
  if (!data.blocks?.length) return "";
  return `<h3>${esc(t("Race blocks in another sport"))}</h3>
    <ul class="plain plan-preview-blocks">${data.blocks.map((b) => `<li>${esc(blockText(b))}</li>`).join("")}</ul>`;
}

const CHOICES = {
  finish: () => t("Lower the goal to finishing"),
  C: () => t("Make it a C race: no sharpening, only easy days around it"),
  hours: (c) => t("Raise your hours to {low}–{high} h a week", { low: hoursText(c.hours_min), high: hoursText(c.hours_max) }),
  accept: () => t("Accept the risk: build the whole block"),
};

function choicesHtml(w, i) {
  if (w.kind !== "block" || !w.choices?.length) return "";
  const buttons = w.choices.filter((c) => c.edit && CHOICES[c.choice])
    .map((c) => `<button class="btn small" type="button" data-preview-choice="${i}:${w.choices.indexOf(c)}">${esc(CHOICES[c.choice](c))}</button>`).join(" ");
  return buttons ? `<p class="actions" role="group" aria-label="${esc(t("Choices for {race}", { race: w.race?.title || "" }))}">${buttons}</p>` : "";
}

function newSportsHtml(data) {
  if (!data.new_sports?.length) return "";
  return data.new_sports.map((ns) => {
    const word = t(SPORT_WORDS[ns.sport] || ns.sport);
    const id = `preview-sport-${esc(ns.sport)}`;
    const methods = (ns.methods || []).map((m) => `<option value="${esc(m.id)}"${m.id === ns.suggested ? " selected" : ""}>${esc(m.name)}</option>`).join("");
    return `<fieldset class="settings-field plan-preview-sport" data-preview-sport-box="${esc(ns.sport)}">
      <legend>${esc(t("Add {sport} to your plan?", { sport: word }))}</legend>
      <p class="sub">${esc(t("For: {races}. Your plan does not train {sport} yet; this preview adds it with the suggested method.", { races: (ns.races || []).join(", "), sport: word }))}</p>
      <label class="check"><input type="radio" name="${id}" value="yes" checked> <span>${esc(t("Yes, with this method"))}</span></label>
      ${methods ? `<label>${esc(t("Method for {sport}", { sport: word }))} <select class="btn" name="${id}-method">${methods}</select></label>` : ""}
      <label class="check"><input type="radio" name="${id}" value="no"> <span>${esc(t("No: only the race, with easy days around it"))}</span></label>
      <p class="actions"><button class="btn small" type="button" data-preview-sport="${esc(ns.sport)}">${esc(t("Use this answer"))}</button></p>
    </fieldset>`;
  }).join("");
}

/** The edits with one more (a choice from the preview, #254): settings merge into the
 * settings edit, a race change into that race's edit, ``pending`` into the race being added. */
export function withEdit(edits, edit) {
  const out = edits.map((e) => ({ ...e, ...(e.values ? { values: { ...e.values } } : {}), ...(e.settings ? { settings: { ...e.settings } } : {}) }));
  if (edit.pending) {
    const add = out.find((e) => e.subject === "race" && e.action === "add");
    if (add) add.values = { ...add.values, ...edit.values };
    return out;
  }
  if (edit.subject === "settings") {
    const found = out.find((e) => e.subject === "settings");
    if (found) found.settings = { ...found.settings, ...edit.settings };
    else out.unshift({ subject: "settings", settings: { ...edit.settings } });
    return out;
  }
  const same = out.find((e) => e.subject === "race" && e.action !== "delete" && e.id && e.id === edit.id);
  if (same) same.values = { ...same.values, ...edit.values };
  else out.push({ ...edit, values: { ...edit.values } });
  return out;
}

// The weeks whose hours the sessions cannot hold (#290 F34): one calm line, nothing to do.
const LIMIT_SPORTS = { run: N("Running"), ride: N("Cycling"), swim: N("Swimming") };

function limitsText(w) {
  const sports = Object.entries(w.sports).sort(([a], [b]) => a.localeCompare(b))
    .map(([sport, hours]) => t("{sport} up to {hours} h", { sport: t(LIMIT_SPORTS[sport] || sport).toLowerCase(), hours: number(Number(hours), 1) }));
  const weeks = (w.weeks || []).slice(0, 6).map((d) => shortDate(d)).join(", ") + ((w.weeks || []).length > 6 ? " …" : "");
  return t("In {n} weeks your hours target is higher than the sessions can hold (their limits in the knowledge base): {sports} under the target ({weeks}). Nothing needs to be done; if you want those hours, add a day for that sport or lower the hours.", {
    n: (w.weeks || []).length, sports: sports.join(` ${t("and")} `), weeks,
  });
}

// The builder's day choices of before #335, no longer used: named in the builder and in the
// preview until a Save leaves them out. The times of day are one name.
const UNUSED_PREFS = {
  run_days: N("Run days"), ride_days: N("Ride days"), brick_days: N("Brick"),
  key_run_days: N("Key sessions running"), key_ride_days: N("Key sessions cycling"), key_swim_days: N("Key sessions swimming"),
  test_days: N("Test day"), open_water_days: N("Open water"), easy_days: N("Days that stay easy"), hard_days: N("Hard days"),
  max_per_day: N("At most sessions a day"),
};
// The builder's own choices of before #339: two a day and strength days follow the method;
// mobility and core are only on or off (their frequency and days come from the method).
const UNUSED_SETTINGS = { doubles: N("Two sessions on one day"), strength_place: N("Strength days") };
const UNUSED_LIGHT = { mobility: N("Mobility: how often and which days"), core: N("Core: how often and which days") };
const UNUSED_TIMES = ["key_time", "long_time", "easy_time", "swim_time", "run_time", "ride_time", "strength_time"];
export const UNUSED_PREF_KEYS = [...Object.keys(UNUSED_PREFS), ...UNUSED_TIMES];

/** The stored choices no longer used, in words: "Run days, Days that stay easy, Time of day". */
export function unusedText(keys) {
  const all = keys || [];
  const names = all.filter((k) => UNUSED_PREFS[k]).map((k) => t(UNUSED_PREFS[k]));
  if (all.some((k) => UNUSED_TIMES.includes(k))) names.push(t("Time of day"));
  names.push(...all.filter((k) => UNUSED_SETTINGS[k]).map((k) => t(UNUSED_SETTINGS[k])));
  for (const [key, name] of Object.entries(UNUSED_LIGHT)) {
    if (all.some((k) => k.startsWith(`${key}.`))) names.push(t(name));
  }
  return names.join(", ");
}

function warningText(w) {
  if (w.kind === "preferences_unused") {
    const list = unusedText(w.keys);
    if (!list) return "";
    return w.removed
      ? t("No longer used in the plan builder, removed with this change: {list}.", { list })
      : t("No longer used in the plan builder: {list}. The plan ignores them; your next Save in the plan builder removes them.", { list });
  }
  if (w.kind === "limits" && w.sports) return limitsText(w);
  if (w.kind === "large_beyond_horizon") return t("Large change beyond the horizon: {weeks} weeks and {sessions} sessions further ahead change.", { weeks: w.weeks ?? 0, sessions: w.sessions ?? 0 });
  if (w.kind === "kb_rule_missing" && !w.text) return t("A rule is missing in the season method: {rule}. Your AI coach proposes it.", { rule: w.rule || "" });
  return w.text || "";
}

function warningsHtml(data) {
  const text = (w) => (data.template && w.kind === "large_beyond_horizon"
    ? t("This changes weeks further ahead too: {weeks} weeks and {sessions} workouts.", { weeks: w.weeks ?? 0, sessions: w.sessions ?? 0 })
    : warningText(w));
  const lines = data.warnings.map((w, i) => [text(w), choicesHtml(w, i)]).filter(([x]) => x);
  if (!lines.length) return "";
  return `<div class="notice warning plan-preview-warnings"><h3>${esc(t("Note"))}</h3><ul>${lines.map(([x, c]) => `<li>${esc(x)}${c}</li>`).join("")}</ul></div>`;
}

// Build on your recent training (#251): where the new season starts from, as one line.
const START_SPORTS = { run: N("run {hours}"), ride: N("bike {hours}"), swim: N("swim {hours}"), strength: N("strength {hours}") };

function hoursText(h) {
  const cents = Math.round(h * 100);
  return number(h, cents % 100 === 0 ? 0 : cents % 10 === 0 ? 1 : 2);
}

function weekRef(item) {
  return item.week ? t("week {n}", { n: item.week }) : t("the week of {date}", { date: shortDate(item.monday) });
}

/** The starting point of a build (``start_point``) in words, or "" when there is none. */
export function startPointText(sp) {
  if (!sp) return "";
  if (!sp.used) {
    if (sp.reason === "no_history") return t("No recent training found to build on: the plan starts at your chosen hours.");
    return t("The plan starts from your settings alone: the season method has no rule yet for building on recent training.");
  }
  const split = Object.entries(sp.sports || {}).filter(([, h]) => h > 0)
    .map(([sport, h]) => t(START_SPORTS[sport] || "{hours}", { hours: hoursText(h) })).join(" · ");
  let out = split
    ? t("Last {n} weeks on average {hours} h ({split})", { n: sp.weeks, hours: hoursText(sp.average), split })
    : t("Last {n} weeks on average {hours} h", { n: sp.weeks, hours: hoursText(sp.average) });
  const first = sp.first;
  if (first) {
    out += t("; start {week} at {hours} h", { week: weekRef(first), hours: hoursText(first.hours) });
    const rec = sp.next_recovery;
    if (rec && rec.monday === first.monday) out += t(" (a recovery week)");
    else if (rec?.week) out += t(", recovery week {n} follows your rhythm", { n: rec.week });
    else if (rec) out += t(", the recovery week of {date} follows your rhythm", { date: shortDate(rec.monday) });
  }
  const extra = [];
  if (sp.race_recovery_weeks) extra.push(t("first {n} recovery week(s) after your race", { n: sp.race_recovery_weeks }));
  if (sp.calm) extra.push(t("the first weeks do not build up faster, as you chose"));
  if (sp.held) extra.push(t("you are tired, so the first week does not build up"));
  if (sp.missed) extra.push(sp.missed_counted ? t("{n} missed week(s) count in the average", { n: sp.missed }) : t("{n} missed week(s) do not count in the average", { n: sp.missed }));
  if (sp.tests_later?.length) extra.push(t("no new test yet where you tested recently"));
  return `${out}${extra.length ? `; ${extra.join("; ")}` : ""}.`;
}

function startPointHtml(data) {
  const text = startPointText(data.start_point);
  if (!text) return "";
  return `<h3>${esc(t("Starting point"))}</h3><p class="plan-preview-start">${esc(text)}</p>`;
}

// A plan that does not hold what the goal asks is not stored (query/plan_goal.py): what
// falls short, and what helps.
const LONGEST = {
  run: N("Longest run: {reached}, your goal asks {asked}"),
  ride: N("Longest ride: {reached}, your goal asks {asked}"),
  swim: N("Longest swim: {reached}, your goal asks {asked}"),
};

function gapText(g) {
  if (g.what === "brick") return t("Long ride with a run after it: {reached}, your goal asks {asked}", { reached: g.reached, asked: g.asked });
  const line = LONGEST[g.sport];
  return line ? t(line, { reached: hoursMinutes(g.reached * 60), asked: hoursMinutes(g.asked * 60) }) : "";
}

/** Why the change is not carried out, with what helps; "" when nothing stands in the way. */
export function blockedHtml(blocked, { first = false } = {}) {
  if (!blocked) return "";
  const head = blocked.whole
    ? t("With this your plan does not reach your goal")
    : t("With this your plan gets further from your goal");
  const { hours } = blocked;
  const helps = [];
  if (hours) helps.push(t("{low}–{high} hours a week", { low: hoursText(hours.low), high: hoursText(hours.high) }));
  else if (hours === undefined) helps.push(t("more hours a week"));
  if (blocked.moments?.length) helps.push(t("a fixed training that does not count toward your hours ({names})", { names: blocked.moments.join(", ") }));
  helps.push(t("another goal"));
  return `<div class="notice warning plan-preview-blocked"><h3>${esc(head)}</h3>
    <ul>${blocked.gaps.map(gapText).filter(Boolean).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    <p>${esc(first ? t("So no plan is made yet. What helps: {helps}.", { helps: helps.join(", ") }) : t("Your current plan stays as it is. What helps: {helps}.", { helps: helps.join(", ") }))}</p></div>`;
}

// A refusal with the builder's own prefix is written for a log, not for a reader.
const plainError = (text) => (String(text || "").startsWith("plan_builder:")
  ? t("These choices do not go together. Check the race, the sport and the method.")
  : t(text));

// Nothing would be made: a first plan the builder cannot build. A change beside a plan that is
// there can still be saved.
export const cannotApply = (data) => Boolean(data.blocked || data.stays || (data.new_plan && data.error));

const NO_GOAL = N("Choose a race in the future first. For a plan without a race, ask your AI coach or take a ready-made plan.");

function summaryText(data) {
  if (data.answers_only) return t("Your answers are kept. They change nothing in the plan you have now.");
  if (!data.plan && !data.new_plan) return t("You have no season plan yet, so this changes nothing in your plan now.");
  // No goal yet is a step to take, not a fault: its sentence says what to choose.
  if (data.error === NO_GOAL) return t(NO_GOAL);
  if (data.error) return t("The plan builder cannot build a season with this: {error}", { error: plainError(data.error) });
  const n = data.counts;
  if (nothing(data) && !data.unchanged) return t("Your calendar stays as it is. Your choices count from the next change of your plan on.");
  if (!n.weeks && !n.targets && !n.sessions) return t("This changes nothing in your season plan.");
  if (data.new_plan) {
    return t("This makes your first plan: {weeks} weeks from {date}, with {sessions} sessions.", {
      date: longDate(data.from_day),
      weeks: data.weeks.length,
      sessions: data.sessions.added,
    });
  }
  const sessions = countsText(data.sessions);
  return t("From {date}: {weeks} weeks change. Sessions: {sessions}.", {
    date: longDate(data.from_day),
    weeks: data.weeks.length,
    sessions: sessions || t("none"),
  });
}

/** How many trainings a new build leaves as they are, and how to have those built again too. */
export function agreedText(data) {
  if (!data.agreed) return "";
  const stay = data.agreed === 1 ? t("1 training you agreed to or changed stays as it is.") : t("{n} trainings you agreed to or changed stay as they are.", { n: data.agreed });
  return `${stay} ${t("Ask your AI coach if agreed trainings should be built again too.")}`;
}

const agreedHtml = (data) => (data.agreed ? `<p class="muted">${esc(agreedText(data))}</p>` : "");

function longestText(longest) {
  const time = Object.fromEntries(Object.entries(longest).map(([sport, minutes]) => [sport, lengthText({ seconds: minutes * 60 })]));
  if (time.ride && time.run) return t("Your longest ride gets to {ride}, your longest run to {run}.", time);
  if (time.ride) return t("Your longest ride gets to {ride}.", time);
  if (time.run) return t("Your longest run gets to {run}.", time);
  return time.swim ? t("Your longest swim gets to {swim}.", time) : "";
}

function lastsText(g, data) {
  const vars = { n: g.weeks, date: g.race_date ? longDate(g.race_date) : "" };
  if (!g.race_date || data.template?.block) return g.weeks === 1 ? t("Your plan takes 1 week.") : t("Your plan takes {n} weeks.", vars);
  return g.weeks === 1 ? t("1 week to your race on {date}.", vars) : t("{n} weeks to your race on {date}.", vars);
}

const ON_TOP = { strength: N("strength training"), core: N("core"), mobility: N("mobility") };

/** What the hours of a plan for a race do not count, while the chart above shows it. */
function onTopText(more) {
  if (!more) return "";
  const names = more.what.map((kind) => (ON_TOP[kind] ? t(ON_TOP[kind]) : sportLabel(kind)));
  const last = names.pop();
  const what = names.length ? `${names.join(", ")} ${t("and")} ${last}` : last;
  return t("On top of that: {what}, up to {time} a week.", { what, time: hoursMinutes(more.minutes * 60) });
}

/** A first plan in a few sentences: how long, the hours it starts and peaks at next to what
 * you do now, and the longest sessions. */
export function glanceText(data) {
  const g = data.glance;
  // A template counts in minutes, as the chart above it does.
  if (data.template) {
    const [from, to] = [g.first_hours, g.peak_hours].map((hours) => hoursMinutes(hours * 3600));
    return [
      lastsText(g, data),
      from === to ? t("You start with {from} a week.", { from }) : t("You start with {from} a week, and grow to {to}.", { from, to }),
      g.fixed_min ? t("Your fixed trainings come on top of that: up to {time} a week.", { time: hoursMinutes(g.fixed_min * 60) }) : "",
      onTopText(g.on_top),
      longestText(g.longest),
    ].filter(Boolean);
  }
  const from = hoursText(g.first_hours);
  const to = hoursText(g.peak_hours);
  const now = data.start_point?.used ? data.start_point.average : null;
  const grows = g.peak_hours - g.first_hours >= 0.5;
  const near = isNum(now) && Math.abs(now - g.first_hours) <= 0.1 * now;
  const one = from === "1";
  const start = near ? (one ? t("You start with 1 hour a week, which is about what you do now") : t("You start with {hours} hours a week, which is about what you do now", { hours: from }))
    : isNum(now) ? (one ? t("You start with 1 hour a week; lately you did {now}", { now: hoursText(now) }) : t("You start with {hours} hours a week; lately you did {now}", { hours: from, now: hoursText(now) }))
      : one ? t("You start with 1 hour a week") : t("You start with {hours} hours a week", { hours: from });
  return [
    lastsText(g, data),
    grows ? t("{start}, and grow to {hours}.", { start, hours: to }) : `${start}.`,
    longestText(g.longest),
  ].filter(Boolean);
}

// What the athlete should know before choosing: their own choices the plan could not follow.
// Everything else the builder noted waits under Details.
const TO_KNOW = new Set(["block", "equipment", "preference", "template_unfit", "after_plan", "goes_on", "coach_strength"]);
// A setting counts only when the athlete chose it, not a value of the method.
const toKnow = (w) => TO_KNOW.has(w.kind) || (w.kind === "setting" && !("from_method" in w));

function toKnowHtml(data) {
  const g = data.glance;
  const lines = [];
  if (g.over_max) {
    const vars = { n: g.over_max.weeks, hours: hoursText(g.over_max.hours) };
    lines.push(esc(vars.n === 1 ? t("In 1 week the workouts take longer than your maximum of {hours} hours.", vars) : t("In {n} weeks the workouts take longer than your maximum of {hours} hours.", vars)));
  }
  data.warnings.forEach((w, i) => { if (toKnow(w) && warningText(w)) lines.push(`${esc(warningText(w))}${choicesHtml(w, i)}`); });
  if (!lines.length) return "";
  return `<div class="notice plan-preview-know"><h3>${esc(t("Good to know"))}</h3><ul>${lines.map((x) => `<li>${x}</li>`).join("")}</ul></div>`;
}

const SPORT = { run: N("Running"), ride: N("Cycling"), swim: N("Swimming") };
const ASKS = {
  run: N("Your goal asks a longest run of at least {time}."),
  ride: N("Your goal asks a longest ride of at least {time}."),
  swim: N("Your goal asks a longest swim of at least {time}."),
};
const inMinutes = (minutes) => hoursMinutes(minutes * 60);

function startLine(sport, start, several) {
  const known = [
    start.week ? t("{time} in a usual week", { time: inMinutes(start.week) }) : "",
    start.longest ? t("longest session {time}", { time: inMinutes(start.longest) }) : "",
    // Hard work is never read as a fact: it is the athlete's own answer, or an estimate.
    !start.quality ? "" : start.said?.includes("quality") ? t("{time} of hard work in one session", { time: inMinutes(start.quality) }) : t("an estimated {time} of hard work in one session", { time: inMinutes(start.quality) }),
  ].filter(Boolean);
  const words = known.join(", ") || t("you begin with care");
  return several ? `${t(SPORT[sport])}: ${words}` : words;
}

/** A season from a plan template (#1189): where you start, what your goal asks and whether you
 * get there; or why there is no template for it. "" for every other plan. */
export function templateHtml(data) {
  const found = data.template;
  if (!found) return "";
  const lines = [];
  if (found.fresh && !data.new_plan) lines.push(`<p class="notice">${esc(t("This takes the place of your plan from {date} on. You can undo it.", { date: longDate(found.first) }))}</p>`);
  if (found.kind !== "template") {
    const why = found.why ? t("The plan template cannot hold this: {what}.", { what: found.why }) : t("The plan template does not get you to your goal from here.");
    lines.push(`<p class="notice warning">${esc(`${why} ${t("Your weeks are worked out without it, and do not follow your answers about where you start.")}`)}</p>`);
  } else if (found.fresh) {
    const starts = Object.entries(found.starts);
    lines.push(`<h3>${esc(t("Where you start"))}</h3><ul>${starts.map(([sport, start]) => `<li>${esc(startLine(sport, start, starts.length > 1))}</li>`).join("")}</ul>`);
  } else {
    lines.push(`<p>${esc(t("You go on with the plan that began on {date}. New answers about where you start do not change it.", { date: longDate(found.first) }))}</p>`);
  }
  const asks = Object.entries(found.asks || {});
  if (found.block) {
    const date = longDate(found.block.until);
    lines.push(`<h3>${esc(t("Your block"))}</h3><p data-block-ends>${esc(`${found.block.test ? t("It ends on {date}, with a test in the last week.", { date }) : t("It ends on {date}.", { date })} ${t("Nothing follows by itself: near the end you get one proposal for what comes next.")}`)}</p>${found.outlook?.text ? `<p>${esc(found.outlook.text)}</p>` : ""}`);
  } else if (found.outlook) {
    const { state: code, text } = found.outlook;
    const state = text || t("You are on course for your goal.");
    const short = code === "not_enough" && found.kind === "template";
    lines.push(`<h3>${esc(t("Your goal"))}</h3><p${short ? ' class="notice warning"' : ""} data-outlook="${esc(code)}">${short ? `<b>${esc(t("This plan stays short of your goal."))}</b> ` : ""}${esc(state)}</p>`);
    // Only where the page can go there: the plan form.
    if (found.first_steps && data.first_steps) lines.push(`<p><button class="btn" type="button" data-first-steps>${esc(t("Go to \"{plan}\"", { plan: found.first_steps.name }))}</button> <span class="sub">${esc(t("Your answers are kept."))}</span></p>`);
    // Short of the goal the sentence above has the numbers.
    if (asks.length && found.outlook.state === "on_course") lines.push(`<p class="sub">${esc(asks.map(([sport, minutes]) => t(ASKS[sport], { time: inMinutes(minutes) })).join(" "))}</p>`);
  }
  return `<div class="plan-preview-template">${lines.join("")}</div>${chartHtml(data) || SEASON_CHART}`;
}

/** The sessions of the first weeks of a new plan, in the rows of the calendar's week. */
function firstWeeksHtml(data) {
  const weeks = data.first_weeks || [];
  if (!weeks.length) return "";
  // The length stands behind the day already.
  const short = (s) => (s.seconds ? (s.name || "").replace(/\s+\d+\s*(?:min|['′])$/u, "") : s.name);
  const row = (s) => itemHtml({ kind: "workout", plan: true, sport: sportKey(s.sport), title: short(s) || sportLabel(s.sport), when: shortDay(s.date), seconds: s.seconds }, { canEdit: false });
  const name = (week) => weekName(data.weeks.find((w) => w.monday === week.monday) || week);
  return `<h3>${esc(t("The first weeks"))}</h3>${weeks.map((w) => `<h4>${esc(name(w))}</h4><ul class="plain wv-items">${w.sessions.map(row).join("")}</ul>`).join("")}`;
}

function firstPlanHtml(data) {
  // A plan that is made again changes every week: that is what was asked.
  const whole = (w) => data.template?.fresh && w.kind === "large_beyond_horizon";
  const rest = data.warnings.filter((w) => !toKnow(w) && w.kind !== "hours_cap" && !whole(w));
  return `${templateHtml(data)}${agreedHtml(data)}<div class="plan-preview-glance">${glanceText(data).map((x) => `<p>${esc(x)}</p>`).join("")}</div>
    ${toKnowHtml(data)}
    ${newSportsHtml(data)}${data.template ? firstWeeksHtml(data) : ""}
    ${data.template ? "" : chartHtml(data)}
    <details class="collapsible plan-preview-details"><summary>${esc(t("Details"))}</summary>
      ${startPointHtml(data)}
      ${warningsHtml({ ...data, warnings: rest })}
      ${blocksHtml(data)}
      ${weeksHtml(data)}
      ${data.template ? "" : listsHtml(data)}
      ${racesHtml(data)}
      <p class="sub">${esc(t("Your AI coach can fine-tune this afterwards."))}</p>
    </details>`;
}

// The plan as weeks, the plan as it is next to the new one (#1191). The chart comes with the
// first preview (fetchPreview): many pages load this module and never show one.
let seasonChart = null;
const chartHtml = (data) => (data.chart && seasonChart ? seasonChart(data.chart, { view: "compare", plain: Boolean(data.template || data.plain) }) : "");

export function bodyHtml(data) {
  if (data.glance) return firstPlanHtml(data);
  if (data.blocked) return blockedHtml(data.blocked, { first: data.new_plan });
  if (data.no_race) return `<p class="notice" data-no-race>${noRaceHtml()}</p>`;
  if (data.stays) return `<div class="notice warning plan-preview-blocked"><p>${esc(data.stays.text)}</p></div>`;
  return `<p>${esc(summaryText(data))}</p>${agreedHtml(data)}${templateHtml(data)}
    ${startPointHtml(data)}
    ${warningsHtml(data)}
    ${newSportsHtml(data)}
    ${blocksHtml(data)}
    ${data.template ? "" : chartHtml(data)}
    ${weeksHtml(data)}
    ${listsHtml(data)}
    ${racesHtml(data)}
    ${data.error || nothing(data) ? "" : `<p class="sub">${esc(t("Your AI coach can fine-tune this afterwards."))}</p>`}`;
}

// A plan from a template that stays as it is: there is nothing to put in the calendar.
const nothing = (data) => Boolean(data.template && !data.error && !Object.values(data.counts).some(Boolean));

// The dialog's own words: a first plan is made, a change is carried out.
const words = (data) => (nothing(data) ? { title: t("What changes in your plan"), apply: t("Keep my choices"), cancel: t("Go back") } : data.template ? { title: data.new_plan ? t("Your new plan") : t("What changes in your plan"), apply: t("Put in calendar"), cancel: t("Go back") } : data.new_plan
  ? { title: t("Your new plan"), apply: t("Make this plan"), cancel: t("Go back") }
  : { title: t("What changes in your plan"), apply: t("Carry out"), cancel: t("Cancel") });

function dialog() {
  let el = document.querySelector("dialog.plan-preview-dialog");
  if (el) return el;
  el = document.createElement("dialog");
  el.className = "plan-preview-dialog";
  el.setAttribute("aria-labelledby", "plan-preview-title");
  el.setAttribute("aria-describedby", "plan-preview-summary");
  document.body.append(el);
  return el;
}

/** The error a change call gave, in words for the page (a race error keeps its code). */
export function changeProblem(error) {
  if (error?.code === "not_whole") return t("Your current plan stays as it is: with this change it would not fit your goal.");
  if (error?.code === "template_stays" && error.values?.text) return error.values.text;
  if (error?.code === "duplicate") {
    return t("{name} on {date} is already in your races and events. Change that one instead.", {
      name: error.values?.name || "",
      date: error.values?.date ? longDate(error.values.date) : "",
    });
  }
  if (error?.english?.startsWith("plan_builder:")) return plainError(error.english);
  return t(error?.message || "Could not save.");
}

/**
 * Ask the server what the edits (and drafts) would change. Resolves to the preview, with
 * ``reshapes: false`` when the change does not touch the plan (a name or note) and can be
 * saved directly.
 */
export async function fetchPreview({ edits = [], drafts = [] }) {
  const reply = await post("plan/preview", { edits, drafts });
  if (reply.data.chart) seasonChart ??= (await import("./season_chart.js").catch(() => ({}))).seasonChartHtml || null;
  return reply.data;
}

/**
 * Show the preview and let the athlete choose. ``opener`` gets focus back. ``allowDraft``
 * offers "Opslaan als concept" (one edit; ``draftId`` updates that draft). Resolves to
 * ``{action: "applied" | "queued" | "interrupting" | "draft" | "cancel", reply}``: queued
 * and interrupting when a revision was running (#267).
 */
export function choose(data, { edits = [], drafts = [], opener = null, allowDraft = true, draftId = null, title = "" } = {}) {
  const el = dialog();
  const draftable = allowDraft && !data.new_plan && edits.length === 1 && !drafts.length;
  el.innerHTML = `<div class="quick-head"><h2 id="plan-preview-title" tabindex="-1">${esc(words(data).title)}</h2></div>
    ${title ? `<p class="sub">${esc(title)}</p>` : ""}
    <div id="plan-preview-summary">${bodyHtml(data)}</div>
    <p class="notice warning" data-preview-error role="alert" hidden></p>
    <div class="notice warning plan-preview-running" data-preview-running hidden></div>
    <p class="sub" data-preview-status role="status" aria-live="polite"></p>
    <p class="actions" data-preview-actions>
      <button class="btn primary" type="button" data-preview-apply${cannotApply(data) ? " disabled" : ""}${nothing(data) && data.unchanged ? " hidden" : ""}>${esc(words(data).apply)}</button>
      ${draftable ? `<button class="btn" type="button" data-preview-draft>${esc(t("Save as draft"))}</button>` : ""}
      <button class="btn" type="button" data-preview-cancel>${esc(words(data).cancel)}</button>
    </p>`;
  if (opened) opened.resolve({ action: "cancel" });
  let shown = data;
  let current = edits;
  return new Promise((resolve) => {
    let busy = false;
    const finish = (result) => {
      opened = null;
      el.removeEventListener("click", onClick);
      el.removeEventListener("cancel", onCancel);
      if (el.open) el.close();
      if (opener?.isConnected) opener.focus();
      resolve(result);
    };
    opened = { resolve: finish };
    // Another preview in the same dialog: its words too, as a first plan can have become a
    // change when a second window made the plan meanwhile.
    const redraw = () => {
      const { title: heading, apply, cancel } = words(shown);
      el.querySelector("#plan-preview-title").textContent = heading;
      el.querySelector("#plan-preview-summary").innerHTML = bodyHtml(shown);
      const go = el.querySelector("[data-preview-apply]");
      go.textContent = apply;
      go.disabled = cannotApply(shown);
      go.hidden = Boolean(nothing(shown) && shown.unchanged);
      el.querySelector("[data-preview-actions] [data-preview-cancel]").textContent = cancel;
    };
    const status = (text) => { el.querySelector("[data-preview-status]").textContent = text; };
    const problem = (text) => {
      const box = el.querySelector("[data-preview-error]");
      box.textContent = text;
      box.hidden = !text;
    };
    el.querySelector("[data-first-steps]")?.addEventListener("click", () => { if (!busy) finish({ action: "first-steps" }); });
    const onCancel = (event) => {
      event.preventDefault();
      if (!busy) finish({ action: "cancel" });
    };
    // A choice for a race block, or the answer about a new sport (#254): the preview runs
    // again with that edit added; Doorvoeren then carries out all of it as one revision.
    const again = async (edit, button) => {
      busy = true;
      problem("");
      status(t("Working out what it changes…"));
      try {
        const next = withEdit(current, edit);
        const fresh = await fetchPreview({ edits: next, drafts });
        current = next;
        shown = fresh;
        redraw();
        const draft = el.querySelector("[data-preview-draft]");
        if (draft) draft.hidden = current.length !== 1;
        status(t("The preview now includes your choice."));
        el.querySelector("#plan-preview-title").focus();
      } catch (error) {
        status("");
        problem(changeProblem(error));
        if (button?.isConnected) button.focus();
      }
      busy = false;
    };
    // The plan moved since the preview (a second tab, a sync, the AI coach): nothing was
    // saved; show what would change now and let the athlete confirm that (#809).
    const moved = (reply) => {
      if (!reply?.data?.changed) return false;
      shown = reply.data.preview;
      redraw();
      status(t("The plan changed since you looked. This is what would change now; carry it out again if that is fine."));
      el.querySelector("#plan-preview-title").focus();
      return true;
    };
    // A revision is running: the choices, in place of the dialog's own buttons.
    const running = (p) => {
      const box = el.querySelector("[data-preview-running]");
      const line = progressLine(p);
      const draft = draftable || drafts.length;
      box.innerHTML = `<h3 id="plan-preview-running-title" tabindex="-1">${esc(runningTitle(p))}</h3>
        ${line ? `<p>${esc(line.text)}</p>` : ""}
        <p>${esc(t("What should happen with your change?"))}</p>
        <p class="actions" role="group" aria-labelledby="plan-preview-running-title">
          <button class="btn primary" type="button" data-preview-when="after">${esc(t("Wait and carry it out after"))}</button>
          <button class="btn" type="button" data-preview-when="interrupt">${esc(t("Interrupt and carry it out now"))}</button>
          ${draft ? `<button class="btn" type="button" data-preview-when="draft">${esc(t("Save as draft"))}</button>` : ""}
          <button class="btn" type="button" data-preview-cancel>${esc(t("Cancel"))}</button>
        </p>
        <p class="sub">${esc(t("Interrupting keeps what the plan builder already changed; your AI coach stops fine-tuning it, and your change runs next from that plan."))}</p>`;
      box.hidden = false;
      el.querySelector("[data-preview-actions]").hidden = true;
      status("");
      box.querySelector("#plan-preview-running-title").focus();
    };
    // Wait, interrupt or keep as a draft (#267).
    const when = async (choice) => {
      busy = true;
      problem("");
      status(choice === "draft" ? t("Saving the draft…") : t("Saving…"));
      try {
        if (choice === "draft") {
          // Drafts being carried out stay drafts; a new change becomes one (each edit).
          let reply = null;
          if (!drafts.length) {
            for (const edit of current) {
              reply = await post("plan/drafts", { edit, ...(draftId && current.length === 1 ? { id: draftId } : {}) });
            }
          }
          busy = false;
          return finish({ action: "draft", reply: reply?.data });
        }
        const reply = await post("plan/changes", { edits: current, drafts, when: choice, token: shown.token });
        busy = false;
        if (moved(reply)) return;
        refreshRevisionStatus();
        finish({ action: choice === "interrupt" ? "interrupting" : "queued", reply: reply.data });
      } catch (error) {
        busy = false;
        status("");
        problem(changeProblem(error));
      }
    };
    const onClick = async (event) => {
      if (event.target.closest("[data-ready-link]")) {
        finish({ action: "cancel" });
        if (openReady()) event.preventDefault();
        return;
      }
      const button = event.target.closest("button");
      if (!button || busy) return;
      if (button.matches("[data-preview-cancel]")) return finish({ action: "cancel" });
      if (button.dataset.previewWhen) return when(button.dataset.previewWhen);
      if (button.dataset.previewChoice) {
        const [i, j] = button.dataset.previewChoice.split(":").map(Number);
        const edit = shown.warnings[i]?.choices?.[j]?.edit;
        if (edit) await again(edit, button);
        return;
      }
      if (button.dataset.previewSport) {
        const sport = button.dataset.previewSport;
        const ns = (shown.new_sports || []).find((x) => x.sport === sport);
        if (!ns) return;
        const yes = el.querySelector(`[name="preview-sport-${sport}"]:checked`)?.value !== "no";
        const method = el.querySelector(`[name="preview-sport-${sport}-method"]`)?.value || ns.suggested;
        const settings = { block_sports: { ...ns.block_sports, [sport]: yes } };
        if (yes && method) settings.sport_methods = { ...ns.sport_methods, [sport]: method };
        await again({ subject: "settings", settings }, button);
        return;
      }
      const apply = button.matches("[data-preview-apply]");
      if (!apply && !button.matches("[data-preview-draft]")) return;
      busy = true;
      problem("");
      status(apply ? t("Carrying out…") : t("Saving the draft…"));
      try {
        const reply = apply
          ? await post("plan/changes", { edits: current, drafts, token: shown.token })
          : await post("plan/drafts", { edit: current[0], ...(draftId ? { id: draftId } : {}) });
        busy = false;
        if (apply && moved(reply)) return;
        if (apply) refreshRevisionStatus();
        finish({ action: apply ? "applied" : "draft", reply: reply.data });
      } catch (error) {
        busy = false;
        if (error?.code === "revision_running") return running(error.values);
        status("");
        problem(changeProblem(error));
      }
    };
    el.addEventListener("click", onClick);
    el.addEventListener("cancel", onCancel);
    el.showModal();
    el.querySelector("#plan-preview-title").focus();
  });
}

/** The status line after a choice, for the page's own aria-live line. */
export function outcomeText(result) {
  if (result.action === "applied") {
    const r = result.reply || {};
    if (r.revision && r.new_plan) return t("Your plan is ready. You find it in the calendar; your AI coach fine-tunes it next.");
    if (r.revision) return t("Carried out: your plan was revised (revision {n}). Your AI coach fine-tunes it next.", { n: r.revision });
    if (r.answers_only) return t("Your answers are kept. They change nothing in the plan you have now.");
    if (r.error) return t("Saved, but the plan builder could not build your plan: {error}", { error: t(r.error) });
    return t("Carried out. Your plan did not need to change.");
  }
  if (result.action === "draft") return t("Saved as a draft. It changes nothing until you carry it out.");
  if (result.action === "queued") return t("Saved. It is carried out as the next revision when the running one has finished.");
  if (result.action === "interrupting") return t("Saved. The running revision stops its fine-tuning; yours is carried out right after.");
  return t("Nothing changed.");
}

/** The change was saved (carried out now, or after the running revision, #267). */
export function changed(result) {
  return ["applied", "queued", "interrupting"].includes(result?.action);
}

/** Preview the edits, then let the athlete choose; resolves like ``choose``. */
export async function previewChange(options) {
  const data = await fetchPreview(options);
  if (data.reshapes === false) return { action: "direct", data };
  return choose(data, options);
}

// The drafts list, shared by the season view, the plan builder and the races card --------

const ACTION_NAMES = { add: N("new"), change: N("change"), delete: N("delete") };

export function draftTitle(draft) {
  if (draft.kind === "settings") return t("Plan builder settings");
  const what = t(ACTION_NAMES[draft.action] || draft.action || "");
  return `${draft.title || t("Race or event")} (${what})`;
}

/** One list of drafts with Doorvoeren, Bewerken and Weggooien each (``edit`` false: no
 * Bewerken, e.g. on the season view, which links to the page instead). */
export function draftsHtml(drafts, { heading = true, editHref = null, all = false } = {}) {
  if (!drafts?.length) return "";
  const items = drafts.map((d) => {
    const label = draftTitle(d);
    // A link to the page that edits it, or (no link) a button for `bindDrafts`' onEdit.
    const href = editHref ? editHref(d) : null;
    const edit = href
      ? `<a class="btn small" href="${esc(href)}" aria-label="${esc(t("Edit draft: {name}", { name: label }))}">${esc(t("Edit"))}</a>`
      : `<button class="btn small" type="button" data-draft-edit="${esc(String(d.id))}" aria-label="${esc(t("Edit draft: {name}", { name: label }))}">${esc(t("Edit"))}</button>`;
    return `<li data-draft="${esc(String(d.id))}"><div><b>${esc(label)}</b><div class="sub">${esc(t("Saved {when}", { when: userDateTime(d.updated_at) }))}${d.stale ? ` · ${esc(t("its race or event is gone"))}` : ""}</div></div>
      <p class="actions">
        ${d.stale ? "" : `<button class="btn small primary" type="button" data-draft-apply="${esc(String(d.id))}" aria-label="${esc(t("Carry out draft: {name}", { name: label }))}">${esc(t("Carry out"))}</button>`}
        ${d.stale ? "" : edit}
        <button class="btn small" type="button" data-draft-discard="${esc(String(d.id))}" aria-label="${esc(t("Discard draft: {name}", { name: label }))}">${esc(t("Discard"))}</button>
      </p></li>`;
  }).join("");
  const together = all && drafts.filter((d) => !d.stale).length > 1
    ? `<p class="actions"><button class="btn" type="button" data-draft-apply-all>${esc(t("Carry out all drafts together"))}</button></p>`
    : "";
  return `${heading ? `<h3>${esc(t("Drafts"))}</h3>` : ""}<p class="sub">${esc(t("A draft changes nothing in your plan until you carry it out."))}</p>
    <ul class="plain plan-drafts">${items}</ul>${together}`;
}

/**
 * Wire the draft buttons inside ``root``: Doorvoeren previews the draft(s) again and then
 * applies; Weggooien removes it. ``onEdit(draft)`` handles Bewerken; ``after(text, focusSel)``
 * redraws and says what happened.
 */
export function bindDrafts(root, { drafts, onEdit = null, after }) {
  root.addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    if (!button || !root.contains(button)) return;
    const byId = (id) => drafts().find((d) => String(d.id) === String(id));
    if (button.dataset.draftApply || button.matches("[data-draft-apply-all]")) {
      const ids = button.dataset.draftApply ? [Number(button.dataset.draftApply)] : drafts().filter((d) => !d.stale).map((d) => d.id);
      try {
        const data = await fetchPreview({ drafts: ids });
        const result = await choose(data, { drafts: ids, opener: button, allowDraft: false });
        await after(outcomeText(result), changed(result) ? null : button);
      } catch (error) {
        await after(changeProblem(error), button);
      }
    } else if (button.dataset.draftDiscard) {
      const draft = byId(button.dataset.draftDiscard);
      try {
        await post(`plan/drafts/${encodeURIComponent(button.dataset.draftDiscard)}/delete`);
        await after(t("Draft discarded: {name}.", { name: draft ? draftTitle(draft) : "" }), null);
      } catch (error) {
        await after(changeProblem(error), button);
      }
    } else if (button.dataset.draftEdit && onEdit) {
      const draft = byId(button.dataset.draftEdit);
      if (draft) onEdit(draft, button);
    }
  });
}

export async function loadDrafts() {
  const reply = await get("plan/drafts");
  return reply.data.drafts || [];
}

