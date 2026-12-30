// Plan against done (#424, phase a): Training → Form → Plan against done. How the weeks
// went against the plan: one sentence first, then the planned and done hours per week as a chart
// (done per sport in its own colour, the plan as a dashed outline, the share of the plan as
// a line), and the numbers per week and phase under Details. It was a closed row below
// Build a plan; a week in the table opens that week in the calendar. Data: the `trend` of
// GET /planning (query/planning.py).
import { mount, series, token, tooltipBase } from "./charts.js";
import { esc, hoursMinutes, isNum, longDate, number, shortDate, sportName } from "./format.js";
import { summarySpan } from "./accordion.js";
import { t } from "./i18n.js";
import { phaseText } from "./plan_phase.js";
import { sportKey } from "./symbols.js";

const FAMILY_SPORT = { swim: "swimming", ride: "cycling", run: "running", strength: "strength_training", walk: "walking" };

function pct(value) {
  return isNum(value) ? `${number(value)}%` : "–";
}

function weekName(week) {
  return isNum(week.number) ? t("Week {n}", { n: number(week.number) }) : shortDate(week.start);
}

/** Advice first: how the last weeks went against the plan, in one sentence. */
export function trendSummary(trend) {
  const share = (trend?.totals || {}).done_pct;
  if (!isNum(share)) return t("No plan in these weeks to compare with.");
  if (share > 120) return t("More than the plan: {pct} of the planned time in the weeks with a plan.", { pct: pct(share) });
  if (share >= 90) return t("You do what the plan asks: {pct} of the planned time in these weeks.", { pct: pct(share) });
  if (share >= 70) return t("Mostly on plan: {pct} of the planned time in these weeks.", { pct: pct(share) });
  return t("Well below the plan: {pct} of the planned time in these weeks. Ask your AI coach for a plan that fits.", { pct: pct(share) });
}

function shownWeeks(trend) {
  return (trend?.weeks || []).filter((w) => w.has_plan || w.done_s);
}

function tableRow(label, x) {
  return `${label}<td>${isNum(x.goal_s) ? esc(hoursMinutes(x.goal_s)) : "–"}</td>
      <td>${esc(hoursMinutes(x.done_s || 0))}</td>
      <td>${esc(pct(x.done_pct))}</td>
      <td>${esc(pct(x.sessions_done_pct))}</td>
      <td>${esc(pct(x.compliance_avg))}</td>`;
}

/** The card: the sentence, the chart and the numbers. Without weeks to show it says
 * when that changes: `starts`, the day a plan that is still to come begins, or once there is one. */
export function planDoneHtml(trend, { starts = "", share = false } = {}) {
  const weeks = shownWeeks(trend);
  if (!weeks.length) {
    return `<section class="card empty-state" aria-labelledby="plan-done-title">
      <h2 id="plan-done-title">${esc(t("Nothing to compare yet"))}</h2>
      ${starts ? `<p>${esc(t("Your plan starts on {date}. After that you see here how each week went.", { date: longDate(starts) }))}</p>`
        : `<p>${esc(t("Once you have a plan and train with it, you see here how the weeks went against it."))}</p>
      ${share ? "" : `<p class="actions"><a class="btn" href="#/planning/builder">${esc(t("Build a plan"))}</a></p>`}`}
    </section>`;
  }
  const rows = weeks.map((w) => `<tr${w.when === "current" ? ' aria-current="date"' : ""}>${tableRow(
    `<th scope="row"><a href="#/schedule?view=week&amp;date=${esc(w.start)}">${esc(weekName(w))}</a>${w.phase ? `<div class="sub">${esc(phaseText(w.phase))}</div>` : ""}</th>`,
    w,
  )}</tr>`).join("");
  const phases = (trend.phases || []).filter((p) => p.phase);
  const phaseRows = phases.map((p) => `<tr>${tableRow(
    `<th scope="row">${esc(phaseText(p.phase))}<div class="sub">${esc(`${shortDate(p.start)} – ${shortDate(p.end)}`)}</div></th>`,
    p,
  )}</tr>`).join("");
  const head = (first) => `<thead><tr><th scope="col">${esc(first)}</th><th scope="col">${esc(t("Planned"))}</th><th scope="col">${esc(t("Done"))}</th><th scope="col">${esc(t("Of plan"))}</th><th scope="col">${esc(t("Workouts as planned"))}</th><th scope="col">${esc(t("Time as planned"))}</th></tr></thead>`;
  return `<section class="card" aria-labelledby="plan-done-title" data-plan-done>
    <h2 id="plan-done-title">${esc(trendSummary(trend))}</h2>
    <div class="chart planning-trend" role="img" aria-label="${esc(t("Planned and done training time per week"))}"></div>
    <details class="collapsible" name="plan-done-weeks"><summary>${esc(t("Per week and phase"))} ${summarySpan(t("{n} weeks", { n: weeks.length }))}</summary>
      <div class="table-wrap"><table>${head(t("Week"))}<tbody>${rows}</tbody></table></div>
      ${phaseRows ? `<h3>${esc(t("Per phase"))}</h3><div class="table-wrap"><table>${head(t("Phase"))}<tbody>${phaseRows}</tbody></table></div>` : ""}
      <p class="sub">${esc(t("Workouts as planned: of the planned workouts whose day has passed, the share done as planned. Time as planned: the time you trained against the time planned, for the workouts you did."))}</p>
    </details>
  </section>`;
}

