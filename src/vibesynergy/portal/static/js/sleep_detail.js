// The sleep parts of Health → Recovery & sleep (#462): nightly time asleep per stage with the
// sleep score, when you sleep (bedtime to wake time per night, and how regular that is), a
// hypnogram per night, the other nightly measurements and the sleep check. Nights come from
// the best sleep source.
import { alpha, crossedLimit, limitKeyHtml, limitLines, limitWords, mount, rangeColour, series, token, tooltipBase } from "./charts.js";
import { esc, hoursMinutes, isNum, number, shortDate, value } from "./format.js";
import { N, t } from "./i18n.js";

// Same colours as the Day page's sleep chart.
export const STAGES = [
  ["deep", "sleep.deep", N("Deep"), "s7"],
  ["light", "sleep.light", N("Light"), "s1"],
  ["rem", "sleep.rem", N("REM"), "s3"],
  ["awake", "sleep.awake", N("Awake"), "s2"],
];
const OTHER = [
  ["sleep.avg_hrv", N("HRV asleep"), "ms"],
  ["sleep.avg_hr", N("Heart rate asleep"), "bpm"],
  ["sleep.avg_respiration", N("Breathing rate asleep"), "brpm"],
];
// Clock window of the hypnograms and the bedtime chart: 18:00 to 14:00, as minutes from noon.
const FROM = 6 * 60;
const TO = 26 * 60;

// Local clock time as minutes from noon (so a night doesn't wrap around midnight).
export function fromNoon(iso, tz) {
  const parts = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date(iso));
  const hour = Number(parts.find((p) => p.type === "hour").value);
  const minute = Number(parts.find((p) => p.type === "minute").value);
  return (hour * 60 + minute - 12 * 60 + 24 * 60) % (24 * 60);
}

export function clockText(minutesFromNoon) {
  const total = Math.round(minutesFromNoon + 12 * 60) % (24 * 60);
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
}

// The sleep check (#100): nights whose measurement may be off, with the reason and what
// does not count. Your own choice ("it's right", "incomplete") is said; you make it on Today.
export function checksHtml(nights) {
  const marked = (nights || []).filter((n) => n.check);
  if (!marked.length) return "";
  const line = (n) => {
    const c = n.check;
    const date = shortDate(n.local_date);
    let words;
    if (c.override === "ok") words = t("You said this night was measured right.");
    else if (c.override === "incomplete") words = [t("You marked this night as incomplete."), c.effect].filter(Boolean).join(" ");
    else words = [c.headline && `${c.headline}${c.reasons?.length ? `: ${c.reasons.join("; ")}` : ""}.`, c.effect].filter(Boolean).join(" ");
    return `<li data-sleep-check-night="${esc(n.local_date)}"><b>${esc(date)}</b> ${esc(words)}</li>`;
  };
  return `<p class="sub">${t("Nights whose measurement may be off. A badly recorded or incomplete night doesn't count for the advice or your averages.")}</p>
    <ul class="sleep-checks">${marked.map(line).join("")}</ul>`;
}

export function minutesText(m) {
  return m >= 60 ? hoursMinutes(m * 60) : t("{m} min", { m });
}

export function regularityText(r) {
  if (!r) return "";
  return `<p class="sub">${esc(t("You sleep around {time}, give or take {sd} over {n} nights. Under about 30 minutes is regular.", { time: r.midpoint.mean, sd: minutesText(r.midpoint.sd_min), n: number(r.nights) }))}</p>`;
}

// Charts ------------------------------------------------------------------------------

// Stage bars with the score line under them; the score alone when no stages were recorded;
// a plain message when neither is there.
export function perNightHtml(hasStages, hasScore, weekly = false) {
  if (!hasStages && !hasScore) return `<p class="empty">${t("No sleep stages or sleep score recorded in this period.")}</p>`;
  const score = `<span><i style="background:var(--ink-2)"></i>${t("Sleep score")}</span>`;
  if (!hasStages) {
    return `<div class="legend">${score}</div>
      <div class="chart sleep-stages sleep-score-only" role="img" aria-label="${esc(weekly ? t("Average sleep score per week") : t("Sleep score per night"))}"></div>
      <p class="sub">${t("No sleep stages recorded in this period.")}</p>`;
  }
  const nightly = hasScore ? t("Time in each sleep stage per night, with the sleep score") : t("Time in each sleep stage per night");
  const perWeek = hasScore ? t("Average time in each sleep stage per week, with the sleep score") : t("Average time in each sleep stage per week");
  return `<div class="legend">${STAGES.map(([, , label, color]) => `<span><i style="background:var(--${color})"></i>${t(label)}</span>`).join("")}${hasScore ? score : ""}</div>
      <div class="chart sleep-stages" role="img" aria-label="${esc(weekly ? perWeek : nightly)}"></div>`;
}

