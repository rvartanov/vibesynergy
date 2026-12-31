// Training → Zones & thresholds (#/zones), Form (#/zones/form) and Performance
// (#/zones/bests), #247.
//
// Zones & thresholds: the values the plan uses per sport (FTP, LTHR, max HR, threshold pace,
// CSS), their zones, what Garmin and intervals.icu hold now, the history of each value and
// the coach's open proposals. One sport is open at a time. A change saves with its own Save
// button; Garmin and intervals.icu only change when the athlete ticks them. The cards are
// reusable: sportCard() can be mounted elsewhere.
//
// Form: fitness, fatigue and form coloured by form zone (#218) with the projection to the
// races, then the volume per week and the time in zones (the former Training analysis).
// One period for the page, the shared period picker (#296); sport and the way load is counted
// are choices that also apply.
//
// Performance: best efforts, the race predictions, the fitness markers and the power curve.
//
// The former Plan against done address (#/zones/plan, #424 Form's second page) opens Plan →
// Progress (pages/planning.js).
import { dropForm, formKey, inPlace, keepForms } from "../dirty_forms.js";
import { mountBests } from "../bests_block.js";
import { mountStrengthBaseline } from "../strength_baseline.js";
import { formHtml, mountForm } from "../form_block.js";
import { mountPredictions } from "../race_predictions.js";
import { bindThresholdTalk, thresholdTalkButtonHtml } from "../threshold_chat.js";
import {
  CURVE_SPORTS,
  bindZoneKind,
  loadCurve,
  mountMarkers,
  mountVolume,
  selectHtml,
  volumeCardHtml,
  zonesCardHtml,
} from "../training_analysis.js";
import { get, post, prefs as loadAllPrefs } from "../api.js";
import { addDays, distanceUnit, esc, isNum, metresPerUnit, number, typedNumber, userDate, userDateTime } from "../format.js";
import { N, t } from "../i18n.js";
import { isoToday, pagePeriod, queryHasPeriodKeys } from "../period_picker.js";
import { sportIcon, sportKey, withSportIcon } from "../symbols.js";
import { shortText, summarySpan } from "../accordion.js";
import { athleteProfile } from "../athlete_profile.js";
import {
  METRIC_NAMES,
  PLATFORMS,
  clockText,
  mismatchLine,
  resultsText,
  valueText,
} from "../zones_notice.js";

export { valueText };

const KEEP = "zones"; // a value that is typed and not saved yet, in this tab
const SPORT_NAMES = { bike: N("Cycling"), run: N("Running"), swim: N("Swimming") };
const METHODS = [
  ["manual", N("Entered yourself")],
  ["test", N("Test")],
  ["race", N("Race")],
  ["field", N("Training")],
  ["device_auto", N("Measured by your watch")],
  ["estimate", N("Estimate")],
];
const METHOD_NAMES = Object.fromEntries(METHODS);
// What VibeSynergy cannot set on a platform (the page says so instead of offering it).
// Empty since Garmin takes the running threshold pace (profile lactate threshold).
const UNSUPPORTED = { garmin: {} };

// The page head: the tab's name as the title (the tabs are the shell's) and one line.
function headHtml(title, hint) {
  return `<div class="page-head"><div><h1>${esc(t(title))}</h1>${hint ? `<p class="sub">${esc(hint)}</p>` : ""}</div></div>`;
}

export async function render(view, { args = [], query, meta, stale, go }) {
  if (args[0] === "bests") return renderBests(view, { query, meta, stale, go });
  if (args[0] === "form") return renderForm(view, { query, meta, stale, go });
  if (args[0] === "plan") return progressMoved();
  document.title = `${t("Zones & thresholds")} · ${t("Training")} · VibeSynergy`;
  view.innerHTML = `<p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p>`;
  let reply;
  try {
    reply = await get("thresholds");
  } catch (error) {
    if (stale()) return;
    view.innerHTML = `${headHtml(N("Zones & thresholds"))}
      <p class="notice error" role="alert">${esc(t("Could not load your zones: {error}", { error: error.message }))}</p>`;
    return;
  }
  if (stale()) return;
  // About you (sex, heart rates) keeps its own state: the cards above redraw after a change.
  const profile = document.createElement("section");
  profile.className = "card";
  profile.id = "about-you";
  // Starting weights (#457) keeps its own state like About you; not part of a share link.
  const shared = Boolean(meta?.data?.share);
  const strength = shared ? null : document.createElement("section");
  if (strength) strength.className = "card sw-card";
  draw(view, reply.data, [], stale, { profile, strength, talk: meta?.data });
  if (shared) {
    // Only to look at: nothing to change, and nothing about the athlete's own details.
    profile.hidden = true;
    view.querySelectorAll("button, .zones-edit, .zones-proposals").forEach((el) => el.remove());
    return;
  }
  mountStrengthBaseline(strength, { stale });
  athleteProfile(profile, { stale, about: reply.data.about }).catch((error) => {
    if (!stale()) profile.textContent = t("Could not load: {error}", { error: error.message });
  });
}

// `go`: where a choice that is part of the address leads; in the chat not to the address (#1049).
const toAddress = (hash) => {
  location.hash = hash;
};

// Training → Form ---------------------------------------------------------------------------

const FORM_SPORTS = [
  ["", N("All sports")],
  ["run", N("Running")],
  ["cycl", N("Cycling")],
  ["walk", N("Walking")],
  ["swim", N("Swimming")],
];
const LOADS = [
  ["vibesynergy", N("VibeSynergy")],
  ["trimp", N("Heart rate (TRIMP)")],
  ["tss", N("Power (TSS)")],
  ["garmin", N("Garmin training load")],
];
const FORM_DEFAULTS = { sport: "", load: "vibesynergy", include_coaching: true };
const FORM_PERIOD = { period: "last_3m" };
// The page's former ranges (days of past) as periods, so an older address opens the same past.
const OLD_RANGES = { 90: { period: "last_3m" }, 182: { period: "last_6m" }, 365: { period: "last_12m" } };

