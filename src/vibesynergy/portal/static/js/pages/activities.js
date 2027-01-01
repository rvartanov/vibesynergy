// Activities: one row per real session (merged across sources), filterable, with totals for
// the whole match. Filters live in the address, so a filtered list can be bookmarked.
import { TWICE_LABEL, twiceIcon } from "../calendar_icons.js";
import { get, url } from "../api.js";
import {
  elevation,
  esc,
  hoursMinutes,
  isNum,
  km,
  number,
  shortDay,
  sourceName,
  sportName,
  timeOfDay,
} from "../format.js";
import { N, t } from "../i18n.js";
import { chipsHtml, toggleChip } from "../chips.js";
import { formatPeriodRange, isoToday, pagePeriod, periodStorageKey, presetRows, resolvePeriod, saveStored } from "../period_picker.js";
import { averageSpeed, distanceText, speedLabel, speedText } from "../sport_units.js";
import { mountRouteThumbs, routeThumbHtml } from "../route_thumb.js";
import { sportChip } from "../symbols.js";

const DEFAULT = { period: "all" };

const SORTS = [
  ["date", N("Newest first")],
  ["distance", N("Longest distance")],
  ["duration", N("Longest time")],
  ["load", N("Highest load")],
  ["ascent", N("Most climbing")],
  ["avg_hr", N("Highest average HR")],
];

const PAGE = 50;
// A phone (#463): one search box and sport chips; the period and the order wait in a closed
// row; every activity is a card (date, name, time, distance) instead of a clipped table.
const phoneWidth = () => Boolean(window.matchMedia?.("(max-width: 599px)").matches);
// Cards (key figures, the route on a map, photos) or the table: a wider screen may choose,
// kept on this device; a phone always has the cards.
const LAYOUT_KEY = "vibesynergy-activities-layout";
function keptLayout() {
  try {
    return localStorage.getItem(LAYOUT_KEY) === "table" ? "table" : "cards";
  } catch {
    return "cards";
  }
}

// The filters that differ from the default, in words, for the closed row's summary.
function chosenFilters(filters, periodValue, today, sports) {
  const out = [];
  if (filters.sport) out.push(sportName(filters.sport));
  const label = periodLabel(periodValue, today);
  if (label) out.push(label);
  if (filters.sort && filters.sort !== "date") out.push(t(SORTS.find(([id]) => id === filters.sort)?.[1] || ""));
  return out.filter(Boolean);
}

// The period in words, or "" for the default (all time).
function periodLabel(value, today) {
  const v = value || {};
  if (v.start && v.end) return formatPeriodRange(v.start, v.end);
  const period = v.period || DEFAULT.period;
  if (period === DEFAULT.period) return "";
  if (/^\d{4}$/.test(period)) return period;
  if (period === "year") return today.slice(0, 4);
  const preset = presetRows().find(([id]) => id === period);
  if (preset) return t(preset[1]);
  const { start, end } = resolvePeriod({ period }, today);
  return formatPeriodRange(start, end);
}

