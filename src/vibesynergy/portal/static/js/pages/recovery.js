// Health → Recovery (#247): how rested you are. HRV against your own normal band (the band
// is the signal, one night is not; each night takes the colour of where it falls, #218),
// resting heart rate, Paraatheid and Body Battery per day, and the recovery markers your AI
// coach reads (moved here from Zones & thresholds). The morning check-ins are in the Diary.
// Missing data is never drawn as zero.
import { get } from "../api.js";
import { alpha, crossedLimit, limitKeyHtml, limitLines, limitWords, markLimits, mount, rangeColour, token, tooltipBase } from "../charts.js";
import { esc, isNum, number, shortDate } from "../format.js";
import { N, t } from "../i18n.js";
import {
  apiParams,
  bindPeriodPicker,
  isoToday,
  mergePeriodValue,
  periodPickerHtml,
  saveStored,
  writePeriodQuery,
} from "../period_picker.js";

const STORAGE = "vibesynergy.period.recovery";
const DEFAULT = { period: "last_1m" };
const EXTRA = [["last_12m", N("12 months")]];

function column(data, metric) {
  const i = data.columns.indexOf(metric);
  return i < 0 ? data.rows.map(() => null) : data.rows.map((row) => row[i]);
}

function last(values) {
  for (let i = values.length - 1; i >= 0; i -= 1) if (isNum(values[i])) return { value: values[i], index: i };
  return null;
}

function tilesHtml(data) {
  const tile = (label, main, context) =>
    `<div class="card tile"><div class="label">${esc(label)}</div><div class="value">${main}</div><div class="context">${esc(context)}</div></div>`;
  const tiles = [];
  const hrv = last(column(data, "hrv.night_avg"));
  if (hrv) {
    const low = column(data, "hrv.baseline_low")[hrv.index];
    const high = column(data, "hrv.baseline_high")[hrv.index];
    const where = !isNum(low) || !isNum(high)
      ? t("no normal band yet")
      : hrv.value < low ? t("below your normal band ({low}–{high})", { low: number(low), high: number(high) })
      : hrv.value > high ? t("above your normal band ({low}–{high})", { low: number(low), high: number(high) })
      : t("within your normal band ({low}–{high})", { low: number(low), high: number(high) });
    tiles.push(tile(t("HRV last night"), `${esc(number(hrv.value))} ms`, where));
  }
  const rhr = last(column(data, "hr.resting"));
  if (rhr) {
    const values = column(data, "hr.resting").filter(isNum);
    const mean = values.reduce((a, b) => a + b, 0) / values.length;
    tiles.push(tile(t("Resting heart rate"), `${esc(number(rhr.value))} bpm`, t("average in this period {n} bpm", { n: number(mean) })));
  }
  const ready = last(column(data, "recovery.readiness"));
  if (ready) tiles.push(tile(t("Readiness (Garmin)"), esc(number(ready.value)), shortDate(data.rows[ready.index][0])));
  return tiles.length ? `<section class="grid tiles">${tiles.join("")}</section>` : "";
}

