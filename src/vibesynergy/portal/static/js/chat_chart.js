// A chart under an answer of the AI coach (#1046). The answer only holds which metrics and
// which dates; the values are read here, so the chart shows what is stored and nothing else.
import { get } from "./api.js";
import { disposeChart } from "./charts.js";
import { addDays, esc, isNum, metricLabel, metricUnit, parseDay, shortDate, value } from "./format.js";
import { N, t } from "./i18n.js";
import { panelChart, prepare, tableHtml, time } from "./metric_panels.js";

export const PERIODS = [[28, N("4 weeks")], [91, N("3 months")], [365, N("1 year")]];
const drawn = new Map(); // slot -> redraw, for the colour theme

const days = (start, end) => Math.round((parseDay(end) - parseDay(start)) / 86400000) + 1;

/** The period buttons: the period of the answer first when it is none of the fixed ones. */
export function periodChoices({ start, end }) {
  const length = days(start, end);
  const fixed = PERIODS.map(([n, label]) => ({ label: t(label), start: addDays(end, 1 - n), end, on: Math.abs(n - length) <= (n > 30 ? 2 : 0) }));
  if (fixed.some((choice) => choice.on)) return fixed.map((choice) => (choice.on ? { ...choice, start } : choice));
  return [{ label: `${shortDate(start)} – ${shortDate(end)}`, start, end, on: true }, ...fixed];
}

/** One line per metric in words: what a screen reader gets, and the figures at a glance. */
export function summaryLines(metrics, stats, catalogue) {
  return metrics.map((id) => {
    const name = metricLabel(id, catalogue);
    const s = stats[id] || {};
    if (!s.n) return t("{metric}: no values in this period", { metric: name });
    const show = (v) => (isNum(v) ? value(v, metricUnit(id, catalogue[id]?.unit)) : "–");
    return t("{metric}: average {mean}, lowest {min}, highest {max}", { metric: name, mean: show(s.mean), min: show(s.min), max: show(s.max) });
  });
}

function address(metrics, { start, end }) {
  const params = new URLSearchParams();
  for (const id of metrics) params.append("m", id);
  params.set("start", start);
  params.set("end", end);
  return `#/metrics?${params}`;
}

/** The points of a small line of 100 by 32, or "" with fewer than two values. */
export function sparkPath(points) {
  if (points.length < 2) return "";
  const values = points.map(([, v]) => v);
  const times = points.map(([d]) => time(d));
  const low = Math.min(...values);
  const range = Math.max(...values) - low || 1;
  const wide = times[times.length - 1] - times[0] || 1;
  return `M${points.map(([, v], i) => `${(((times[i] - times[0]) / wide) * 100).toFixed(1)} ${(30 - ((v - low) / range) * 28).toFixed(1)}`).join("L")}`;
}

// Small first: the chat is for talking. One row per metric with its last value; a tap opens
// the chart itself.
function rowsHtml(metrics, input, catalogue) {
  return metrics
    .map((id) => {
      const points = input.raw[id];
      const last = points[points.length - 1];
      return `<span class="chat-chart-row"><span><span class="sub">${esc(metricLabel(id, catalogue))}</span><b>${esc(last ? value(last[1], metricUnit(id, catalogue[id]?.unit)) : "–")}</b></span>
        <svg viewBox="0 0 100 32" preserveAspectRatio="none" aria-hidden="true"><path d="${sparkPath(points)}"/></svg></span>`;
    })
    .join("");
}

