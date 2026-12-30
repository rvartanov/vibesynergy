// Fitness, fatigue and form with the projection to the races: the top card of Training →
// Form and the Form tile on Today (#247).
import { get } from "./api.js";
import { esc, isNum, number, sportName } from "./format.js";
import { N, t } from "./i18n.js";
import { fitnessChart, fitnessLegendHtml } from "./fitness_chart.js";

// Friel's five form zones, the same words everywhere (#247): name and what it means. The
// bounds are in the knowledge base (article form-zones); the server names the zone.
export const FORM_ZONE = {
  transition: [N("Transition"), N("very rested; fitness is fading")],
  fresh: [N("Fresh"), N("ready to race")],
  grey: [N("Grey zone"), N("keeping fitness, not building it")],
  optimal: [N("Optimal"), N("building fitness")],
  high_risk: [N("High risk"), N("a lot of training in a short time; plan rest soon")],
};

// Fitness and the projection ------------------------------------------------------------

export function zoneText(zone) {
  return FORM_ZONE[zone] ? t(FORM_ZONE[zone][0]) : "–";
}

// The range role per zone (#218), for the chip and the chart alike: both ends are a limit
// crossed (fitness fading, very tired), optimal is where fitness grows, fresh is race-ready.
// Never colour alone: the zone's name is always written.
const ZONE_ROLE = { transition: "warning", fresh: "info", grey: "neutral", optimal: "good", high_risk: "danger" };
const CHIP_CLASS = { warning: "warning", info: "info", neutral: "", good: "good", danger: "danger" };

/** The form zones for the chart (fitness_chart.js): order, role per zone, the zones that
 * get a marker, and their names. */
export const FORM_ZONES_CHART = {
  order: Object.keys(FORM_ZONE),
  tones: Object.keys(FORM_ZONE).map((zone) => ZONE_ROLE[zone]),
  marked: ["transition", "high_risk"],
  name: zoneText,
};

/** The zone as a chip with its meaning, or "" without a zone. */
export function zoneChipHtml(zone) {
  const found = FORM_ZONE[zone];
  if (!found) return "";
  return `<span class="chip ${CHIP_CLASS[ZONE_ROLE[zone]] || ""}" data-form-zone="${esc(zone)}">${esc(t(found[0]))}</span> ${esc(t(found[1]))}`;
}

// Under four weeks of training the server judges neither load nor form (`history.enough`):
// one sentence says so instead.
const shortHistory = (part) => part?.history?.enough === false;
const historyText = () => t("Load and form can be judged after four weeks of training.");

// Any training load at all in the past rows (fitness or fatigue above zero)?
export function hasLoad(fitness) {
  return (fitness?.rows || []).some((r) => (isNum(r[2]) && r[2] !== 0) || (isNum(r[3]) && r[3] !== 0));
}

// One plain line before the numbers: where fitness is heading over the last week.
function trendLine(c) {
  const ramp = c.ctl_ramp_7d;
  if (!isNum(ramp)) return "";
  const text = ramp >= 1 ? t("Your fitness is building.") : ramp <= -1 ? t("Your fitness is dropping.") : t("Your fitness is steady.");
  return `<p class="dash-recovery-summary">${esc(text)}</p>`;
}

/**
 * The card: a trend line, four numbers, the chart (coloured by form zone) and where the
 * numbers come from. `note` says how this load is counted; the projection is VibeSynergy's
 * own load only.
 */
