// Toggle chips (#270, #382): compact choices as buttons with aria-pressed in a fieldset with
// its legend. One shared component for the plan builder and the forms of the chat's
// functions. Weekdays by default (Ma … Zo, the full name for a screen reader) with "No
// preference"; `values` gives other choices ([value, short, full]); `none: null` leaves the
// "none" chip out; `min` and `max` bound how many may be on; `single` makes it one choice.
// A value's fourth item marks a choice that stands alone (it turns the others off); a chip
// with aria-disabled is greyed with its reason (`data-why`, said when it is clicked).
import { esc, weekdayName } from "./format.js";
import { N, t } from "./i18n.js";

export const DAYS = [N("Monday"), N("Tuesday"), N("Wednesday"), N("Thursday"), N("Friday"), N("Saturday"), N("Sunday")];

export function shortWeekday(day) {
  const name = weekdayName(day); // day 0 is Monday
  return name.charAt(0).toUpperCase() + name.slice(1);
}

export function chipsHtml(key, chosen, { legend, none = N("No preference"), hint = "", values = null, hideLegend = false, max = 0, min = 0, single = false } = {}) {
  const picked = new Set((chosen || []).map(String));
  const items = values || DAYS.map((d, i) => [String(i), shortWeekday(i), t(d)]);
  const hintId = hint ? `chips-${key}-hint` : "";
  const chips = items.map(([v, short, full, alone]) => `<button type="button" class="day-chip" data-chip-value="${esc(v)}"${alone ? " data-chip-alone" : ""} aria-pressed="${picked.has(v)}">${short === full ? esc(short) : `<span aria-hidden="true">${esc(short)}</span><span class="visually-hidden">${esc(full)}</span>`}</button>`).join("");
  const noneChip = none === null ? "" : `<button type="button" class="day-chip day-chip-none" data-chip-none aria-pressed="${!picked.size}">${esc(t(none))}</button>`;
  return `<fieldset class="day-chips" data-chips="${esc(key)}"${max ? ` data-chips-max="${max}"` : ""}${min ? ` data-chips-min="${min}"` : ""}${single ? " data-chips-single" : ""}${hintId ? ` aria-describedby="${hintId}"` : ""}><legend${hideLegend ? ' class="visually-hidden"' : ""}>${esc(legend)}</legend>${hint ? `<p class="sub field-help" id="${hintId}">${esc(hint)}</p>` : ""}
    <div class="chip-row">${chips}${noneChip}</div></fieldset>`;
}

export function chipValues(root, key) {
  return [...root.querySelectorAll(`[data-chips="${key}"] [data-chip-value][aria-pressed="true"]`)].map((b) => b.dataset.chipValue);
}

// A click on a chip: on or off ("No preference" clears the others; a single choice turns the
// others off). `say` tells why a click changed nothing. Fires "change" on the chip when it
// changed something. Returns false when the click was not on a chip.
export function toggleChip(event, say = () => {}) {
  const chip = event.target.closest?.("[data-chips] button");
  if (!chip || chip.disabled) return false;
  // Greyed with a reason (#417): it stays reachable so the reason is heard, but never turns on.
  if (chip.getAttribute("aria-disabled") === "true") {
    say(chip.dataset.why || "");
    return true;
  }
  const group = chip.closest("[data-chips]");
  const pressed = chip.getAttribute("aria-pressed") === "true";
  const max = Number(group.dataset.chipsMax || 0);
  const min = Number(group.dataset.chipsMin || 0);
  const single = group.hasAttribute("data-chips-single");
  if (single) {
    if (pressed) return true;
    for (const other of group.querySelectorAll("[data-chip-value]")) other.setAttribute("aria-pressed", String(other === chip));
    chip.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }
  if (pressed && min && !chip.hasAttribute("data-chip-none") && group.querySelectorAll('[data-chip-value][aria-pressed="true"]').length <= min) {
    say(min > 1 ? t("At least {n} days.", { n: min }) : t("Pick at least one."));
    return true;
  }
  if (chip.hasAttribute("data-chip-none")) {
    for (const other of group.querySelectorAll("[data-chip-value]")) other.setAttribute("aria-pressed", "false");
  } else if (!pressed && chip.hasAttribute("data-chip-alone")) {
    // A choice that stands alone ("nothing extra") turns the others off, and they it.
    for (const other of group.querySelectorAll("[data-chip-value]")) other.setAttribute("aria-pressed", String(other === chip));
  } else if (!pressed && max && group.querySelectorAll('[data-chip-value][aria-pressed="true"]').length >= max) {
    say(t("At most {n} days.", { n: max }));
    return true;
  } else {
    chip.setAttribute("aria-pressed", String(!pressed));
    if (!pressed) for (const alone of group.querySelectorAll("[data-chip-alone]")) alone.setAttribute("aria-pressed", "false");
  }
  const any = group.querySelector('[data-chip-value][aria-pressed="true"]');
  group.querySelector("[data-chip-none]")?.setAttribute("aria-pressed", String(!any));
  chip.dispatchEvent(new Event("change", { bubbles: true }));
  return true;
}
