// Parts of the app under an answer of the AI coach (#1049), drawn by the pages' own components
// with the stored data of now: the week, the month, a day with its workouts, activities, one
// activity, a night, the check-in, a form to add something, proposed thresholds, or a button to a page. A tap on an item opens the same sheet as in the calendar.
import { get } from "./api.js";
import { esc, longDate } from "./format.js";
import { N, t } from "./i18n.js";
import { GROUPS } from "./nav.js";
import { followTheme } from "./theme_watch.js";
import { openKeys, reopen } from "./view_memory.js";

const LIMIT = 50;
let parts = 0;
const drawn = new WeakMap(); // slot -> {turn, html, from, date, host, kept}: its last drawing

/** The page a button opens: its name and address in the menu. */
export function pageOf(id) {
  if (id === "settings") return { label: t("Settings"), href: "settings" };
  const found = GROUPS.flatMap((group) => group.tabs).find((x) => x.id === id);
  return found ? { label: t(found.label), href: found.href } : null;
}

const linkHtml = (href, label) => `<p class="chat-part-link"><a class="btn small" href="#/${esc(href)}">${esc(t("Open {name}", { name: label }))} <span aria-hidden="true">›</span></a></p>`;

async function drawWeek(host, { date, today, share, uid, meta, kept, changed }) {
  const [{ bindWeekView, loadWeek }, { bindAskSteps, bindWatchRetry }] = await Promise.all([import("./week_view.js"), import("./garmin_watch.js")]);
  const week = await loadWeek(date);
  // Its own host: a filter redraws the whole of it, the title, link and notice stay.
  const inner = document.createElement("div");
  host.append(inner);
  bindWeekView(inner, week, { today, anchor: date, canEdit: !share, uid, talk: meta.data }, {
    onDraw: () => {
      bindAskSteps(inner);
      bindWatchRetry(inner);
      // The week as it stands now, after a filter or a choice in it; what is open does not count.
      const bare = inner.cloneNode(true);
      bare.querySelector("[data-week-text]")?.removeAttribute("open");
      kept.html = bare.innerHTML;
    },
    onChange: changed,
    kept,
  });
  host.insertAdjacentHTML("afterbegin", `<h3 class="chat-part-title">${esc(t("Week of {date}", { date: longDate(week.start) }))}</h3>`);
}

async function drawNight(host, date) {
  const [{ sleepHtml }, { checksHtml, hypnogramsHtml }, reply] = await Promise.all([import("./pages/day.js"), import("./sleep_detail.js"), get("sleep", { start: date, end: date })]);
  const nights = reply.data.nights;
  const tz = reply.meta.timezone;
  host.innerHTML = `<h3 class="chat-part-title">${esc(t("Night to {date}", { date: longDate(date) }))}</h3>
    ${sleepHtml(nights[0], tz)}${nights[0]?.stages?.length ? hypnogramsHtml(nights, tz, { legend: false }) : ""}${checksHtml(nights)}`;
}

// The questions of this morning; on a later day the answers are in the diary.
async function drawCheckin(host, { date, today, meta }) {
  host.innerHTML = `<h3 class="chat-part-title">${esc(t("Check-in of {date}", { date: longDate(date) }))}</h3><div></div>`;
  if (date !== today) {
    host.lastElementChild.remove();
    return;
  }
  const { mountQuickLog } = await import("./quicklog.js");
  await mountQuickLog(host.lastElementChild, meta, () => !host.isConnected, { variant: "checkin" });
}

// host -> {clear, redraw} of a part with a map or charts. A chat that loads again drops its old
// messages without a word to them, so what they held is cleared here.
const live = new Map();

function sweep() {
  for (const [host, { clear }] of live) {
    if (host.isConnected) continue;
    clear();
    live.delete(host);
  }
}

let watching = false;
function keepLive(host, part) {
  live.set(host, part);
  if (!watching) followTheme(() => live.forEach(({ redraw }, one) => one.isConnected && redraw()));
  watching = true;
}

// A form of quick add; on a later day it is only the way to the page.
const addForm = (only, title) => async (host, { asked, today, uid }) => {
  if (asked.date !== today) {
    host.innerHTML = `<h3 class="chat-part-title">${esc(t(title))}</h3>`;
    return;
  }
  await (await import("./quick_add.js")).mountQuickAdd(host, { only, today, key: uid });
};