export function column(seriesData, metric) {
  const i = seriesData.columns.indexOf(metric);
  return seriesData.rows.map((row) => (i < 0 ? null : row[i]));
}

// A night under the short-sleep limit (#218) gets a triangle over its bar in the range's
// colour, the limit is a dashed line, and the tooltip says so; per week no night is judged.
// `weekly`: the page shows weekly averages; the tooltip says over how many nights, and a week
// without nights stays a gap.
export function stagesChart(el, seriesData, hasStages = true, shortRange = null, { weekly = false } = {}) {
  const periods = seriesData.rows.map((row) => row[0]);
  const muted = token("muted");
  const perWeek = seriesData.granularity !== "day";
  const periodLabel = (i) => {
    const day = shortDate(periods[i]);
    if (!weekly) return perWeek ? t("Week of {date}", { date: day }) : day;
    const n = seriesData.n[i];
    return weekText(periods[i], Math.max(n["sleep.duration"] || 0, n["sleep.score"] || 0));
  };
  const scoreLine = weekly ? { connectNulls: false, ...weekSymbols(column(seriesData, "sleep.score")) } : { connectNulls: true, symbolSize: 5 };
  const noNights = (i) => weekly && !isNum(column(seriesData, "sleep.duration")[i]) && !isNum(column(seriesData, "sleep.score")[i]);
  if (!hasStages) {
    mount(el, {
      grid: { left: 44, right: 16, top: 16, bottom: 28 },
      xAxis: { type: "category", data: periods, axisLabel: { color: muted, formatter: (d) => shortDate(d) }, axisLine: { lineStyle: { color: token("axis") } }, axisTick: { show: false } },
      yAxis: { type: "value", scale: true, splitNumber: 3, axisLabel: { color: muted }, splitLine: { lineStyle: { color: token("grid") } } },
      tooltip: {
        ...tooltipBase(),
        trigger: "axis",
        formatter: (items) => {
          const i = items[0].dataIndex;
          if (noNights(i)) return `<b>${esc(periodLabel(i))}</b>`;
          const score = column(seriesData, "sleep.score")[i];
          const asleep = column(seriesData, "sleep.duration")[i];
          return `<b>${esc(periodLabel(i))}</b><br>${isNum(asleep) ? `${esc(t("Asleep"))} ${esc(hoursMinutes(asleep))} · ` : ""}${isNum(score) ? esc(t("score {n}", { n: number(score) })) : ""}`;
        },
      },
      series: [{
        name: t("Sleep score"),
        type: "line",
        data: column(seriesData, "sleep.score"),
        ...scoreLine,
        lineStyle: { width: 2, color: token("ink-2") },
        itemStyle: { color: token("ink-2") },
      }],
    });
    return;
  }
  const range = perWeek ? null : shortRange;
  const asleepAll = column(seriesData, "sleep.duration");
  mount(el, {
    grid: [
      { left: 44, right: 16, top: 16, height: "58%" },
      { left: 44, right: 16, top: "76%", bottom: 28 },
    ],
    xAxis: [0, 1].map((i) => ({
      type: "category",
      gridIndex: i,
      data: periods,
      axisLabel: { show: i === 1, color: muted, formatter: (d) => shortDate(d) },
      axisLine: { lineStyle: { color: token("axis") } },
      axisTick: { show: false },
    })),
    yAxis: [
      { type: "value", gridIndex: 0, axisLabel: { color: muted, formatter: (v) => `${v} h` }, splitLine: { lineStyle: { color: token("grid") } } },
      { type: "value", gridIndex: 1, scale: true, splitNumber: 2, axisLabel: { color: muted }, splitLine: { lineStyle: { color: token("grid") } } },
    ],
    axisPointer: { link: [{ xAxisIndex: "all" }] },
    tooltip: {
      ...tooltipBase(),
      trigger: "axis",
      axisPointer: { type: "shadow" },
      formatter: (items) => {
        const i = items[0].dataIndex;
        if (noNights(i)) return `<b>${esc(periodLabel(i))}</b>`;
        const lines = STAGES.map(([, metric, label]) => {
          const v = column(seriesData, metric)[i];
          return isNum(v) ? `${t(label)} ${esc(hoursMinutes(v))}` : null;
        }).filter(Boolean);
        const score = column(seriesData, "sleep.score")[i];
        const asleep = column(seriesData, "sleep.duration")[i];
        const words = range ? limitWords(crossedLimit(asleep, range)) : "";
        return `<b>${esc(periodLabel(i))}</b><br>${esc(t("Asleep"))} ${esc(hoursMinutes(asleep))}${isNum(score) ? ` · ${esc(t("score {n}", { n: number(score) }))}` : ""}${words ? `<br>${esc(words)}` : ""}<br>${lines.join(weekly ? "<br>" : " · ")}`;
      },
    },
    series: [
      ...STAGES.map(([, metric, label, color], index) => ({
        name: t(label),
        type: "bar",
        stack: "night",
        barMaxWidth: 22,
        data: column(seriesData, metric).map((v) => (isNum(v) ? Math.round((v / 3600) * 100) / 100 : null)),
        itemStyle: { color: token(color) },
        markLine: index === 0 && range ? limitLines(hourRange(range)) : undefined,
      })),
      ...(range ? [shortNights(seriesData, asleepAll, range)] : []),
      {
        name: t("Sleep score"),
        type: "line",
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: column(seriesData, "sleep.score"),
        ...scoreLine,
        lineStyle: { width: 2, color: token("ink-2") },
        itemStyle: { color: token("ink-2") },
      },
    ],
  });
}

