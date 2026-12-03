// Settings' tabs (#/settings/<theme>), shared by the Settings page and the AI coach's settings
// and tasks, which open from Settings → AI coach (#247) while they still live at
// #/coach/settings and #/coach/tasks.
import { esc } from "./format.js";
import { N, t } from "./i18n.js";

export const THEMES = [
  ["sources", N("Sources")],
  ["sync", N("Publishing and sync")],
  ["alerts", N("Alerts")],
  ["sharing", N("Sharing")],
  ["account", N("Account")],
  ["system", N("System")],
];
// Not a theme of the Settings page: a link to the AI coach's own pages.
const AI_COACH = ["coach", N("AI coach"), "#/coach/settings"];

export function settingsTabsHtml(current) {
  return `<nav class="tabs settings-nav" aria-label="${esc(t("Settings"))}">${[...THEMES, AI_COACH]
    .map(([id, label, href]) => `<a class="btn" href="${href || `#/settings/${id}`}"${id === current ? ' aria-current="page"' : ""}>${esc(t(label))}</a>`)
    .join("")}</nav>`;
}

/** Settings → AI coach: the head, Settings' tabs and the two pages, Settings and Tasks. */
export function aiCoachHeadHtml(current) {
  const pages = [["settings", t("Settings")], ["tasks", t("Tasks")]];
  return `<div class="page-head settings-head"><div><p class="settings-caption">${esc(t("Settings"))}</p><h1>${esc(t(AI_COACH[1]))}</h1></div></div>
    ${settingsTabsHtml("coach")}
    <nav class="tabs settings-subnav" aria-label="${esc(t(AI_COACH[1]))}">${pages
      .map(([id, label]) => `<a href="#/coach/${id}"${id === current ? ' aria-current="page"' : ""}>${esc(label)}</a>`)
      .join("")}</nav>`;
}

export const aiCoachTitle = () => t(AI_COACH[1]);