// A page of the menu as it is, without its head: the part has its name.
const wholePage = (page) => ({
  draw: async (host, { meta, uid, place }) => {
    host.innerHTML = `<h3 class="chat-part-title">${esc(pageOf(page).label)}</h3>`;
    return (await import("./page_part.js")).mountPage(host, { page, meta, uid, place });
  },
  link: () => [pageOf(page).href, pageOf(page).label],
});
const WHOLE = ["zones", "gear", "lab", "form", "bests", "progress", "events"];

const SINGLE = {
  ...Object.fromEntries(WHOLE.map((page) => [page, wholePage(page)])),
  activity: { draw: async (host, { asked, meta, uid }) => (await import("./pages/activity.js")).mountActivity(host, { id: asked.id, meta, key: uid }), link: (asked) => [`activity/${encodeURIComponent(asked.id)}`, t("Activity")] },
  setup: {
    draw: async (host) => {
      const [{ setupGuideHtml }, { data }] = await Promise.all([import("./setup_guide.js"), get("setup")]);
      host.innerHTML = setupGuideHtml(data, { asked: true });
    },
    link: () => ["dashboard", t("Today")],
  },
  night: { draw: (host, { asked }) => drawNight(host, asked.date), link: () => ["recovery?chart=sleep", t("Recovery & sleep")] },
  checkin: { draw: (host, { asked, today, meta }) => drawCheckin(host, { date: asked.date, today, meta }), link: () => ["diary", t("Diary")] },
  measurement: { draw: addForm("measurement", N("Measurement")), link: () => ["body", pageOf("body").label] },
  threshold: { draw: async (host, { asked, uid }) => (await import("./pages/zones.js")).mountProposals(host, { ids: asked.ids, uid }), link: () => ["zones", pageOf("zones").label] },
  add_activity: { draw: addForm("activity", N("Activity")), link: () => ["activities", t("Activities")] },
};

/** A part that stands on its own: drawn once, on the page (a chart needs its width), and it
 * keeps itself up to date. */
async function drawSingle(slot, asked) {
  const { data } = await get("meta");
  const host = document.createElement("div");
  slot.replaceChildren(host);
  const { draw, link } = SINGLE[asked.part];
  const part = await draw(host, { asked, today: data.today, meta: { data }, uid: `chat-part-${++parts}`, place: slot.dataset.place });
  if (part?.clear) keepLive(host, part);
  slot.insertAdjacentHTML("beforeend", linkHtml(...link(asked)));
}

/** The day chosen in the old drawing is chosen in the new one, what was open opens, and the
 * focus stays. Gives
 * the element to focus once `host` is on the page. */
function carry(old, host, plain) {
  const day = old.host.querySelector('.sched-cell[aria-pressed="true"]')?.dataset.day;
  const cell = day && host.querySelector(`.sched-cell[data-day="${CSS.escape(day)}"]`);
  if (cell?.getAttribute("aria-pressed") === "false") cell.click(); // the chosen one opens a form
  reopen(host, openKeys(old.host));
  for (const button of old.host.querySelectorAll('[data-parts-for][aria-expanded="true"]')) {
    const again = host.querySelector(`[data-parts-for="${CSS.escape(button.dataset.partsFor)}"]`);
    if (again?.getAttribute("aria-expanded") === "false") again.click();
  }
  const held = document.activeElement;
  if (!old.host.contains(held)) return null;
  const like = (root, id) => [...root.querySelectorAll(held.localName)].map((el) => [plain(el.cloneNode(false).outerHTML, id), el]);
  const before = like(old.host, old.uid);
  const [tag] = before.find(([, el]) => el === held);
  const nth = before.filter(([one]) => one === tag).findIndex(([, el]) => el === held);
  return like(host, host.dataset.uid).filter(([one]) => one === tag)[nth]?.[1];
}

/** Draw one part ({part, date, end}) in `slot`. `changed` runs after a change made in it, and
 * after its Undo.
 * `keep`: when nothing in it changed, what stands there stays, with its open days and its
 * notice with Undo. */
