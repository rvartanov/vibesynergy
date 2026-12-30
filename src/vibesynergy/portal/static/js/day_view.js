// The Day view of the calendar (#466): Plan → Calendar · Day, and the page for one coming day.
// On top one sentence (what is planned, or what you did; today with the way to today's
// advice), then the all-day items in a band, then a time line of 48 px per hour with every
// timed item at its time, its height following how long it lasts (at least 44 px), and items
// that overlap side by side. Today has a line for the moment now. Every empty hour is a
// button that opens a new item at that hour; a tap on an item opens it, as in the week
// (week_view.js). Overview is the day as a list. Swiping left or right moves a day; the ‹ ›
// buttons in the calendar's header do the same without a swipe (WCAG 2.5.7).
import { get } from "./api.js";
import { clockOfMinutes, esc, isNum, localMinutes, parseClock } from "./format.js";
import { t } from "./i18n.js";
import { dayItems, itemHtml } from "./week_view.js";

export const HOUR_PX = 48;
const MIN_PX = 44;
const FIRST_HOUR = 6;
const LAST_HOUR = 22;

/** The calendar's data for one day, with the time zone its moments are read in. */
export async function loadDay(date) {
  const [calendar, planning] = await Promise.all([
    get("schedule", { start: date, end: date }),
    get("planning", { week: date, week_only: true }).then((r) => r.data, () => null),
  ]);
  return { date, data: calendar.data, timezone: calendar.meta?.timezone, planning };
}

// Minutes after midnight where an item starts, and how long it lasts; no start: all day.
function placed(item, timezone) {
  const start = item.time ? parseClock(item.time) : item.startUtc ? localMinutes(item.startUtc, timezone) : null;
  if (start === null || start === undefined) return null;
  const length = isNum(item.minutes) && item.minutes > 0 ? item.minutes : isNum(item.seconds) && item.seconds > 0 ? Math.round(item.seconds / 60) : 60;
  return { start, end: Math.min(24 * 60, start + length) };
}

/** Side by side: items that overlap share the width; each gets its column and the count of
 * columns of its cluster. */
export function columns(spans) {
  const order = spans.map((s, i) => ({ ...s, i })).sort((a, b) => a.start - b.start || b.end - a.end);
  const out = new Array(spans.length);
  let cluster = [];
  let clusterEnd = -1;
  const close = () => {
    const count = Math.max(1, ...cluster.map((c) => out[c.i].col + 1));
    for (const c of cluster) out[c.i].cols = count;
    cluster = [];
  };
  const ends = [];
  for (const s of order) {
    if (s.start >= clusterEnd && cluster.length) {
      close();
      ends.length = 0;
    }
    let col = ends.findIndex((end) => end <= s.start);
    if (col === -1) col = ends.length;
    ends[col] = s.end;
    out[s.i] = { col, cols: 1 };
    cluster.push(s);
    clusterEnd = Math.max(clusterEnd, s.end);
  }
  if (cluster.length) close();
  return out;
}

// The sentence on top: what is planned on a coming day, what you did on a past one.
function headText(items, { date, today }) {
  const names = (list) => list.map((i) => i.title).filter(Boolean).join(", ");
  if (date < today) {
    const done = items.filter((i) => i.status === "done");
    return done.length ? t("Done: {list}.", { list: names(done) }) : t("Nothing done this day.");
  }
  const open = items.filter((i) => i.status !== "done");
  if (open.length) return t("Planned: {list}.", { list: names(open) });
  const done = names(items);
  return done ? t("Done: {list}. Nothing else planned.", { list: done }) : t("Nothing planned.");
}

function rangeText(span) {
  return `${clockOfMinutes(span.start)}–${clockOfMinutes(span.end)}`;
}

// The largest part of the hour from `at` (`size` px) that no item covers, relative to the
// hour; null when less than 26 px of it is free (a tap target of at least 24 px).
function freePart(at, size, taken) {
  let pieces = [[at, at + size]];
  for (const [from, to] of taken) {
    pieces = pieces.flatMap(([a, b]) => (to <= a || from >= b ? [[a, b]] : [[a, Math.max(a, from)], [Math.min(b, to), b]]).filter(([x, y]) => y - x > 0));
  }
  const best = pieces.sort((p, q) => (q[1] - q[0]) - (p[1] - p[0]))[0];
  return best && best[1] - best[0] >= 26 ? { from: best[0] - at, size: best[1] - best[0] } : null;
}

/** The whole Day view of `day` (from `loadDay`). `list`: Overview, the day as a list. `now`:
 * minutes after midnight today, for the line of the moment now. */
