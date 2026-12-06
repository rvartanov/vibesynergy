// Fitness, fatigue and form: one chart for Training → Form and the Form tile on Today, so
// both look the same. Top: daily load (bars), fitness and fatigue. Bottom: form, with the
// heavy-fatigue band below the knowledge base's deep-form bound (`deepTsb`, the one the safety rule uses). Rows marked computed are dashed;
// an optional projection continues dashed after today, with race days marked. With the
// form zones (#218) the form line takes each day's zone colour, the tooltip names the zone
// and a day in an outer zone (transition, high risk) gets a marker: never colour alone.
// rows: [date, load, ctl, atl, tsb, …, …, source] as the training-load query returns them.
import { alpha, mount, rangeVisualMap, series, token, tooltipBase } from "./charts.js";
import { dayMonth, esc, monthYear, number, shortDate } from "./format.js";
import { t } from "./i18n.js";

// The tone token per range role, for the legend's swatches (charts.js rangeColour).
const TONE_VAR = { good: "--msg-success", warning: "--msg-warning", danger: "--msg-danger", info: "--msg-info", neutral: "--secondary" };

/**
 * The chart's key. `zones` ({order, tones, name}) adds one line with the form zones in their
 * colours, each named.
 */
export function fitnessLegendHtml({ projection = false, zones = null } = {}) {
  const zoneKey = zones
    ? `<div class="legend key form-zone-key"><span class="sub">${esc(t("Form zones"))}:</span>${zones.order.map((zone, i) => `<span><i style="background:var(${TONE_VAR[zones.tones[i]] || TONE_VAR.neutral})"></i>${esc(zones.name(zone))}</span>`).join("")}</div>`
    : "";
  return `<div class="legend key"><span><i style="background:var(--s1)"></i>${t("Fitness (42-day load)")}</span><span><i style="background:var(--s2)"></i>${t("Fatigue (7-day load)")}</span><span><i class="faint"></i>${t("Daily load")}</span><span><i style="background:var(--s3)"></i>${t("Form = fitness − fatigue")}</span>${projection ? `<span><i class="faint"></i>${t("Projection (dashed)")}</span>` : ""}</div>${zoneKey}`;
}

/**
 * rows: the training-load rows. `rowZones`: the form zone per row (from the server, on the
 * knowledge base's bounds); with `zones` ({order, tones, marked}) the form line is coloured
 * by zone and the zones in `marked` get a marker. `deepTsb`: the form below which the
 * overreaching band starts (the server's `form_bands.deep_tsb`); without it no band is drawn.
 */
