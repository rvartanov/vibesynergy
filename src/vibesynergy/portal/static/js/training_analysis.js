// The parts of the former Training analysis (#247): on Training → Form the volume per week
// and the time in zones; on Training → Performance the power curve and the fitness markers
// (VO2max, fitness age). Each part draws into a card the page gives it. The numbers are
// VibeSynergy's own (load per activity from power, pace or heart rate, with the thresholds
// valid that day).
import { get } from "./api.js";
import { alpha, mount, series, token, tooltipBase } from "./charts.js";
import { elevation, esc, hoursMinutes, isNum, km, monthYear, number, shortDate, sportName } from "./format.js";
import { N, t } from "./i18n.js";
import { speedUnit } from "./sport_units.js";
import { zoneBadge, zoneLabel, zoneRows, zoneTable, zoneTitle, zoneToken } from "./zone_presentation.js";

// Volume is grouped into families, so the chart stays readable with a dozen sport names; each
// has the colour its sport has everywhere (css/semantic.css).
const FAMILIES = [
  [N("Running"), /run/i, "sport-run"],
  [N("Cycling"), /cycl|ride/i, "sport-bike"],
  [N("Walking & hiking"), /walk|hik/i, "sport-walk"],
  [N("Swimming"), /swim/i, "sport-swim"],
  [N("Gym & strength"), /strength|training|fitness|yoga|pilates|mobility|elliptical|row/i, "sport-strength"],
];
const OTHER = N("Other");
const COLOURS = { ...Object.fromEntries(FAMILIES.map(([name, , colour]) => [name, colour])), Coaching: "secondary", [OTHER]: "sport-other" };
const VOLUME_PER = { day: N("Volume per day"), week: N("Volume per week"), month: N("Volume per month"), year: N("Volume per year") };

// Axis labels: the day for periods up to a year, month and year beyond.
function dateLabel(long) {
  return long ? (d) => monthYear(d) : (d) => shortDate(d);
}

export function selectHtml(name, options, current, id = name) {
  return `<select class="btn" id="${esc(id)}" name="${esc(name)}">${options
    .map(([v, label]) => `<option value="${esc(v)}"${v === current ? " selected" : ""}>${esc(t(label))}</option>`)
    .join("")}</select>`;
}

// Volume ------------------------------------------------------------------------------

function family(sport) {
  if (sport === "coaching") return N("Coaching");
  const found = FAMILIES.find(([, pattern]) => pattern.test(sport || ""));
  return found ? found[0] : OTHER;
}

/** The volume card: hours per week (or month) per sport family, with the totals. */
export function volumeCardHtml(data) {
  return `<section class="card" aria-labelledby="volume-title">
    <h2 id="volume-title">${esc(t(VOLUME_PER[data.granularity] || "Volume"))}</h2>
    ${data.volume.buckets.length ? `<div class="chart volume" role="img" aria-label="${esc(t("Training time per period and sport"))}"></div>` : ""}
    ${volumeTable(data.volume.totals)}
  </section>`;
}

export function mountVolume(root, data) {
  const el = root.querySelector(".chart.volume");
  if (el) volumeChart(el, data.volume.buckets);
}

