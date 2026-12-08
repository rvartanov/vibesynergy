// Are the coming days on the watch? One place for the words the Planning page and the
// inbox use (#232), the "no steps" line with its request to the AI coach (#445), and the
// summary of "Try again" (#445).

import { esc, longDate } from "./format.js";
import { N, t } from "./i18n.js";

// Why a session is not on Garmin (horizon ``cause``).
export const GARMIN_CAUSES = {
  mirror_refused: N("intervals.icu did not accept it, so it cannot pass it on."),
  garmin_refused: N("Garmin did not accept it."),
  sent: N("It was sent; it shows here after the next Garmin sync."),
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