export function fitnessChart(el, rows, { projection = null, zoneText = () => "", rowZones = null, zones = null, deepTsb = null } = {}) {
  const ahead = projection?.rows || [];
  const n = rows.length;
  const dates = [...rows.map((r) => r[0]), ...ahead.map((r) => r.date)];
  const muted = token("muted");
  const narrow = el.clientWidth < 520;
  const label = (v) => (dates.length > 400 ? monthYear(v) : narrow ? dayMonth(v) : shortDate(v));
  const axis = (i, show) => ({
    type: "category",
    gridIndex: i,
    data: dates,
    boundaryGap: false,
    axisLabel: { show, color: muted, hideOverlap: true, formatter: label },
    axisLine: { lineStyle: { color: token("axis") } },
    axisTick: { show: false },
  });
  const yAxis = (i, name) => ({
    type: "value",
    gridIndex: i,
    name,
    nameTextStyle: { color: muted, align: "left" },
    axisLabel: { color: muted },
    splitLine: { lineStyle: { color: token("grid") } },
  });
  const pad = ahead.map(() => null);
  // Rows marked computed (an estimate) are dashed, never passed off as measured.
  const estimated = rows.map((r) => r[7] === "computed");
  const mixed = estimated.some(Boolean) && estimated.some((e) => !e);
  const line = (name, i, color, axisIndex = 0) => ({
    name,
    type: "line",
    xAxisIndex: axisIndex,
    yAxisIndex: axisIndex,
    data: [...rows.map((r, j) => (mixed && estimated[j] ? null : r[i])), ...pad],
    showSymbol: false,
    connectNulls: false,
    lineStyle: { width: 2, color },
    itemStyle: { color },
  });
  const dashedEstimate = (name, i, color, axisIndex = 0) => ({
    name,
    type: "line",
    xAxisIndex: axisIndex,
    yAxisIndex: axisIndex,
    data: [...rows.map((r, j) => (estimated[j] || estimated[j - 1] || estimated[j + 1] ? r[i] : null)), ...pad],
    showSymbol: false,
    connectNulls: false,
    lineStyle: { width: 2, color, type: "dashed" },
    itemStyle: { color },
    tooltip: { show: false },
  });
  const key = { 2: "ctl", 3: "atl", 4: "tsb" };
  const projected = (name, i, color, axisIndex = 0) => ({
    name: `${name} (${t("projection")})`,
    type: "line",
    xAxisIndex: axisIndex,
    yAxisIndex: axisIndex,
    // Starts at today's value, so the dashed line joins the solid one.
    data: [...rows.map((r, j) => (j === n - 1 ? r[i] : null)), ...ahead.map((r) => r[key[i]])],
    showSymbol: false,
    lineStyle: { width: 2, color, type: "dashed", opacity: 0.8 },
    itemStyle: { color },
  });
  const races = (projection?.races || []).filter((r) => dates.includes(r.date));
  const zoneAt = (j) => (j < n ? rowZones?.[j] : ahead[j - n]?.form_zone) ?? null;
  const colourByZone = Boolean(zones && (rowZones?.some(Boolean) || ahead.some((r) => r.form_zone)));
  // The form series (index 4 = past form, and the projected and estimated form) as
  // [date, form, zone index] items, so the visualMap colours each stretch by its zone.
  const zoned = (item) => {
    if (!colourByZone) return item;
    return {
      ...item,
      showSymbol: true,
      symbol: "none",
      data: item.data.map((value, j) => {
        if (value === null || value === undefined) return null;
        const zone = zoneAt(j);
        const point = { value: [dates[j], value, zones.order.indexOf(zone)] };
        if (zones.marked.includes(zone)) Object.assign(point, { symbol: "triangle", symbolSize: 7 });
        return point;
      }),
    };
  };
  const deep = Number.isFinite(deepTsb);
  const formSeries = [];
  const allSeries = [
      {
        name: t("Daily load"),
        type: "bar",
        data: [...rows.map((r) => r[1] || null), ...pad],
        itemStyle: { color: alpha(token("ink-2"), 0.25) },
        barMaxWidth: 6,
      },
      {
        ...line(t("Fitness"), 2, series(1)),
        markLine: races.length
          ? {
              silent: true,
              symbol: "none",
              lineStyle: { color: token("axis"), type: "dotted" },
              // The race's letter (A/B/C); its name is in the race list.
              label: { color: muted, position: "insideEndTop", formatter: (p) => p.name },
              data: races.map((r) => ({ xAxis: r.date, name: r.priority || t("Race") })),
            }
          : undefined,
      },
      line(t("Fatigue"), 3, series(2)),
      {
        ...line(t("Form"), 4, series(3), 1),
        form: true,
        areaStyle: { color: alpha(series(3), 0.12) },
        markArea: deep ? { silent: true, itemStyle: { color: alpha(token("msg-danger"), 0.06) }, data: [[{ yAxis: -1000 }, { yAxis: deepTsb }]] } : undefined,
        markLine: {
          silent: true,
          symbol: "none",
          lineStyle: { color: token("axis"), type: "dashed" },
          label: { show: false },
          data: deep ? [{ yAxis: 0 }, { yAxis: deepTsb }] : [{ yAxis: 0 }],
        },
      },
      ...(mixed ? [dashedEstimate(t("Fitness"), 2, series(1)), dashedEstimate(t("Fatigue"), 3, series(2)), { ...dashedEstimate(t("Form"), 4, series(3), 1), form: true }] : []),
      ...(ahead.length ? [projected(t("Fitness"), 2, series(1)), projected(t("Fatigue"), 3, series(2)), { ...projected(t("Form"), 4, series(3), 1), form: true }] : []),
  ].map((item, index) => {
    if (!item.form) return item;
    formSeries.push(index);
    const { form: _form, ...rest } = item;
    return zoned(rest);
  });
  mount(el, {
    grid: [
      { left: 8, right: 8, top: 24, height: "50%", containLabel: true },
      { left: 8, right: 8, top: "70%", bottom: 8, containLabel: true },
    ],
    xAxis: [axis(0, false), axis(1, true)],
    yAxis: [yAxis(0, t("Load")), yAxis(1, t("Form"))],
    axisPointer: { link: [{ xAxisIndex: "all" }] },
    tooltip: {
      ...tooltipBase(),
      trigger: "axis",
      formatter: (items) => {
        const i = items[0].dataIndex;
        if (i < n) {
          const r = rows[i];
          const estimate = r[7] === "computed" ? `<br><i>${esc(t("Estimated by VibeSynergy"))}</i>` : "";
          const zone = rowZones?.[i] ? zoneText(rowZones[i]) : "";
          return `<b>${esc(shortDate(r[0]))}</b><br>${t("Fitness")} ${number(r[2])} · ${t("Fatigue")} ${number(r[3])}<br>${t("Form")} ${number(r[4])}${zone ? ` (${esc(zone)})` : ""} · ${t("Load that day")} ${number(r[1])}${estimate}`;
        }
        const r = ahead[i - n];
        const zone = zoneText(r.form_zone);
        return `<b>${esc(shortDate(r.date))}</b> · ${esc(t("projection"))}<br>${t("Fitness")} ${number(r.ctl)} · ${t("Fatigue")} ${number(r.atl)}<br>${t("Form")} ${number(r.tsb)}${zone ? ` (${esc(zone)})` : ""}`;
      },
    },
    series: allSeries,
    ...(colourByZone ? { visualMap: rangeVisualMap(formSeries, zones.tones, series(3)) } : {}),
  });
}