/** An address with the former `range=<days>` gets the period it meant instead. */
export function formPeriodQuery(query, today) {
  const params = new URLSearchParams(query || "");
  const days = Number(params.get("range"));
  params.delete("range");
  if (!days || queryHasPeriodKeys(params)) return params;
  const old = OLD_RANGES[days] || { start: addDays(today, 1 - days), end: today };
  if (old.period) params.set("period", old.period);
  else {
    params.set("start", old.start);
    params.set("end", old.end);
  }
  return params;
}

/** The choices of the Form page from its address, each checked against its list. */
export function formChoices(query) {
  const pick = (name, list) => {
    const value = query?.get(name) ?? FORM_DEFAULTS[name];
    return list.some(([v]) => v === value) ? value : FORM_DEFAULTS[name];
  };
  return {
    sport: pick("sport", FORM_SPORTS),
    load: pick("load", LOADS),
    include_coaching: query?.get("include_coaching") !== "false",
  };
}

/** The Form page's address for these choices and this period: only what differs from the
 * defaults. */
export function formHash(choices, period = null, value = period?.value) {
  const params = new URLSearchParams();
  for (const [key, chosen] of Object.entries(choices)) {
    if (chosen !== FORM_DEFAULTS[key]) params.set(key, String(chosen));
  }
  if (period) period.write(params, value);
  const qs = params.toString();
  return `#/zones/form${qs ? `?${qs}` : ""}`;
}

// How the chosen load is counted, in one line.
function loadNote(load) {
  if (load.load === "vibesynergy") return t("Your load as VibeSynergy counts it: power on the bike, pace in the water, otherwise heart rate.");
  if (load.load === "tss") return t("Load is estimated from power and your FTP. Activities without power add nothing.");
  if (load.load === "garmin") return t("Older activities count as zero load until the Garmin history fill reaches them.");
  const p = load.hr_profile || {};
  if (!isNum(p.max_hr)) return t("Set your maximum heart rate under Zones & thresholds to estimate load from heart rate.");
  return t("Load is estimated from each activity's duration and average heart rate (max {max} bpm, resting {rest} bpm). Activities without heart rate add nothing.", { max: number(p.max_hr), rest: number(p.rest_hr) });
}

function formFiltersHtml(choices, period) {
  const loadName = t(LOADS.find(([v]) => v === choices.load)[1]);
  const how = choices.include_coaching ? loadName : `${loadName} · ${t("without coaching")}`;
  return `<form class="filters form-filters" aria-label="${esc(t("What the page shows"))}">
    ${period.html()}
    <label>${esc(t("Sport"))} ${selectHtml("sport", FORM_SPORTS, choices.sport, "form-sport")}</label>
    <details class="collapsible form-more"${choices.load !== "vibesynergy" || !choices.include_coaching ? " open" : ""}>
      <summary>${esc(t("Counting: {how}", { how }))}</summary>
      <p class="sub" id="form-load-hint">${esc(t("Compare with another way of counting load. The projection to your races uses VibeSynergy's own."))}</p>
      <label>${esc(t("Load"))} ${selectHtml("load", LOADS, choices.load, "form-load").replace("<select ", '<select aria-describedby="form-load-hint" ')}</label>
      <label class="check"><input type="checkbox" name="include_coaching"${choices.include_coaching ? " checked" : ""}> ${esc(t("Include coaching load"))}</label>
    </details>
  </form>`;
}

// The season beside the form chart (#1191): the whole plan, whatever period the page shows.
const seasonCardHtml = () => `<section class="card" aria-labelledby="form-season"><h2 id="form-season">${esc(t("Your season in weeks"))}</h2>
    <p class="sub">${esc(t("The whole season, whatever period and filters you chose above."))}</p>
    <div data-season-host></div></section>`;

async function renderForm(view, { query, meta, stale, go = toAddress }) {
  document.title = `${t("Form")} · ${t("Training")} · VibeSynergy`;
  const today = meta?.data?.today || isoToday();
  const address = formPeriodQuery(query, today);
  const choices = formChoices(address);
  const period = pagePeriod({ screen: "form", route: "#/zones/form", query: address, today, defaultValue: FORM_PERIOD });
  view.innerHTML = `${headHtml(N("Form"), t("How fit and how fresh you are, where the plan takes you on race day, and what you trained."))}
    ${formFiltersHtml(choices, period)}
    <div data-form-body><p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p></div>`;
  period.bind(view, (next) => {
    go(formHash(choices, period, next));
  });
  const filters = view.querySelector(".form-filters");
  filters.addEventListener("change", (event) => {
    const el = event.target;
    if (!el.name || el.name.startsWith("period-")) return;
    const next = { ...choices, [el.name]: el.type === "checkbox" ? el.checked : el.value };
    go(formHash(next, period));
  });
  // The projection is VibeSynergy's own load over every sport; another choice shows that
  // load's own curve without a projection. Every part follows the one period.
  const own = choices.load === "vibesynergy" && !choices.sport && choices.include_coaching;
  const [form, training] = await Promise.all([
    own ? get("form", period.api()) : Promise.resolve(null),
    get("training", {
      ...period.api(),
      sport: choices.sport,
      load: choices.load,
      include_coaching: choices.include_coaching,
    }),
  ]);
  if (stale()) return;
  const data = training.data;
  const fitness = own ? form.data.fitness : data.load;
  const projection = own ? form.data.projection : null;
  const shared = Boolean(meta?.data?.share); // a link shows the form, not the plan behind it
  const body = view.querySelector("[data-form-body]");
  body.innerHTML = `${formHtml(fitness, projection, { note: loadNote(data.load) })}
    ${shared ? "" : seasonCardHtml()}
    ${volumeCardHtml(data)}
    ${zonesCardHtml(data.zone_kinds || { hr: data.zones }, choices.sport)}
    <p class="sub">${esc(t("Best efforts, race predictions, VO2max and the power curve are under Performance."))} <a href="#/zones/bests">${esc(t("Performance"))}</a></p>`;
  mountForm(body, fitness, projection);
  mountVolume(body, data);
  if (!shared) import("../season_chart_load.js").then((m) => m.mountSeasonChart(body.querySelector("[data-season-host]"), { calendar: true, line: true }, stale), () => {});
  bindZoneKind(body, choices.sport, data.zone_kinds || { hr: data.zones });
}

// Training → Form → Plan against done (#424) --------------------------------------------------