// `ranges` (#218): the limits per metric from the server; a day past one gets the range's
// colour and a triangle, the limit is a dashed line, and the tooltip names it.
function lineChart(el, data, lines, { band = null, ranges = {} } = {}) {
  const days = data.rows.map((row) => row[0]);
  const muted = token("muted");
  const series = lines.map(([metric, label, colour]) => ({
    name: t(label),
    type: "line",
    data: markLimits(column(data, metric), ranges[metric]),
    connectNulls: false,
    symbolSize: 5,
    // Every day past a limit keeps its triangle, however many days are shown.
    showAllSymbol: ranges[metric] ? true : "auto",
    lineStyle: { width: 2, color: token(colour) },
    itemStyle: { color: token(colour) },
    markLine: limitLines(ranges[metric]),
  }));
  const lineValues = lines.map(([metric]) => column(data, metric));
  let tooltip = { ...tooltipBase(), trigger: "axis" };
  if (lines.some(([metric]) => ranges[metric])) {
    tooltip = {
      ...tooltip,
      formatter: (items) => {
        const i = items[0].dataIndex;
        const rows = lines.map(([metric, , , unit = ""], n) => {
          const v = lineValues[n][i];
          if (!isNum(v)) return null;
          const words = limitWords(crossedLimit(v, ranges[metric]));
          return `${esc(series[n].name)} ${esc(`${number(v)}${unit ? ` ${unit}` : ""}`)}${words ? ` · ${esc(words)}` : ""}`;
        });
        return [`<b>${esc(shortDate(days[i]))}</b>`, ...rows.filter(Boolean)].join("<br>");
      },
    };
  }
  if (band) {
    const low = column(data, band[0]);
    const high = column(data, band[1]);
    // Each night of the first line takes the colour of where it falls against the band;
    // a night below it also gets a marker (never colour alone). The line keeps its colour.
    const values = series[0].data;
    const places = values.map((v, i) => bandPlace(v, low[i], high[i]));
    series[0].data = values.map((v, i) => {
      const place = places[i];
      if (!place) return v;
      const point = { value: v, itemStyle: { color: rangeColour(BAND_TONES[place]) } };
      return place === "below" ? { ...point, symbol: "triangle", symbolSize: 9 } : point;
    });
    const unit = band[2] || "";
    tooltip = {
      ...tooltip,
      formatter: (items) => {
        const i = items[0].dataIndex;
        const v = values[i];
        const place = places[i];
        return `<b>${esc(shortDate(days[i]))}</b><br>${esc(series[2].name)} ${isNum(v) ? esc(`${number(v)}${unit ? ` ${unit}` : ""}`) : "—"}${place ? `<br>${esc(t(BAND_WORDS[place]))}` : ""}${isNum(low[i]) && isNum(high[i]) ? ` (${esc(number(low[i]))}–${esc(number(high[i]))})` : ""}`;
      },
    };
    // The normal band as a shaded area: an invisible base plus the band's height.
    series.unshift(
      { name: "low", type: "line", data: low, stack: "band", lineStyle: { opacity: 0 }, symbol: "none", tooltip: { show: false } },
      {
        name: t("Normal band"),
        type: "line",
        data: high.map((h, i) => (isNum(h) && isNum(low[i]) ? h - low[i] : null)),
        stack: "band",
        lineStyle: { opacity: 0 },
        symbol: "none",
        areaStyle: { color: alpha(token("s1"), 0.18) },
        tooltip: { show: false },
      },
    );
  }
  mount(el, {
    grid: { left: 44, right: 16, top: 16, bottom: 28 },
    xAxis: { type: "category", data: days, axisLabel: { color: muted, formatter: (d) => shortDate(d) }, axisLine: { lineStyle: { color: token("axis") } }, axisTick: { show: false } },
    yAxis: { type: "value", scale: true, splitNumber: 3, axisLabel: { color: muted }, splitLine: { lineStyle: { color: token("grid") } } },
    tooltip,
    series,
  });
}

// Where a night's HRV falls against your normal band: its range role (#218). The band is
// your own baseline; no band, no range.
const BAND_TONES = { below: "warning", within: "good", above: "info" };
const BAND_WORDS = { below: N("below your normal band"), within: N("within your normal band"), above: N("above your normal band") };
const TONE_VAR = { good: "--msg-success", warning: "--msg-warning", info: "--msg-info" };

export function bandPlace(value, low, high) {
  if (!isNum(value) || !isNum(low) || !isNum(high)) return null;
  return value < low ? "below" : value > high ? "above" : "within";
}

function bandKeyHtml() {
  return `<div class="legend key rec-band-key"><span class="sub">${esc(t("Each night against your normal band"))}:</span>${Object.entries(BAND_TONES)
    .map(([place, tone]) => `<span><i style="background:var(${TONE_VAR[tone]})"></i>${esc(t(BAND_WORDS[place]))}${place === "below" ? " ▲" : ""}</span>`)
    .join("")}</div>`;
}

