// Today → Diary (#247, #336, #463): the feed of each day, everything that happened: the
// workouts with their own notes, your notes and the check-ins, newest day first. A note is
// said first in Today's say-it box (the same component and card: the AI coach fills the
// tags, the plain fields are always there, Undo takes the tags back); a check-in is made on Today or with +, pain and complaints have their own home,
// Health → Complaints, and the search is More → Search. Saving or deleting a note redraws
// only the days, and what you type survives a reload (dirty_forms.js). A long period shows its
// newest month first; "Load more" adds the month before it, until the period is complete.
import { TWICE_LABEL } from "../calendar_icons.js";
import { get, post } from "../api.js";
import { mountSay } from "../today_say.js";
import { patternFieldsHtml, patternValues } from "../quicklog.js";
import { addDays, esc, hoursMinutes, isNum, km, number, shortDate, sourceName, sportName, tagName } from "../format.js";
import { tagChip } from "../symbols.js";
import { N, t } from "../i18n.js";
import { pagePeriod } from "../period_picker.js";
import { oneOpenPerGroup } from "../accordion.js";
import { noteActivityHtml } from "./day.js";
import { shownBefore } from "../view_memory.js";
import { bindDiaryTalk, diaryTalkButtonHtml } from "../diary_chat.js";

const DEFAULT = { period: "last_1m" };
const CHECKIN_LABELS = {
  sleep_quality: [N("Sleep quality"), N("poor"), N("good")],
  soreness: [N("Muscle soreness"), N("fresh"), N("heavy")],
  mood: [N("Mood"), N("sad"), N("cheerful")],
  stress: [N("Stress"), N("calm"), N("stressed")],
  motivation: [N("Motivation"), N("low"), N("high")],
};

