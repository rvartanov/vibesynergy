// The best stretches inside one activity (#125): a run's fastest time per distance and the
// best average power per duration, in one closed row on the activity page, next to your best
// in the 90 days before. The numbers come from the activities' own streams; without them there
// is no row, and without an earlier activity to compare with no column.
import { summarySpan } from "./accordion.js";
import { get } from "./api.js";
import { BEST_NAMES, durationLabel } from "./bests_block.js";
import { iconSvg } from "./ds_icons.js";
import { clock, esc, isNum, number } from "./format.js";
import { t } from "./i18n.js";
import { speedText } from "./sport_units.js";

const newBestIcon = () => `<span class="effort-best" role="img" aria-label="${esc(t("New best"))}" title="${esc(t("New best"))}">${iconSvg("circle-check", { size: 18 })}</span>`;

// `rows`: {cells, best}; the second cell, the value, gets the icon of a new best.
function table(caption, heads, rows) {
  const cells = ({ cells: row, best }) => row.map((cell, i) => (i
    ? `<td class="num">${i === 1 && best ? newBestIcon() : ""}${esc(cell)}</td>`
    : `<th scope="row">${esc(cell)}</th>`)).join("");
  return `<h3>${esc(caption)}</h3><div class="table-wrap"><table><caption class="visually-hidden">${esc(caption)}</caption>
    <thead><tr>${heads.map((head, i) => `<th scope="col"${i ? ' class="num"' : ""}>${esc(head)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((row) => `<tr>${cells(row)}</tr>`).join("")}</tbody></table></div>`;
}

const splitName = (metres) => (BEST_NAMES[metres] ? t(BEST_NAMES[metres]) : `${number(metres)} m`);

/** The row's content. `before`: the same two lists over the days before this activity, or
 * null while it is not there (yet). Values are compared as they are shown, so a difference
 * nobody can see is no new best. */
export function effortsHtml(data, sport, before = null) {
  const splits = (data?.fastest_splits || []).filter((s) => isNum(s.seconds) && s.seconds > 0);
  const curve = (data?.power_curve || []).filter((p) => isNum(p.watts) && p.watts > 0);
  if (!splits.length && !curve.length) return "";
  const times = new Map((before?.fastest_splits || []).map((s) => [s.distance_m, s.seconds]));
  const watts = new Map((before?.power_curve || []).map((p) => [p.seconds, p.watts]));
  const parts = [];
  const names = [];
  const news = [];
  const compared = (own, earlier) => own.some((key) => earlier.has(key));
  const bestHead = t("Best before");
  let hasBefore = false;
  if (splits.length) { // only a run has these, also when its sport is called trail or treadmill
    names.push(t("Pace"));
    const compare = compared(splits.map((s) => s.distance_m), times);
    hasBefore ||= compare;
    parts.push(table(t("Fastest time per distance"), [t("Distance"), t("Time"), t("Pace"), ...(compare ? [bestHead] : [])], splits.map((s) => {
      const old = times.get(s.distance_m);
      const best = isNum(old) && Math.round(s.seconds) < Math.round(old);
      if (best) news.push(splitName(s.distance_m));
      const cells = [splitName(s.distance_m), clock(s.seconds), speedText("run", s.distance_m / s.seconds)];
      return { best, cells: compare ? [...cells, isNum(old) ? clock(old) : "—"] : cells };
    })));
  }
  if (curve.length) {
    names.push(t("Power"));
    const compare = compared(curve.map((p) => p.seconds), watts);
    hasBefore ||= compare;
    const w = (value) => `${number(Math.round(value))} W`;
    parts.push(table(t("Best average power per duration"), [t("Duration"), t("Best power"), ...(compare ? [bestHead] : [])], curve.map((p) => {
      const old = watts.get(p.seconds);
      const best = isNum(old) && Math.round(p.watts) > Math.round(old);
      if (best) news.push(durationLabel(p.seconds));
      const cells = [durationLabel(p.seconds), w(p.watts)];
      return { best, cells: compare ? [...cells, isNum(old) ? w(old) : "—"] : cells };
    })));
  }
  if (news.length) names.unshift(news.length === 1 ? t("New best: {what}", { what: news[0] }) : t("{n} new bests", { n: news.length }));
  const note = hasBefore ? `<p class="sub">${esc(t("Best before: your best in the {n} days before this activity.", { n: before.days }))}</p>` : "";
  return `<summary>${esc(t("Best efforts"))} ${summarySpan(names.join(" · "))}</summary>${note}${parts.join("")}`;
}

/** Fills the row, first with this activity and then with the comparison, which reads the
 * activities before it. `compare` is off behind a share link: it tells about other activities. */
export async function mountEfforts(host, { id, sport, compare, stale }) {
  let own;
  try {
    own = (await get("activity-efforts", { id })).data;
  } catch {
    return; // no row; the rest of the page stands
  }
  const html = stale() || !host.isConnected ? "" : effortsHtml(own, sport);
  if (!html) return;
  host.innerHTML = html;
  host.hidden = false;
  if (!compare) return;
  let before;
  try {
    before = (await get("activity-efforts-before", { id })).data;
  } catch {
    return; // the numbers stay, without the comparison
  }
  if (stale() || !host.isConnected) return;
  const focused = host.contains(document.activeElement);
  host.innerHTML = effortsHtml(own, sport, before);
  if (focused) host.querySelector("summary").focus({ preventScroll: true });
}
