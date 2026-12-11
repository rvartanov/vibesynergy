// Plan against done as bars: the one way the calendar shows progress, in the week view, on
// the "This week" tile of Today and under the month (week_view.js, pages/schedule.js). A row
// per sport and a total first: the sport's icon, a track whose fill is what was done, a tick
// where the plan says you should be by now, hatching when behind, and the hours as text
// ("3.5 / 5 h") with a status icon. Colour is never the only channel. `compact` is the same
// row at a smaller size where space is tight (the month on a phone); the encoding does not
// change. Every row has one accessible sentence; a row is a button when `filter` is given
// (a tap filters the days to that sport), else a plain image with the same name.
import { esc, number } from "./format.js";
import { N, t } from "./i18n.js";
import { sportIcon, sportKey, sportLabel } from "./symbols.js";
import { calIcon, statusIcon } from "./calendar_icons.js";

const SPORT_STATE = { ahead: N("ahead of schedule"), on_track: N("on schedule"), behind: N("behind schedule") };

const hours = (seconds) => number((seconds || 0) / 3600, 1);

/** The sports that have something planned this week. */
export const sportsWithPlan = (progress) => (progress?.sports || []).filter((s) => (s.goal_s || 0) > 0);

function rowHtml(s, { filter, interactive, total = false }) {
  const goal = s.goal_s || 0;
  const done = s.done_s || 0;
  const expected = s.expected_s || 0;
  const scale = Math.max(goal, done, 1);
  const fill = Math.min(100, (done / scale) * 100).toFixed(1);
  const tick = Math.min(100, (expected / scale) * 100).toFixed(1);
  const behind = s.state === "behind";
  const name = total ? t("Total") : sportLabel(s.family);
  const label = [
    t("{sport}: {done} of {total} h done, {expected} h expected by now", { sport: name, done: hours(done), total: hours(goal), expected: hours(expected) }),
    s.state ? t(SPORT_STATE[s.state]) : "",
  ].filter(Boolean).join(", ");
  const icon = total ? `<span class="wv-sigma" aria-hidden="true">Σ</span>` : `<span class="sport-icon" aria-hidden="true">${sportIcon(sportKey(s.family))}</span>`;
  const mark = behind ? statusIcon("behind") : s.state ? calIcon("done", t(SPORT_STATE[s.state]), { cls: "cal-status is-ok" }) : "";
  const body = `${icon}<span class="wv-track" aria-hidden="true"><span class="wv-fill" style="width:${fill}%"></span><span class="wv-tick" style="left:${tick}%"></span></span>
    <span class="wv-num">${mark}<span>${esc(t("{done} / {total} h", { done: hours(done), total: hours(goal) }))}</span></span>`;
  const state = s.state ? ` data-state="${esc(s.state)}"` : "";
  if (total || !interactive) {
    const key = total ? "" : ` data-sport="${esc(sportKey(s.family))}"`;
    return `<li><span class="wv-sport${total ? " is-total" : ""}"${key}${state} role="img" aria-label="${esc(label)}">${body}</span></li>`;
  }
  const key = sportKey(s.family);
  return `<li><button type="button" class="wv-sport" data-wv-filter="${esc(key)}" data-sport="${esc(key)}"${state} aria-pressed="${filter === key}" aria-label="${esc(label)}">${body}</button></li>`;
}

/** The key line: what the fill, the tick and the hatching mean. */
export function barsKeyHtml() {
  return `<p class="sub wv-key"><span class="wv-key-fill" aria-hidden="true"></span> ${esc(t("done"))} <span class="wv-key-tick" aria-hidden="true"></span> ${esc(t("where you would be now"))} <span class="wv-key-hatch" aria-hidden="true"></span> ${esc(t("hatched: behind"))}</p>`;
}

/**
 * The bars of one week: the total row, then a row per sport with a plan. Empty without a plan.
 * `filter` (a sport key or "") makes the rows buttons; `compact` the smaller size; `key` adds
 * the key line (once per page where several weeks are shown); `label` names the list.
 */
export function planBarsHtml(progress, { filter = null, compact = false, key = true, label = "" } = {}) {
  const sports = sportsWithPlan(progress);
  if (!sports.length) return "";
  const interactive = filter !== null;
  const rows = [rowHtml(progress.totals || {}, { filter, interactive, total: true }), ...sports.map((s) => rowHtml(s, { filter, interactive }))].join("");
  return `<ul class="plain wv-sports${compact ? " is-compact" : ""}" aria-label="${esc(label || t("Plan against done"))}">${rows}</ul>${key ? barsKeyHtml() : ""}`;
}