export function dayViewHtml(day, { today, list = false, canEdit = false, now = null }) {
  const { date, data, timezone } = day;
  const entry = data.days.find((d) => d.date === date) || { date, planned: [], done: [], skipped: [] };
  const missing = new Set((day.planning?.horizon?.missing || []).map((m) => m.session_id));
  const items = dayItems(entry, data, { today, missing });
  const spans = items.map((i) => placed(i, timezone));
  const timed = items.map((item, k) => ({ item, span: spans[k] })).filter((x) => x.span);
  const allDay = items.filter((_, k) => !spans[k]);
  const ctx = { canEdit, data };
  // A timed item shows its time as a range ("07:00–07:45"), not its length.
  const row = ({ item, span }, style = "") => itemHtml({ ...item, time: rangeText(span), seconds: null }, { ...ctx, style });
  const advice = date === today ? `<a href="#/dashboard">${esc(t("Advice for today"))} <span aria-hidden="true">›</span></a>` : "";
  const head = `<div class="dv-head"><p class="dv-sentence">${esc(headText([...allDay, ...[...timed].sort((x, y) => x.span.start - y.span.start).map((x) => x.item)], { date, today }))}</p>${advice}</div>`;
  if (list) {
    const sorted = [...allDay.map((item) => ({ item })), ...timed.sort((a, b) => a.span.start - b.span.start)];
    const rows = sorted.map((x) => (x.span ? row(x) : itemHtml(x.item, ctx))).join("");
    return `<div class="day-view is-list" data-day-view data-date="${esc(date)}">${head}
      ${rows ? `<ul class="plain wv-items dv-list" aria-label="${esc(t("Items of the day"))}">${rows}</ul>` : `<p class="sub">${esc(t("Rest"))}</p>`}</div>`;
  }
  const band = allDay.length
    ? `<div class="dv-allday"><span class="sub dv-allday-label">${esc(t("All day"))}</span><ul class="plain wv-items" aria-label="${esc(t("All day"))}">${allDay.map((i) => itemHtml(i, ctx)).join("")}</ul></div>`
    : "";
  const starts = timed.map((x) => x.span.start);
  const ends = timed.map((x) => x.span.end);
  const first = Math.min(FIRST_HOUR, ...starts.map((m) => Math.floor(m / 60)), ...(isNum(now) ? [Math.floor(now / 60)] : []));
  const last = Math.max(LAST_HOUR, ...ends.map((m) => Math.ceil(m / 60)), ...(isNum(now) ? [Math.ceil((now + 1) / 60)] : []));
  const top = (minutes) => ((minutes - first * 60) * HOUR_PX) / 60;
  // Where the items are, in pixels: an empty hour's button covers only the free part of it,
  // so a tap target is never hidden under an item.
  const taken = timed.map((x) => [top(x.span.start), top(x.span.start) + Math.max(MIN_PX, top(x.span.end) - top(x.span.start))]);
  const hours = [];
  for (let h = first; h < Math.min(24, last); h += 1) {
    const label = `<span class="dv-hour-label" aria-hidden="true">${esc(clockOfMinutes(h * 60))}</span>`;
    const free = canEdit ? freePart(top(h * 60), HOUR_PX, taken) : null;
    let slot = "";
    if (free) {
      // The free part's first quarter of an hour.
      const minutes = Math.ceil((h * 60 + (free.from * 60) / HOUR_PX) / 15) * 15;
      const hhmm = `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
      slot = `<button type="button" class="dv-slot" style="top:${free.from}px;height:${free.size}px" data-item-new="${esc(date)}" data-item-time="${hhmm}" aria-label="${esc(t("New item at {time}", { time: clockOfMinutes(minutes) }))}"></button>`;
    }
    hours.push(`<div class="dv-hour" style="top:${top(h * 60)}px">${label}${slot}</div>`);
  }
  const cols = columns(timed.map((x) => x.span));
  const placedRows = timed.map((x, k) => {
    const { col, cols: count } = cols[k];
    const height = Math.max(MIN_PX, top(x.span.end) - top(x.span.start));
    const style = `top:${top(x.span.start)}px;height:${height}px;--col:${col};--cols:${count}`;
    return row(x, style);
  }).join("");
  const nowLine = isNum(now) && date === today
    ? `<div class="dv-now" data-dv-now style="top:${top(now)}px"><span>${esc(clockOfMinutes(now))}</span></div>`
    : "";
  const height = (Math.min(24, last) - first) * HOUR_PX;
  return `<div class="day-view" data-day-view data-date="${esc(date)}">${head}${band}
    <div class="dv-line" role="group" aria-label="${esc(t("Time line of the day"))}" data-dv-line>
      <div class="dv-grid" style="height:${height}px">${hours.join("")}
        ${placedRows ? `<ul class="plain dv-items" aria-label="${esc(t("Items of the day"))}">${placedRows}</ul>` : ""}
        ${nowLine}
      </div>
    </div>
    ${timed.length || allDay.length ? "" : `<p class="sub dv-empty">${esc(t("Nothing in the calendar yet. Tap an hour to add an item."))}</p>`}
  </div>`;
}

/** The moment now on the clock of `timezone`, in minutes after midnight. */
export function nowMinutes(timezone) {
  return localMinutes(new Date().toISOString(), timezone);
}

/** A swipe left or right on the Day view moves a day (`onSwipe(-1 | 1)`). */
export function bindDaySwipe(host, onSwipe) {
  let from = null;
  host.addEventListener("touchstart", (event) => {
    const touch = event.touches[0];
    from = event.touches.length === 1 ? { x: touch.clientX, y: touch.clientY } : null;
  }, { passive: true });
  host.addEventListener("touchend", (event) => {
    if (!from) return;
    const touch = event.changedTouches[0];
    const dx = touch.clientX - from.x;
    const dy = touch.clientY - from.y;
    from = null;
    if (Math.abs(dx) > 60 && Math.abs(dy) < 40) onSwipe(dx < 0 ? 1 : -1);
  }, { passive: true });
}

