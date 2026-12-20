// The week's "target vs. feasible" line (#679 P04): one quiet line under the week header when
// the hours target is not what the week can hold, with a small icon and a name, three choices
// and the five numbers behind a native "Details" disclosure. Nothing shows when target and
// range agree, for a week the athlete left as it is, or for a race week (the server leaves
// those out of `hours_detail`). The change that fits (a day added, shorter sessions) goes to
// the AI coach in the chat; the target moves to the nearest limit as one revision with undo;
// "leave it" is remembered for the week. Every button is at least 44 px high; they sit in one
// row of three at 375 px and stack in a column at 320 px (design.css, .wv-hours).
import { post } from "./api.js";
import { esc, hoursMinutes, longDate } from "./format.js";
import { t } from "./i18n.js";
import { calIcon } from "./calendar_icons.js";

const SLACK_MIN = 5;
const minutes = (value) => hoursMinutes(value * 60);

/** The sentence: the conclusion first, the numbers as meaning. */
export function hoursSentence(detail) {
  if (detail.reason === "minima_above_target") {
    return t("Your target is {target}; the sessions take at least {least} together.", { target: minutes(detail.target_min), least: minutes(detail.feasible_min) });
  }
  return t("Your target is {target}; with your days {most} fit.", { target: minutes(detail.target_min), most: minutes(detail.feasible_max) });
}

function reasonText(detail) {
  if (detail.reason === "minima_above_target") {
    return t("No session can be shorter than its minimum in the knowledge base; together the minimums are {least}.", { least: minutes(detail.feasible_min) });
  }
  return t("No session can be longer than its maximum in the knowledge base; together the maximums are {most}.", { most: minutes(detail.feasible_max) });
}

function detailsHtml(detail) {
  const range = detail.feasible_max == null ? t("from {least}, no upper limit", { least: minutes(detail.feasible_min) }) : t("{least} to {most}", { least: minutes(detail.feasible_min), most: minutes(detail.feasible_max) });
  const rows = [
    [t("Target"), minutes(detail.target_min)],
    [t("Feasible"), range],
    [t("Counted"), minutes(detail.counted_min)],
    [t("Not counted"), minutes(detail.non_counting_min)],
  ];
  return `<details class="wv-hours-details" name="wv-hours-details"><summary class="sub">${esc(t("Details"))}</summary>
    <dl class="wv-hours-list">${rows.map(([name, value]) => `<dt>${esc(name)}</dt><dd>${esc(value)}</dd>`).join("")}</dl>
    <p class="sub">${esc(reasonText(detail))}</p></details>`;
}

/** The line without its choices, for a revision's before and after (the choices belong to the
 * week itself): the sentence and the numbers behind "Details"; "" when the week agrees. */
export function hoursInfoHtml(detail) {
  if (!detail || !detail.reason) return "";
  return `<div class="wv-hours" data-hours-info><p class="wv-hours-text">${calIcon("behind", t("Target and week do not agree"), { cls: "wv-hours-ic" })} <span>${esc(hoursSentence(detail))}</span></p>${detailsHtml(detail)}</div>`;
}

function button(choice, label, why = "") {
  if (!why) return `<button class="btn small" type="button" data-hours-choice="${choice}">${esc(label)}</button>`;
  const id = `hours-why-${choice}`;
  return `<span class="wv-hours-off"><button class="btn small" type="button" aria-disabled="true" aria-describedby="${id}" data-hours-off="${choice}">${esc(label)}</button><span class="sub" id="${id}">${esc(why)}</span></span>`;
}

/**
 * The line for the week `start`, or "". `detail`: the week's `hours_detail` from the plan page;
 * `freeDay`: a coming day without a session; `coach`: the AI coach can be talked to;
 * `notice`: what the last choice did, with its revision to undo.
 */
export function hoursLineHtml(detail, { freeDay = false, coach = false, notice = null } = {}) {
  if (notice) {
    return `<p class="wv-hours" data-hours-line data-state="done" role="status">${calIcon("done", t("Target and week agree"), { cls: "wv-hours-ic" })}
      <span>${esc(notice.text)}</span>${notice.revision ? ` <button class="linkish" type="button" data-hours-undo="${esc(String(notice.revision))}">${esc(t("Undo"))}</button>` : ""}</p>`;
  }
  if (!detail || !detail.reason || detail.kept) return "";
  const more = detail.reason === "maxima_below_target";
  const noCoach = coach ? "" : t("An AI coach is needed for this.");
  const fit = more
    ? button("fit-day", t("Add a day"), noCoach || (freeDay ? "" : t("No free day this week.")))
    : button("fit-short", t("Shorter sessions"), noCoach || (detail.counted_min <= detail.feasible_min + SLACK_MIN ? t("The sessions are already as short as they can be.") : ""));
  const target = button("target", more ? t("Lower the target") : t("Raise the target"), detail.target_to == null ? t("This week has no hours per sport to change.") : "");
  return `<div class="wv-hours" data-hours-line data-reason="${esc(detail.reason)}">
    <p class="wv-hours-text">${calIcon("behind", t("Target and week do not agree"), { cls: "wv-hours-ic" })} <span>${esc(hoursSentence(detail))}</span></p>
    <div class="wv-hours-choices" role="group" aria-label="${esc(t("What do you want to do?"))}">${fit}${target}${button("keep", t("Leave it"))}</div>
    ${detailsHtml(detail)}</div>`;
}

/** What the coach is asked when the athlete picks the change that fits. */
export function fitRequest(choice, start, detail) {
  const date = longDate(start);
  return choice === "fit-day"
    ? t("Add a training day to the week of {date}, so my hours target of {target} fits.", { date, target: minutes(detail.target_min) })
    : t("Shorten the sessions of the week of {date}, so they fit my hours target of {target}.", { date, target: minutes(detail.target_min) });
}

/** What was done, in a sentence, once the target moved. */
export function doneText(detail, targetMin) {
  return t("Target of this week is now {target} (was {was}).", { target: minutes(targetMin), was: minutes(detail.target_min) });
}

/** Carry out a pick that changes data: "target" or "keep". Resolves with the server's answer. */
export const choose = (start, choice) => post("plan/week/hours-choice", { monday: start, choice });
export const undo = (revision) => post(`plan/revisions/${revision}/revert`, {});