export async function render(view, ctx) {
  const { query, meta, stale } = ctx;
  const share = meta?.data?.share;
  const write = !share || share.can_write;
  const today = meta.data.today;
  // The search lives in More → Search (#463); an old address with a query goes there.
  const old = (query.get("q") || "").trim();
  if (old) {
    location.replace(`#/search?q=${encodeURIComponent(old.slice(0, 200))}`);
    return;
  }
  const period = pagePeriod({ screen: "diary", route: "#/diary", query, today, defaultValue: DEFAULT });
  const params = { ...period.api() };
  // Drawn again in place, or after a reload: the months that were loaded stay (they belong to
  // this period only).
  const periodKey = Object.values(params).join(" ");
  const [shownPeriod, shownFrom] = shownBefore(view).split("|");
  const reply = await get("diary", { ...params, ...(shownFrom && shownPeriod === periodKey ? { since: shownFrom } : { months: 1 }) });
  if (stale()) return;
  document.title = `${t("Diary")} · ${t("Today")} · VibeSynergy`;
  const { data } = reply;
  view.innerHTML = `<div class="page-head"><div><h1>${esc(t("Diary"))}</h1>
      <p class="sub">${esc(t("Everything that happened, day by day: workouts, notes and check-ins."))}</p></div></div>
    <p class="sub">${esc(t("Check in on Today or with +."))} ${esc(t("Pain and complaints:"))} <a href="#/injuries">${esc(t("Health → Complaints"))}</a>
      · ${esc(t("Search:"))} <a href="#/search">${esc(t("More → Search"))}</a></p>
    ${write ? '<div class="card say-it" data-diary-say></div>' : ""}
    <form class="filters">${period.html()}</form>
    <div class="flash" role="status"></div>
    <section class="card" aria-labelledby="diary-days"><h2 id="diary-days">${esc(t("Day by day"))}</h2>
      <div data-diary-days></div>
      <p class="sub" role="status" data-diary-shown></p>
      <p class="actions" data-diary-more hidden><button class="btn" type="button">${esc(t("Load more"))}</button></p></section>`;

  oneOpenPerGroup(view);
  period.bind(view);
  const days = view.querySelector("[data-diary-days]");
  const shown = view.querySelector("[data-diary-shown]");
  const more = view.querySelector("[data-diary-more]");
  const moreButton = more.querySelector("button");
  let part = data.part;
  const say = (message, tone = "") => {
    if (shown.textContent !== message) shown.textContent = message; // the same is not said twice
    shown.classList.toggle("error-text", tone === "error");
  };
  const covers = () => (part.more ? t("Shown from {date}.", { date: shortDate(part.from) }) : "");
  const setPart = (next) => {
    part = next;
    days.dataset.viewShown = `${periodKey}|${part.from}`;
    more.hidden = !part.more;
  };
  const drawDays = (fresh) => {
    days.innerHTML = historyHtml(fresh, write, meta.data);
    setPart(fresh.part);
    say(covers());
  };
  drawDays(data);
  // One change of the days at a time: a redraw after a save and a month being added would
  // otherwise overwrite each other.
  let turn = Promise.resolve();
  const inTurn = (work) => (turn = turn.catch(() => {}).then(work));

  const loadMore = async () => {
    const { data: older } = await get("diary", { ...params, months: 1, before: part.from });
    if (stale()) return;
    const holder = document.createElement("div");
    holder.innerHTML = historyHtml(older, write, meta.data);
    const added = [...holder.querySelectorAll(".diary-history > li")];
    const y = window.scrollY;
    const list = days.querySelector(".diary-history");
    if (list) list.append(...added);
    else days.replaceChildren(...holder.childNodes);
    setPart(older.part);
    const count = new Set(added.map((li) => li.dataset.day)).size;
    const said = count === 1 ? t("1 day added.") : t("{n} days added.", { n: count });
    say(`${said} ${part.more ? covers() : t("The whole period is shown.")}`);
    // Reading goes on at the first new entry, without a jump (the button moved down, or went).
    if (added[0]) {
      added[0].tabIndex = -1;
      added[0].focus({ preventScroll: true });
    }
    window.scrollTo(0, y);
  };
  let loading = false;
  moreButton.addEventListener("click", async () => {
    if (loading) return;
    loading = true;
    // Not `disabled`: that would take the focus away.
    moreButton.setAttribute("aria-disabled", "true");
    moreButton.textContent = t("Loading…");
    try {
      await inTurn(loadMore);
    } catch (error) {
      say(t("Could not load more: {error}", { error: error.message }), "error");
    } finally {
      loading = false;
      moreButton.removeAttribute("aria-disabled");
      moreButton.textContent = t("Load more");
    }
  });
  bindDiaryTalk(days);
  if (!write) return;

  const flash = (message, tone = "success", undo = null) => {
    const slot = view.querySelector(".flash");
    slot.innerHTML = message ? `<div class="notice ${tone}">${esc(message)}${undo ? ` <button type="button" class="btn small" data-flash-undo>${esc(undo.label)}</button>` : ""}</div>` : "";
    slot.querySelector("[data-flash-undo]")?.addEventListener("click", async (event) => {
      event.target.disabled = true;
      try {
        await undo.run();
        await redrawDays();
        flash(undo.done);
      } catch (error) {
        flash(t("Not saved: {error}", { error: error.message }), "error");
      }
    });
  };
  // Only the days are drawn again: the say-it box keeps its words and an open card.
  // The months that were loaded stay.
  const redrawDays = () =>
    inTurn(async () => {
      const fresh = await get("diary", { ...params, since: part.from });
      if (!stale()) drawDays(fresh.data);
    });
  mountSay(view.querySelector("[data-diary-say]"), {
    choices: data.choices,
    today,
    ai: Boolean(meta.data.coach_chat),
    calendar: false,
    chips: false,
    id: "diary",
    label: t("Say what happened"),
    placeholder: t("e.g. Slept badly, legs heavy after the long run"),
    submit: t("Add"),
    more: { tags: true, date: true },
    pattern: { html: patternFieldsHtml, values: patternValues },
    onSaved: async (message, undo) => {
      await redrawDays();
      flash(message, "success", undo);
    },
  });

  // Delete a note: asks once on the button itself.
  days.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-delete-note]");
    if (!button) return;
    if (button.dataset.confirm !== "1") {
      button.dataset.confirm = "1";
      button.textContent = t("Really delete?");
      return;
    }
    try {
      await post("diary/note", { id: button.dataset.deleteNote, delete: true });
      await redrawDays();
      flash(t("Note deleted."));
      view.querySelector("#diary-days").setAttribute("tabindex", "-1");
      view.querySelector("#diary-days").focus();
    } catch (error) {
      flash(error.message, "error");
    }
  });
}

// Within a day, what happened comes first, then how you felt, then what you wrote about it.
const KIND_ORDER = { event: 0, checkin: 1, note: 2 };

function noteBody(item, write, talk) {
  const tags = item.tags.map((tag) => tagChip(tag, tagName(tag))).join(" ");
  const remove = write ? ` · <button class="linkish" type="button" data-delete-note="${esc(item.id)}">${esc(t("Delete"))}</button>` : "";
  const discuss = diaryTalkButtonHtml(item, talk);
  return `${tags} ${esc(item.text)}<div class="sub">${esc(sourceName(item.source))}${remove}${discuss ? ` · ${discuss}` : ""}</div>`;
}