// The former Progress / Plan against done address (#424): it is Plan → Progress now.
function progressMoved() {
  location.replace("#/planning/progress");
}

// Training → Performance --------------------------------------------------------------------

const BESTS_PERIOD = { period: "last_3m" };

async function renderBests(view, { query, meta, stale, go }) {
  document.title = `${t("Performance")} · ${t("Training")} · VibeSynergy`;
  const today = meta?.data?.today || isoToday();
  // One period for best efforts, the fitness markers and the power curve (#296).
  const period = pagePeriod({ screen: "performance", route: "#/zones/bests", query, today, defaultValue: BESTS_PERIOD });
  const periodParams = period.api();
  const share = meta?.data?.share;
  const prefs = share ? {} : await loadAllPrefs().then((reply) => reply.data || {}, () => ({}));
  if (stale()) return;
  view.innerHTML = `${headHtml(N("Performance"), t("Your best efforts, what they predict for a race, and your fitness markers."))}
    <form class="filters">${period.html()}</form>
    <section class="card" aria-labelledby="bests-title"><h2 id="bests-title">${esc(t("Best efforts"))}</h2><div data-bests></div></section>
    <section class="card" aria-labelledby="predictions-title"><h2 id="predictions-title">${esc(t("Race predictions"))}</h2>
      <div data-predictions><p class="sub" role="status">${esc(t("Loading…"))}</p></div></section>
    <section class="card" aria-labelledby="markers-title"><h2 id="markers-title">${esc(t("Fitness markers"))}</h2>
      <div data-markers><p class="sub" role="status">${esc(t("Loading…"))}</p></div></section>
    <section class="card" aria-labelledby="curve-title"><h2 id="curve-title">${esc(t("Power curve"))}</h2>
      <p class="sub" id="curve-hint">${esc(t("Your best average power per duration. It reads every power file, so it loads when you open it."))}</p>
      <details class="collapsible" data-curve><summary>${esc(t("Show the power curve"))}</summary>
        <div class="filters">
          <label>${esc(t("Sport"))} ${selectHtml("curve_sport", CURVE_SPORTS, "cycl", "curve-sport")}</label>
        </div>
        <div class="curve" data-curve-host></div>
      </details></section>`;
  period.bind(view, go && ((next) => go(`?${period.write(new URLSearchParams(), next)}`)));
  mountBests(view.querySelector("[data-bests]"), {
    periodParams,
    sport: prefs.best_sport,
    canSave: !share,
    stale,
    linkActivities: !share || share.pages.includes("activities"),
  });
  mountPredictions(view.querySelector("[data-predictions]"), { stale });
  const markers = view.querySelector("[data-markers]");
  mountMarkers(markers, { periodParams, stale }).catch((error) => {
    if (!stale() && markers.isConnected) markers.innerHTML = `<p class="notice error" role="alert">${esc(t("This part could not load"))}: ${esc(error.message)}</p>`;
  });
  const curve = view.querySelector("[data-curve]");
  const sport = view.querySelector('[id$="curve-sport"]');
  const load = () => loadCurve(view.querySelector("[data-curve-host]"), { sport: sport.value, periodParams, stale });
  curve.addEventListener("toggle", () => {
    if (curve.open && !curve.dataset.loaded) {
      curve.dataset.loaded = "1";
      load();
    }
  });
  sport.addEventListener("change", load);
}

function draw(view, data, results, stale, slots, applied = null) {
  // The sport you opened stays open when the page redraws after a change (one at a time).
  const open = new Set(
    [...view.querySelectorAll("[data-sport-card] > details[open]")].map((d) => d.parentElement.dataset.sportCard),
  );
  view.innerHTML = `
    ${headHtml(N("Zones & thresholds"), t("Your plan and workouts use these values. Update them after a test or race."))}
    ${thresholdTalkButtonHtml(slots.talk)}
    ${applied ? appliedHtml(applied) : ""}
    <p class="notice info" data-zones-status role="status" aria-live="polite"${results.length ? "" : " hidden"}>${resultsText(results)}</p>
    ${proposalsCard(data.proposals || [])}
    ${data.intervals && data.intervals.connected !== false && !data.intervals.ok ? `<p class="notice warning">${esc(t("intervals.icu could not be reached; its values are missing below."))}</p>` : ""}
    <div class="zones-grid">${(data.sports || []).map((sport) => sportCard(sport, data, { open: open.has(sport.sport) })).join("")}</div>
    <div data-strength-slot></div>
    <div data-athlete-profile-slot></div>
    ${generalCard(data)}`;
  const strengthSlot = view.querySelector("[data-strength-slot]");
  if (slots.strength) strengthSlot.replaceWith(slots.strength);
  else strengthSlot.remove();
  view.querySelector("[data-athlete-profile-slot]").replaceWith(...[slots.profile]);
  bindThresholdTalk(view);
  bind(view, data, stale, slots);
  // The control that was tapped is gone after the redraw: focus goes to what can undo it.
  (view.querySelector("[data-undo-threshold]") || view.querySelector("[data-zones-applied]"))?.focus();
}

// What "Use this" did, in one line that stays until the next change: the new value and Undo
// (#463). After an undo it says what is in use again.
function appliedHtml(applied) {
  const undo = applied.id
    ? ` <button class="btn small" type="button" data-undo-threshold="${esc(String(applied.id))}" data-sport="${esc(applied.sport)}" data-metric="${esc(applied.metric)}"${applied.ignored ? " data-undo-ignored" : ""}>${esc(t("Undo"))}</button>`
    : "";
  return `<p class="notice success zones-applied" data-zones-applied tabindex="-1" role="status" aria-live="polite">${esc(applied.text)}${undo}</p>`;
}

// Proposals ---------------------------------------------------------------------------------