/** Draw the chart into `el` (the card's .planning-trend). */
export function planDoneChart(el, trend) {
  const shown = shownWeeks(trend);
  if (!el || !shown.length) return;
  const labels = shown.map((w) => w.start);
  const muted = token("muted");
  // Done per sport in the sport's own colour; the plan as an outline behind it.
  const families = [...new Set(shown.flatMap((w) => (w.sports || []).map((s) => s.family || "other")))];
  const sportSeries = families.map((fam) => {
    const key = sportKey(FAMILY_SPORT[fam] || fam);
    return {
      name: sportName(FAMILY_SPORT[fam] || fam),
      type: "bar",
      stack: "done",
      barMaxWidth: 26,
      data: shown.map((w) => {
        const s = (w.sports || []).find((x) => (x.family || "other") === fam);
        return s ? Math.round((s.done_s / 3600) * 100) / 100 : 0;
      }),
      itemStyle: { color: token(`sport-${key}`) || series(1) },
    };
  });
  // Phone: the legend goes under the chart (it covered the axis names), long dates
  // become day-month, and labels that would still touch are left out.
  const narrow = el.clientWidth < 520;
  mount(el, {
    grid: { left: 8, right: 8, top: 28, bottom: narrow ? 56 : 40, containLabel: true },
    legend: { type: "scroll", bottom: 0, textStyle: { color: token("ink-2") }, itemWidth: 10, itemHeight: 10 },
    xAxis: {
      type: "category",
      data: labels,
      axisLabel: { color: muted, hideOverlap: true, formatter: (v) => shortDate(v) },
      axisLine: { lineStyle: { color: token("axis") } },
      axisTick: { show: false },
    },
    yAxis: [
      { type: "value", name: t("hours"), nameTextStyle: { color: muted, align: "left" }, axisLabel: { color: muted }, splitLine: { lineStyle: { color: token("grid") } } },
      { type: "value", name: "%", max: (v) => Math.max(120, Math.ceil(v.max / 10) * 10), axisLabel: { color: muted }, splitLine: { show: false } },
    ],
    tooltip: {
      ...tooltipBase(),
      trigger: "axis",
      axisPointer: { type: "shadow" },
      formatter: (items) => {
        const w = shown[items[0].dataIndex];
        return `<b>${esc(shortDate(w.start))}</b><br>${esc(t("Planned"))} ${esc(isNum(w.goal_s) ? hoursMinutes(w.goal_s) : "–")} · ${esc(t("Done"))} ${esc(hoursMinutes(w.done_s || 0))}<br>${esc(t("Of plan"))} ${esc(pct(w.done_pct))}`;
      },
    },
    series: [
      {
        name: t("Planned"),
        type: "bar",
        barGap: "-100%",
        barMaxWidth: 26,
        data: shown.map((w) => (isNum(w.goal_s) ? Math.round((w.goal_s / 3600) * 100) / 100 : null)),
        itemStyle: { color: "transparent", borderColor: token("ink-2"), borderType: "dashed", borderWidth: 1 },
        z: 1,
      },
      ...sportSeries,
      {
        name: t("Of plan"),
        type: "line",
        yAxisIndex: 1,
        data: shown.map((w) => w.done_pct),
        showSymbol: true,
        symbol: "diamond",
        connectNulls: false,
        lineStyle: { width: 2, color: series(3) },
        itemStyle: { color: series(3) },
      },
    ],
  });
}