// The day's own numbers (13-12-2026): HRV, resting heart rate, the night's sleep, fitness and
// form, in one compact line like a check-in's, each linking to where it is explained. A page
// that is not part of a shared view gets the number without a link.
function dayNumbersHtml(date, nums, share) {
  if (!nums) return "";
  const link = (page, href, html) => (share && !share.pages?.includes(page) ? html : `<a href="${esc(href)}">${html}</a>`);
  const chart = (metric) => `#/metrics?m=${encodeURIComponent(metric)}&start=${addDays(date, -27)}&end=${date}`;
  const bit = (label, value, unit = "") => `${esc(label)} <b>${esc(value)}</b>${unit ? ` ${esc(unit)}` : ""}`;
  const parts = [];
  if (isNum(nums.hrv)) parts.push(link("metrics", chart("hrv.night_avg"), bit(t("HRV"), number(nums.hrv), "ms")));
  if (isNum(nums.rhr)) parts.push(link("metrics", chart("hr.resting"), bit(t("Resting heart rate"), number(nums.rhr), "bpm")));
  if (isNum(nums.sleep_score) || isNum(nums.sleep_s)) {
    const sleep = isNum(nums.sleep_score) ? number(nums.sleep_score) : hoursMinutes(nums.sleep_s);
    const extra = isNum(nums.sleep_score) && isNum(nums.sleep_s) ? ` (${esc(hoursMinutes(nums.sleep_s))})` : "";
    parts.push(link("day", `#/day/${date}`, `${bit(t("Sleep"), sleep)}${extra}`));
  }
  if (isNum(nums.ctl)) parts.push(link("zones", "#/zones/form", bit(t("Fitness"), number(nums.ctl))));
  if (isNum(nums.tsb)) parts.push(link("zones", "#/zones/form", bit(t("Form"), `${nums.tsb > 0 ? "+" : ""}${number(nums.tsb)}`)));
  if (!parts.length) return "";
  return `<li class="diary-daynums" data-day="${date}"><span class="when">${esc(shortDate(date))}</span><div><span class="chip recovery">${esc(t("Day"))}</span> ${parts.join(" · ")}</div></li>`;
}

function historyHtml(data, write, talk) {
  const events = data.events || [];
  const byGroup = Object.fromEntries(events.map((e) => [e.group_id, e]));
  // A Garmin and a Strava note about the same merged activity (e.g. its feel and its
  // description) belong on that activity's line, not as separate look-alike entries.
  const attached = new Map();
  const standaloneNotes = [];
  for (const n of data.notes) {
    if (n.activity_id && byGroup[n.activity_id]) {
      (attached.get(n.activity_id) || attached.set(n.activity_id, []).get(n.activity_id)).push(n);
    } else {
      standaloneNotes.push(n);
    }
  }

  const entries = [
    ...events.map((e) => ({ date: e.local_date, kind: "event", item: e, notes: attached.get(e.group_id) || [] })),
    ...standaloneNotes.map((n) => ({ date: n.start_date, kind: "note", item: n })),
    ...data.checkins.map((c) => ({ date: c.date, kind: "checkin", item: c })),
  ].sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : KIND_ORDER[a.kind] - KIND_ORDER[b.kind]));
  if (!entries.length) return `<div class="empty">${t("No workouts, notes or check-ins in this period yet.")}</div>`;
  const days = data.days || {};
  const share = talk?.share;
  let lastDate = null;
  return `<ul class="diary-history">${entries
    .map(({ date, kind, item, notes }) => {
      const first = date !== lastDate;
      lastDate = date;
      const numbers = first ? dayNumbersHtml(date, days[date], share) : "";
      return numbers + entryHtml({ date, kind, item, notes });
    })
    .join("")}</ul>`;

  function entryHtml({ date, kind, item, notes }) {
      const day = `<span class="when">${esc(shortDate(date))}</span>`;
      if (kind === "event") {
        const bits = [item.distance_m ? km(item.distance_m) : null, item.moving_s ? hoursMinutes(item.moving_s) : null, item.recorded_twice ? t(TWICE_LABEL) : null].filter(Boolean);
        const own = (notes || []).map((n) => `<li>${noteBody(n, write, talk)}</li>`).join("");
        return `<li data-day="${date}">${day}<div><span class="chip">${t("workout")}</span> <a href="#/activity/${encodeURIComponent(item.group_id)}">${esc(item.name || sportName(item.sport))}</a>${bits.length ? ` · ${esc(bits.join(" · "))}` : ""}${own ? `<ul class="diary-event-notes">${own}</ul>` : ""}</div></li>`;
      }
      if (kind === "checkin") {
        const scores = Object.entries(CHECKIN_LABELS)
          .filter(([k]) => item[k] !== null && item[k] !== undefined)
          .map(([k, [label, lowKey, highKey]]) => {
            const low = t(lowKey);
            const high = t(highKey);
            return `${esc(t(label))} <b title="1 = ${esc(low)}, 5 = ${esc(high)}">${item[k]}</b>`;
          })
          .join(" · ");
        return `<li data-day="${date}">${day}<div><span class="chip recovery">${t("check-in")}</span> ${scores}${item.note ? `<div>${esc(item.note)}</div>` : ""}</div></li>`;
      }
      const range = item.end_date !== item.start_date ? ` – ${esc(shortDate(item.end_date))}` : "";
      // A standalone note can still be tied to an activity outside this page's events (e.g. an
      // edge case at the edge of the period): keep its own link back in that case.
      // It says which workout (date, sport, name) and links to it.
      const activity = item.activity_id && !byGroup[item.activity_id] ? noteActivityHtml(item) : "";
      return `<li data-day="${date}">${day}${range ? `<span class="when">${range}</span>` : ""}<div>${noteBody(item, write, talk)}${activity}</div></li>`;
  }
}