function proposalsCard(proposals, uid = "zones") {
  if (!proposals.length) return "";
  return `<section class="card zones-proposals" aria-labelledby="${uid}-proposals-title">
    <h2 id="${uid}-proposals-title">${esc(t("Suggested new values"))}</h2>
    <ul class="zones-proposal-list">${proposals.map((p) => `<li>
      <p><strong>${withSportIcon(p.sport, esc(sportLabel(p.sport)))} · ${esc(t(METRIC_NAMES[p.metric] || p.metric))}: ${esc(valueText(p.metric, p.value))}</strong>
        <span class="sub">${esc(methodLine(p))}</span>${powerSourceText(p)}${sourceLink(p)}</p>
      ${p.summary ? `<details name="${uid}-why"><summary>${esc(t("Why"))} ${summarySpan(shortText(p.summary))}</summary><p>${esc(p.summary)}</p></details>` : ""}
      <div class="zones-actions">
        <button class="btn primary" type="button" data-accept="${esc(String(p.id))}" data-sport="${esc(p.sport)}">${esc(t("Take over"))}</button>
        <button class="btn" type="button" data-dismiss="${esc(String(p.id))}">${esc(t("Ignore"))}</button>
      </div></li>`).join("")}</ul>
    <fieldset class="zones-push"><legend>${esc(t("When you take one over, also set it in"))}</legend>
      ${pushBoxes(uid === "zones" ? "proposal" : `${uid}-proposal`)}</fieldset>
    ${proposals.length > 1 ? `<button class="btn" type="button" data-accept-all>${esc(t("Take over all"))}</button>` : ""}
  </section>`;
}

function pushBoxes(prefix, sport) {
  return Object.entries(PLATFORMS).map(([key, name]) => {
    const id = `${prefix}-push-${key}${sport ? `-${sport}` : ""}`;
    return `<label class="check" for="${id}"><input type="checkbox" id="${id}" name="push-${key}"> ${esc(t("Also in {platform}", { platform: name }))}</label>`;
  }).join("");
}

// One sport ---------------------------------------------------------------------------------

// One line for the collapsed tile: the values your plan uses, e.g. "FTP 300 W · LTHR 140".
export function summaryLine(sport) {
  const parts = (sport.metrics || [])
    .filter((m) => m.plan && m.plan.value != null)
    .map((m) => `${t(METRIC_NAMES[m.metric] || m.metric)} ${valueText(m.metric, m.plan.value)}`);
  return parts.length ? parts.join(" · ") : t("Not set");
}

export function sportCard(sport, data = {}, { open = false } = {}) {
  const name = sportLabel(sport.sport);
  const titleId = `zones-${sport.sport}-title`;
  return `<section class="card zones-sport" data-sport-card="${esc(sport.sport)}" data-sport="${sportKey(sport.sport)}" aria-labelledby="${titleId}">
    <h2 id="${titleId}"><span class="sport-icon">${sportIcon(sport.sport)}</span>${esc(name)}</h2>
    <p class="zones-summary" data-summary>${esc(summaryLine(sport))}</p>
    ${derivedHtml(sport)}
    ${compareHtml(sport)}
    <details class="collapsible zones-more" name="zones-sports"${open ? " open" : ""}><summary>${esc(t("Zones, change and history"))}</summary>
    <div class="table-wrap"><table class="zones-values">
      <caption class="visually-hidden">${esc(t("Thresholds for {sport}", { sport: name }))}</caption>
      <thead><tr><th scope="col">${esc(t("Value"))}</th><th scope="col">${esc(t("In your plan"))}</th>
        <th scope="col"><span class="visually-hidden">${esc(t("Change"))}</span></th></tr></thead>
      <tbody>${sport.metrics.map((m) => metricRow(sport, m)).join("")}</tbody></table></div>
    ${editForm(sport)}
    ${zonesBlock(sport)}
    ${measuredBlock(sport)}
    ${platformNotes(sport, data)}
    ${historyBlock(sport)}
    </details>
  </section>`;
}

function metricRow(sport, m) {
  const plan = m.plan;
  const label = t(METRIC_NAMES[m.metric] || m.metric);
  const planCell = plan
    ? `<strong>${esc(valueText(m.metric, plan.value))}</strong><span class="sub zones-source">${esc(methodLine(plan))}</span>${powerSourceText(plan)}${sourceLink(plan)}`
    : `<span class="sub">${esc(t("Not set"))}</span>`;
  return `<tr><th scope="row">${esc(label)}</th><td data-label="${esc(t("In your plan"))}">${planCell}</td>
    <td class="zones-edit-cell"><button class="btn small" type="button" data-edit="${esc(m.metric)}" aria-label="${esc(t("Change {metric}", { metric: label }))}">${esc(t("Change"))}</button></td></tr>`;
}

function platformCell(sport, m, platform) {
  const value = m[platform];
  if ((UNSUPPORTED[platform]?.[sport.sport] || []).includes(m.metric)) {
    return `<td data-label="${PLATFORMS[platform]}"><span class="sub">${esc(t("not available"))}</span></td>`;
  }
  if (value === null || value === undefined) return `<td data-label="${PLATFORMS[platform]}"><span class="sub">–</span></td>`;
  const differs = (sport.mismatches || []).some((x) => x.platform === platform && x.metric === m.metric);
  return `<td data-label="${PLATFORMS[platform]}">${esc(valueText(m.metric, value))}${differs ? ` <span class="chip warning">${esc(t("differs"))}</span>` : ""}</td>`;
}

