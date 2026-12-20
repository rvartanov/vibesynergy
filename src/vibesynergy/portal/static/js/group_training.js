// Today → "Group training from RunSynergy": a "Training geven" session whose workout can be
// the group schedule from RunSynergy (#235: one time step per block, no target, so you can
// blow the whistle). Nothing changes until "Adopt" is chosen; then
// the plan's normal delivery puts it on the watch. The same proposal shows under Waiting
// for you and on Planning, always with its day, a mark when that has passed and the plan's
// other sessions that day (#113). A group training on a day without that session (an
// optional fixed moment, #275) is offered to add.
import { post } from "./api.js";
import { esc, number, shortDay } from "./format.js";
import { t } from "./i18n.js";

/** Group trainings waiting for a decision: one line to Waiting for you, where you decide
 * (Today and the calendar's current week, #247, #424). */
export function groupWaitingHtml(list) {
  const n = Array.isArray(list) ? list.length : 0;
  if (!n) return "";
  const text = n === 1 ? t("Waiting for you: a group training from RunSynergy") : t("Waiting for you: {n} group trainings from RunSynergy", { n: number(n) });
  return `<p class="sub dash-group-waiting"><a href="#/inbox">${esc(text)}</a></p>`;
}

/** The day it is for, with the start time when there is one: "do 20-11-2026 19:30" (as the server says it). */
export function groupWhen(p) {
  return [shortDay(p.date), p.start].filter(Boolean).join(" ");
}

/** What to weigh before adopting: the day has passed, or the plan already has a session. */
export function groupMarksHtml(p) {
  const marks = [];
  if (p.past) marks.push(`<p class="sub"><span class="chip warning">${esc(t("Passed"))}</span> ${esc(t("This day has passed."))}</p>`);
  const others = (p.same_day || []).map((s) => s.name).filter(Boolean);
  if (others.length) marks.push(`<p class="sub"><span class="chip info">${esc(t("Same day"))}</span> ${esc(t("That day your plan also has {names}.", { names: others.join(", ") }))}</p>`);
  return marks.join("");
}

export function bindGroupTrainings(view) {
  view.querySelectorAll("[data-adopt-group]").forEach((button) => {
    button.addEventListener("click", async () => {
      const box = button.closest("[data-group-training]");
      const status = box?.querySelector("[data-group-status]");
      button.disabled = true;
      if (status) status.textContent = t("Saving…");
      try {
        await post("plan/session/group-training", { session_id: button.dataset.adoptGroup });
        button.remove();
        if (status) status.textContent = t("Adopted. It reaches your watch within a few minutes.");
      } catch (error) {
        button.disabled = false;
        if (status) status.textContent = t(error.message);
      }
    });
  });
}
