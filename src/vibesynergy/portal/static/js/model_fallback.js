// What the app says when a provider gave an error and the fallback model took over (#1062):
// under the answer in the chat and among the notices a plain line, with the names of the
// models behind a tap; the run log names them at once.
import { esc } from "./format.js";
import { N, t } from "./i18n.js";

export const PROVIDER_NAMES = { anthropic: "Anthropic (Claude)", openai: "OpenAI", google: "Google (Gemini)", xai: "xAI (Grok)", openrouter: "OpenRouter", local: N("Local server") };

const WHY = {
  busy: N("too busy, or over its limit"),
  access: N("the key or sign-in was refused"),
  unreachable: N("no answer"),
  error: N("something went wrong there"),
};

const named = ({ provider, model }) => `${t(PROVIDER_NAMES[provider] || provider)} · ${model}`;

/** One plain line of a stored fallback ({from, to, why}), without names. */
export function fallbackLine({ why }) {
  return t("Your AI coach's provider gave an error ({why}); the fallback model took over.", { why: t(WHY[why] || WHY.error) });
}

/** The same with the names of both models. */
export function fallbackText({ from, to, why }) {
  return t("{from} gave an error ({why}). {to} took over.", { from: named(from), why: t(WHY[why] || WHY.error), to: named(to) });
}

/** The plain line; the names, and what `more` adds, are behind a tap. */
export function fallbackHtml(item, group, { line = "", more = "" } = {}) {
  return `<details class="collapsible model-fallback" name="${esc(group)}"><summary>${esc(fallbackLine(item))}${line ? ` ${esc(line)}` : ""}</summary><p class="sub">${esc(fallbackText(item))}</p>${more}</details>`;
}
