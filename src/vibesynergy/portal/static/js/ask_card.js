// Under an answer that asks for a yes to something the chat does in the app (chat_app.py): the
// action with its values, as they are stored. The yes carries out exactly this, whatever the
// AI coach wrote above it. Everything is set as text.
import { userDate } from "./format.js";
import { t } from "./i18n.js";

const DAY = /^\d{4}-\d{2}-\d{2}$/;

const shown = (value) => (typeof value !== "string" ? JSON.stringify(value) : DAY.test(value) ? userDate(value) : value);

/** The values as lines, "change.set.weeks: other"; nested ones with their path. */
export function askLines(params, path = "") {
  return Object.entries(params || {}).flatMap(([key, value]) => {
    const name = path ? `${path}.${key}` : key;
    if (value && typeof value === "object" && Object.keys(value).length && !Array.isArray(value)) return askLines(value, name);
    return [`${name}: ${shown(value)}`];
  });
}

/** The cards of an answer's questions: normally one. The same question twice is one card. */
export function askCards(tools) {
  const asked = new Map((tools || []).filter((item) => item.ask).map((item) => [JSON.stringify(item.ask), item.ask]));
  return [...asked.values()].map((ask) => {
    const card = document.createElement("section");
    card.className = "fn-card";
    card.dataset.chatAsked = ask.action;
    const line = document.createElement("p");
    line.textContent = t("Your yes carries this out: {what}", { what: ask.label ? t(ask.label) : ask.action });
    card.append(line);
    const lines = askLines(ask.params);
    if (lines.length) {
      const text = document.createElement("pre");
      text.className = "publication-description";
      text.textContent = lines.join("\n");
      text.tabIndex = 0;
      text.setAttribute("role", "region");
      text.setAttribute("aria-label", t("What exactly is carried out"));
      card.append(text);
    }
    return card;
  });
}
