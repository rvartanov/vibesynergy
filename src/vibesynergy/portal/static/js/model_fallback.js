// What the app says when a provider gave an error and the fallback model took over (#1062):
// under the answer in the chat, among the notices and in the run log.
import { N, t } from "./i18n.js";

export const PROVIDER_NAMES = { anthropic: "Anthropic (Claude)", openai: "OpenAI", google: "Google (Gemini)", xai: "xAI (Grok)", openrouter: "OpenRouter", local: N("Local server") };

const WHY = {
  busy: N("too busy, or over its limit"),
  access: N("the key or sign-in was refused"),
  unreachable: N("no answer"),
  error: N("something went wrong there"),
};

const named = ({ provider, model }) => `${t(PROVIDER_NAMES[provider] || provider)} · ${model}`;

/** One plain line of a stored fallback ({from, to, why}). */
export function fallbackText({ from, to, why }) {
  return t("{from} gave an error ({why}). {to} took over.", { from: named(from), why: t(WHY[why] || WHY.error), to: named(to) });
}
