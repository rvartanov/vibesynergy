// The pieces of a complaint's status that Health → Complaints and Today share (#461, #911):
// its name, a quiet icon for its kind, the trend, and the one-tap "today?" better / same /
// worse, which writes the day's entry in the injury log.
import { post } from "./api.js";
import { iconSvg } from "./ds_icons.js";
import { complaintTitle, esc, isNum } from "./format.js";
import { N, t } from "./i18n.js";

const KINDS = { niggle: N("Niggle"), injury: N("Injury"), illness: N("Illness"), pain: N("Pain") };
const TRENDS = {
  better: { glyph: "↘", label: N("better") },
  same: { glyph: "→", label: N("same") },
  worse: { glyph: "↗", label: N("worse") },
};
const COURSE = { better: "better", same: "stable", worse: "worse" };

export const isIllness = (item) => item.kind === "illness";
export const titleOf = (item) => (isIllness(item) ? t(item.title) : complaintTitle(item));

/** A quiet icon with an accessible name: what kind of complaint it is. */
export function kindIcon(item) {
  const name = t(KINDS[item.kind] || item.kind || "");
  return `<span class="complaint-icon" role="img" aria-label="${esc(name)}" title="${esc(name)}">${iconSvg(isIllness(item) ? "battery-charging" : "activity", { size: 18 })}</span>`;
}

/** The trend as a quiet icon with its name; nothing when the trend is not known. */
export function trendHtml(trend) {
  const def = TRENDS[trend];
  if (!def) return "";
  const label = t(def.label);
  return `<span class="complaint-trend ${trend}" role="img" aria-label="${esc(label)}" title="${esc(label)}">${def.glyph}</span>`;
}

/** The "today?" buttons. `chosen` (a course of the log, or null) marks today's answer. */
export function todayButtonsHtml({ chosen = undefined, name = "" } = {}) {
  const label = name ? `${name}: ${t("How is it today?")}` : t("How is it today?");
  const pressed = (kind) => (chosen === undefined ? "" : ` aria-pressed="${chosen === COURSE[kind]}"`);
  return `<div class="complaint-today" role="group" aria-label="${esc(label)}"><span class="sub">${esc(t("today?"))}</span>
        ${Object.keys(COURSE).map((kind) => `<button class="btn small" type="button" data-today="${kind}"${pressed(kind)}>${esc(t(kind))}</button>`).join("")}</div>`;
}

/** Log "better / same / worse today"; the score of the last entry carries on. */
export function saveToday(item, kind) {
  return post("diary/injury", {
    injury_id: item.id,
    course: COURSE[kind],
    ...(isNum(item.latest_pain) ? { pain: item.latest_pain } : {}),
  });
}