function volumeChart(el, buckets) {
  const periods = [...new Set(buckets.map((b) => b.period))].sort();
  const names = [...FAMILIES.map(([name]) => name), N("Coaching"), OTHER];
  const hours = Object.fromEntries(names.map((n) => [n, Object.fromEntries(periods.map((p) => [p, 0]))]));
  for (const b of buckets) hours[family(b.sport)][b.period] += b.moving_s / 3600;
  const used = names.filter((n) => periods.some((p) => hours[n][p] > 0));
  const muted = token("muted");
  mount(el, {
    grid: { left: 44, right: 16, top: 30, bottom: 28 },
    legend: { top: 0, textStyle: { color: token("ink-2") }, itemWidth: 10, itemHeight: 10 },
    xAxis: {
      type: "category",
      data: periods,
      axisLabel: { color: muted, hideOverlap: true, formatter: dateLabel(periods.length > 1 && Date.parse(periods[periods.length - 1]) - Date.parse(periods[0]) > 400 * 86400000) },
      axisLine: { lineStyle: { color: token("axis") } },
      axisTick: { show: false },
    },
    yAxis: {
      type: "value",
      name: t("hours"),
      nameTextStyle: { color: muted, align: "left" },
      axisLabel: { color: muted },
      splitLine: { lineStyle: { color: token("grid") } },
    },
    tooltip: {
      ...tooltipBase(),
      trigger: "axis",
      axisPointer: { type: "shadow" },
      formatter: (items) =>
        `<b>${esc(shortDate(items[0].axisValue))}</b><br>` +
        items
          .filter((i) => i.value > 0)
          .map((i) => `${i.marker}${esc(i.seriesName)} ${esc(hoursMinutes(i.value * 3600))}`)
          .join("<br>"),
    },
    series: used.map((name) => ({
      name: t(name),
      type: "bar",
      stack: "time",
      barMaxWidth: 28,
      data: periods.map((p) => Math.round(hours[name][p] * 100) / 100),
      itemStyle: { color: token(COLOURS[name]) },
    })),
  });
}

function volumeTable(totals) {
  const rows = {};
  for (const [sport, total] of Object.entries(totals)) {
    const r = (rows[family(sport)] ||= { count: 0, moving_s: 0, distance_m: 0, ascent_m: 0 });
    for (const k of Object.keys(r)) r[k] += total[k] || 0;
  }
  const sorted = Object.entries(rows).sort((a, b) => b[1].moving_s - a[1].moving_s);
  if (!sorted.length) return `<div class="empty">${t("No activities in this period.")}</div>`;
  return `<div class="table-wrap"><table><caption class="visually-hidden">${esc(t("Totals per sport"))}</caption><thead><tr><th scope="col">${t("Sport")}</th><th scope="col">${t("Activities")}</th><th scope="col">${t("Time")}</th><th scope="col">${t("Distance")}</th><th scope="col">${t("Climb")}</th></tr></thead><tbody>${sorted
    .map(
      ([name, r]) =>
        `<tr><th scope="row">${esc(t(name))}</th><td>${number(r.count)}</td><td>${esc(hoursMinutes(r.moving_s))}</td><td>${r.distance_m ? esc(km(r.distance_m)) : "–"}</td><td>${r.ascent_m ? esc(elevation(r.ascent_m)) : "–"}</td></tr>`,
    )
    .join("")}</tbody></table></div>`;
}

// Time in zones ------------------------------------------------------------------------

const ZONE_KINDS = ["hr", "pace", "power"];

function zoneKindLabel(kind, sport) {
  if (kind === "pace") return t(["km/h", "mph"].includes(speedUnit(sport)) ? "Speed" : "Pace");
  if (kind === "power") return t("Power");
  return t("Heart rate");
}

/** The time-in-zones card: one measurement at a time (heart rate, pace, power). */
export function zonesCardHtml(kinds, sport) {
  const options = ZONE_KINDS.map((kind) => [kind, zoneKindLabel(kind, sport)]);
  const panels = ZONE_KINDS.map((kind) => {
    const dist = kinds[kind] || { total_seconds_by_zone: {}, coaching_seconds_by_zone: {}, weekly_seconds_by_zone: {}, activities_with_zones: 0 };
    return `<div data-zone-panel="${kind}"${kind === "hr" ? "" : " hidden"}>${zonePanel(dist, kind, sport)}</div>`;
  }).join("");
  return `<section class="card" data-zones aria-labelledby="zones-time-title">
    <div class="page-head"><h2 id="zones-time-title" data-zone-heading>${esc(zoneTitle("hr", sport))}</h2>
      <label>${esc(t("Measurement"))} ${selectHtml("zone_kind", options, "hr", "zone-kind").replace("<select ", "<select data-zone-kind ")}</label></div>
    <p class="sub">${esc(t("A zone number means a different effort for heart rate, pace and power."))}</p>
    ${panels}
  </section>`;
}

