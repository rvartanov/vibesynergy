// A mini calendar in a small popup (#247, shared interface rule 41): tap the month and year
// in a calendar's header to jump. It has a month and a year choice and a small month grid.
// Three modes:
//   month: pick a month and year, then "Go to …";
//   week:  tap a week row in the grid (a tap on a day of the row gives that day, Enter on the
//          row the week's first day);
//   day:   tap a day in the grid;
//   year:  pick a year from a short list.
// One shared module, so every page with a calendar jumps the same way. A non-modal dialog:
// the trigger says it opens one (aria-haspopup, aria-expanded), focus moves into it, Escape
// or a tap outside closes it and focus goes back to the trigger. Weekday and month names come
// from format.js; the week starts on the localisation's first weekday (Monday, or Sunday in
// the United States; #436), as in the calendar grid.
import { addDays, esc, firstWeekday, isoDay, longDate, monthName, monthYear, parseDay, weekdayName, weekStartOf } from "./format.js";
import { t } from "./i18n.js";

const MIN_YEAR = 2000;
const MAX_YEAR = 2100;
const YEARS_AROUND = 4; // the year list: this many before and after the chosen year

const clampYear = (y) => Math.min(MAX_YEAR, Math.max(MIN_YEAR, y));
const firstOf = (year, month) => `${String(year).padStart(4, "0")}-${String(month + 1).padStart(2, "0")}-01`;

/** The trigger: one button with the month and year (or the year) it shows. */
export function datePickerButtonHtml(label, { mode = "month" } = {}) {
  return `<span class="date-pick"><button type="button" class="btn date-pick-open" data-date-pick="${esc(mode)}" aria-haspopup="dialog" aria-expanded="false">${esc(label)} <span aria-hidden="true">▾</span></button></span>`;
}

/** The weeks of a month by their first day: every week that has a day in it. Exported for tests. */
export function monthWeeks(first, weekday = firstWeekday()) {
  const d = parseDay(first);
  const last = isoDay(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)));
  const out = [];
  for (let m = weekStartOf(first, weekday); m <= last; m = addDays(m, 7)) out.push(m);
  return out;
}

function dayCells(start, { month, today, mode, value }) {
  return Array.from({ length: 7 }, (_, i) => {
    const day = addDays(start, i);
    const cls = ["date-pick-day", day.slice(0, 7) !== month ? "is-outside" : "", day === today ? "is-today" : ""].filter(Boolean).join(" ");
    // Day mode: each day is a button of its own (a day is what the calendar opens).
    return mode === "day"
      ? `<button type="button" class="${cls} date-pick-daybtn" data-day="${day}" aria-pressed="${day === value}" aria-label="${esc(longDate(day))}">${Number(day.slice(8))}</button>`
      : `<span class="${cls}" data-date="${day}">${Number(day.slice(8))}</span>`;
  }).join("");
}

function gridHtml(first, { mode, value, today }) {
  const month = first.slice(0, 7);
  // A row that opens the week view is that view's week: Monday to Sunday in every region.
  const start = mode === "week" ? 0 : firstWeekday();
  const head = `<div class="date-pick-row date-pick-head" aria-hidden="true">${Array.from({ length: 7 }, (_, i) => `<span>${esc(weekdayName(i + start))}</span>`).join("")}</div>`;
  const chosen = weekStartOf(value, start);
  const rows = monthWeeks(first, start).map((m) => mode === "week"
    ? `<button type="button" class="date-pick-row date-pick-week" data-week="${m}" aria-pressed="${m === chosen}" aria-label="${esc(t("Week of {date}", { date: longDate(m) }))}">${dayCells(m, { month, today })}</button>`
    : mode === "day"
      ? `<div class="date-pick-row">${dayCells(m, { month, today, mode, value })}</div>`
      : `<div class="date-pick-row" aria-hidden="true">${dayCells(m, { month, today })}</div>`).join("");
  return `${head}${rows}`;
}

function monthPopupHtml(first, { mode, value, today }) {
  const year = Number(first.slice(0, 4));
  const shown = parseDay(first).getUTCMonth();
  const years = [];
  for (let y = clampYear(year - YEARS_AROUND - 1); y <= clampYear(year + YEARS_AROUND + 1); y++) years.push(y);
  const months = Array.from({ length: 12 }, (_, m) => `<option value="${m}"${m === shown ? " selected" : ""}>${esc(monthName(firstOf(2000, m)))}</option>`).join("");
  return `<div class="date-pick-bar">
      <button type="button" class="btn date-pick-step" data-step="-1" aria-label="${esc(t("Previous month"))}">‹</button>
      <select data-pick-month aria-label="${esc(t("Month"))}">${months}</select>
      <select data-pick-year aria-label="${esc(t("Year"))}">${years.map((y) => `<option value="${y}"${y === year ? " selected" : ""}>${y}</option>`).join("")}</select>
      <button type="button" class="btn date-pick-step" data-step="1" aria-label="${esc(t("Next month"))}">›</button>
    </div>
    <div class="date-pick-grid" data-pick-grid${mode === "week" || mode === "day" ? ` role="group" aria-label="${esc(mode === "day" ? monthYear(first, "long") : t("Weeks of {month}", { month: monthYear(first, "long") }))}"` : ""}>${gridHtml(first, { mode, value, today })}</div>
    ${mode === "month" ? `<button type="button" class="btn primary date-pick-go" data-pick-go>${esc(t("Go to {month}", { month: monthYear(first, "long") }))}</button>` : ""}`;
}

