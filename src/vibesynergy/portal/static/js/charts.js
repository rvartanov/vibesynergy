// Chart helpers on ECharts. Colours come from the CSS role tokens, so charts follow the
// light/dark theme; pages re-render on theme change.
import * as echarts from "../vendor/echarts/echarts.esm.min.mjs";
import { esc, shortDate } from "./format.js";
import { N, t } from "./i18n.js";

const live = new Set();

export function token(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
}

export function series(n) {
  return token(`s${n}`);
}

// Hex -> rgba with alpha, for area washes.
export function alpha(hex, a) {
  const h = hex.replace("#", "");
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
  return `rgba(${r}, ${g}, ${b}, ${a})`;
}

// A chart drawn while its block is folded or hidden gets no width; when the block opens
// (or its box changes size for any other reason) the chart is fitted to it again.
const fitted = typeof ResizeObserver === "undefined" ? null : new ResizeObserver((entries) => {
  for (const entry of entries) {
    if (!entry.contentRect.width) continue;
    const chart = echarts.getInstanceByDom(entry.target);
    if (chart && !chart.isDisposed()) chart.resize();
  }
});

// `keep`: a chart outside the page (in the chat, which stays open over every page) is not
// disposed with the page; who draws it disposes it. So is one inside [data-keep-charts].
export function mount(el, option, { keep = false } = {}) {
  const chart = echarts.init(el, null, { renderer: "svg" });
  chart.setOption({ animation: false, textStyle: { fontFamily: token("font") }, ...option });
  if (!keep && !el.closest("[data-keep-charts]")) live.add(chart);
  fitted?.observe(el);
  return chart;
}

// Take away one chart drawn with `keep`.
export function disposeChart(el) {
  if (!el) return;
  fitted?.unobserve(el);
  echarts.getInstanceByDom(el)?.dispose();
}

const cleanups = [];

// Run when the page is left (e.g. to remove a map).
export function onLeave(fn) {
  cleanups.push(fn);
}

// Dispose every chart (and map) of the page being left.
export function disposeAll() {
  for (const chart of live) {
    fitted?.unobserve(chart.getDom());
    chart.dispose();
  }
  live.clear();
  while (cleanups.length) {
    try {
      cleanups.pop()();
    } catch {
      // a failed cleanup must not block the next page
    }
  }
}

let resizeTimer = null;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => live.forEach((c) => c.resize()), 100);
});

function tooltipBase() {
  return {
    backgroundColor: token("surface"),
    borderColor: token("ring"),
    borderWidth: 1,
    padding: [6, 10],
    textStyle: { color: token("ink"), fontSize: 13 },
    extraCssText: "box-shadow: 0 2px 10px rgba(0,0,0,.12); border-radius: 8px;",
    confine: true,
  };
}

// Colour by range (#218): a value gets the colour of its range's role (good, warning,
// danger, info or neutral), from the theme's message tokens, so light and dark both work.
// The ranges themselves never live here: they come with the data (the athlete's zones,
// thresholds and baselines, or the knowledge base). Colour is never the only signal: a chart
// coloured this way also names the range in its tooltip and marks a crossed limit.
const RANGE_TOKENS = { good: "msg-success", warning: "msg-warning", danger: "msg-danger", info: "msg-info", neutral: "secondary" };

export function rangeColour(tone) {
  return token(RANGE_TOKENS[tone] || RANGE_TOKENS.neutral);
}

/**
 * A hidden piecewise visualMap that colours the series `seriesIndex` (one or a list) by the
 * range of each point: its data items are [x, y, range index] and `tones` lists the tone per
 * range index. A point without a range (index -1) keeps `fallback`.
 */
export function rangeVisualMap(seriesIndex, tones, fallback) {
  return {
    type: "piecewise",
    show: false,
    seriesIndex,
    dimension: 2,
    pieces: tones.map((tone, value) => ({ value, color: rangeColour(tone) })),
    outOfRange: { color: fallback },
  };
}

// Limits of a kind of data (#218), as the server sends them (query/chart_ranges.py):
// { worse: "higher" | "lower", limits: [{ at, op, tone, rule }, …] } from mild to strict.
const OPS = {
  ">=": (v, at) => v >= at,
  ">": (v, at) => v > at,
  "<=": (v, at) => v <= at,
  "<": (v, at) => v < at,
};

// What each limit means, for the tooltip and the key.
const LIMIT_WORDS = {
  rhr_up: N("Resting heart rate well above your usual"),
  short_sleep: N("Short night"),
  low_readiness: N("Low readiness"),
  pain_flag: N("Pain: weigh it before hard work"),
  pain_refuse: N("Pain: rest or very easy"),
  bp_stage1: N("High blood pressure, stage 1"),
  bp_stage2: N("High blood pressure, stage 2"),
};

