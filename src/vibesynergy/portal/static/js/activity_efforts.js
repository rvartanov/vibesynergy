// The best stretches inside one activity (#125): a run's fastest time per distance and the
// best average power per duration, in one closed row on the activity page. The numbers come
// from the activity's own stream; without them there is no row.
import { summarySpan } from "./accordion.js";
import { BEST_NAMES, durationLabel } from "./bests_block.js";
import { clock, esc, isNum, number } from "./format.js";
import { t } from "./i18n.js";
import { speedText } from "./sport_units.js";

function table(caption, heads, rows) {
  const cells = (row) => row.map((cell, i) => (i ? `<td class="num">${esc(cell)}</td>` : `<th scope="row">${esc(cell)}</th>`)).join("");
  return `<h3>${esc(caption)}</h3><div class="table-wrap"><table><caption class="visually-hidden">${esc(caption)}</caption>
    <thead><tr>${heads.map((head, i) => `<th scope="col"${i ? ' class="num"' : ""}>${esc(head)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((row) => `<tr>${cells(row)}</tr>`).join("")}</tbody></table></div>`;
}

export function effortsHtml(data, sport) {
  const splits = (data?.fastest_splits || []).filter((s) => isNum(s.seconds) && s.seconds > 0);
  const curve = (data?.power_curve || []).filter((p) => isNum(p.watts) && p.watts > 0);
  if (!splits.length && !curve.length) return "";
  const parts = [];
  const names = [];
  if (splits.length) {
    names.push(t("Pace"));
    parts.push(table(t("Fastest time per distance"), [t("Distance"), t("Time"), t("Pace")], splits.map((s) => [
      BEST_NAMES[s.distance_m] ? t(BEST_NAMES[s.distance_m]) : `${number(s.distance_m)} m`,
      clock(s.seconds),
      speedText(sport, s.distance_m / s.seconds),
    ])));
  }
  if (curve.length) {
    names.push(t("Power"));
    parts.push(table(t("Best average power per duration"), [t("Duration"), t("Best power")], curve.map((p) => [
      durationLabel(p.seconds),
      `${number(Math.round(p.watts))} W`,
    ])));
  }
  return `<summary>${esc(t("Best efforts"))} ${summarySpan(names.join(" · "))}</summary>${parts.join("")}`;
}