function yearPopupHtml(value) {
  const year = Number(value.slice(0, 4));
  const from = clampYear(year - YEARS_AROUND);
  const to = clampYear(year + YEARS_AROUND);
  const items = [];
  for (let y = from; y <= to; y++) items.push(`<button type="button" class="btn date-pick-year" data-year="${y}" aria-pressed="${y === year}">${y}</button>`);
  return `<div class="date-pick-years">${items.join("")}</div>`;
}

const TITLES = { month: "Choose a month", week: "Choose a week", day: "Choose a day", year: "Choose a year" };

/**
 * Make `trigger` (from datePickerButtonHtml) open the mini calendar. `value` is the day the
 * calendar shows now (yyyy-mm-dd); `onPick(day)` gets the first day of the chosen month (month
 * mode), the chosen day in the week or else its first day (week mode), the chosen day (day mode) or the chosen year's first day (year
 * mode). Returns `close()`.
 */
export function bindDatePicker(trigger, { mode = "month", value, today = value, onPick }) {
  const holder = trigger.closest(".date-pick") || trigger.parentElement;
  let pop = null;
  let first = `${value.slice(0, 7)}-01`;

  const close = ({ focus = false } = {}) => {
    if (!pop) return;
    pop.remove();
    pop = null;
    trigger.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", outside, true);
    if (focus) trigger.focus();
  };
  const outside = (event) => {
    if (pop && !holder.contains(event.target)) close();
  };
  const pick = (day) => {
    close({ focus: true });
    onPick(day);
  };
  // Only the grid and the Go button change when the month or year changes: the select that
  // has focus is never drawn again.
  const redrawGrid = () => {
    pop.querySelector("[data-pick-month]").value = String(parseDay(first).getUTCMonth());
    const years = pop.querySelector("[data-pick-year]");
    const year = first.slice(0, 4);
    if (![...years.options].some((o) => o.value === String(Number(year)))) {
      years.insertAdjacentHTML("beforeend", `<option value="${Number(year)}">${Number(year)}</option>`);
      [...years.options].sort((a, b) => Number(a.value) - Number(b.value)).forEach((o) => years.append(o));
    }
    years.value = String(Number(year));
    const grid = pop.querySelector("[data-pick-grid]");
    grid.innerHTML = gridHtml(first, { mode, value, today });
    if (mode === "week") grid.setAttribute("aria-label", t("Weeks of {month}", { month: monthYear(first, "long") }));
    if (mode === "day") grid.setAttribute("aria-label", monthYear(first, "long"));
    const go = pop.querySelector("[data-pick-go]");
    if (go) go.textContent = t("Go to {month}", { month: monthYear(first, "long") });
  };
  const open = () => {
    first = `${value.slice(0, 7)}-01`;
    pop = document.createElement("div");
    pop.className = "date-pick-pop card";
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", t(TITLES[mode] || TITLES.month));
    pop.innerHTML = mode === "year" ? yearPopupHtml(value) : monthPopupHtml(first, { mode, value, today });
    holder.append(pop);
    trigger.setAttribute("aria-expanded", "true");
    document.addEventListener("pointerdown", outside, true);
    const target = pop.querySelector('[aria-pressed="true"]') || pop.querySelector("select, button");
    target?.focus();
  };

  trigger.addEventListener("click", () => (pop ? close({ focus: true }) : open()));
  holder.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && pop) {
      event.preventDefault();
      event.stopPropagation();
      close({ focus: true });
    }
  });
  // Tabbing out of the popup closes it; the focus goes where the Tab key sent it.
  // Safari gives a tapped button no focus but an element around it (<main>): that is a tap
  // inside the popup, and closing here would lose it.
  holder.addEventListener("focusout", (event) => {
    const to = event.relatedTarget;
    if (pop && to && !holder.contains(to) && !to.contains(holder)) close();
  });
  holder.addEventListener("change", (event) => {
    if (!pop) return;
    const month = pop.querySelector("[data-pick-month]");
    const year = pop.querySelector("[data-pick-year]");
    if (event.target !== month && event.target !== year) return;
    first = firstOf(Number(year.value), Number(month.value));
    redrawGrid();
  });
  holder.addEventListener("click", (event) => {
    if (!pop || !pop.contains(event.target)) return;
    const el = event.target.closest("button");
    if (!el) return;
    if (el.dataset.step) {
      const d = parseDay(first);
      const next = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + Number(el.dataset.step), 1));
      if (next.getUTCFullYear() < MIN_YEAR || next.getUTCFullYear() > MAX_YEAR) return;
      first = isoDay(next);
      redrawGrid();
    } else if (el.dataset.week) pick(event.target.closest("[data-date]")?.dataset.date || el.dataset.week);
    else if (el.dataset.day) pick(el.dataset.day);
    else if (el.dataset.year) pick(`${el.dataset.year}-01-01`);
    else if ("pickGo" in el.dataset) pick(first);
  });
  return { close };
}