function zonePanel(z, kind, sport) {
  const totals = z.total_seconds_by_zone || {};
  const total = Object.values(totals).reduce((a, b) => a + b, 0);
  if (!total) return `<div class="empty">${t("No recorded zone data in this period.")}</div>`;
  const rows = Object.entries(totals).map(([zone, seconds]) => ({ zone: Number(zone), seconds }));
  const share = kind === "hr" ? z.three_zone_share : null;
  const split = share
    ? `<p class="sub">${esc(t("Easy (zones 1–2) {low}% · moderate (zone 3) {moderate}% · hard (zones 4–5) {high}%", { low: Math.round(share.low * 100), moderate: Math.round(share.moderate * 100), high: Math.round(share.high * 100) }))}${isNum(z.polarisation_index) ? ` · ${esc(t("polarisation index {n}", { n: number(z.polarisation_index, 2) }))}` : ""}</p>`
    : "";
  const weekly = z.weekly_seconds_by_zone || {};
  const weeks = Object.keys(weekly).sort();
  const weekBlock = weeks.length
    ? `<details class="collapsible"><summary>${esc(t("Time in zones by week"))}</summary>${zoneWeekLegend(weekly)}${zoneWeekChartSlot()}${zoneWeekTable(weekly)}</details>`
    : "";
  const coaching = Object.values(z.coaching_seconds_by_zone || {}).reduce((sum, value) => sum + value, 0);
  return `${zoneRows(rows, { kind, sport })}${zoneTable(rows, { kind, sport })}${split}${weekBlock}
    <p class="sub">${esc(t("Activities with zone data: {n}.", { n: number(z.activities_with_zones) }))}${coaching ? ` ${esc(t("Coaching zone time: {time}", { time: hoursMinutes(coaching) }))}` : ""}</p>`;
}

function zoneIds(weekly) {
  return [...new Set(Object.values(weekly).flatMap((row) => Object.keys(row)))].map(Number).sort((a, b) => a - b);
}

function zoneWeekLegend(weekly) {
  return `<div class="legend zone-legend">${zoneIds(weekly).map((zone) => zoneBadge(zone)).join("")}</div>`;
}

function zoneWeekChartSlot() {
  return `<div class="chart zone-week" role="img" aria-label="${esc(t("Time in zones by week"))}"></div>`;
}

function zoneWeekTable(weekly) {
  const weeks = Object.keys(weekly).sort();
  const ids = zoneIds(weekly);
  const caption = t("Time in zones by week");
  return `<div class="table-wrap zone-table" tabindex="0" role="region" aria-label="${esc(caption)}"><table>
    <caption class="visually-hidden">${esc(caption)}</caption>
    <thead><tr><th scope="col">${esc(t("Week"))}</th>${ids.map((zone) => `<th scope="col">${zoneBadge(zone)}</th>`).join("")}</tr></thead>
    <tbody>${weeks.map((week) => `<tr><th scope="row">${esc(shortDate(week))}</th>${ids.map((zone) => {
      const seconds = weekly[week][String(zone)] ?? weekly[week][zone] ?? 0;
      return `<td class="num">${seconds ? esc(hoursMinutes(seconds)) : "–"}</td>`;
    }).join("")}</tr>`).join("")}</tbody></table></div>`;
}

/** Wire the measurement choice; the weekly chart draws when its block is open. */
export function bindZoneKind(root, sport, kinds) {
  const select = root.querySelector("[data-zone-kind]");
  const heading = root.querySelector("[data-zone-heading]");
  if (!select) return;
  const show = (kind) => {
    root.querySelectorAll("[data-zone-panel]").forEach((panel) => {
      const on = panel.dataset.zonePanel === kind;
      panel.hidden = !on;
      if (on) paintZoneChart(panel, kinds[kind]);
    });
    if (heading) heading.textContent = zoneTitle(kind, sport);
  };
  select.addEventListener("change", () => show(select.value));
  for (const details of root.querySelectorAll("[data-zone-panel] details")) {
    details.addEventListener("toggle", () => {
      if (details.open) paintZoneChart(details.closest("[data-zone-panel]"), kinds[details.closest("[data-zone-panel]").dataset.zonePanel]);
    });
  }
  show(select.value);
}