// A value the data itself shows, with one tap to use it (#463): the highest heart rate of the
// last 12 months that was held for a while, not a one-sample spike (#695). It is marked as
// coming from your data, not typed, and names the activity it came from, with a link. Using it
// applies at once; Ignore hides that value from that activity. Both are logged in the history
// and can be undone from the line that confirms them.
function derivedHtml(sport) {
  const items = (sport.derived || []).map((d) => {
    const name = t(METRIC_NAMES[d.metric] || d.metric);
    if (d.needs === "maximal") {
      return `<li class="sub">${esc(t("Your training so far does not show your maximum heart rate. A race or an all-out test does; mark it as a race or test and the value appears here."))}</li>`;
    }
    if (d.value == null) {
      return `<li class="sub">${esc(t("Not enough heart rate data yet to suggest a value for {metric}.", { metric: name }))}</li>`;
    }
    return `<li><span class="zones-derived-text"><span class="zones-derived-mark" aria-hidden="true">✦</span><span class="visually-hidden">${esc(t("from your data"))}: </span>
      <strong>${esc(name)}: ${esc(valueText(d.metric, d.value))}</strong>
      <span class="sub">${esc(t("from your data: the highest you held in the last 12 months"))}</span>
      <span class="sub zones-derived-source">${esc(t("{sport}, {date}:", { sport: sportLabel(sport.sport), date: userDate(d.date) }))}${activityLink(d.activity_id, d.name || undefined)}</span></span>
      <span class="zones-derived-actions">
      <button class="btn small" type="button" data-use-derived data-sport="${esc(sport.sport)}" data-metric="${esc(d.metric)}" data-value="${esc(String(d.value))}" data-activity="${esc(d.activity_id || "")}" aria-label="${esc(t("Use this: {metric} {value}", { metric: name, value: valueText(d.metric, d.value) }))}">${esc(t("Use this"))}</button>
      ${d.activity_id ? `<button class="btn small" type="button" data-ignore-derived data-sport="${esc(sport.sport)}" data-metric="${esc(d.metric)}" data-value="${esc(String(d.value))}" data-activity="${esc(d.activity_id)}" aria-label="${esc(t("Ignore: {metric} {value}", { metric: name, value: valueText(d.metric, d.value) }))}">${esc(t("Ignore"))}</button>` : ""}</span></li>`;
  });
  return items.length ? `<ul class="zones-derived">${items.join("")}</ul>` : "";
}

