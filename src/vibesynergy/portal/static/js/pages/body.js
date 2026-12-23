// Body (#462): every weigh-in with a smoothed trend, open; body composition over time and blood
// pressure readings are closed rows with a one-line latest value, and so are the girths and
// skinfolds typed in by hand (body_sizes.js, #955). Weight and composition come from the scale, blood pressure from the monitor; one
// source per measurement (the best one), so mirrored copies aren't counted twice.
import { summarySpan } from "../accordion.js";
import { get } from "../api.js";
import { alpha, crossedLimit, limitLines, limitWords, markLimits, mount, rangeColour, series, token, tooltipBase } from "../charts.js";
import { esc, isNum, number, shortDate, userDateTime, weight, weightUnit } from "../format.js";
import { mountSizes, sizesPanelHtml, sizesSummary } from "../body_sizes.js";
import { N, t } from "../i18n.js";
import { isoToday, pagePeriod } from "../period_picker.js";

const DEFAULT = { period: "last_12m" };
const TREND_DAYS = 7; // the weight trend: average of the weigh-ins in the last 7 days
const COMPOSITION = [
  ["body.fat_mass", N("Fat mass"), "s2"],
  ["body.muscle_mass", N("Muscle mass"), "s1"],
];
const DAY_MS = 86400000;

export async function render(view, { query, meta, stale }) {
  const today = meta?.data?.today || isoToday();
  const period = pagePeriod({ screen: "body", route: "#/body", query, today, defaultValue: DEFAULT });
  const reply = await get("body", period.api());
  if (stale()) return;
  document.title = `${t("Body")} · VibeSynergy`;
  const { data, meta: replyMeta } = reply;
  const tz = replyMeta.timezone;
  const readings = (metric) => data.measurements.filter((r) => r.metric === metric);
  const weights = readings("body.weight");
  const bp = pairs(readings("bp.systolic"), readings("bp.diastolic"), readings("bp.pulse"));
  // An empty frame is never shown for missing data.
  const hasComposition = [...COMPOSITION.map(([metric]) => metric), "body.fat_pct"].some((metric) => {
    const i = data.trend.columns.indexOf(metric);
    return i >= 0 && data.trend.rows.some((row) => isNum(row[i]));
  });

  view.innerHTML = `
    <div class="page-head"><h1>${t("Body")}</h1>
      <div class="sub">${esc(shortDate(replyMeta.period.start))} – ${esc(shortDate(replyMeta.period.end))}</div></div>
    <form class="filters">${period.html()}</form>
    <section class="card" aria-labelledby="body-weight-title">
      <h2 id="body-weight-title">${t("Weight")}</h2>
      ${weightLine(data, tz)}
      ${weights.length ? `<div class="legend"><span><i style="background:${alpha(series(1), 0.5)}"></i>${t("Weigh-in")}</span><span><i style="background:var(--s1)"></i>${esc(t("{n}-day trend", { n: TREND_DAYS }))}</span></div>
        <div class="chart body-weight" role="img" aria-label="${esc(t("Weigh-ins and weight trend"))}"></div>` : `<div class="empty">${t("No weigh-ins in this period.")}</div>`}
    </section>
    <h2 class="visually-hidden">${t("Details")}</h2>
    <div class="health-rows">
      ${row("comp", t("Body composition"), compositionSummary(data.latest), hasComposition ? `<div class="legend">${COMPOSITION.map(([, label, c]) => `<span><i style="background:var(--${c})"></i>${t(label)} (${weightUnit()})</span>`).join("")}<span><i style="background:var(--s3)"></i>${t("Body fat")} (%)</span></div>
        <div class="chart body-comp" role="img" aria-label="${esc(t("Fat mass, muscle mass and body fat percentage over time"))}"></div>` : `<div class="empty">${t("No body composition measured in this period. A scale that measures body fat fills this in.")}</div>`)}
      ${row("bp", t("Blood pressure"), bpSummary(bp, tz), bp.length ? `<div class="legend"><span><i style="background:var(--s8)"></i>${t("Systolic")}</span><span><i style="background:var(--s1)"></i>${t("Diastolic")}</span></div>
        <div class="chart body-bp" role="img" aria-label="${esc(t("Blood pressure readings"))}"></div>${bpKeyHtml(data.ranges)}${bpTable(bp, tz)}` : `<div class="empty">${t("No blood pressure readings in this period.")}</div>`)}
      ${data.sizes ? row("sizes", t("Girths and skinfolds"), sizesSummary(data.sizes), sizesPanelHtml()) : ""}
    </div>`;

  period.bind(view);
  if (weights.length) weightChart(view.querySelector(".body-weight"), weights, tz);
  // A chart in a closed row is drawn when the row first opens (it has no width before).
  const draws = {
    comp: () => hasComposition && compositionChart(view.querySelector(".body-comp"), data.trend),
    bp: () => bp.length && bpChart(view.querySelector(".body-bp"), bp, tz, data.ranges || {}),
  };
  for (const details of view.querySelectorAll("[data-body-row]")) {
    details.addEventListener("toggle", () => {
      if (!details.open || details.dataset.drawn) return;
      details.dataset.drawn = "1";
      draws[details.dataset.bodyRow]?.();
    });
  }
  const sizesRow = view.querySelector('[data-body-row="sizes"]');
  if (sizesRow) await mountSizes(sizesRow, { view, sizes: data.sizes, today, stale });
}