function paintZoneChart(panel, dist) {
  const el = panel.querySelector(".zone-week");
  if (!el || el.dataset.ready || !el.closest("details")?.open) return;
  const weekly = dist?.weekly_seconds_by_zone || {};
  const weeks = Object.keys(weekly).sort();
  const ids = zoneIds(weekly);
  if (!weeks.length || !ids.length) return;
  el.dataset.ready = "1";
  const muted = token("muted");
  mount(el, {
    grid: { left: 44, right: 16, top: 12, bottom: 28 },
    xAxis: {
      type: "category",
      data: weeks,
      axisLabel: { color: muted, hideOverlap: true, formatter: (v) => shortDate(v) },
      axisLine: { lineStyle: { color: token("axis") } },
      axisTick: { show: false },
    },
    yAxis: {
      type: "value",
      min: 0,
      name: t("hours"),
      nameTextStyle: { color: muted, align: "left" },
      axisLabel: { color: muted },
      splitLine: { lineStyle: { color: token("grid") } },
    },
    tooltip: {
      ...tooltipBase(),
      trigger: "axis",
      axisPointer: { type: "shadow" },
      formatter: (items) => {
        const head = `<b>${esc(shortDate(items[0].axisValue))}</b>`;
        const lines = items
          .filter((item) => item.value > 0)
          .map((item) => `${item.marker}${esc(item.seriesName)} ${esc(hoursMinutes(item.value * 3600))}`);
        return [head, ...lines].join("<br>");
      },
    },
    series: ids.map((zone) => ({
      name: zoneLabel(zone),
      type: "bar",
      stack: "zones",
      barMaxWidth: 28,
      data: weeks.map((week) => {
        const seconds = weekly[week][String(zone)] ?? weekly[week][zone] ?? 0;
        return Math.round((seconds / 3600) * 100) / 100;
      }),
      itemStyle: { color: token(zoneToken(zone)) },
    })),
  });
}

// Fitness markers (Performance) ---------------------------------------------------------

function latest(changes) {
  return changes?.length ? changes[changes.length - 1] : null;
}

// A trend chart only says something once the values cover more than a month.
function spansMonth(changes) {
  if (!changes || changes.length < 2) return false;
  return (Date.parse(changes[changes.length - 1].date) - Date.parse(changes[0].date)) / 86400000 > 31;
}

/** VO2max and fitness age over the last 12 months, from Garmin. The race predictions have
 * their own card (with Garmin's next to VibeSynergy's), so they are not repeated here. */
/** VO2max and fitness age over the page's period (`periodParams`, the shared picker's API
 * parameters, #296). */
export async function mountMarkers(host, { periodParams, stale }) {
  const reply = await get("fitness-markers", periodParams);
  if (stale() || !host.isConnected) return;
  const m = reply.data.markers || {};
  const vo2 = latest(m["fitness.vo2max.run"]);
  const ride = latest(m["fitness.vo2max.ride"]);
  const age = latest(m["fitness.fitness_age"]);
  if (!vo2 && !ride && !age) {
    host.innerHTML = `<p class="empty">${esc(t("No VO2max or fitness age from Garmin in this period."))}</p>`;
    return;
  }
  const facts = [
    vo2 && [t("VO2max (running)"), number(vo2.value, 1)],
    ride && [t("VO2max (cycling)"), number(ride.value, 1)],
    age && [t("Fitness age"), t("{n} years", { n: number(age.value, 1) })],
  ].filter(Boolean);
  host.innerHTML = `<div class="facts">${facts.map(([label, value]) => `<div>${esc(label)}<b>${esc(value)}</b></div>`).join("")}</div>
    ${spansMonth(m["fitness.vo2max.run"]) ? `<div class="chart vo2" role="img" aria-label="${esc(t("Running VO2max over the chosen period"))}"></div>` : ""}
    <p class="sub">${esc(t("Latest values from Garmin in this period."))}</p>`;
  const el = host.querySelector(".vo2");
  if (el) vo2Chart(el, m["fitness.vo2max.run"], reply.meta.period);
}

