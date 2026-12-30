// Health → Recovery & sleep (#462, #247): am I recovering? One glance at the top (the day's
// advice, four chips: HRV against your normal band, resting heart rate, last night's sleep,
// readiness), one chart with a switch (HRV against your own normal band, each night in the
// colour of where it falls #218; resting heart rate; sleep per night; readiness and Body
// Battery) and closed rows for the detail: sleep stages and regularity, during sleep, the
// recovery markers your AI coach reads, and the nights the sleep check marked. The former
// Sleep page is this page with the Sleep chart (#/sleep redirects). The morning check-ins
// are in the Diary. Missing data is never drawn as zero. Over more than a year the server gives
// averages per week (`by` is "week"): then no day or night is judged against a limit or band.
import { get } from "../api.js";
import { mountDayDetails, settleDayDetails } from "./day.js";
import { summarySpan } from "../accordion.js";
import { alpha, crossedLimit, limitKeyHtml, limitLines, limitWords, markLimits, mount, rangeColour, token, tooltipBase } from "../charts.js";
import { chipsHtml, toggleChip } from "../chips.js";
import { failedAdvice, verdictHtml } from "../daily_advice.js";
import { clockOfText, esc, hoursMinutes, isNum, number, shortDate } from "../format.js";
import { N, t } from "../i18n.js";
import { isoToday, pagePeriod, periodHash } from "../period_picker.js";
import { readinessParts } from "../readiness_parts.js";
import { checksHtml, column as sleepColumn, duringSleep, hypnogramsHtml, otherHtml, perNightHtml, regularityText, stagesChart, STAGES, timesChart, weeksHtml, weekSymbols, weekText, weekTimesChart } from "../sleep_detail.js";

const DEFAULT = { period: "last_1m" };
const MAX_DAYS = 15000; // the most the server gives (MAX_SLEEP_NIGHTS): more than "All time"
const CHARTS = ["hrv", "rhr", "sleep", "ready"];
const CHART_NAMES = { hrv: N("HRV"), rhr: N("Resting heart rate"), sleep: N("Sleep"), ready: N("Readiness") };
const NO_DATA = { hrv: N("No HRV in this period."), rhr: N("No resting heart rate in this period."), sleep: N("No sleep recorded in this period."), ready: N("No readiness in this period.") };

function column(data, metric) {
  const i = data.columns.indexOf(metric);
  return i < 0 ? data.rows.map(() => null) : data.rows.map((row) => row[i]);
}

function last(values) {
  for (let i = values.length - 1; i >= 0; i -= 1) if (isNum(values[i])) return { value: values[i], index: i };
  return null;
}

// The four chips: a word and a number each; "—" when there is none, never zero.
function chipsRowHtml(s, nights) {
  const chip = (label, word, main) =>
    `<li class="health-chip"><span class="sub">${esc(label)}</span><b>${esc(main)}</b>${word ? `<span class="sub">${esc(word)}</span>` : ""}</li>`;
  const hrv = last(column(s, "hrv.night_avg"));
  const place = hrv ? bandPlace(hrv.value, column(s, "hrv.baseline_low")[hrv.index], column(s, "hrv.baseline_high")[hrv.index]) : null;
  const rhr = last(column(s, "hr.resting"));
  const ready = last(column(s, "recovery.readiness"));
  const night = [...nights].reverse().find((n) => isNum(n.duration_s));
  return `<ul class="health-chips" aria-label="${esc(t("Latest values"))}">
    ${chip(t("HRV"), place ? t(CHIP_WORDS[place]) : "", hrv ? `${number(hrv.value)} ms` : "—")}
    ${chip(t("Resting heart rate"), "", rhr ? `${number(rhr.value)} bpm` : "—")}
    ${chip(t("Sleep"), "", night ? hoursMinutes(night.duration_s) : "—")}
    ${chip(t("Readiness"), "", ready ? number(ready.value) : "—")}</ul>`;
}

