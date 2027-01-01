// The icon language of the calendar views (#424 phase c, #459): a calendar item shows its
// kind (a colour bar plus a small icon), where it came from (a calm icon) and its status as
// icons only, each with an accessible name and a tooltip; the words are in the item sheet.
// Shapes after Lucide (ISC licence), inline SVG.
import { esc } from "./format.js";
import { N, t } from "./i18n.js";
import { kindLabel } from "./calendar_kinds.js";
import { ICONS } from "./ds_icons.js";

const NOTE = '<path d="M16 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V8Z"/><path d="M15 3v4a2 2 0 0 0 2 2h4"/>';
const SHAPES = {
  workout: ICONS.activity,
  race: ICONS.flag,
  coaching_session: '<path d="m3 11 18-5v12L3 14v-3z"/><path d="M11.6 16.8a3 3 0 1 1-5.8-1.6"/>',
  group_training: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
  camp: '<path d="M3.5 21 14 3M20.5 21 10 3M15.5 21 12 15l-3.5 6M2 21h20"/>',
  tocht: '<path d="m8 3 4 8 5-5 5 15H2L8 3z"/>',
  unavailable: '<circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/>',
  other: NOTE,
  plan: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18M9 16l2 2 4-4"/>',
  own: '<circle cx="12" cy="8" r="5"/><path d="M20 21a8 8 0 0 0-16 0"/>',
  runsynergy: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  coach: '<path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/>',
  key: '<path d="m15.5 7.5 2.3 2.3a1 1 0 0 0 1.4 0l2.1-2.1a1 1 0 0 0 0-1.4L19 4"/><path d="m21 2-9.6 9.6"/><circle cx="7.5" cy="15.5" r="5.5"/>',
  done: '<path d="M20 6 9 17l-5-5"/>',
  waiting: '<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3M12 17h.01"/>',
  no_watch: '<circle cx="12" cy="12" r="6"/><path d="M12 10v2M12 14h.01M16.13 7.66l-.81-4.05a2 2 0 0 0-2-1.61h-2.68a2 2 0 0 0-2 1.61l-.78 4.05M7.88 16.36l.8 4a2 2 0 0 0 2 1.61h2.72a2 2 0 0 0 2-1.61l.81-4.05"/>',
  behind: ICONS["triangle-alert"],
  changed: '<path d="M5 9c2.5-3 4.5-3 7 0s4.5 3 7 0M5 15c2.5-3 4.5-3 7 0s4.5 3 7 0"/>',
  skipped: '<circle cx="12" cy="12" r="10"/><path d="M8 12h8"/>',
  moved: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  missed: '<path d="M18 6 6 18M6 6l12 12"/>',
  optional: '<circle cx="12" cy="12" r="9" stroke-dasharray="4 3"/>',
  extra: '<path d="M12 5v14M5 12h14"/>',
  twice: '<rect x="8" y="8" width="14" height="14" rx="2"/><path d="M4 16a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2"/>',
  info: ICONS.info,
};

/** Where an item came from: the plan, yourself, RunSynergy or the AI coach. */
export const ORIGIN_LABELS = { plan: N("From your plan"), own: N("Added by you"), runsynergy: N("From RunSynergy"), coach: N("From your AI coach") };
/** An item's status as an icon. */
export const STATUS_LABELS = { done: N("Done"), waiting: N("Waiting for you"), no_watch: N("Not on your watch"), behind: N("Behind schedule"), missed: N("Missed"), skipped: N("Skipped"), moved: N("Workout moved to another day") };

/** A key workout of the plan (#609): one quiet key, in every view that shows a planned session. */
export const KEY_LABEL = N("Key workout");
/** The second record of a session, such as one ride from two devices: it is in no total. */
export const TWICE_LABEL = N("Recorded twice, counted once");

function svg(shape, size) {
  return `<svg class="ds-i" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${shape}</svg>`;
}

/** One icon with its name for a screen reader and as a tooltip. */
export function calIcon(name, label, { cls = "", size = 14, hidden = false } = {}) {
  const shape = SHAPES[name] || SHAPES.other;
  // Beside its own words the icon is decoration: hidden from a screen reader.
  if (hidden) return `<span class="cal-ic${cls ? ` ${cls}` : ""}" data-icon="${esc(name)}" aria-hidden="true">${svg(shape, size)}</span>`;
  return `<span class="cal-ic${cls ? ` ${cls}` : ""}" data-icon="${esc(name)}" role="img" aria-label="${esc(label)}" title="${esc(label)}">${svg(shape, size)}</span>`;
}

export const kindIcon = (kind) => calIcon(SHAPES[kind] ? kind : "other", kindLabel(kind), { cls: "cal-kind" });
export const originIcon = (origin) => (ORIGIN_LABELS[origin] ? calIcon(origin, t(ORIGIN_LABELS[origin]), { cls: "cal-origin" }) : "");
/** The key mark of a key session, else nothing; `size` for a tight line. */
export const keyIcon = (isKey, size = 14) => (isKey ? calIcon("key", t(KEY_LABEL), { cls: "cal-key", size }) : "");
export const twiceIcon = (twice) => (twice ? calIcon("twice", t(TWICE_LABEL), { cls: "cal-twice" }) : "");
export const statusIcon = (status) => (STATUS_LABELS[status] ? calIcon(status, t(STATUS_LABELS[status]), { cls: `cal-status is-${status}` }) : "");

/** The legend behind the ⓘ next to the week's head: every icon with its name. */
export function iconLegendHtml() {
  const row = (icon, name) => `<li>${icon} ${esc(name)}</li>`;
  const kinds = ["workout", "coaching_session", "group_training", "race", "unavailable", "camp", "other"].map((k) => row(kindIcon(k), kindLabel(k)));
  const origins = Object.keys(ORIGIN_LABELS).map((o) => row(originIcon(o), t(ORIGIN_LABELS[o])));
  const marks = [row(calIcon("key", t(KEY_LABEL), { cls: "cal-key" }), t(KEY_LABEL)), row(twiceIcon(true), t(TWICE_LABEL))];
  const states = Object.keys(STATUS_LABELS).map((s) => row(statusIcon(s), t(STATUS_LABELS[s])));
  return `<details class="wv-legend" name="wv-attn"><summary>${calIcon("info", "", { hidden: true })} <span class="sub">${esc(t("What the icons mean"))}</span></summary>
    <ul class="plain wv-legend-list">${[...kinds, ...origins, ...marks, ...states].join("")}</ul></details>`;
}