export function formHtml(fitness, projection, { note = "" } = {}) {
  const c = fitness?.current;
  if (!c || !hasLoad(fitness)) {
    // No load yet: an empty state instead of flat zero lines and "0" tiles.
    return `<section class="card" aria-labelledby="form-title">
      <h2 id="form-title">${t("Fitness, fatigue and form")}</h2>
      <p class="empty">${t("No training load yet. VibeSynergy counts it from power, pace or heart rate: set your thresholds under Zones & thresholds.")} <a href="#/zones">${t("Zones & thresholds")}</a></p>
    </section>`;
  }
  const zone = FORM_ZONE[c.form_zone];
  const signed = (v, digits = 0) => (isNum(v) ? `${v > 0 ? "+" : ""}${number(v, digits)}` : "–");
  const tile = (label, value, context) => `<div class="card tile"><div class="label">${esc(label)}</div><div class="value">${esc(value)}</div><div class="context">${context}</div></div>`;
  const zoned = (fitness.row_zones || []).some(Boolean) || (projection?.rows || []).some((r) => r.form_zone);
  const proj = projection?.rows?.length
    ? `<p class="sub">${esc(t("After today: a projection if you do the plan as written. It changes when the plan changes."))}</p>
      <details class="details"><summary>${t("How the projection is made")}</summary>
        <p class="sub">${esc(t("Planned load per session: from its steps and their intensity ({a} sessions); without steps, its planned time at your own recent load per hour for that kind of session ({b} sessions); weeks with only a weekly target get that target spread over the week ({c} weeks). Nothing else is added.", { a: number(projection.basis.workouts_with_load), b: number(projection.basis.workouts_from_time), c: number(projection.basis.weeks_from_targets) }))}</p>
      </details>`
    : "";
  return `<section class="card" aria-labelledby="form-title">
    <h2 id="form-title">${t("Fitness, fatigue and form")}</h2>
    ${shortHistory(fitness) ? `<p class="dash-recovery-summary" data-short-history>${esc(historyText())}</p>` : trendLine(c)}
    <div class="grid tiles">
      ${tile(t("Fitness"), number(c.ctl), esc(t("42-day average load")))}
      ${tile(t("Fatigue"), number(c.atl), esc(t("7-day average load")))}
      ${tile(t("Form"), signed(c.tsb), zone ? zoneChipHtml(c.form_zone) : "")}
      ${tile(t("Ramp rate"), signed(c.ctl_ramp_7d, 1), esc(t("fitness change over 7 days")))}
    </div>
    ${fitnessLegendHtml({ projection: Boolean(projection?.rows?.length), zones: zoned ? FORM_ZONES_CHART : null })}
    <div class="chart pmc form-chart" role="img" aria-label="${esc(t("Fitness, fatigue and form over the chosen range and projected to the races"))}"></div>
    ${note ? `<p class="sub">${esc(note)}</p>` : ""}
    ${proj}
  </section>`;
}

/** Draw the chart after formHtml is in the page. */
export function mountForm(root, fitness, projection) {
  const el = root.querySelector(".form-chart");
  if (el && hasLoad(fitness)) {
    fitnessChart(el, fitness.rows || [], { projection, zoneText, rowZones: fitness.row_zones || null, zones: FORM_ZONES_CHART, deepTsb: shortHistory(fitness) ? undefined : fitness.form_bands?.deep_tsb });
  }
}

// The Form tile on Today (#230, #247) ------------------------------------------------------

// Sport per load family, so a row reads "Cycling", not "ride".
const FAMILY_SPORT = { swim: "swimming", ride: "cycling", run: "running", strength: "strength_training", walk: "walking" };

/** Whether the start page has load to show: fitness or fatigue above zero. */
export function formTileEmpty(load) {
  return !load || Boolean(load.error) || !((isNum(load.ctl) && load.ctl > 0) || (isNum(load.atl) && load.atl > 0));
}

function change(now, before) {
  if (!isNum(now) || !isNum(before)) return "";
  const diff = Math.round((now - before) * 10) / 10;
  if (!diff) return t("same as a week ago");
  return t("{diff} on a week ago", { diff: `${diff > 0 ? "+" : ""}${number(diff, Math.abs(diff) < 10 ? 1 : 0)}` });
}

const signedForm = (v) => (isNum(v) ? `${v > 0 ? "+" : ""}${number(v)}` : "–");

/**
 * The closed tile's one line (html): today's form and its zone, the zone as a chip with its
 * name (never colour alone). The zone is named by the server from the knowledge base's
 * bounds; without one, only the number.
 */
