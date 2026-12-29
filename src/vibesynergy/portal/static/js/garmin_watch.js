// Are the coming days on the watch? One place for the words the calendar's week view and
// the inbox use (#232), the "no steps" line with its request to the AI coach (#445), the
// summary of "Try again" (#445), and the watch row of the week view (watchRowHtml, #424
// phase c: on the calendar's week and the "This week" tile on Today).

import { post } from "./api.js";
import { shortText, summarySpan } from "./accordion.js";
import { esc, longDate } from "./format.js";
import { N, t } from "./i18n.js";
import { calIcon } from "./calendar_icons.js";

// Why a session is not on Garmin (horizon ``cause``).
export const GARMIN_CAUSES = {
  mirror_refused: N("intervals.icu did not accept it, so it cannot pass it on."),
  copy_off: N("The copy to intervals.icu is off, so nothing passes it on."),
  garmin_refused: N("Garmin did not accept it."),
  sent: N("It was sent, but it is not in Garmin's calendar."),
  not_sent: N("It has not been sent yet."),
  no_steps: N("Not on your watch: this session has no steps."),
};

/** One missing session in a line: what, when and why. */
export function missingText(item, day = longDate(item.date)) {
  const why = GARMIN_CAUSES[item.cause] ? t(GARMIN_CAUSES[item.cause]) : "";
  if (item.cause === "no_steps") return `${t("{title} ({day}):", { title: item.title, day })} ${why}`;
  return [t("Not on your Garmin yet: {title} ({day}).", { title: item.title, day }), why].join(" ").trim();
}

/** The button that asks the AI coach for the steps of a session without them. */
export function askStepsHtml(item) {
  if (item.cause !== "no_steps") return "";
  return ` <button class="btn small" type="button" data-garmin-steps="${esc(item.session_id)}" data-title="${esc(item.title || "")}" data-date="${esc(item.date || "")}">${esc(t("Let the AI coach make the steps"))}</button>`;
}

// The chat opens with the request written out, not sent (the pattern of the events'
// "Let the AI coach adjust it", #424).
async function askSteps(button) {
  const { openChat } = await import("./chat.js");
  await openChat(button);
  const input = document.getElementById("chat-input");
  if (!input || input.closest("[hidden]")) return; // no AI coach yet: the chat says how to set one up
  input.value = t("Make the steps for {title} on {day}, so it reaches my watch.", {
    title: button.dataset.title,
    day: longDate(button.dataset.date),
  });
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
}

export function bindAskSteps(view) {
  view.querySelectorAll("[data-garmin-steps]").forEach((button) => {
    button.addEventListener("click", () => askSteps(button));
  });
}

const SENT = {
  unchanged: N("already on your watch"),
  sending: N("on its way"),
  not_sent: N("not sent"),
};

/** "Try again" in one line, with the sessions that were not sent under Details. */
export function sendReportHtml(sessions) {
  if (!Array.isArray(sessions)) return esc(t("Sent again. It reaches your watch within a few minutes."));
  if (!sessions.length) return esc(t("Nothing to send in the coming days."));
  const counts = {};
  sessions.forEach((s) => { counts[s.status] = (counts[s.status] || 0) + 1; });
  const line = Object.keys(SENT)
    .filter((k) => counts[k])
    .map((k) => `${counts[k]} ${t(SENT[k])}`)
    .join(" · ");
  const left = sessions.filter((s) => s.status === "not_sent");
  const details = left.length
    ? `<details name="plan-send"><summary>${esc(t("Details"))}</summary><ul class="plain">${left
      .map((s) => `<li>${esc(`${s.title} (${longDate(s.date)}): ${s.reason || ""}`)}</li>`)
      .join("")}</ul></details>`
    : "";
  return `${esc(line)}${details}`;
}

// The card. Null without a plan or without a connected Garmin (the server leaves it out):
// then there is nothing to check. Each missing session says why (#232), with the service's
// own words under Details, and "Try again" sends the plan to intervals.icu and Garmin now and
// says per session what it did (#445). A session without steps asks the AI coach for them
// (#445). A session changed minutes ago is on its way: a quiet line, not something to check.
function missingHtml(item) {
  const details = item.error
    ? `<details name="plan-missing"><summary>${esc(t("Details"))} ${summarySpan(shortText(item.error))}</summary><p class="sub">${esc(item.error)}</p></details>`
    : "";
  return `<li>${esc(missingText(item))}${askStepsHtml(item)}${details}</li>`;
}

/** The watch check in the week view (#424 phase c): nothing when all is well; else one
 * closed line "Watch: n to check" that opens on what to check and how to fix it. */
export function watchRowHtml(h) {
  if (!h || h.has_plan === false) return "";
  const rows = [
    ...(h.missing || []).map(missingHtml),
    ...(h.duplicates || []).map((i) => `<li>${esc(t("Twice on your Garmin: {title} ({day}).", { title: i.title, day: longDate(i.date) }))}</li>`),
    ...(h.outdated || []).map((i) => `<li>${esc(t("Old version on your Garmin: {title} ({day}).", { title: i.title, day: longDate(i.date) }))}</li>`),
    ...(h.fill?.behind
      ? [`<li>${esc(h.fill.resumes && h.fill.planned_through
        ? t("Nothing is planned between {start} and {day}. Ask your AI coach to fill the days between.", { start: longDate(h.fill.planned_through), day: longDate(h.fill.resumes) })
        : h.fill.resumes
        ? t("Nothing is planned until {day}. Ask your AI coach to fill the days before it.", { day: longDate(h.fill.resumes) })
        : h.fill.planned_through
        ? t("Your plan runs only to {day}. Ask your AI coach to fill it up to {end}.", { day: longDate(h.fill.planned_through), end: longDate(h.through) })
        : t("Nothing is planned for the coming days. Ask your AI coach to fill your plan up to {end}.", { end: longDate(h.through) }))}</li>`]
      : []),
  ];
  if (!rows.length) return "";
  const pending = (h.pending || []).map((i) => `<li>${esc(t("On its way to your Garmin: {title} ({day}).", { title: i.title, day: longDate(i.date) }))}</li>`);
  const retry = (h.missing || []).length || (h.outdated || []).length
    ? `<p><button class="btn" type="button" data-garmin-retry>${esc(t("Try again"))}</button></p>
      <div class="sub" role="status" data-garmin-retry-status></div>`
    : "";
  return `<details class="wv-attn wv-watch" name="wv-attn" data-wv-watch><summary>${calIcon("no_watch", t("Not on your watch"))} ${esc(t("Watch: {n} to check", { n: rows.length }))}</summary>
    <ul class="plain">${rows.join("")}</ul>
    ${pending.length ? `<ul class="plain sub">${pending.join("")}</ul>` : ""}
    ${retry}
  </details>`;
}

/** "Try again": queue the copy to intervals.icu and the delivery to Garmin now. */
export function bindWatchRetry(view) {
  const button = view.querySelector("[data-garmin-retry]");
  const status = view.querySelector("[data-garmin-retry-status]");
  if (!button || !status) return;
  button.addEventListener("click", async () => {
    button.disabled = true;
    status.textContent = t("Sending…");
    try {
      const done = await post("garmin/deliver_now", {});
      status.innerHTML = sendReportHtml(done?.data?.sessions);
    } catch {
      status.textContent = t("Something went wrong. Try again.");
    }
    button.disabled = false;
  });
}
