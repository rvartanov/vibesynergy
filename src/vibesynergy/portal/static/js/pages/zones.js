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
// Progress (#/zones/plan): its own Training tab. This week and last week as the
// calendar's bars against the plan (plan_bars.js), then plan against done for every week
// (plan_done.js; #424 it was Form's second page, before that a closed row below Plan → Build a
// plan). The calendar keeps the bars only in a closed row at the bottom of a week.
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
import { addDays, distanceUnit, esc, isNum, metresPerUnit, number, parseDecimal, userDate, userDateTime } from "../format.js";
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

export async function render(view, { args = [], query, meta, stale }) {
  if (args[0] === "bests") return renderBests(view, { query, meta, stale });
  if (args[0] === "form") return renderForm(view, { query, meta, stale });
  if (args[0] === "plan") return renderPlanDone(view, { meta, stale });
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
  const strength = meta?.data?.share ? null : document.createElement("section");
  if (strength) strength.className = "card sw-card";
  draw(view, reply.data, [], stale, { profile, strength, talk: meta?.data });
  if (strength) mountStrengthBaseline(strength, { stale });
  athleteProfile(profile, { stale }).catch((error) => {
    if (!stale()) profile.textContent = t("Could not load: {error}", { error: error.message });
  });
}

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

async function renderForm(view, { query, meta, stale }) {
  document.title = `${t("Form")} · ${t("Training")} · VibeSynergy`;
  const today = meta?.data?.today || isoToday();
  const address = formPeriodQuery(query, today);
  const choices = formChoices(address);
  const period = pagePeriod({ screen: "form", route: "#/zones/form", query: address, today, defaultValue: FORM_PERIOD });
  view.innerHTML = `${headHtml(N("Form"), t("How fit and how fresh you are, where the plan takes you on race day, and what you trained."))}
    ${formFiltersHtml(choices, period)}
    <div data-form-body><p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p></div>`;
  period.bind(view, (next) => {
    location.hash = formHash(choices, period, next);
  });
  const filters = view.querySelector(".form-filters");
  filters.addEventListener("change", (event) => {
    const el = event.target;
    if (!el.name || el.name.startsWith("period-")) return;
    const next = { ...choices, [el.name]: el.type === "checkbox" ? el.checked : el.value };
    location.hash = formHash(next, period);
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
  const body = view.querySelector("[data-form-body]");
  body.innerHTML = `${formHtml(fitness, projection, { note: loadNote(data.load) })}
    ${volumeCardHtml(data)}
    ${zonesCardHtml(data.zone_kinds || { hr: data.zones }, choices.sport)}
    <p class="sub">${esc(t("Best efforts, race predictions, VO2max and the power curve are under Performance."))} <a href="#/zones/bests">${esc(t("Performance"))}</a></p>`;
  mountForm(body, fitness, projection);
  mountVolume(body, data);
  bindZoneKind(body, choices.sport, data.zone_kinds || { hr: data.zones });
}

// Training → Form → Plan against done (#424) --------------------------------------------------

async function renderPlanDone(view, { meta, stale }) {
  document.title = `${t("Progress")} · ${t("Training")} · VibeSynergy`;
  const today = meta?.data?.today || isoToday();
  const share = meta?.data?.share;
  const calendar = !share || share.pages.includes("schedule");
  const { mondayOf, conclusionText } = await import("../week_view.js");
  const thisWeek = mondayOf(today);
  const weeks = [
    [thisWeek, N("This week")],
    [addDays(thisWeek, -7), N("Last week")],
  ];
  view.innerHTML = `${headHtml(N("Progress"), t("This week and last week against the plan, and how every week went."))}
    ${weeks.map(([start, name]) => `<section class="card progress-week" aria-labelledby="progress-${start}" data-progress-week="${start}">
      <h2 id="progress-${start}">${esc(t(name))} <span class="sub">${esc(t("Week of {date}", { date: userDate(start) }))}</span></h2>
      <div data-progress-bars><p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p></div></section>`).join("")}
    <h2 class="progress-all">${esc(t("Plan against done"))}</h2>
    <p class="sub">${esc(t("How your weeks went against the plan, per week and per phase."))}</p>
    <div data-plan-done-body><p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p></div>`;
  const [{ planDoneChart, planDoneHtml }, { planBarsHtml }, reply, ...progress] = await Promise.all([
    import("../plan_done.js"),
    import("../plan_bars.js"),
    get("planning").then((r) => r.data, () => null),
    ...weeks.map(([start]) => get("schedule/progress", { week: start }).then((r) => r.data, () => null)),
  ]);
  if (stale()) return;
  weeks.forEach(([start], i) => {
    const slot = view.querySelector(`[data-progress-week="${start}"] [data-progress-bars]`);
    const bars = planBarsHtml(progress[i], { label: t("Plan against done, week of {date}", { date: userDate(start) }) });
    const line = bars ? conclusionText(progress[i]) : "";
    const open = calendar ? `<p class="sub"><a href="#/schedule?view=week&date=${start}">${esc(t("Open the week in the calendar"))}</a></p>` : "";
    slot.innerHTML = bars ? `${line ? `<p class="wv-conclusion">${esc(line)}</p>` : ""}${bars}${open}` : `<p class="sub">${esc(t("No plan for this week."))}</p>${open}`;
  });
  const body = view.querySelector("[data-plan-done-body]");
  if (!reply) {
    body.innerHTML = `<p class="notice error" role="alert">${esc(t("This could not be loaded. Try again later."))}</p>`;
    return;
  }
  body.innerHTML = planDoneHtml(reply.trend);
  planDoneChart(body.querySelector(".planning-trend"), reply.trend);
}

// Training → Performance --------------------------------------------------------------------

const BESTS_PERIOD = { period: "last_3m" };

async function renderBests(view, { query, meta, stale }) {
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
  period.bind(view);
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
  const sport = view.querySelector("#curve-sport");
  const load = () => loadCurve(view.querySelector("[data-curve-host]"), { sport: sport.value, periodParams, stale });
  curve.addEventListener("toggle", () => {
    if (curve.open && !curve.dataset.loaded) {
      curve.dataset.loaded = "1";
      load();
    }
  });
  sport.addEventListener("change", load);
}

function draw(view, data, results, stale, slots) {
  // The sport you opened stays open when the page redraws after a change (one at a time).
  const open = new Set(
    [...view.querySelectorAll("[data-sport-card] > details[open]")].map((d) => d.parentElement.dataset.sportCard),
  );
  view.innerHTML = `
    ${headHtml(N("Zones & thresholds"), t("Your plan and workouts use these values. Update them after a test or race."))}
    ${thresholdTalkButtonHtml(slots.talk)}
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
  view.querySelector("[data-athlete-profile-slot]").replaceWith(slots.profile);
  bindThresholdTalk(view);
  bind(view, data, stale, slots);
}

// Proposals ---------------------------------------------------------------------------------

function proposalsCard(proposals) {
  if (!proposals.length) return "";
  return `<section class="card zones-proposals" aria-labelledby="zones-proposals-title">
    <h2 id="zones-proposals-title">${esc(t("Suggested new values"))}</h2>
    <ul class="zones-proposal-list">${proposals.map((p) => `<li>
      <p><strong>${withSportIcon(p.sport, esc(sportLabel(p.sport)))} · ${esc(t(METRIC_NAMES[p.metric] || p.metric))}: ${esc(valueText(p.metric, p.value))}</strong>
        <span class="sub">${esc(methodLine(p))}</span>${powerSourceText(p)}${sourceLink(p)}</p>
      ${p.summary ? `<details name="zones-why"><summary>${esc(t("Why"))} ${summarySpan(shortText(p.summary))}</summary><p>${esc(p.summary)}</p></details>` : ""}
      <div class="zones-actions">
        <button class="btn primary" type="button" data-accept="${esc(String(p.id))}" data-sport="${esc(p.sport)}">${esc(t("Take over"))}</button>
        <button class="btn" type="button" data-dismiss="${esc(String(p.id))}">${esc(t("Ignore"))}</button>
      </div></li>`).join("")}</ul>
    <fieldset class="zones-push"><legend>${esc(t("When you take one over, also set it in"))}</legend>
      ${pushBoxes("proposal")}</fieldset>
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
    ${mismatchNotice(sport)}
    <details class="collapsible zones-more" name="zones-sports"${open ? " open" : ""}><summary>${esc(t("Zones, change and history"))}</summary>
    <div class="table-wrap"><table class="zones-values">
      <caption class="visually-hidden">${esc(t("Thresholds for {sport}", { sport: name }))}</caption>
      <thead><tr><th scope="col">${esc(t("Value"))}</th><th scope="col">${esc(t("In your plan"))}</th>
        <th scope="col">Garmin</th><th scope="col">intervals.icu</th><th scope="col"><span class="visually-hidden">${esc(t("Change"))}</span></th></tr></thead>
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
    ${platformCell(sport, m, "garmin")}${platformCell(sport, m, "intervals")}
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

function mismatchNotice(sport) {
  const seen = new Set();
  const list = (sport.mismatches || []).filter((x) => {
    const key = `${x.platform}:${x.metric}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  if (!list.length) return "";
  const lines = list.map((x) => `<li>${esc(mismatchLine(x))}</li>`).join("");
  const platforms = [...new Set(list.map((x) => x.platform))];
  return `<div class="notice warning zones-mismatch"><p><strong>${esc(t("Not the same everywhere"))}</strong></p><ul>${lines}</ul>
    <p class="sub">${esc(t("The button sends the values of your plan and checks that they were kept."))}</p>
    <div class="zones-actions">${platforms.map((p) => `<button class="btn" type="button" data-push-now="${esc(p)}" data-sport="${esc(sport.sport)}">${esc(t("Set your plan in {platform}", { platform: PLATFORMS[p] }))}</button>`).join("")}</div></div>`;
}

function editForm(sport) {
  const options = sport.metrics.map((m) => `<option value="${esc(m.metric)}">${esc(t(METRIC_NAMES[m.metric] || m.metric))}</option>`).join("");
  const today = isoToday();
  const id = `edit-${sport.sport}`;
  return `<form class="zones-edit" data-edit-form="${esc(sport.sport)}" hidden aria-labelledby="${id}-title">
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
  return { current: t("in use"), proposed: t("suggested"), dismissed: t("ignored"), superseded: "" }[status] ?? "";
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
  const value = parseDecimal(raw);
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
  const redraw = (reply) => {
    if (stale() || !view.isConnected) return;
    draw(view, reply.data, reply.data.push_results || [], stale, slots);
  };
  const fail = (error) => {
    if (stale() || !view.isConnected) return;
    status.hidden = false;
    status.className = "notice error";
    status.textContent = t("Not saved: {error}", { error: error.message });
  };
  const pushChoice = (scope) => ({
    garmin: Boolean(scope.querySelector("[name=push-garmin]")?.checked),
    intervals: Boolean(scope.querySelector("[name=push-intervals]")?.checked),
  });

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
        redraw(await post("thresholds/set", {
          sport, metric, value,
          method: form.querySelector("[name=method]").value,
          date_set: form.querySelector("[name=date_set]").value || null,
          power_source: ["ftp", "threshold_power"].includes(metric) ? (form.querySelector("[name=power_source]").value.trim() || null) : null,
          push: pushChoice(form),
        }));
      } catch (problem) {
        submit.disabled = false;
        error.hidden = false;
        error.textContent = t("Not saved: {error}", { error: problem.message });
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