export function formTileLine(load) {
  const found = FORM_ZONE[load?.form_zone];
  const chip = found ? ` · <span class="chip ${CHIP_CLASS[ZONE_ROLE[load.form_zone]] || ""}" data-form-zone="${esc(load.form_zone)}">${esc(t(found[0]))}</span>` : "";
  return `${esc(t("Form {tsb}", { tsb: signedForm(load?.tsb) }))}${chip}`;
}

/**
 * The open tile: today's form with its zone and meaning, fitness and fatigue with the change
 * on a week ago, the last six weeks with the projection to the races (drawn by
 * mountFormTileChart), the ramp rate, this week's load per sport, where the numbers come from
 * and the way to Training → Form.
 */
export function formTileHtml(load, { linkForm = true } = {}) {
  const chip = zoneChipHtml(load.form_zone);
  const zoneLine = `<p class="dash-form-zone">${esc(t("Form {tsb}", { tsb: signedForm(load.tsb) }))}${chip ? ` · ${chip}` : ""}</p>`;
  const numbers = `<dl class="dash-form-numbers">
      <div><dt>${esc(t("Fitness"))}</dt><dd>${esc(number(load.ctl))} <span class="sub">${esc(change(load.ctl, load.ctl_7d_ago))}</span></dd></div>
      <div><dt>${esc(t("Fatigue"))}</dt><dd>${esc(number(load.atl))} <span class="sub">${esc(change(load.atl, load.atl_7d_ago))}</span></dd></div>
    </dl>`;
  const learning = shortHistory(load) ? `<p class="sub" data-short-history>${esc(historyText())}</p>` : "";
  const ramp = isNum(load.ctl_ramp_7d)
    ? `<p class="sub">${esc(t("Ramp rate: {n} fitness per week.", { n: `${load.ctl_ramp_7d > 0 ? "+" : ""}${number(load.ctl_ramp_7d, 1)}` }))}</p>`
    : "";
  const sports = (Array.isArray(load.week_by_sport) ? load.week_by_sport : []).filter((row) => isNum(row.load) && row.load > 0);
  const perSport = sports.length
    ? `<h3>${esc(t("Load this week"))}</h3><ul class="trends">${sports.map((row) => `<li>${esc(sportName(FAMILY_SPORT[row.family] || row.family))}: ${esc(number(row.load))}</li>`).join("")}</ul>`
    : "";
  return `${zoneLine}${learning}${numbers}
    <div data-form-chart-host><p class="sub" role="status">${esc(t("Loading…"))}</p></div>
    ${ramp}${perSport}
    <p class="sub">${esc(t("Your load as VibeSynergy counts it: power on the bike, pace in the water, otherwise heart rate."))}</p>
    ${linkForm ? `<p class="sub"><a href="#/zones/form">${esc(t("Training → Form"))}</a></p>` : ""}`;
}

/** Draw the tile's six-week chart once, when the tile is open and can size it. */
export async function mountFormTileChart(host, stale) {
  if (!host || host.dataset.drawn) return;
  host.dataset.drawn = "1";
  try {
    const { data } = await get("form", { range: 42 });
    if (stale() || !host.isConnected) return;
    if (!hasLoad(data.fitness)) {
      host.innerHTML = "";
      return;
    }
    const projection = Boolean(data.projection?.rows?.length);
    const zoned = (data.fitness.row_zones || []).some(Boolean);
    host.innerHTML = `${fitnessLegendHtml({ projection, zones: zoned ? FORM_ZONES_CHART : null })}
      <div class="chart pmc form-chart dash-form-chart" role="img" aria-label="${esc(t("Fitness, fatigue and form over the last six weeks and projected to the races"))}"></div>`;
    fitnessChart(host.querySelector(".form-chart"), data.fitness.rows || [], { projection: data.projection, zoneText, rowZones: data.fitness.row_zones || null, zones: FORM_ZONES_CHART, deepTsb: shortHistory(data.fitness) ? undefined : data.fitness.form_bands?.deep_tsb });
  } catch (error) {
    if (!stale() && host.isConnected) host.innerHTML = `<p class="notice error" role="alert">${esc(t("This part could not load"))}: ${esc(error.message)}</p>`;
  }
}
