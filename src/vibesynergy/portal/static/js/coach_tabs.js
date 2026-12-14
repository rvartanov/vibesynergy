// The head every Coach page shares. The tabs are the shell's (nav.js, #247): Messages ·
// Conversations · Memory · Log. The page title is the tab's name in the menu. The AI coach's
// settings, tasks and prompts are one page, Settings → AI coach (#463).
import { esc } from "./format.js";
import { N, t } from "./i18n.js";
import { aiCoachHeadHtml, aiCoachTitle } from "./settings_tabs.js";

const COACH_TITLES = {
  "": N("Messages"),
  chats: N("Conversations"),
  prompts: N("Coach prompts"),
  memory: N("Memory"),
  log: N("Log"),
  tasks: N("Tasks"), // in a shared view, which has no Settings
};
const SETTINGS_PAGES = new Set(["settings"]);

export function coachTabLabel(id) {
  return COACH_TITLES[id] ? t(COACH_TITLES[id]) : t("Coach");
}

/** The head of a Coach page without its body: the h1 (and an intro). */
export function coachHeadHtml(tab, { heading, intro = "" } = {}) {
  const title = heading || coachTabLabel(tab);
  return `<div class="page-head"><div><h1>${esc(title)}</h1>${intro ? `<p class="sub">${esc(intro)}</p>` : ""}</div></div>`;
}

// Head and an empty body for one tab. `heading` defaults to the tab's own name.
export function coachShell(view, tab, { heading, intro = "", share = null } = {}) {
  if (SETTINGS_PAGES.has(tab) && !share) {
    document.title = `${aiCoachTitle()} · ${t("Settings")} · VibeSynergy`;
    view.innerHTML = `${aiCoachHeadHtml()}${intro ? `<p class="sub">${esc(intro)}</p>` : ""}
      <div data-coach-tab></div>`;
    return view.querySelector("[data-coach-tab]");
  }
  const title = heading || coachTabLabel(tab);
  document.title = `${title} · ${t("Coach")} · VibeSynergy`;
  view.innerHTML = `${coachHeadHtml(tab, { heading, intro })}
    <div data-coach-tab></div>`;
  return view.querySelector("[data-coach-tab]");
}