export async function render(view, { query, meta, stale }) {
  const today = meta?.data?.today || isoToday();
  const period = pagePeriod({ screen: "activities", route: "#/activities", query, today, defaultValue: DEFAULT });
  let periodValue = period.value;
  const filters = {
    sport: query.get("sport") || "",
    text: query.get("text") || "",
    sort: query.get("sort") || "date",
  };
  const reply = await get("activities", { ...period.api(), ...filters, limit: PAGE, offset: 0 });
  if (stale()) return;
  const tz = reply.meta.timezone;
  document.title = `${t("Activities")} · ${t("Training")} · VibeSynergy`;
  const { data } = reply;

  const phone = phoneWidth();
  const sports = [["", t("All sports")], ...data.sports.map((s) => [s.sport, sportName(s.sport)])];
  const searchField = `<label class="grow">${t("Search")} <input class="btn" type="search" name="text" value="${esc(filters.text)}" placeholder="${esc(t("Name contains…"))}"></label>`;
  // The filter is one closed row (13-12-2026): what is chosen shows in its summary, with a
  // count, and Reset filters next to it brings back every activity of all time.
  const chosen = chosenFilters(filters, period.value, today, data.sports);
  const active = chosen.length > 0 || Boolean(filters.text);
  const summary = chosen.length ? chosen.join(" · ") : t("All activities");
  const badge = chosen.length
    ? ` <span class="act-filter-count" aria-hidden="true">${chosen.length}</span><span class="visually-hidden">${esc(t("{n} filters on", { n: chosen.length }))}</span>`
    : "";
  const sportField = phone
    ? `<input type="hidden" name="sport" value="${esc(filters.sport)}">
      ${chipsHtml("sport", [filters.sport], { legend: t("Sport"), hideLegend: true, none: null, single: true, values: sports.map(([value, name]) => [value, name, name]) })}`
    : `<label>${t("Sport")} ${select("sport", [["", t("All sports")], ...data.sports.map((s) => [s.sport, `${sportName(s.sport)} (${s.count})`])], filters.sport)}</label>`;
  const filtersHtml = `<form class="filters act-filters" role="search">
      ${searchField}
      <details class="collapsible act-filter"><summary>${esc(t("Filters"))}${badge} <span class="sub act-filter-summary" data-summary>${esc(summary)}</span></summary>
        <div class="act-filter-body">
          ${sportField}
          ${period.html()}
          <label>${t("Sort")} ${select("sort", SORTS, filters.sort)}</label>
        </div>
      </details>
      ${active ? `<button class="btn" type="button" data-filter-reset>${esc(t("Reset filters"))}</button>` : ""}
    </form>`;
  const layout = phone ? "cards" : keptLayout();
  const cards = layout === "cards";
  const layoutChoice = phone
    ? ""
    : `<span class="sched-views act-layout" role="group" aria-label="${esc(t("Show as"))}">${[["cards", N("Cards")], ["table", N("Table")]]
        .map(([id, name]) => `<button class="btn" type="button" data-act-layout="${id}" aria-pressed="${id === layout}">${esc(t(name))}</button>`)
        .join("")}</span>`;
  const list = cards ? cardsHtml(data.activities, tz) : tableHtml(data.activities, tz);
  const refocus = keepFocus(view);
  view.innerHTML = `
    <div class="page-head"><h1>${t("Activities")}</h1></div>
    ${filtersHtml}
    <div class="act-list-head"><div class="sub totals">${totalsText(data.totals)}</div>${layoutChoice}</div>
    <div class="${cards ? "act-feed" : "card"}">
      ${data.activities.length ? list : `<div class="empty">${t("No activities match these filters.")}</div>`}
      <div class="more"></div>
    </div>`;
  const tiles = meta?.data?.tiles || "";
  if (cards) mountRouteThumbs(view, tiles);
  view.querySelector(".act-layout")?.addEventListener("click", (event) => {
    const button = event.target.closest("[data-act-layout]");
    if (!button || button.getAttribute("aria-pressed") === "true") return;
    try {
      localStorage.setItem(LAYOUT_KEY, button.dataset.actLayout);
    } catch {
      /* not kept: this view only */
    }
    render(view, { query, meta, stale });
  });

  refocus();
  const form = view.querySelector("form");
  const apply = () => {
    const params = new URLSearchParams();
    for (const [key, value] of new FormData(form)) {
      if (value && key !== "period-preset" && !key.startsWith("period-") && !(key === "sort" && value === "date")) {
        params.set(key, value);
      }
    }
    period.write(params, periodValue);
    const qs = params.toString();
    location.hash = `#/activities${qs ? `?${qs}` : ""}`;
  };
  period.bind(view, (next) => {
    periodValue = next;
    apply();
  });
  form.addEventListener("change", (event) => {
    if (event.target.name?.startsWith("period-")) return;
    apply();
  });
  view.querySelector("[data-chips=sport]")?.addEventListener("click", (event) => toggleChip(event));
  view.querySelector("[data-chips=sport]")?.addEventListener("change", (event) => {
    const hidden = form.querySelector("input[name=sport]");
    if (hidden && event.target.dataset.chipValue !== undefined) hidden.value = event.target.dataset.chipValue;
  });
  bindParts(view.querySelector(".act-feed, .card"));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    apply();
  });
  view.querySelector("[data-filter-reset]")?.addEventListener("click", () => {
    // The period is also remembered for this screen: forget it, then show everything.
    saveStored(periodStorageKey("activities"), DEFAULT);
    location.hash = "#/activities";
  });

  let next = data.next_offset;
  const more = view.querySelector(".more");
  const showMore = () => {
    more.innerHTML = next === null ? "" : `<button class="btn" type="button">${esc(t("Show {n} more", { n: PAGE }))}</button>`;
    more.querySelector("button")?.addEventListener("click", async () => {
      const page = await get("activities", { ...period.api(), ...filters, limit: PAGE, offset: next });
      if (cards) {
        view.querySelector(".act-cards").insertAdjacentHTML("beforeend", cardRowsHtml(page.data.activities, tz));
        mountRouteThumbs(view, tiles);
      } else view.querySelector("tbody").insertAdjacentHTML("beforeend", rowsHtml(page.data.activities, tz));
      next = page.data.next_offset;
      showMore();
    });
  };
  showMore();
}

