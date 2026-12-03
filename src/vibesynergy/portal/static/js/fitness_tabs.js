// The head of Training → Zones & thresholds, Form and Performance (#247): the page title is
// the tab's name in the menu. The tabs themselves are the shell's (nav.js).
import { esc } from "./format.js";
import { N, t } from "./i18n.js";

const FITNESS_TABS = [
  ["", N("Zones & thresholds")],
  ["form", N("Form")],
  ["bests", N("Performance")],
];

export function fitnessHeadHtml(current, intro = "") {
  const label = (FITNESS_TABS.find(([id]) => id === current) || FITNESS_TABS[0])[1];
  return `<div class="page-head"><div><h1>${esc(t(label))}</h1>${intro ? `<div class="sub">${esc(intro)}</div>` : ""}</div></div>`;
}
