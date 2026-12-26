// What the app says when a provider gave an error and the fallback model took over (#1062):
// under the answer in the chat and among the notices a plain line, with the names of the
// models behind a tap; the run log names them at once.
import { esc, userDateTime } from "./format.js";
import { N, t } from "./i18n.js";

const WHY = {
  limit: N("the usage limit is reached"),
  busy: N("too busy, or over its limit"),
  access: N("the key or sign-in was refused"),
  unreachable: N("no answer"),
  error: N("something went wrong there"),
};

/** One plain line of a stored fallback ({from, to, why}), without names. */
export function fallbackLine({ why }) {
  return t("Your AI coach's provider gave an error ({why}); the fallback model took over.", { why: t(WHY[why] || WHY.error) });
}

/** The same with both models; `named` says how one is called (the run log adds its provider). */
export function fallbackText({ from, to, why }, named = ({ model }) => model) {
  return t("{from} gave an error ({why}). {to} took over.", { from: named(from), why: t(WHY[why] || WHY.error), to: named(to) });
}

/** What the provider said more, one short sentence each. */
export function fallbackMore({ code, resets_at: resets, retried, paid }) {
  return [
    resets ? t("The limit starts again on {moment}.", { moment: userDateTime(resets) }) : "",
    code?.startsWith("subscription_sharing_usage_limit") ? t("The provider can limit each linked app apart from your plan. Look at the usage page of your account there.") : "",
    retried ? t("It was asked twice.") : "",
    paid ? t("The fallback model is paid per use.") : "",
    code ? t("The provider's code: {code}", { code }) : "",
  ].filter(Boolean);
}

/** The plain line; the names, and what `more` adds, are behind a tap. */
export function fallbackHtml(item, group, { line = "", more = "" } = {}) {
  return `<details class="collapsible model-fallback" name="${esc(group)}"><summary>${esc(fallbackLine(item))}${line ? ` ${esc(line)}` : ""}</summary><p class="sub">${esc([fallbackText(item), ...fallbackMore(item)].join(" "))}</p>${more}</details>`;
}