// `ranges` (#218): the limits per metric from the server; a day past one gets the range's
// colour and a triangle, the limit is a dashed line, and the tooltip names it. `weekly`: the
// rows are averages per week; the band is that week's average, and nothing is judged.
function lineChart(el, data, lines, { band = null, ranges: dayRanges = {}, weekly = false } = {}) {
  const ranges = weekly ? {} : dayRanges;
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
    ...(weekly ? weekSymbols(column(data, metric)) : {}),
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
    const places = values.map((v, i) => (weekly ? null : bandPlace(v, low[i], high[i])));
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
  if (weekly) {
    tooltip = {
      ...tooltip,
      formatter: (items) => {
        const i = items[0].dataIndex;
        const n = Math.max(...lines.map(([metric]) => data.n[i][metric] || 0));
        const rows = lines.map(([, label, , unit = ""], k) => {
          const v = lineValues[k][i];
          return isNum(v) ? `${esc(t(label))} ${esc(`${number(v)}${unit ? ` ${unit}` : ""}`)}` : null;
        });
        const low = band && column(data, band[0])[i];
        const high = band && column(data, band[1])[i];
        if (isNum(low) && isNum(high)) rows.push(`${esc(t("Normal band"))} ${esc(number(low))}–${esc(number(high))} ${esc(band[2])}`);
        return [`<b>${esc(weekText(days[i], n, { days: !band }))}</b>`, ...rows.filter(Boolean)].join("<br>");
      },
    };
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
const CHIP_WORDS = { below: N("below band"), within: N("in band"), above: N("above band") };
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


// The recovery markers your AI coach reads (moved here from Zones & thresholds).
function markerItems(markers) {
  const m = markers || {};
  const items = [];
  if (m.resting_hr) items.push(t("Resting heart rate: {value} bpm on average over 60 days", { value: number(m.resting_hr.value) }));
  if (m.hrv_low && m.hrv_high) items.push(t("HRV: your normal range is {low}–{high} ms", { low: number(m.hrv_low.value), high: number(m.hrv_high.value) }));
  if (m.hrv_week) items.push(t("HRV this week: {value} ms", { value: number(m.hrv_week.value) }));
  return items;
}

function row(key, title, summary, body) {
  return `<details class="collapsible gear-row" name="health-detail" data-health-row="${key}"><summary><span class="gear-what"><span class="gear-name">${esc(title)}</span>${summarySpan(summary)}</span></summary><div class="gear-panel">${body}</div></details>`;
}

// What the chart area holds for one choice: its html, and how it is drawn into `host`.
function chartPart(kind, { s, ranges, sleep, hasStages, hasScore, weekly }) {
  const hrvLine = [["hrv.night_avg", N("HRV"), "s1", "ms"]];
  const hrvBand = ["hrv.baseline_low", "hrv.baseline_high", "ms"];
  if (kind === "hrv" && weekly) {
    return {
      html: `<div class="chart rec-hrv" role="img" aria-label="${esc(t("Average HRV per week with your normal band"))}"></div>
        <div class="legend key"><span><i style="background:var(--s1);opacity:.35"></i>${esc(t("Normal band"))}</span></div>`,
      draw: (el) => lineChart(el.querySelector(".rec-hrv"), s, hrvLine, { band: hrvBand, weekly }),
    };
  }
  if (kind === "hrv") {
    return {
      html: `<div class="chart rec-hrv" role="img" aria-label="${esc(t("HRV per night with your normal band"))}"></div>${bandKeyHtml()}
        <p class="sub">${esc(t("A night outside the band is not a signal on its own; several nights in a row are."))}</p>`,
      draw: (el) => lineChart(el.querySelector(".rec-hrv"), s, hrvLine, { band: hrvBand }),
    };
  }
  if (kind === "rhr") {
    return {
      html: `<div class="chart rec-rhr" role="img" aria-label="${esc(weekly ? t("Average resting heart rate per week") : t("Resting heart rate per day"))}"></div>${weekly ? "" : limitKeyHtml(ranges["hr.resting"], (v) => `${number(v)} bpm`)}`,
      draw: (el) => lineChart(el.querySelector(".rec-rhr"), s, [["hr.resting", N("Resting heart rate"), "s2", "bpm"]], { ranges, weekly }),
    };
  }
  if (kind === "ready") {
    return {
      html: `<div class="chart rec-ready" role="img" aria-label="${esc(weekly ? t("Average readiness and highest Body Battery per week") : t("Readiness and highest Body Battery per day"))}"></div>${!weekly && column(s, "recovery.readiness").some(isNum) ? limitKeyHtml(ranges["recovery.readiness"], number) : ""}`,
      draw: (el) => lineChart(el.querySelector(".rec-ready"), s, [["recovery.readiness", N("Readiness"), "s3"], ["recovery.body_battery.max", N("Body Battery (highest)"), "s4"]], { ranges, weekly }),
    };
  }
  const range = sleep.data.ranges?.["sleep.duration"];
  return {
    html: `${perNightHtml(hasStages, hasScore, sleep.data.by === "week")}${hasStages && sleep.data.series.granularity === "day" ? limitKeyHtml(range, hoursMinutes) : ""}`,
    draw: (el) => {
      const chart = el.querySelector(".sleep-stages");
      if (chart) stagesChart(chart, sleep.data.series, hasStages, range, { weekly: sleep.data.by === "week" });
    },
  };
}

export async function render(view, { query, meta, stale }) {
  const today = meta?.data?.today || isoToday();
  const period = pagePeriod({ screen: "recovery", route: "#/recovery", query, today, defaultValue: DEFAULT, maxDays: MAX_DAYS });
  // The recovery series is the page; sleep and the day's advice add to it (a share link
  // that lacks them, or a failed call, only leaves that part out).
  const [reply, sleepReply, adviceReply] = await Promise.all([
    get("recovery", { ...period.api(), weeks: 1 }),
    get("sleep", { ...period.api(), weeks: 1 }).catch(() => null),
    get("advice").catch(() => null),
  ]);
  if (stale()) return;
  document.title = `${t("Recovery & sleep")} · ${t("Health")} · VibeSynergy`;
  const { data, meta: replyMeta } = reply;
  const s = data.series;
  const weekly = data.by === "week";
  const ranges = data.ranges || {};
  const sleep = sleepReply ? { data: sleepReply.data, tz: sleepReply.meta.timezone } : null;
  // Over about a year the server gives weekly averages; `nights` then holds only the latest
  // night and the ones the sleep check marked.
  const nights = sleep?.data.nights || [];
  const weeks = sleep?.data.by === "week" ? sleep.data.weeks : null;
  const hasStages = !!sleep && STAGES.some(([, metric]) => sleepColumn(sleep.data.series, metric).some(isNum));
  const hasScore = !!sleep && sleepColumn(sleep.data.series, "sleep.score").some(isNum);
  const has = {
    hrv: column(s, "hrv.night_avg").some(isNum),
    rhr: column(s, "hr.resting").some(isNum),
    sleep: hasStages || hasScore,
    ready: column(s, "recovery.readiness").some(isNum) || column(s, "recovery.body_battery.max").some(isNum),
  };
  // Opens on HRV against the band, or on Sleep when the last night was marked bad (or when
  // the address asks for a chart); a chart without data is never the first.
  const lastCheck = nights.length ? nights[nights.length - 1].check : null;
  const wanted = query?.get?.("chart");
  const first = [wanted, lastCheck && ["bad", "incomplete"].includes(lastCheck.state) ? "sleep" : null, ...CHARTS].find((k) => CHARTS.includes(k) && has[k]) || "hrv";
  let current = first;

  const markers = markerItems(data.markers);
  const during = sleep ? duringSleep(sleep.data.series, sleep.data.during) : [];
  const marked = nights.filter((n) => n.check);
  const rows = [];
  const parts = readinessParts(data.readiness_parts);
  if (parts) rows.push(row("readiness", t("This morning's readiness"), parts.summary, parts.html));
  if (sleep && nights.length) {
    const r = sleep.data.regularity;
    const avg = sleep.data.summary?.["sleep.duration"];
    const summary = [avg && t("Asleep {time} on average", { time: hoursMinutes(avg.mean) }), r && t("bedtime around {time}", { time: clockOfText(r.bedtime.mean) })].filter(Boolean).join(", ");
    rows.push(row("sleep", t("Sleep stages and regularity"), summary || t("Bedtimes and wake times"), `
      <h3>${t("When you sleep")}</h3>
      <div class="chart sleep-times" role="img" aria-label="${esc(weeks ? t("Average bedtime to wake time per week") : t("Bedtime to wake time per night"))}"></div>${regularityText(r)}
      ${weeks ? weeksHtml(weeks, sleep.data.series) : ""}
      ${nights.some((n) => n.stages?.length) ? `<h3>${t("Hypnograms")}</h3>${hypnogramsHtml(nights, sleep.tz)}` : ""}`));
  }
  if (during.length) rows.push(row("during", t("During sleep"), during.slice(0, 2).map((d) => `${t(d.label)} ${number(d.mean)} ${d.unit}`).join(" · "), otherHtml(during)));
  if (markers.length) rows.push(row("markers", t("Recovery markers"), markers[Math.min(1, markers.length - 1)], `<ul>${markers.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    <p class="sub">${esc(t("Measured by Garmin. Your AI coach uses them to judge recovery."))}</p>`));
  if (marked.length) rows.push(row("checks", t("Nights the sleep check marked"), t("{n} nights", { n: number(marked.length) }), checksHtml(nights)));

  // Today's key numbers, the timeline and the other measurements (they were the start page's
  // "The day in numbers", #463): a closed row, loaded when it first opens.
  const share = meta?.data?.share ? new Set(meta.data.share.pages) : null;
  if (!share || share.has("today") || share.has("day")) {
    rows.push(row("day", t("The day in numbers"), t("Steps, stress, Body Battery and the timeline"), `
      <div data-day-numbers></div>
      <div data-timeline-wrap><h3>${t("Timeline")}</h3><div data-timeline></div></div>
      <details class="collapsible" data-day-other-wrap><summary data-other-summary>${t("Other measurements")}</summary><div data-day-other></div></details>`));
  }

  const switchHtml = chipsHtml("health-chart", [first], {
    legend: t("Chart shown"),
    hideLegend: true,
    none: null,
    single: true,
    values: CHARTS.map((k) => [k, t(CHART_NAMES[k]), t(CHART_NAMES[k])]),
  }).replace(/<button type="button" class="day-chip" data-chip-value="(\w+)"/g, (m, k) => (has[k] ? m : `${m} aria-disabled="true" data-why="${esc(t(NO_DATA[k]))}"`));
  const advice = failedAdvice(adviceReply?.data) ? "" : verdictHtml(adviceReply.data.view);

  view.innerHTML = `
    <div class="page-head"><h1>${t("Recovery & sleep")}</h1>
      <div class="sub">${esc(shortDate(replyMeta.period.start))} – ${esc(shortDate(replyMeta.period.end))}</div></div>
    <form class="filters">${period.html()}</form>
    ${weekly && (s.rows.length || nights.length) ? `<p class="sub" data-by-week>${esc(t("Averages per week; a shorter period shows each day."))}</p>` : ""}
    ${advice}
    ${chipsRowHtml(data.latest || s, nights)}
    <section class="card health-chart-card" aria-label="${esc(t("Chart shown"))}">
      ${switchHtml}
      <p class="sub" role="status" data-health-say></p>
      <div data-health-chart></div>
    </section>
    ${rows.length ? `<h2 class="visually-hidden">${t("Details")}</h2><div class="health-rows">${rows.join("")}</div>` : ""}
    <p class="sub">${esc(t("Your morning check-ins are in the diary:"))} <a href="#/diary">${esc(t("Today → Diary"))}</a></p>`;

  const host = view.querySelector("[data-health-chart]");
  const say = view.querySelector("[data-health-say]");
  const show = (kind) => {
    current = kind;
    const part = chartPart(kind, { s, ranges, sleep, hasStages, hasScore, weekly });
    // A fresh box each time: the old chart is left with its detached element.
    host.innerHTML = has[kind] ? part.html : `<p class="empty">${esc(t(NO_DATA[kind]))}</p>`;
    if (has[kind]) part.draw(host);
  };
  const params = () => {
    const p = new URLSearchParams(query || "");
    p.set("chart", current);
    return p;
  };
  period.bind(view, (next) => {
    location.hash = periodHash("#/recovery", params(), next, DEFAULT);
  });
  const chips = view.querySelector('[data-chips="health-chart"]');
  chips.addEventListener("click", (event) => {
    say.textContent = "";
    toggleChip(event, (text) => {
      say.textContent = text;
    });
  });
  chips.addEventListener("change", (event) => {
    const kind = event.target.dataset.chipValue;
    if (!CHARTS.includes(kind) || kind === current) return;
    show(kind);
    history.replaceState(null, "", `#/recovery?${params()}`);
  });
  show(first);
  // A chart in a closed row is drawn when the row first opens (it has no width before).
  for (const details of view.querySelectorAll("[data-health-row]")) {
    details.addEventListener("toggle", async () => {
      if (!details.open || details.dataset.drawn) return;
      details.dataset.drawn = "1";
      const el = details.querySelector(".sleep-times");
      if (el && weeks) weekTimesChart(el, weeks);
      else if (el) timesChart(el, nights, sleep.tz);
      if (details.dataset.healthRow === "day") await mountDay(details, { today, meta, stale });
    });
  }
}

// The day's numbers of today in their row: the key numbers with their last 14 days, the
// timeline and the other measurements, the same parts as another day's page.
async function mountDay(details, { today, meta, stale }) {
  const host = details.querySelector(".gear-panel");
  try {
    const [reply, timelineReply] = await Promise.all([get("today", { date: today }), get("day", { date: today })]);
    if (stale() || !host.isConnected) return;
    const hosts = {
      numbers: host.querySelector("[data-day-numbers]"),
      timeline: host.querySelector("[data-timeline]"),
      other: host.querySelector("[data-day-other]"),
    };
    const result = await mountDayDetails(hosts, { date: today, today, meta, stale, reply, timelinePromise: Promise.resolve(timelineReply) });
    if (!stale()) settleDayDetails(host, result);
  } catch (error) {
    if (!stale() && host.isConnected) host.innerHTML = `<p class="notice error" role="alert">${esc(t("This part could not load"))}: ${esc(error.message)}</p>`;
  }
}
