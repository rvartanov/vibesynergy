// The chat's quiet icon for full AI mode (#844), apart from full_ai.js so the chat stays light.
import { iconSvg } from "./ds_icons.js";
import { t } from "./i18n.js";

/** The quiet icon in the chat while the mode is on: a link to its settings. */
export function fullAiMark(state) {
  const away = state === "away";
  const text = away ? t("Full AI mode is on, but your AI coach is away") : t("Full AI mode is on");
  const link = document.createElement("a");
  link.className = `full-ai-mark${away ? " is-away" : ""}`;
  link.href = "#/coach/settings";
  link.title = text;
  link.setAttribute("aria-label", text);
  link.innerHTML = iconSvg(away ? "triangle-alert" : "activity", { size: 18 });
  return link;
}