// What Garmin and intervals.icu hold, behind one line (#463): "differs from your watch" when
// they do not match the plan, with the lines, the values side by side and the buttons that
// send the plan there. When everything matches the line is a plain way in.
function compareHtml(sport) {
  const hasValues = (sport.metrics || []).some((m) => m.garmin != null || m.intervals != null);
  const seen = new Set();
  const list = (sport.mismatches || []).filter((x) => {
    const key = `${x.platform}:${x.metric}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  if (!hasValues && !list.length) return "";
  const platforms = [...new Set(list.map((x) => x.platform))];
  const name = sportLabel(sport.sport);
  let title = t("Compare with your watch and intervals.icu");
  if (platforms.length === 2) title = t("Differs from your watch and intervals.icu");
  else if (platforms[0] === "garmin") title = t("Differs from your watch");
  else if (platforms[0]) title = t("Differs from {platform}", { platform: PLATFORMS[platforms[0]] });
  const lines = list.length ? `<ul class="zones-mismatch">${list.map((x) => `<li>${esc(mismatchLine(x))}</li>`).join("")}</ul>
    <p class="sub">${esc(t("The button sends the values of your plan and checks that they were kept."))}</p>
    <div class="zones-actions">${platforms.map((p) => `<button class="btn" type="button" data-push-now="${esc(p)}" data-sport="${esc(sport.sport)}">${esc(t("Set your plan in {platform}", { platform: PLATFORMS[p] }))}</button>`).join("")}</div>` : "";
  return `<details class="collapsible zones-compare" name="zones-compare">
    <summary>${list.length ? `<span class="chip warning">${esc(title)}</span>` : esc(title)}</summary>
    ${lines}
    <div class="table-wrap"><table class="zones-values zones-compare-table">
      <caption class="visually-hidden">${esc(t("What your watch and intervals.icu hold for {sport}", { sport: name }))}</caption>
      <thead><tr><th scope="col">${esc(t("Value"))}</th><th scope="col">${esc(t("In your plan"))}</th>
        <th scope="col">Garmin</th><th scope="col">intervals.icu</th></tr></thead>
      <tbody>${sport.metrics.map((m) => `<tr><th scope="row">${esc(t(METRIC_NAMES[m.metric] || m.metric))}</th>
        <td data-label="${esc(t("In your plan"))}">${m.plan ? esc(valueText(m.metric, m.plan.value)) : `<span class="sub">${esc(t("Not set"))}</span>`}</td>
        ${platformCell(sport, m, "garmin")}${platformCell(sport, m, "intervals")}</tr>`).join("")}</tbody></table></div>
  </details>`;
}

function editForm(sport) {
  const options = sport.metrics.map((m) => `<option value="${esc(m.metric)}">${esc(t(METRIC_NAMES[m.metric] || m.metric))}</option>`).join("");
  const today = isoToday();
  const id = `edit-${sport.sport}`;
  return `<form class="zones-edit" data-keep data-dirty-key="zones-${esc(sport.sport)}" data-edit-form="${esc(sport.sport)}" hidden aria-labelledby="${id}-title">
    <h3 id="${id}-title">${esc(t("Change a value"))}</h3>
    <div class="zones-edit-fields">
      <div class="settings-field"><label for="${id}-metric">${esc(t("Value"))}</label><select class="btn" id="${id}-metric" name="metric">${options}</select></div>
      <div class="settings-field"><label for="${id}-value">${esc(t("New value"))} <span class="sub" data-unit></span></label>
        <input class="btn" id="${id}-value" name="value" inputmode="decimal" autocomplete="off" required aria-describedby="${id}-hint">
        <p class="sub" id="${id}-hint" data-hint></p></div>
      <div class="settings-field"><label for="${id}-date">${esc(t("Date"))}</label><input class="btn" type="date" id="${id}-date" name="date_set" value="${today}" max="${today}"></div>
      <div class="settings-field" data-power-source-field hidden><label for="${id}-power-source">${esc(t("Measured with"))}</label>
        <input class="btn" id="${id}-power-source" name="power_source" autocomplete="off" maxlength="80" aria-describedby="${id}-power-source-hint">
        <p class="sub" id="${id}-power-source-hint">${esc(t(sport.sport === "run" ? "The device or power source, for example wrist power or a foot pod. Running power from another source does not fit these zones." : "The power meter or trainer."))}</p></div>
      <div class="settings-field"><label for="${id}-method">${esc(t("Where it comes from"))}</label><select class="btn" id="${id}-method" name="method">
        ${METHODS.map(([key, label]) => `<option value="${key}">${esc(t(label))}</option>`).join("")}</select></div>
    </div>
    <fieldset class="zones-push"><legend>${esc(t("Also set it in"))}</legend>${pushBoxes("edit", sport.sport)}
</fieldset>
    <p class="notice error" data-edit-error role="alert" hidden></p>
    <div class="zones-actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
      <button class="btn" type="button" data-edit-cancel>${esc(t("Cancel"))}</button></div>
  </form>`;
}

function zonesBlock(sport) {
  const blocks = [];
  const z = sport.zones || {};
  if (z.hr) blocks.push(zoneTable(t("Heart rate zones"), z.hr.zones, (row) => rangeText(row.low, row.high, "bpm")));
  if (z.power) blocks.push(zoneTable(t(sport.sport === "run" ? "Running power zones" : "Power zones"), z.power.zones, (row) => rangeText(row.low, row.high, "W")));
  if (z.pace) {
    const unit = sport.sport === "swim" ? t("/100 m") : `/${distanceUnit()}`;
    blocks.push(zoneTable(t("Pace zones"), z.pace.zones, (row) => paceRange(row.slow, row.fast, unit)));
  }
  if (!blocks.length) return `<p class="sub">${esc(t("Zones appear once the plan has a threshold for this sport."))}</p>`;
  return `<div class="zones-tables">${blocks.join("")}</div>`;
}

function zoneTable(title, rows, text) {
  return `<div class="table-wrap"><table class="zones-zone-table"><caption>${esc(title)}</caption>
    <thead><tr><th scope="col">${esc(t("Zone"))}</th><th scope="col">${esc(t("Range"))}</th></tr></thead>
    <tbody>${rows.map((row) => `<tr><th scope="row"><span class="zone-badge"><i class="zone-swatch" style="background:var(--zone-${Math.min(row.zone, 7)})" aria-hidden="true"></i><span class="zone-code" aria-hidden="true">Z${esc(row.label)}</span><span class="visually-hidden">${esc(t("Zone {n}", { n: row.label }))}</span></span></th><td>${esc(text(row))}</td></tr>`).join("")}</tbody></table></div>`;
}

function measuredBlock(sport) {
  const items = [];
  if (sport.highest_hr) {
    items.push(`<li>${esc(t("Highest heart rate in the last 12 months: {value} bpm", { value: number(sport.highest_hr.value) }))} ${activityLink(sport.highest_hr.activity_id, userDate(sport.highest_hr.date))}</li>`);
  }
  return items.length ? `<ul class="zones-measured sub">${items.join("")}</ul>` : "";
}

function platformNotes(sport, data) {
  const notes = [];
  for (const metric of UNSUPPORTED.garmin[sport.sport] || []) {
    notes.push(t("VibeSynergy cannot set {metric} in Garmin; your watch keeps its own.", { metric: t(METRIC_NAMES[metric]) }));
  }
  if (sport.sport === "run") notes.push(t("Garmin may change your running threshold itself after a run."));
  return `${notes.length ? `<ul class="sub zones-notes">${notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}`;
}

function historyBlock(sport) {
  const rows = sport.metrics.flatMap((m) => m.history.map((h) => ({ ...h, metric: m.metric })));
  if (!rows.length) return "";
  return `<details class="collapsible zones-history"><summary>${esc(t("History"))}</summary>
    <ul>${rows.map((h) => `<li><strong>${esc(t(METRIC_NAMES[h.metric] || h.metric))}</strong>: ${esc(h.previous != null ? `${valueText(h.metric, h.previous)} → ` : "")}${esc(valueText(h.metric, h.value))}
      <span class="sub">${esc([h.date_set ? userDate(h.date_set) : "", t(METHOD_NAMES[h.method] || h.method), statusName(h.status)].filter(Boolean).join(" · "))}</span>${powerSourceText(h)}${sourceLink(h)}
      ${h.pushes.length ? `<span class="sub"> · ${esc(h.pushes.map((p) => `${PLATFORMS[p.platform] || p.platform} ${p.outcome === "ok" ? t("done") : t("failed")} (${userDateTime(p.at)})`).join(", "))}</span>` : ""}</li>`).join("")}</ul></details>`;
}

// The measured recovery markers (resting heart rate, HRV range) live on Health → Recovery
// (#247); here only the recovery baselines the plan uses (thresholds), and one line there.
function generalCard(data) {
  const m = data.measured || {};
  const items = [];
  for (const g of data.general || []) {
    if (g.plan) items.push(`${t(METRIC_NAMES[g.metric] || g.metric)} (${t("plan")}): ${valueText(g.metric, g.plan.value)}`);
  }
  const recovery = m.resting_hr || m.hrv_low || m.hrv_week
    ? `<p class="sub">${esc(t("Your recovery markers (resting heart rate, HRV) are under"))} <a href="#/recovery">${esc(t("Health → Recovery"))}</a></p>`
    : "";
  if (!items.length) return recovery;
  return `<section class="card zones-general"><h2>${esc(t("Recovery baselines in your plan"))}</h2>
    <ul>${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>${recovery}</section>`;
}

// Formatting --------------------------------------------------------------------------------

function sportLabel(sport) {
  return t(SPORT_NAMES[sport] || sport);
}

function statusName(status) {
  return { current: t("in use"), proposed: t("suggested"), dismissed: t("ignored"), ignored: t("ignored"), withdrawn: t("ignore taken back"), superseded: "" }[status] ?? "";
}

function rangeText(low, high, unit) {
  if (low === null || low === undefined) return t("up to {high} {unit}", { high: number(high), unit });
  if (high === null || high === undefined) return t("{low} {unit} and up", { low: number(low), unit });
  return `${number(low)}–${number(high)} ${unit}`;
}

function paceRange(slow, fast, unit) {
  if (unit === `/${distanceUnit()}`) {
    slow = slow == null ? slow : slow * metresPerUnit() / 1000;
    fast = fast == null ? fast : fast * metresPerUnit() / 1000;
  }
  if (slow === null || slow === undefined) return t("slower than {pace}", { pace: `${clockText(fast)} ${unit}` });
  if (fast === null || fast === undefined) return t("faster than {pace}", { pace: `${clockText(slow)} ${unit}` });
  return `${clockText(slow)}–${clockText(fast)} ${unit}`;
}

function methodLine(row) {
  const parts = [t(METHOD_NAMES[row.method] || row.method)];
  if (row.date_set) parts.push(userDate(row.date_set));
  return parts.join(" · ");
}

// The device or power source a power threshold was measured with (#327).
export function powerSourceText(row) {
  if (!row || !row.power_source) return "";
  return ` <span class="sub zones-power-source">${esc(t("measured with {source}", { source: row.power_source }))}</span>`;
}

// The test or race a value came from (#84), else the activity.
function sourceLink(row) {
  const text = row.method === "test" ? t("Open the test") : row.method === "race" ? t("Open the race") : undefined;
  return activityLink(row.activity_id, text);
}

function activityLink(id, text) {
  if (!id) return "";
  return ` <a href="#/activity/${encodeURIComponent(id)}">${esc(text || t("activity"))}</a>`;
}

// Parsing the edit form: pace and CSS as m:ss, the rest as a number.
export function parseValue(metric, text) {
  const raw = String(text ?? "").trim();
  if (!raw) return null;
  if (["threshold_pace", "css"].includes(metric)) {
    const match = raw.match(/^(\d{1,2}):(\d{2})$/);
    if (!match) return null;
    const seconds = Number(match[1]) * 60 + Number(match[2]);
    return metric === "threshold_pace" ? seconds * 1000 / metresPerUnit() : seconds;
  }
  const value = typedNumber(raw, { min: 20, max: 3000 });
  return Number.isFinite(value) ? value : null;
}

const HINTS = {
  threshold_pace: N("Minutes and seconds per {unit}, for example 5:30."),
  css: N("Minutes and seconds per 100 m, for example 2:30."),
};
const ENTER_NUMBER = N("Enter a number.");
const UNITS = { ftp: "W", threshold_power: "W", lthr: "bpm", max_hr: "bpm", css: N("/100 m") };

// Events ------------------------------------------------------------------------------------

function bind(view, data, stale, slots) {
  const status = view.querySelector("[data-zones-status]");
  const redraw = (reply, applied = null) => {
    if (stale() || !view.isConnected) return;
    draw(view, reply.data, reply.data.push_results || [], stale, slots, applied);
    view.dispatchEvent(new CustomEvent("part-changed", { bubbles: true })); // the coach screen reads again
  };
  const planRow = (reply, sport, metric) =>
    reply.data.sports.find((x) => x.sport === sport)?.metrics.find((m) => m.metric === metric)?.plan || null;
  const fail = (error) => {
    if (stale() || !view.isConnected) return;
    status.hidden = false;
    status.className = "notice error";
    status.textContent = t("Not saved: {error}", { error: error.message });
  };

  for (const card of view.querySelectorAll("[data-sport-card]")) {
    const sport = card.dataset.sportCard;
    const form = card.querySelector("[data-edit-form]");
    const metricSelect = form.querySelector("[name=metric]");
    const sync = () => {
      const metric = metricSelect.value;
      const unit = metric === "threshold_pace" ? `/${distanceUnit()}` : t(UNITS[metric] || "");
      form.querySelector("[data-unit]").textContent = unit ? `(${unit})` : "";
      form.querySelector("[data-hint]").textContent = HINTS[metric] ? t(HINTS[metric], { unit: distanceUnit() }) : "";
      form.querySelector("[data-power-source-field]").hidden = !["ftp", "threshold_power"].includes(metric);
      const garmin = form.querySelector("[name=push-garmin]");
      const blocked = (UNSUPPORTED.garmin[sport] || []).includes(metric);
      garmin.disabled = blocked;
      if (blocked) garmin.checked = false;
    };
    metricSelect.addEventListener("change", sync);
    metricSelect.addEventListener("input", sync); // also when what was typed comes back
    for (const button of card.querySelectorAll("[data-edit]")) {
      button.addEventListener("click", () => {
        metricSelect.value = button.dataset.edit;
        sync();
        form.hidden = false;
        form.querySelector("[name=value]").focus();
      });
    }
    form.querySelector("[data-edit-cancel]").addEventListener("click", () => {
      form.hidden = true;
      form.reset();
      dropForm(inPlace(view, KEEP), formKey(form));
      card.querySelector(`[data-edit="${metricSelect.value}"]`)?.focus();
    });
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const error = form.querySelector("[data-edit-error]");
      const metric = metricSelect.value;
      const value = parseValue(metric, form.querySelector("[name=value]").value);
      if (value === null) {
        error.hidden = false;
        error.textContent = t(HINTS[metric] || ENTER_NUMBER, { unit: distanceUnit() });
        form.querySelector("[name=value]").focus();
        return;
      }
      error.hidden = true;
      const submit = form.querySelector("[type=submit]");
      submit.disabled = true;
      try {
        const reply = await post("thresholds/set", {
          sport, metric, value,
          method: form.querySelector("[name=method]").value,
          date_set: form.querySelector("[name=date_set]").value || null,
          power_source: ["ftp", "threshold_power"].includes(metric) ? (form.querySelector("[name=power_source]").value.trim() || null) : null,
          push: pushChoice(form),
        });
        dropForm(inPlace(view, KEEP), formKey(form));
        redraw(reply);
      } catch (problem) {
        submit.disabled = false;
        error.hidden = false;
        error.textContent = t("Not saved: {error}", { error: problem.message });
      }
    });
  }

  for (const button of view.querySelectorAll("[data-use-derived]")) {
    button.addEventListener("click", async () => {
      const { sport, metric } = button.dataset;
      button.disabled = true;
      try {
        const reply = await post("thresholds/set", {
          sport, metric, value: Number(button.dataset.value), method: "field",
          activity_id: button.dataset.activity || null,
        });
        const row = planRow(reply, sport, metric);
        redraw(reply, row && {
          id: row.id, sport, metric,
          text: t("{metric} is now {value}.", { metric: t(METRIC_NAMES[metric] || metric), value: valueText(metric, row.value) }),
        });
      } catch (error) {
        button.disabled = false;
        fail(error);
      }
    });
  }
  for (const button of view.querySelectorAll("[data-ignore-derived]")) {
    button.addEventListener("click", async () => {
      const { sport, metric } = button.dataset;
      button.disabled = true;
      try {
        const reply = await post("thresholds/ignore", {
          sport, activity_id: button.dataset.activity, value: Number(button.dataset.value),
        });
        const row = (reply.data.sports.find((x) => x.sport === sport)?.metrics.find((m) => m.metric === metric)?.history || [])
          .find((h) => h.status === "ignored" && h.activity_id === button.dataset.activity);
        redraw(reply, row && {
          id: row.id, sport, metric, ignored: true,
          text: t("Ignored: {metric} {value}. It is not offered again.", { metric: t(METRIC_NAMES[metric] || metric), value: valueText(metric, row.value) }),
        });
      } catch (error) {
        button.disabled = false;
        fail(error);
      }
    });
  }
  for (const button of view.querySelectorAll("[data-undo-threshold]")) {
    button.addEventListener("click", async () => {
      const { sport, metric } = button.dataset;
      button.disabled = true;
      try {
        const reply = await post(`thresholds/${button.dataset.undoThreshold}/undo`);
        const row = planRow(reply, sport, metric);
        const name = t(METRIC_NAMES[metric] || metric);
        if (button.hasAttribute("data-undo-ignored")) {
          redraw(reply, { sport, metric, text: t("The suggestion for {metric} is back.", { metric: name }) });
          return;
        }
        redraw(reply, {
          sport, metric,
          text: row ? t("Back to {value} for {metric}.", { value: valueText(metric, row.value), metric: name }) : t("{metric} is no longer set.", { metric: name }),
        });
      } catch (error) {
        button.disabled = false;
        fail(error);
      }
    });
  }

  for (const button of view.querySelectorAll("[data-push-now]")) {
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        redraw(await post("thresholds/push", {
          sport: button.dataset.sport,
          push: { garmin: button.dataset.pushNow === "garmin", intervals: button.dataset.pushNow === "intervals" },
        }));
      } catch (error) {
        button.disabled = false;
        fail(error);
      }
    });
  }

  bindProposals(view, data, { redraw, fail });
  keepForms(view, inPlace(view, KEEP), {
    reveal: (form) => {
      form.hidden = false;
      for (let row = form.closest("details"); row; row = row.parentElement.closest("details")) row.open = true;
    },
  });
}