// A choice redraws the page, and with it the chip, list or button that was used: call before
// the redraw, and the result after it, so the focus is on that choice again.
function keepFocus(view) {
  const active = document.activeElement;
  if (!view.contains(active)) return () => {};
  const { chipValue, actLayout } = active.dataset;
  const same = chipValue !== undefined
    ? `[data-chips=sport] [data-chip-value="${CSS.escape(chipValue)}"]`
    : actLayout
      ? `[data-act-layout="${CSS.escape(actLayout)}"]`
      : active.matches("form select[name]") && `form select[name="${CSS.escape(active.name)}"]`;
  return () => {
    const next = same && view.querySelector(same);
    if (!next) return;
    next.focus({ preventScroll: true });
    // On a phone the filters fold away after a choice: their row then has the focus.
    if (document.activeElement !== next) next.closest("details")?.querySelector("summary").focus({ preventScroll: true });
  };
}

function select(name, options, current) {
  return `<select class="btn" name="${name}">${options
    .map(([value, label]) => `<option value="${esc(value)}"${value === current ? " selected" : ""}>${esc(t(label))}</option>`)
    .join("")}</select>`;
}

function totalsText(totals) {
  const parts = [totals.count === 1 ? t("1 activity") : t("{n} activities", { n: number(totals.count) })];
  if (totals.moving_s) parts.push(hoursMinutes(totals.moving_s));
  if (totals.distance_m) parts.push(km(totals.distance_m));
  if (totals.ascent_m) parts.push(t("{n} m climbing", { n: number(totals.ascent_m) }));
  return esc(parts.join(" · "));
}

// The list as cards (a feed): per activity its sport, name, day, time and sources, the key
// figures large, the route on a small map and the first photos. The name opens the activity;
// a multisport holder folds its parts away like the table does.
// The parts of a multisport fold open under it.
function bindParts(host) {
  host?.addEventListener("click", (event) => {
    const button = event.target.closest("[data-parts-for]");
    if (!button) return;
    const open = button.getAttribute("aria-expanded") !== "true";
    button.setAttribute("aria-expanded", String(open));
    for (const row of host.querySelectorAll(`[data-part-of="${CSS.escape(button.dataset.partsFor)}"]`)) row.hidden = !open;
  });
}

/** The activities of `start` to `end` as this page's cards, in `host` (the chat, #1049). */
export async function mountActivities(host, { start, end, meta, limit }) {
  const reply = await get("activities", { start, end, limit, offset: 0 });
  host.innerHTML = reply.data.activities.length
    ? `<div class="act-feed">${cardsHtml(reply.data.activities, reply.meta.timezone)}</div>`
    : `<p class="sub">${esc(t("No activities on these days."))}</p>`;
  bindParts(host.firstElementChild);
  mountRouteThumbs(host, meta?.data?.tiles || "");
}

function cardsHtml(activities, tz) {
  return `<ul class="plain act-cards" aria-label="${esc(t("Activities"))}">${cardRowsHtml(activities, tz)}</ul>`;
}

// The figures that matter for this activity, most telling first; empty ones are left out.
function keyFigures(a) {
  const speed = a.distance_m ? averageSpeed(a) : null;
  const power = a.sport_units?.power;
  return [
    a.distance_m ? [t("Distance"), distanceText(a.sport, a.distance_m)] : null,
    [t("Time"), hoursMinutes(a.moving_s ?? a.elapsed_s)],
    speed && speedLabel(a.sport) ? [speedLabel(a.sport), speedText(a.sport, speed)] : null,
    isNum(a.ascent_m) && a.ascent_m > 0 ? [t("Climb"), elevation(a.ascent_m)] : null,
    isNum(a.avg_hr) ? [t("Avg HR"), `${Math.round(a.avg_hr)} bpm`] : null,
    power ? [t("Power"), power] : null,
  ].filter((f) => f && f[1] && f[1] !== "–").slice(0, 5);
}

function photosHtml(a, id) {
  const media = a.media;
  if (!media?.photos?.length) return "";
  const more = media.count - media.photos.length;
  const label = media.count === 1 ? t("1 photo") : t("{n} photos", { n: media.count });
  return `<a class="act-photos" href="#/activity/${encodeURIComponent(id)}" aria-label="${esc(label)}">${media.photos
    .map((p, i) => `<span class="act-photo">${`<img src="${esc(url(`activity-media/photo/${encodeURIComponent(p.id)}`, { size: "thumb" }))}" alt="" loading="lazy" decoding="async">`}${i === media.photos.length - 1 && more > 0 ? `<span class="act-photo-more" aria-hidden="true">+${more}</span>` : ""}</span>`)
    .join("")}</a>`;
}