// How a limit's value reads in the key.
const OP_WORDS = { ">=": N("from {value}"), ">": N("above {value}"), "<=": N("{value} or lower"), "<": N("under {value}") };

/** The strictest limit `value` crossed, or null (also for a missing value or range). */
export function crossedLimit(value, range) {
  if (typeof value !== "number" || !Number.isFinite(value) || !range?.limits) return null;
  let hit = null;
  for (const limit of range.limits) if (OPS[limit.op]?.(value, limit.at)) hit = limit;
  return hit;
}

/** The words for a limit, e.g. "Short night"; "" for an unknown one. */
export function limitWords(limit) {
  return limit && LIMIT_WORDS[limit.rule] ? t(LIMIT_WORDS[limit.rule]) : "";
}

/**
 * A line's data with each point past a limit in its range's colour and drawn as a triangle,
 * so colour is never the only signal. `valueOf` reads the number from a data item (plain
 * numbers by default; [x, y] pairs need `(d) => d[1]`).
 */
export function markLimits(data, range, valueOf = (d) => d) {
  if (!range) return data;
  return data.map((d) => {
    const hit = crossedLimit(d === null ? null : valueOf(d), range);
    return hit ? { value: d, symbol: "triangle", symbolSize: 10, itemStyle: { color: rangeColour(hit.tone) } } : d;
  });
}

/** The limits as dashed lines in their range's colour; the key under the chart names them. */
export function limitLines(range) {
  if (!range?.limits?.length) return undefined;
  return {
    silent: true,
    symbol: "none",
    data: range.limits.map((limit) => ({
      yAxis: limit.at,
      lineStyle: { color: rangeColour(limit.tone), type: "dashed", width: 1.5, opacity: 0.8 },
      label: { show: false },
    })),
  };
}

/**
 * The key under a chart with limits: each limit's colour, the triangle and its meaning, e.g.
 * "▲ Short night (under 6:00)". `formatValue` writes the limit's value. "" without limits.
 */
export function limitKeyHtml(range, formatValue = (v) => String(v)) {
  if (!range?.limits?.length) return "";
  return `<div class="legend key limit-key">${range.limits
    .map((limit) => `<span><i style="background:var(--${RANGE_TOKENS[limit.tone] || RANGE_TOKENS.neutral})"></i>▲ ${esc(limitWords(limit))} (${esc(t(OP_WORDS[limit.op] || "{value}", { value: formatValue(limit.at) }))})</span>`)
    .join("")}</div>`;
}

// A small trend line for a stat tile: points = [[isoDate, value|null], …].
// Hover shows the date and the formatted value; the last value gets an end dot. With a
// `range` (#218), a day past a limit gets its range's colour and a triangle, and the
// tooltip names the limit.
export function sparkline(el, points, formatValue, range = null) {
  const color = series(1);
  const last = [...points].reverse().find(([, v]) => v !== null);
  return mount(el, {
    grid: { left: 4, right: 8, top: 6, bottom: 4 },
    xAxis: { type: "category", data: points.map(([d]) => d), show: false, boundaryGap: false },
    yAxis: { type: "value", show: false, scale: true },
    tooltip: {
      ...tooltipBase(),
      trigger: "axis",
      axisPointer: { type: "line", lineStyle: { color: token("axis"), width: 1 } },
      formatter: (items) => {
        const item = items[0];
        const v = points[item.dataIndex]?.[1];
        const words = limitWords(crossedLimit(v, range));
        return `<span style="color:${token("ink-2")}">${esc(shortDate(item.axisValue))}</span><br><b>${esc(formatValue(v))}</b>${words ? `<br>${esc(words)}` : ""}`;
      },
    },
    series: [
      {
        type: "line",
        data: markLimits(points.map(([, v]) => v), range),
        connectNulls: true,
        // Only the days past a limit get a symbol (and the last day its end dot).
        showSymbol: Boolean(range),
        showAllSymbol: Boolean(range),
        symbol: range ? "none" : "emptyCircle",
        symbolSize: 8,
        lineStyle: { width: 2, color, cap: "round", join: "round" },
        itemStyle: { color, borderColor: token("surface"), borderWidth: 2 },
        areaStyle: { color: alpha(color, 0.1) },
        markPoint: last
          ? {
              symbol: "circle",
              symbolSize: 8,
              itemStyle: { color, borderColor: token("surface"), borderWidth: 2 },
              label: { show: false },
              data: [{ coord: [last[0], last[1]] }],
            }
          : undefined,
      },
    ],
  });
}

export { tooltipBase };