const pushChoice = (scope) => ({
  garmin: Boolean(scope.querySelector("[name=push-garmin]")?.checked),
  intervals: Boolean(scope.querySelector("[name=push-intervals]")?.checked),
});

function bindProposals(view, data, { redraw, fail }) {
  const proposals = view.querySelector(".zones-proposals");
  if (!proposals) return;
  for (const button of proposals.querySelectorAll("[data-accept]")) {
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        redraw(await post(`thresholds/${button.dataset.accept}/accept`, { push: pushChoice(proposals) }));
      } catch (error) {
        button.disabled = false;
        fail(error);
      }
    });
  }
  for (const button of proposals.querySelectorAll("[data-dismiss]")) {
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        redraw(await post(`thresholds/${button.dataset.dismiss}/dismiss`));
      } catch (error) {
        button.disabled = false;
        fail(error);
      }
    });
  }
  proposals.querySelector("[data-accept-all]")?.addEventListener("click", async (event) => {
    event.currentTarget.disabled = true;
    const choice = pushChoice(proposals);
    try {
      let reply = null;
      const sports = new Set();
      for (const p of data.proposals) {
        reply = await post(`thresholds/${p.id}/accept`, {});
        sports.add(p.sport);
      }
      const results = [];
      if (choice.garmin || choice.intervals) {
        for (const sport of sports) {
          if (!data.sports.some((s) => s.sport === sport)) continue;
          reply = await post("thresholds/push", { sport, push: choice });
          results.push(...(reply.data.push_results || []));
        }
        reply.data.push_results = results;
      }
      redraw(reply);
    } catch (error) {
      fail(error);
    }
  });
}

