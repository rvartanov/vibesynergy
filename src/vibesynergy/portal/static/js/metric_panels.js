// One panel per metric on a shared time axis, with the values as a table: the Metrics page and
// the charts in the chat with the AI coach (#1046) draw the same way.
import { alpha, mount, series, token, tooltipBase } from "./charts.js";
import { clock, esc, isNum, km, metricLabel, metricUnit, monthYear, number, parseDay, shortDate, userDate, value } from "./format.js";
import { t } from "./i18n.js";

// Data -------------------------------------------------------------------------------

// Per metric: [[isoDate, value]] (raw and, when asked, smoothed) and the comparison.
export function prepare(metrics, data, smoothDays) {
  const pick = (result) => {
    if (!result) return {};
    return Object.fromEntries(
      metrics.map((m) => {
        const i = result.columns.indexOf(m);
        return [m, result.rows.map((row) => [row[0], row[i]]).filter(([, v]) => isNum(v))];
      }),
    );
  };
  const raw = pick(data.series);
  const compare = pick(data.compare?.series);
  const smooth = smoothDays ? Object.fromEntries(metrics.map((m) => [m, rolling(raw[m], smoothDays)])) : null;
  return { raw, smooth, compare, compareKind: data.compare?.kind };
}

// Trailing mean over the last n calendar days that have a value (at least half of them).
function rolling(points, n) {
  const out = [];
  let lo = 0;
  let sum = 0;
  for (let hi = 0; hi < points.length; hi++) {
    sum += points[hi][1];
    const edge = parseDay(points[hi][0]).getTime() - (n - 1) * 86400000;
    while (parseDay(points[lo][0]).getTime() < edge) sum -= points[lo++][1];
    const count = hi - lo + 1;
    out.push([points[hi][0], count >= Math.ceil(n / 2) ? sum / count : null]);
  }
  return out;
}

function axisValue(unit) {
  if (unit === "s") return (v) => clock(v / 60); // hours:minutes
  if (unit === "m") return (v) => Math.abs(v) >= 1000 ? km(v, 0) : value(v, unit);
  if (["kg", "degC", "delta_degC"].includes(unit)) return (v) => value(v, unit);
  return (v) => number(v, Math.abs(v) < 10 && !Number.isInteger(v) ? 1 : 0);
}

export const time = (d) => parseDay(d).getTime();

export function dateLabel(granularity) {
  return (ms) => {
    const iso = new Date(ms).toISOString().slice(0, 10);
    if (granularity === "year") return String(parseDay(iso).getUTCFullYear());
    if (granularity === "month") {
      return monthYear(iso, "long");
    }
    return userDate(iso);
  };
}

export function periodTitle(iso, granularity) {
  if (granularity === "week") return t("Week of {date}", { date: shortDate(iso) });
  if (granularity === "month") return monthYear(iso, "long");
  if (granularity === "year") return iso.slice(0, 4);
  return shortDate(iso);
}

// Charts -----------------------------------------------------------------------------