// A closed row of the page's accordion (#334) with a one-line summary.
function row(key, title, summary, body) {
  return `<details class="collapsible gear-row" name="body-detail" data-body-row="${key}"><summary><span class="gear-what"><span class="gear-name">${esc(title)}</span>${summarySpan(summary)}</span></summary><div class="gear-panel">${body}</div></details>`;
}

function select(name, options, current) {
  return `<select class="btn" name="${name}">${options
    .map(([v, label]) => `<option value="${esc(v)}"${v === current ? " selected" : ""}>${esc(t(label))}</option>`)
    .join("")}</select>`;
}

// Systolic, diastolic and pulse taken together share a timestamp.
function pairs(sys, dia, pulse) {
  const byTime = (rows) => Object.fromEntries(rows.map((r) => [r.measured_at, r.value]));
  const d = byTime(dia);
  const p = byTime(pulse);
  return sys.map((r) => ({ at: r.measured_at, sys: r.value, dia: d[r.measured_at], pulse: p[r.measured_at] }));
}

// The latest values --------------------------------------------------------------------

// Latest weight with its change over the period, one line.
function weightLine(data, tz) {
  const w = data.latest["body.weight"];
  if (!w) return "";
  const s = data.stats["body.weight"];
  const change = s && isNum(s.change) ? t("{change} over the period", { change: `${s.change > 0 ? "+" : ""}${weight(s.change)}` }) : userDateTime(w.measured_at, tz);
  return `<p class="body-latest"><b>${esc(weight(w.value))}</b> <span class="sub">${esc(change)}</span></p>`;
}

function compositionSummary(latest) {
  const parts = [["body.fat_pct", "Body fat", "%"], ["body.muscle_mass", "Muscle mass", "kg"]]
    .filter(([metric]) => latest[metric])
    .map(([metric, label, unit]) => `${t(label)} ${unit === "kg" ? weight(latest[metric].value) : `${number(latest[metric].value, 1)}${unit}`}`);
  return parts.join(" · ") || t("Not measured in this period");
}

function bpSummary(bp, tz) {
  if (!bp.length) return t("No readings in this period");
  const last = bp[bp.length - 1];
  return `${number(last.sys)}/${number(last.dia)} mmHg · ${t("latest, {when}", { when: userDateTime(last.at, tz) })}`;
}

// Charts ------------------------------------------------------------------------------

function axisStyle() {
  const muted = token("muted");
  return {
    x: { type: "time", axisLabel: { color: muted, hideOverlap: true }, axisLine: { lineStyle: { color: token("axis") } }, splitLine: { show: false } },
    y: (extra = {}) => ({ type: "value", scale: true, axisLabel: { color: muted }, splitLine: { lineStyle: { color: token("grid") } }, ...extra }),
  };
}

// Trend: the mean of the weigh-ins in the TREND_DAYS days up to each weigh-in.
function trend(points) {
  return points.map(([t], i) => {
    const window = [];
    for (let j = i; j >= 0 && t - points[j][0] < TREND_DAYS * DAY_MS; j--) window.push(points[j][1]);
    return [t, Math.round((window.reduce((a, b) => a + b, 0) / window.length) * 10) / 10];
  });
}

function weightChart(el, weights, tz) {
  const points = weights.map((r) => [Date.parse(r.measured_at), r.value]);
  const { x, y } = axisStyle();
  const color = series(1);
  mount(el, {
    grid: { left: 44, right: 16, top: 12, bottom: 28 },
    xAxis: x,
    yAxis: y({ axisLabel: { color: token("muted"), formatter: (v) => weight(v, Number.isInteger(v) ? 0 : 1) } }),
    tooltip: {
      ...tooltipBase(),
      trigger: "axis",
      formatter: (items) => {
        const at = items[0].value[0];
        const lines = items.map((i) => `${i.seriesName} ${weight(i.value[1])}`);
        return `<b>${esc(userDateTime(new Date(at).toISOString(), tz))}</b><br>${lines.join("<br>")}`;
      },
    },
    series: [
      { name: t("Weigh-in"), type: "scatter", data: points, symbolSize: 5, itemStyle: { color: alpha(color, 0.45) } },
      { name: t("Trend"), type: "line", data: trend(points), showSymbol: false, lineStyle: { width: 2, color }, itemStyle: { color } },
    ],
  });
}