// In the chat (#1049): the proposals with these ids as on this page; one that was decided says
// what became of it, with Undo for the value in use. Nothing else of the page is drawn.
const mounted = new Map(); // host -> its draw: a decision in one card is told to the others

export async function mountProposals(host, { ids, uid }) {
  let last = null;
  const draw = (reply, focus = false) => {
    const { data } = reply;
    const results = data.push_results || [];
    const open = (data.proposals || []).filter((p) => ids.includes(p.id));
    const decided = (data.decided || []).filter((x) => ids.includes(x.id));
    const html = `${proposalsCard(open, uid)}${decided.map((h) => {
      const name = `${h.sport === "general" ? "" : `${sportLabel(h.sport)} · `}${t(METRIC_NAMES[h.metric] || h.metric)}: ${valueText(h.metric, h.value)}`;
      const used = h.status === "current";
      const undo = used ? ` <button class="btn small" type="button" data-proposal-undo="${esc(String(h.id))}">${esc(t("Undo"))}</button>` : "";
      return `<p class="notice ${used ? "success" : "info"} zones-applied" tabindex="-1">${esc(name)} · ${esc(used ? t("in use") : h.status === "superseded" ? t("replaced by a newer value") : t("not taken over"))}${undo}</p>`;
    }).join("")}`;
    if (!focus && html === last) return; // nothing changed here: its ticks and focus stay
    last = html;
    host.innerHTML = `${html}<p class="notice info" data-proposal-status role="status" aria-live="polite"${focus && results.length ? "" : " hidden"}>${focus ? resultsText(results) : ""}</p>`;
    const status = host.querySelector("[data-proposal-status]");
    const fail = (error) => {
      status.hidden = false;
      status.className = "notice error";
      status.textContent = t("Not saved: {error}", { error: error.message });
    };
    const redraw = (next) => {
      draw(next, true);
      for (const [other, tell] of mounted) {
        if (!other.isConnected) mounted.delete(other);
        else if (other !== host) tell(next);
      }
    };
    // "Take over all" is about these ones, not about others that are open on the page.
    bindProposals(host, { ...data, proposals: open }, { redraw, fail });
    for (const button of host.querySelectorAll("[data-proposal-undo]")) {
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          redraw(await post(`thresholds/${button.dataset.proposalUndo}/undo`));
        } catch (error) {
          button.disabled = false;
          fail(error);
        }
      });
    }
    // The button that was tapped is gone.
    if (focus) (host.querySelector("[data-proposal-undo]") || host.querySelector(".zones-applied"))?.focus();
  };
  for (const other of mounted.keys()) if (!other.isConnected) mounted.delete(other);
  mounted.set(host, draw);
  const reply = await get("thresholds");
  if (last === null) draw(reply); // else a decision made meanwhile is newer than this answer
}