export async function drawPart(slot, asked, changed = () => {}, { keep = false } = {}) {
  const last = drawn.get(slot) || { turn: 0, html: null };
  const turn = last.turn + 1;
  drawn.set(slot, { ...last, turn });
  const { data } = await get("meta");
  const share = Boolean(data.share);
  const from = asked.from || asked.date;
  // Read again on the day a change left it at, so its notice there stays too.
  const date = keep && last.from === from ? last.date : asked.date;
  const { part, end } = asked;
  const uid = `chat-part-${++parts}`;
  // A redraw (after a change in the sheet) starts from an empty host, without old listeners.
  const host = document.createElement("div");
  const base = { date, today: data.today, meta: { data }, uid, reload: (day) => drawPart(slot, { ...asked, from, date: day }, changed).then(changed) };
  let link = `schedule?view=${part}&date=${date}`;
  let name = t("Calendar");
  let days = "";
  // What stands in the week (its filter, a notice with Undo) goes along to its next drawing.
  const same = last.from === from && last.date === date;
  const kept = same ? { ...last.kept } : {};
  const standing = () => JSON.stringify([last.kept?.filter, last.kept?.hoursNotice]);
  const stood = standing();
  if (part === "week") await drawWeek(host, { ...base, share, kept, changed });
  else if (part === "activities") {
    await (await import("./pages/activities.js")).mountActivities(host, { start: date, end, meta: base.meta, limit: LIMIT });
    link = "activities";
    name = t("Activities");
  } else {
    const calendar = await import("./pages/schedule.js");
    // Every day of the month counts, also one that is chosen later.
    days = JSON.stringify(await (part === "month" ? calendar.mountMonth : calendar.mountDay)(host, base)) || "";
  }
  const { mountNotice, openItemSheet } = share ? {} : await import("./calendar_item.js");
  // From here on nothing waits, so no tap falls between the old drawing and the new one.
  if (drawn.get(slot).turn !== turn) return; // a newer drawing is on its way
  // Chosen in the old drawing while this one was read: draw again, with that choice.
  if (same && standing() !== stood) return drawPart(slot, asked, changed, { keep });
  const plain = (html, id) => html.replaceAll(id, "");
  const html = plain(kept.html ?? host.innerHTML, uid) + days;
  const before = last.kept?.html ? plain(last.kept.html, last.uid) + last.days : last.html;
  if (keep && html === before && last.host.isConnected) return; // not when an error took its place
  drawn.set(slot, { turn, html, days, from, date, host, kept, uid });
  host.insertAdjacentHTML("beforeend", linkHtml(link, name));
  if (!share) {
    // What a change in the sheet did, with its undo, above the part as above the calendar.
    host.insertAdjacentHTML("afterbegin", '<p class="sub" data-item-notice role="status" aria-live="polite"></p>');
    mountNotice(host.firstElementChild, { reload: () => base.reload(date) });
    host.addEventListener("click", (event) => {
      const button = event.target.closest("[data-item-open], [data-item-new]");
      if (!button) return;
      const what = button.dataset.itemOpen ? { id: button.dataset.itemOpen } : { date: button.dataset.itemNew };
      openItemSheet({ ...what, opener: button, done: () => base.reload(date) });
    });
  }
  // Read again: what stands open stays open, unless it moved to another day.
  host.dataset.uid = uid;
  const held = last.host?.isConnected && last.from === from && last.date === date ? carry(last, host, plain) : null;
  slot.replaceChildren(host);
  held?.focus({ preventScroll: true });
}

export async function hydrateParts(log) {
  sweep();
  const slots = [...log.querySelectorAll("[data-chat-part]:not([data-seen])")];
  for (const slot of slots) slot.dataset.seen = "";
  await Promise.all(slots.map(async (slot) => {
    const asked = JSON.parse(slot.dataset.chatPart);
    if (asked.part === "page") {
      const page = pageOf(asked.page);
      if (page) slot.innerHTML = linkHtml(page.href, page.label);
      return;
    }
    try {
      await (SINGLE[asked.part] ? drawSingle : drawPart)(slot, asked);
    } catch (error) {
      console.error("Part failed to load", error);
      delete slot.dataset.seen; // the next message tries again
      slot.innerHTML = `<p class="sub">${esc(t("This part could not load"))}</p>`;
    }
  }));
}
