// The way to the ready-made plans, from every place where the plan builder cannot make a plan
// because there is no race: the builder form and the preview dialog.
import { esc } from "./format.js";
import { t } from "./i18n.js";

/** Why the builder makes no plan without a race, with the link to the ready-made plans (html). */
export function noRaceHtml() {
  return `${esc(t("The plan builder makes plans toward a race. Without a race, take a ready-made plan for running or cycling: it starts on the day you choose."))}
    <a href="#/planning/builder?ready=1" data-ready-link>${esc(t("Choose a ready-made plan"))}</a>`;
}

/** Open the ready-made plans on this page; false when they are not on it (follow the link). */
export function openReady(root = document) {
  const goal = root.querySelector("[data-plan-form] input[data-ready-goal]"); // the one plan form
  if (goal) {
    goal.click();
    goal.focus();
    return true;
  }
  const part = root.querySelector("details[data-ready]");
  if (!part) return false;
  part.open = true;
  part.scrollIntoView({ block: "start" });
  part.querySelector("summary").focus({ preventScroll: true });
  return true;
}