function markersHtml(markers) {
  const m = markers || {};
  const items = [];
  if (m.resting_hr) items.push(t("Resting heart rate: {value} bpm on average over 60 days", { value: number(m.resting_hr.value) }));
  if (m.hrv_low && m.hrv_high) items.push(t("HRV: your normal range is {low}–{high} ms", { low: number(m.hrv_low.value), high: number(m.hrv_high.value) }));
  if (m.hrv_week) items.push(t("HRV this week: {value} ms", { value: number(m.hrv_week.value) }));
  if (!items.length) return "";
  return `<section class="card" aria-labelledby="rec-markers"><h2 id="rec-markers">${esc(t("Recovery markers"))}</h2>
    <ul>${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    <p class="sub">${esc(t("Measured by Garmin. Your AI coach uses them to judge recovery."))}</p></section>`;
}

export async function render(view, { query, meta, stale }) {
  const today = meta?.data?.today || isoToday();
  const value = mergePeriodValue(query, STORAGE, DEFAULT, { today });
  const reply = await get("recovery", apiParams(value, today));
  if (stale()) return;
  document.title = `${t("Recovery")} · ${t("Health")} · VibeSynergy`;
  const { data, meta: replyMeta } = reply;
  const s = data.series;
  const has = (metric) => column(s, metric).some(isNum);
  const ranges = data.ranges || {};
  view.innerHTML = `
    <div class="page-head"><h1>${t("Recovery")}</h1>
      <div class="sub">${esc(shortDate(replyMeta.period.start))} – ${esc(shortDate(replyMeta.period.end))}</div></div>
    <form class="filters">${periodPickerHtml({ id: "period", value, extra: EXTRA, today })}</form>
    ${tilesHtml(s)}
    <section class="card"><h2>${t("HRV and your normal band")}</h2>
      ${has("hrv.night_avg") ? `<div class="chart rec-hrv" role="img" aria-label="${esc(t("HRV per night with your normal band"))}"></div>
      ${bandKeyHtml()}
      <p class="sub">${esc(t("A night outside the band is not a signal on its own; several nights in a row are."))}</p>` : `<p class="empty">${esc(t("No HRV in this period."))}</p>`}</section>
    <section class="card"><h2>${t("Resting heart rate")}</h2>
      ${has("hr.resting") ? `<div class="chart rec-rhr" role="img" aria-label="${esc(t("Resting heart rate per day"))}"></div>${limitKeyHtml(ranges["hr.resting"], (v) => `${number(v)} bpm`)}` : `<p class="empty">${esc(t("No resting heart rate in this period."))}</p>`}</section>
    <section class="card"><h2>${t("Readiness and Body Battery")}</h2>
      ${has("recovery.readiness") || has("recovery.body_battery.max") ? `<div class="chart rec-ready" role="img" aria-label="${esc(t("Readiness and highest Body Battery per day"))}"></div>${has("recovery.readiness") ? limitKeyHtml(ranges["recovery.readiness"], number) : ""}` : `<p class="empty">${esc(t("No readiness in this period."))}</p>`}</section>
    ${markersHtml(data.markers)}
    <p class="sub">${esc(t("Your morning check-ins are in the diary:"))} <a href="#/diary">${esc(t("Health → Diary"))}</a></p>`;
  bindPeriodPicker(view, {
    id: "period",
    value,
    extra: EXTRA,
    today,
    onChange: (next) => {
      saveStored(STORAGE, next);
      const params = writePeriodQuery(new URLSearchParams(), next, { defaultValue: DEFAULT });
      const qs = params.toString();
      location.hash = `#/recovery${qs ? `?${qs}` : ""}`;
    },
  });
  const hrv = view.querySelector(".rec-hrv");
  if (hrv) lineChart(hrv, s, [["hrv.night_avg", N("HRV"), "s1"]], { band: ["hrv.baseline_low", "hrv.baseline_high", "ms"] });
  const rhr = view.querySelector(".rec-rhr");
  if (rhr) lineChart(rhr, s, [["hr.resting", N("Resting heart rate"), "s2", "bpm"]], { ranges });
  const ready = view.querySelector(".rec-ready");
  if (ready) lineChart(ready, s, [["recovery.readiness", N("Readiness"), "s3"], ["recovery.body_battery.max", N("Body Battery (highest)"), "s4"]], { ranges });
}