function cardRowsHtml(activities, tz) {
  return ordered(activities)
    .map((a) => {
      const id = a.sources?.[0] ?? a.group_id;
      const holder = a.parts?.length
        ? ` <button class="btn small act-parts" type="button" aria-expanded="false" data-parts-for="${esc(a.group_id)}">${esc(t("{n} parts", { n: a.parts.length }))}</button>`
        : "";
      const sportText = a.parts?.length ? t("Multisport") : sportName(a.sport);
      const sources = [...new Set((a.sources || []).map((s) => sourceName(s.split(":")[0])))].join(" · ");
      const when = [`${shortDay(a.local_date)} ${timeOfDay(a.start_utc, tz)}`, sources, a.recorded_twice ? t(TWICE_LABEL) : ""].filter(Boolean);
      const figures = keyFigures(a);
      const attrs = a.part_of ? ` class="act-card is-part" data-part-of="${esc(a.part_of)}" hidden` : ` class="act-card${a.parts?.length ? " is-multisport" : ""}"`;
      return `<li${attrs}>
        <div class="act-card-head">${sportChip(a.sport, sportText, { hideName: true })}
          <div class="act-card-title"><a class="act-card-name" href="#/activity/${encodeURIComponent(id)}">${esc(a.name || sportName(a.sport))}</a>${holder}
            <div class="sub act-card-meta">${when.map((w) => `<span>${esc(w)}</span>`).join("")}</div></div></div>
        <dl class="act-figures">${figures.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
        ${a.part_of || a.parts?.length ? "" : routeThumbHtml(id)}
        ${photosHtml(a, id)}</li>`;
    })
    .join("");
}

function tableHtml(activities, tz) {
  return `<div class="table-wrap"><table class="activities">
    <thead><tr>
      <th>${t("Date")}</th><th>${t("Activity")}</th><th class="num">${t("Time")}</th><th class="num">${t("Distance")}</th>
      <th class="num wide">${t("Pace / speed")}</th><th class="num wide">${t("Power")}</th><th class="num wide">${t("Avg HR")}</th><th class="num wide">${t("Climb")}</th><th class="wide">${t("Sources")}</th>
    </tr></thead>
    <tbody>${rowsHtml(activities, tz)}</tbody></table></div>`;
}

// Parts follow their holder; a part whose holder is not in this batch stays a row.
function ordered(activities) {
  const byId = new Map(activities.map((a) => [a.group_id, a]));
  const held = new Set(activities.filter((a) => a.part_of && byId.has(a.part_of)).map((a) => a.group_id));
  const out = [];
  for (const a of activities) {
    if (held.has(a.group_id)) continue;
    out.push(a);
    for (const id of a.parts || []) if (byId.has(id)) out.push(byId.get(id));
  }
  return out.map((a) => (a.part_of && !byId.has(a.part_of) ? { ...a, part_of: null } : a));
}

function rowsHtml(activities, tz) {
  return ordered(activities)
    .map((a) => {
      const id = a.sources?.[0] ?? a.group_id;
      // A multisport holder folds its parts away; a part sits indented under it.
      const holder = a.parts?.length
        ? ` <button class="btn small" type="button" aria-expanded="false" data-parts-for="${esc(a.group_id)}">${esc(t("{n} parts", { n: a.parts.length }))}</button>`
        : "";
      const sportText = a.parts?.length ? t("Multisport") : sportName(a.sport);
      const speed = a.distance_m ? averageSpeed(a) : null;
      const rowAttrs = a.part_of ? ` class="is-part" data-part-of="${esc(a.part_of)}" hidden` : a.parts?.length ? ' class="is-multisport"' : "";
      return `<tr${rowAttrs}>
        <td class="date">${esc(shortDay(a.local_date))} <span class="sub act-time">${esc(timeOfDay(a.start_utc, tz))}</span></td>
        <td><span class="act-name">${a.part_of ? '<span class="part-mark" aria-hidden="true">↳ </span>' : ""}${sportChip(a.sport, sportText, { hideName: true })}<a href="#/activity/${encodeURIComponent(id)}">${esc(a.name || sportName(a.sport))}</a>${twiceIcon(a.recorded_twice)}${holder}</span></td>
        <td class="num">${esc(hoursMinutes(a.moving_s ?? a.elapsed_s))}</td>
        <td class="num">${a.distance_m ? esc(distanceText(a.sport, a.distance_m)) : "–"}</td>
        <td class="num wide">${speed ? esc(speedText(a.sport, speed)) : "–"}</td>
        <td class="num wide">${a.sport_units?.power ? esc(`${a.sport_units.power}${a.sport_units.power_per_kg ? ` · ${a.sport_units.power_per_kg}` : ""}`) : "–"}</td>
        <td class="num wide">${isNum(a.avg_hr) ? `${Math.round(a.avg_hr)}` : "–"}</td>
        <td class="num wide">${isNum(a.ascent_m) && a.ascent_m > 0 ? elevation(a.ascent_m) : "–"}</td>
        <td class="muted wide">${esc((a.sources || []).map((s) => sourceName(s.split(":")[0])).join(" · "))}</td>
      </tr>`;
    })
    .join("");
}