// The range in hours, as the stage bars are drawn.
function hourRange(range) {
  return { ...range, limits: range.limits.map((limit) => ({ ...limit, at: limit.at / 3600 })) };
}

// A triangle just over each short night's bar (asleep and awake), in the colour of the
// limit it crossed.
function shortNights(seriesData, asleep, range) {
  const stages = STAGES.map(([, metric]) => column(seriesData, metric));
  const top = (i) => stages.reduce((sum, values) => sum + (isNum(values[i]) ? values[i] : 0), 0) / 3600;
  return {
    name: t("Short night"),
    type: "scatter",
    symbol: "triangle",
    symbolSize: 10,
    data: asleep.map((v, i) => {
      const hit = crossedLimit(v, range);
      return hit ? { value: Math.round((Math.max(top(i), v / 3600) + 0.4) * 100) / 100, itemStyle: { color: rangeColour(hit.tone) } } : null;
    }),
    tooltip: { show: false },
    z: 3,
  };
}

// The weeks of a long period, newest first, as a table: what the charts show, in text.
export function weeksHtml(weeks, seriesData) {
  const at = new Map(seriesData.rows.map((row, i) => [row[0], i]));
  const asleep = column(seriesData, "sleep.duration");
  const score = column(seriesData, "sleep.score");
  const cells = (w) => {
    const i = at.get(w.week);
    return [
      number(w.nights),
      isNum(asleep[i]) ? hoursMinutes(asleep[i]) : "—",
      isNum(score[i]) ? number(score[i]) : "—",
      isNum(w.bed_min) ? clockText(w.bed_min) : "—",
      isNum(w.wake_min) ? clockText(w.wake_min) : "—",
    ];
  };
  const heads = [t("Week"), t("Nights"), t("Asleep"), t("Sleep score"), t("Bedtime"), t("Wake time")];
  return `<details class="collapsible" data-sleep-weeks><summary>${esc(t("Every week in a table"))}</summary>
    <div class="table-wrap"><table><thead><tr>${heads.map((h) => `<th scope="col">${esc(h)}</th>`).join("")}</tr></thead><tbody>${[...weeks]
      .reverse()
      .map((w) => `<tr><th scope="row">${esc(t("Week of {date}", { date: "\u0000" })).replace("\u0000", `<span class="date">${esc(shortDate(w.week))}</span>`)}</th>${cells(w).map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`)
      .join("")}</tbody></table></div></details>`;
}

// The dots of a line per week: over many weeks only a week that stands alone keeps its dot
// (without neighbours it has no line).
export function weekSymbols(values) {
  const alone = (i) => !isNum(values[i - 1]) && !isNum(values[i + 1]);
  return { showAllSymbol: true, symbolSize: (_, { dataIndex }) => (values.length <= 80 || alone(dataIndex) ? 4 : 0) };
}

// `days`: count days instead of nights.
export function weekText(monday, n, { days = false } = {}) {
  const many = days ? t("{n} days", { n: number(n) }) : t("{n} nights", { n: number(n) });
  const one = days ? t("1 day") : t("1 night");
  const none = days ? t("no days") : t("no nights");
  const count = n === 1 ? one : n ? many : none;
  return `${t("Week of {date}", { date: shortDate(monday) })} · ${count}`;
}

// One bar per night, from bedtime to wake time.
export function timesChart(el, nights, tz) {
  const rows = nights
    .filter((n) => n.start_utc && n.end_utc)
    .map((n) => {
      const bed = fromNoon(n.start_utc, tz);
      let wake = fromNoon(n.end_utc, tz);
      if (wake < bed) wake += 24 * 60;
      return [n.local_date, bed, wake];
    });
  drawTimes(el, rows, (r) => shortDate(r[0]));
}

// One bar per week, from the average bedtime to the average wake time.
export function weekTimesChart(el, weeks) {
  drawTimes(el, weeks.map((w) => [w.week, w.bed_min, w.wake_min, w.timed_nights]), (r) => weekText(r[0], r[3]));
}

function drawTimes(el, rows, label) {
  const muted = token("muted");
  const color = series(1);
  mount(el, {
    grid: { left: 52, right: 16, top: 12, bottom: 28 },
    xAxis: {
      type: "category",
      data: rows.map((r) => r[0]),
      axisLabel: { color: muted, formatter: (d) => shortDate(d) },
      axisLine: { lineStyle: { color: token("axis") } },
      axisTick: { show: false },
    },
    yAxis: {
      type: "value",
      inverse: true,
      min: (range) => Math.max(0, Math.floor((range.min - 30) / 60) * 60),
      max: (range) => Math.min(TO + 6 * 60, Math.ceil((range.max + 30) / 60) * 60),
      interval: 120,
      axisLabel: { color: muted, formatter: (v) => clockText(v) },
      splitLine: { lineStyle: { color: token("grid") } },
    },
    tooltip: {
      ...tooltipBase(),
      trigger: "axis",
      axisPointer: { type: "shadow" },
      formatter: (items) => {
        const r = rows[items[0].dataIndex];
        if (!isNum(r[1])) return `<b>${esc(label(r))}</b>`;
        return `<b>${esc(label(r))}</b><br>${esc(t("{from} to {until}", { from: clockText(r[1]), until: clockText(r[2]) }))}`;
      },
    },
    series: [
      // An invisible bar up to bedtime, then the night itself: a floating bar per night.
      { type: "bar", stack: "t", data: rows.map((r) => r[1]), itemStyle: { color: "transparent" }, barMaxWidth: 18, silent: true },
      { type: "bar", stack: "t", data: rows.map((r) => (isNum(r[1]) ? r[2] - r[1] : null)), itemStyle: { color: alpha(color, 0.75), borderRadius: 3 }, barMaxWidth: 18 },
    ],
  });
}

// Hypnograms: one row per night, stages placed on the same 18:00-14:00 clock window.
export function hypnogramsHtml(nights, tz, { legend = true } = {}) {
  const span = TO - FROM;
  const pos = (iso) => {
    let m = fromNoon(iso, tz);
    if (m < FROM) m += 24 * 60;
    return Math.max(0, Math.min(100, ((m - FROM) / span) * 100));
  };
  const color = Object.fromEntries(STAGES.map(([stage, , , c]) => [stage, c]));
  const ticks = [];
  for (let m = FROM; m <= TO; m += 120) ticks.push(`<span style="left:${((m - FROM) / span) * 100}%">${clockText(m)}</span>`);
  const rows = [...nights]
    .reverse()
    .filter((n) => n.stages?.length)
    .map((n) => {
      const segments = n.stages
        .map((s) => {
          const left = pos(s.start_utc);
          const width = Math.max(pos(s.end_utc) - left, 0.15);
          return `<i class="${esc(s.stage)}" style="left:${left}%;width:${width}%;background:var(--${color[s.stage] || "muted"})"></i>`;
        })
        .join("");
      return `<div class="hyp"><a href="#/dashboard/${esc(n.local_date)}">${esc(shortDate(n.local_date))}</a><div class="hyp-track">${segments}</div><span class="muted">${esc(hoursMinutes(n.duration_s))}</span></div>`;
    })
    .join("");
  return `${legend ? `<div class="legend">${STAGES.map(([, , label, c]) => `<span><i style="background:var(--${c})"></i>${t(label)}</span>`).join("")}</div>` : ""}
    <div class="hyps"><div class="hyp hyp-axis"><span></span><div class="hyp-ticks">${ticks.join("")}</div><span></span></div>${rows}</div>`;
}

// Nightly measurements: period averages from the series, as rows (empty text when none).
// `stats`: the averages over the nights themselves, when the series is per week.
export function duringSleep(seriesData, stats = null) {
  return OTHER.map(([metric, label, unit]) => {
    if (stats) {
      const s = stats[metric];
      return s?.n ? { label, unit, mean: s.mean, min: s.min, max: s.max } : null;
    }
    const values = column(seriesData, metric).filter(isNum);
    if (!values.length) return null;
    const mean = values.reduce((a, b) => a + b, 0) / values.length;
    return { label, unit, mean, min: Math.min(...values), max: Math.max(...values) };
  }).filter(Boolean);
}

export function otherHtml(rows) {
  if (!rows.length) return "";
  return `<div class="table-wrap"><table><thead><tr><th>${t("Measurement")}</th><th>${t("Average")}</th><th>${t("Range")}</th></tr></thead><tbody>${rows
    .map((r) => `<tr><th scope="row">${esc(t(r.label))}</th><td>${esc(value(r.mean, r.unit))}</td><td>${esc(value(r.min, r.unit))} – ${esc(value(r.max, r.unit))}</td></tr>`)
    .join("")}</tbody></table></div>
    <p class="sub">${t("Per night; open Metrics for their trends.")}</p>`;
}