function compositionChart(el, trendData) {
  const col = (metric) => {
    const i = trendData.columns.indexOf(metric);
    return trendData.rows.map((row) => [row[0], i < 0 ? null : row[i]]);
  };
  const { x, y } = axisStyle();
  const line = (name, data, color, axisIndex) => ({
    name,
    type: "line",
    data,
    xAxisIndex: axisIndex,
    yAxisIndex: axisIndex,
    connectNulls: true,
    showSymbol: false,
    lineStyle: { width: 2, color: token(color) },
    itemStyle: { color: token(color) },
  });
  // One panel each, so a kilo of fat isn't flattened next to 75 kg of muscle.
  const panels = [...COMPOSITION.map(([, , , unit]) => unit || "kg"), "%"];
  const height = 100 / panels.length;
  mount(el, {
    grid: panels.map((_, i) => ({ left: 44, right: 16, top: `${i * height + 3}%`, height: `${height - 11}%` })),
    xAxis: panels.map((_, i) => ({ ...x, gridIndex: i, axisLabel: { ...x.axisLabel, show: i === panels.length - 1 } })),
    yAxis: panels.map((unit, i) =>
      y({ gridIndex: i, splitNumber: 2, axisLabel: { color: token("muted"), formatter: (v) => (unit === "%" ? `${v}%` : weight(v, Number.isInteger(v) ? 0 : 1)) } }),
    ),
    axisPointer: { link: [{ xAxisIndex: "all" }] },
    tooltip: {
      ...tooltipBase(),
      trigger: "axis",
      formatter: (items) =>
        `<b>${esc(shortDate(items[0].value[0]))}</b><br>` +
        items.filter((i) => isNum(i.value[1])).map((i) => `${i.marker}${esc(i.seriesName)} ${i.seriesName === t("Body fat") ? `${number(i.value[1], 1)}%` : weight(i.value[1])}`).join("<br>"),
    },
    series: [
      ...COMPOSITION.map(([metric, label, color], i) => line(t(label), col(metric), color, i)),
      line(t("Body fat"), col("body.fat_pct"), "s3", COMPOSITION.length),
    ],
  });
}

// Each reading past a hypertension stage (#218; the stages come from the server, the same
// table as the readings' category) takes the stage's colour and a triangle, the stages are
// dashed lines, and the tooltip names the stage.
function bpChart(el, bp, tz, ranges) {
  const { x, y } = axisStyle();
  const point = (key) => bp.map((r) => [Date.parse(r.at), r[key]]);
  const dots = (name, key, color, range) => ({
    name,
    type: "line",
    data: markLimits(point(key), range, (d) => d[1]),
    symbolSize: 5,
    showAllSymbol: true,
    lineStyle: { width: 1, color: alpha(token(color), 0.5) },
    itemStyle: { color: token(color) },
    markLine: limitLines(range),
  });
  mount(el, {
    grid: { left: 44, right: 16, top: 12, bottom: 28 },
    xAxis: x,
    yAxis: y({ min: (r) => Math.min(50, Math.floor(r.min / 10) * 10), max: (r) => Math.max(160, Math.ceil(r.max / 10) * 10) }),
    tooltip: {
      ...tooltipBase(),
      trigger: "axis",
      formatter: (items) => {
        const r = bp[items[0].dataIndex];
        const words = limitWords(stricter(crossedLimit(r.sys, ranges["bp.systolic"]), crossedLimit(r.dia, ranges["bp.diastolic"])));
        return `<b>${esc(userDateTime(r.at, tz))}</b><br>${number(r.sys)}/${number(r.dia)} mmHg${isNum(r.pulse) ? ` · ${t("pulse {n}", { n: number(r.pulse) })}` : ""}${words ? `<br>${esc(words)}` : ""}`;
      },
    },
    series: [
      dots(t("Systolic"), "sys", "s8", ranges["bp.systolic"]),
      dots(t("Diastolic"), "dia", "s1", ranges["bp.diastolic"]),
    ],
  });
}

// Of two crossed limits, the one of the stricter tone (danger over warning).
function stricter(a, b) {
  if (!a || !b) return a || b;
  return b.tone === "danger" && a.tone !== "danger" ? b : a;
}

// The key: each stage's colour, the triangle and where it starts, e.g. "from 140/90".
function bpKeyHtml(ranges) {
  const sys = ranges?.["bp.systolic"]?.limits || [];
  const dia = ranges?.["bp.diastolic"]?.limits || [];
  if (!sys.length || sys.length !== dia.length) return "";
  return `<div class="legend key limit-key">${sys
    .map((limit, i) => `<span><i style="background:${rangeColour(limit.tone)}"></i>▲ ${esc(limitWords(limit))} (${esc(t("from {value}", { value: `${limit.at}/${dia[i].at}` }))})</span>`)
    .join("")}</div>`;
}

function bpTable(bp, tz) {
  const recent = bp.slice(-8).reverse();
  return `<div class="table-wrap"><table><thead><tr><th>${t("Taken")}</th><th>${t("Blood pressure")}</th><th>${t("Pulse")}</th></tr></thead><tbody>${recent
    .map((r) => `<tr><th scope="row">${esc(userDateTime(r.at, tz))}</th><td>${number(r.sys)}/${number(r.dia)} mmHg</td><td>${isNum(r.pulse) ? `${number(r.pulse)} bpm` : "–"}</td></tr>`)
    .join("")}</tbody></table></div>
    <p class="sub">${esc(t("The latest {n} of {total} readings in this period.", { n: recent.length, total: number(bp.length) }))}</p>`;
}