export function panelChart(el, metrics, input, catalogue, granularity, aggs, span, keep = {}) {
  const height = 150;
  const gap = 40;
  el.style.height = `${24 + metrics.length * (height + gap)}px`;
  const muted = token("muted");
  const grid = token("grid");
  const compareColor = token("muted");
  const out = { grid: [], xAxis: [], yAxis: [], series: [], graphic: [] };
  metrics.forEach((m, i) => {
    const color = series(i + 1); // the metric keeps its chip colour
    const unit = metricUnit(m, catalogue[m]?.unit);
    const top = 24 + i * (height + gap);
    const asBars = aggs[m] === "sum" && granularity !== "day";
    out.grid.push({ left: 56, right: 16, top, height });
    out.xAxis.push({
      type: "time",
      gridIndex: i,
      min: span[0],
      max: span[1],
      axisLabel: { show: i === metrics.length - 1, color: muted, formatter: dateLabel(granularity), hideOverlap: true },
      axisLine: { lineStyle: { color: token("axis") } },
      axisTick: { show: false },
      splitLine: { show: false },
    });
    out.yAxis.push({
      type: "value",
      gridIndex: i,
      scale: !asBars,
      splitNumber: 3,
      axisLabel: { color: muted, fontSize: 11, formatter: axisValue(unit) },
      splitLine: { lineStyle: { color: grid } },
    });
    out.graphic.push({
      type: "text",
      left: 56,
      top: top - 18,
      style: { text: metricLabel(m, catalogue), fill: token("ink-2"), fontSize: 12, fontWeight: 600 },
    });
    const main = input.raw[m].map(([d, v]) => [time(d), v]);
    if (asBars) {
      out.series.push({ type: "bar", name: m, xAxisIndex: i, yAxisIndex: i, data: main, barMaxWidth: 24, itemStyle: { color, borderRadius: [4, 4, 0, 0] } });
    } else {
      const smoothed = input.smooth?.[m];
      out.series.push({
        type: "line",
        name: m,
        xAxisIndex: i,
        yAxisIndex: i,
        data: main,
        showSymbol: main.length < 60,
        symbolSize: 5,
        lineStyle: { width: smoothed ? 1 : 2, color: smoothed ? alpha(color, 0.35) : color },
        itemStyle: { color: smoothed ? alpha(color, 0.35) : color },
      });
      if (smoothed) {
        out.series.push({
          type: "line",
          name: `${m} (average)`,
          xAxisIndex: i,
          yAxisIndex: i,
          data: smoothed.map(([d, v]) => [time(d), v]),
          showSymbol: false,
          connectNulls: false,
          lineStyle: { width: 2.5, color },
          itemStyle: { color },
        });
      }
    }
    if (input.compare[m]?.length) {
      out.series.push({
        type: "line",
        name: `${m} (compare)`,
        xAxisIndex: i,
        yAxisIndex: i,
        data: input.compare[m].map(([d, v]) => [time(d), v]),
        showSymbol: false,
        lineStyle: { width: 1.5, color: alpha(compareColor, 0.8) },
        itemStyle: { color: compareColor },
      });
    }
  });
  const compareName = input.compareKind === "same_last_year" ? t("Same period last year") : t("Previous period");
  mount(el, {
    ...out,
    axisPointer: { link: [{ xAxisIndex: "all" }], lineStyle: { color: token("axis") } },
    tooltip: {
      ...tooltipBase(),
      trigger: "axis",
      formatter: (items) => {
        if (!items.length) return "";
        const iso = new Date(items[0].axisValue).toISOString().slice(0, 10);
        const lines = [`<span style="color:${token("ink-2")}">${esc(periodTitle(iso, granularity))}</span>`];
        for (const item of items) {
          const [metric, suffix] = item.seriesName.split(" (");
          const v = item.value[1];
          if (!isNum(v)) continue;
          const label = suffix === "compare)" ? compareName : suffix === "average)" ? `${metricLabel(metric, catalogue)}, average` : metricLabel(metric, catalogue);
          lines.push(`${esc(label)}: <b>${esc(value(v, metricUnit(metric, catalogue[metric]?.unit)))}</b>`);
        }
        return lines.join("<br>");
      },
    },
  }, keep);
}

export function tableHtml(metrics, data, catalogue) {
  const s = data.series;
  const rows = s.rows
    .slice()
    .reverse()
    .map((row) => `<tr><th scope="row">${esc(periodTitle(row[0], s.granularity))}</th>${metrics.map((m) => `<td class="num">${esc(value(row[s.columns.indexOf(m)], metricUnit(m, catalogue[m]?.unit)))}</td>`).join("")}</tr>`)
    .join("");
  return `<div class="table-wrap"><table><thead><tr><th>${t("Period")}</th>${metrics.map((m) => `<th class="num">${esc(metricLabel(m, catalogue))}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>`;
}