function vo2Chart(el, changes, period) {
  // Change points -> a step line that holds each value until the next one.
  const points = changes.map((c) => [c.date, c.value]);
  points.push([period.end, changes[changes.length - 1].value]);
  const muted = token("muted");
  mount(el, {
    grid: { left: 36, right: 12, top: 12, bottom: 24 },
    xAxis: { type: "time", axisLabel: { color: muted, hideOverlap: true }, axisLine: { lineStyle: { color: token("axis") } } },
    yAxis: { type: "value", scale: true, axisLabel: { color: muted, formatter: (v) => number(v, 1) }, splitLine: { lineStyle: { color: token("grid") } } },
    tooltip: { ...tooltipBase(), trigger: "axis", valueFormatter: (v) => number(v, 1) },
    series: [{ type: "line", step: "end", data: points, showSymbol: false, lineStyle: { width: 2, color: series(1) } }],
  });
}

// Power curve (Performance) -------------------------------------------------------------

export const CURVE_SPORTS = [
  ["cycl", N("Cycling")],
  ["run", N("Running")],
];

function duration(seconds) {
  if (seconds < 60) return `${seconds} s`;
  if (seconds < 3600) return `${seconds / 60} min`;
  return t("{n} h", { n: seconds / 3600 });
}

/** Best average power per duration for one sport and period; reads every power stream, so
 * it only loads when asked (its card is closed until opened). */
export async function loadCurve(host, { sport, periodParams, stale }) {
  host.innerHTML = `<p class="loading" role="status">${esc(t("Reading power data… (a long period takes a while)"))}</p>`;
  try {
    const reply = await get("power_curve", { ...periodParams, sport });
    if (stale() || !host.isConnected) return;
    curveHtml(host, reply.data);
  } catch (error) {
    if (!stale() && host.isConnected) host.innerHTML = `<p class="notice error" role="alert">${esc(t("This part could not load"))}: ${esc(error.message)}</p>`;
  }
}

function curveHtml(el, data) {
  if (!data.curve.length) {
    el.innerHTML = `<div class="empty">${t("No activities with power in this period.")}</div>`;
    return;
  }
  el.innerHTML = `<div class="chart" role="img" aria-label="${esc(t("Best average power per duration"))}"></div>
    <div class="table-wrap"><table><caption class="visually-hidden">${esc(t("Best average power per duration"))}</caption><thead><tr><th scope="col">${t("Duration")}</th><th scope="col">${t("Best power")}</th><th scope="col">${t("Activity")}</th></tr></thead><tbody>${data.curve
      .map(
        (p) =>
          `<tr><th scope="row">${esc(duration(p.seconds))}</th><td>${number(p.watts)} W</td><td><a href="#/activity/${encodeURIComponent(p.activity)}">${esc(p.name || sportName(p.sport))}</a> <span class="muted">${esc(shortDate(p.date))}</span></td></tr>`,
      )
      .join("")}</tbody></table></div>
    <p class="sub">${esc(t("Activities with power data: {n}.", { n: number(data.activities_with_power) }))}</p>`;
  const muted = token("muted");
  mount(el.querySelector(".chart"), {
    grid: { left: 44, right: 16, top: 16, bottom: 28 },
    xAxis: {
      type: "category",
      data: data.curve.map((p) => duration(p.seconds)),
      axisLabel: { color: muted },
      axisLine: { lineStyle: { color: token("axis") } },
      axisTick: { show: false },
    },
    yAxis: { type: "value", name: "W", nameTextStyle: { color: muted }, axisLabel: { color: muted }, splitLine: { lineStyle: { color: token("grid") } } },
    tooltip: {
      ...tooltipBase(),
      trigger: "axis",
      formatter: (items) => {
        const p = data.curve[items[0].dataIndex];
        return `<b>${esc(duration(p.seconds))}: ${number(p.watts)} W</b><br>${esc(p.name || sportName(p.sport))}, ${esc(shortDate(p.date))}`;
      },
    },
    series: [
      {
        type: "line",
        data: data.curve.map((p) => p.watts),
        symbolSize: 6,
        lineStyle: { width: 2, color: series(1) },
        itemStyle: { color: series(1) },
        areaStyle: { color: alpha(series(1), 0.1) },
      },
    ],
  });
}