function build(slot) {
  const asked = JSON.parse(slot.dataset.chatChart);
  const metrics = asked.metrics.map((m) => m.id);
  const catalogue = Object.fromEntries(asked.metrics.map((m) => [m.id, m]));
  const choices = periodChoices(asked);
  const names = metrics.map((id) => metricLabel(id, catalogue)).join(", ");
  slot.innerHTML = `<div class="chat-chart" role="group" aria-label="${esc(t("Chart: {metrics}", { metrics: names }))}">
    <button class="chat-chart-small" type="button" data-small aria-expanded="false" hidden><span data-rows></span><span class="visually-hidden">${esc(t("Larger chart"))}</span><span aria-hidden="true" class="chat-chart-sign"></span></button>
    <p class="sub" data-state role="status"></p>
    <div class="chat-chart-full" data-full hidden>
    <div class="chat-chart-plot" data-plot role="img"></div>
    <div data-lines></div>
    <div class="actions" role="group" aria-label="${esc(t("Period"))}">${choices
      .map((c, i) => `<button class="btn" type="button" data-choice="${i}" aria-pressed="${c.on}">${esc(c.label)}</button>`)
      .join("")}</div>
    <details><summary>${esc(t("Data table"))}</summary><div data-table></div></details>
    <p class="sub"><a data-more>${esc(t("Open in Metrics"))}</a></p></div></div>`;
  const q = (name) => slot.querySelector(`[data-${name}]`);
  let turn = 0;
  let data = null;
  let span = choices.find((c) => c.on);

  const draw = () => {
    if (!data) return;
    const input = prepare(metrics, data, 0);
    q("rows").innerHTML = rowsHtml(metrics, input, catalogue);
    q("small").hidden = false;
    disposeChart(q("plot"));
    if (q("full").hidden) return;
    panelChart(q("plot"), metrics, input, catalogue, data.series.granularity, data.series.agg, [time(span.start), time(span.end)], { keep: true });
  };
  const load = async (choice) => {
    const mine = ++turn;
    q("state").textContent = data ? "" : t("Loading…");
    try {
      const reply = await get("series", { metrics, start: choice.start, end: choice.end });
      if (mine !== turn || !slot.isConnected) return;
      span = choice;
      data = reply.data;
      const lines = summaryLines(metrics, data.stats, catalogue);
      q("plot").setAttribute("aria-label", `${shortDate(span.start)} – ${shortDate(span.end)}. ${lines.join(". ")}`);
      q("lines").replaceChildren(...lines.map((line) => Object.assign(document.createElement("p"), { className: "sub", textContent: line })));
      q("table").innerHTML = tableHtml(metrics, data, catalogue);
      q("more").setAttribute("href", address(metrics, span));
      for (const button of slot.querySelectorAll("[data-choice]")) button.setAttribute("aria-pressed", String(choices[button.dataset.choice] === span));
      q("state").textContent = "";
      draw();
    } catch {
      if (mine !== turn || !slot.isConnected) return;
      q("state").textContent = t("This chart could not load. Choose a period to try again.");
      q("full").hidden = false; // the period buttons
    }
  };
  q("small").addEventListener("click", () => {
    q("full").hidden = !q("full").hidden;
    q("small").setAttribute("aria-expanded", String(!q("full").hidden));
    draw();
  });
  slot.addEventListener("click", (event) => {
    const button = event.target.closest("[data-choice]");
    if (button) load(choices[button.dataset.choice]);
  });
  q("more").setAttribute("href", address(metrics, span));
  drawn.set(slot, draw);
  return load(span);
}

function sweep() {
  for (const slot of drawn.keys()) {
    if (slot.isConnected) continue;
    disposeChart(slot.querySelector("[data-plot]"));
    drawn.delete(slot);
  }
}

// The chat stays open over every page, so it follows a change of the colours itself.
let watching = false;
function watchTheme() {
  if (watching) return;
  watching = true;
  const redraw = () => drawn.forEach((draw, slot) => slot.isConnected && draw());
  new MutationObserver(redraw).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "data-palette"] });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", redraw);
}

/** Draw the charts in `log`, each when it comes near the screen: a long chat reads no more
 *  than it shows. */
export function hydrateCharts(log) {
  sweep();
  const slots = [...log.querySelectorAll("[data-chat-chart]:not([data-seen])")];
  if (!slots.length) return;
  watchTheme();
  const near = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      near.unobserve(entry.target);
      build(entry.target);
    }
  }, { root: log, rootMargin: "300px" });
  for (const slot of slots) {
    slot.dataset.seen = "";
    near.observe(slot);
  }
}
