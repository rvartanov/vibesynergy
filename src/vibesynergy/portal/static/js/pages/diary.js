// Today → Diary (#247, #336): your notes and check-ins day by day, with the workouts of each
// day. "Add a note" opens the form (dates and tags); a check-in is made on Today or with +,
// and pain and complaints have their own home, Health → Complaints. Saving or deleting a
// note redraws only the days, and what you type survives a reload (dirty_forms.js).
import { get, post } from "../api.js";
import { dropForm, keepForms } from "../dirty_forms.js";
import { addDays, esc, hoursMinutes, isNum, km, number, shortDate, sourceName, sportName, tagName } from "../format.js";
import { tagChip } from "../symbols.js";
import { N, t } from "../i18n.js";
import { pagePeriod } from "../period_picker.js";
import { oneOpenPerGroup } from "../accordion.js";
import { noteActivityHtml } from "./day.js";
import { bindDiaryTalk, diaryTalkButtonHtml } from "../diary_chat.js";

const DEFAULT = { period: "last_1m" };
const KEEP = "diary";
const CHECKIN_LABELS = {
  sleep_quality: [N("Sleep quality"), N("poor"), N("good")],
  soreness: [N("Muscle soreness"), N("fresh"), N("heavy")],
  mood: [N("Mood"), N("sad"), N("cheerful")],
  stress: [N("Stress"), N("calm"), N("stressed")],
  motivation: [N("Motivation"), N("low"), N("high")],
};

function noteFormHtml(data, today) {
  return `<p class="actions"><button class="btn" type="button" data-note-open aria-expanded="false" aria-controls="diary-note">${esc(t("Add a note"))}</button></p>
    <form class="card diary-note" id="diary-note" data-diary-note data-keep data-dirty-key="diary-note" aria-labelledby="diary-note-title" hidden>
      <h2 id="diary-note-title">${esc(t("Add a note"))}</h2>
      <div class="diary-dates">
        <label>${esc(t("Date"))} <input class="btn" type="date" name="date" value="${esc(today)}" required></label>
        <label>${esc(t("Until"))} <input class="btn" type="date" name="end" placeholder="${esc(t("optional"))}"></label>
      </div>
      <label class="diary-text">${esc(t("What happened"))} <textarea class="diary-textarea" name="text" maxlength="5000" required placeholder="${esc(t("e.g. Cold since yesterday; stayed home"))}"></textarea></label>
      <div class="diary-tags" role="group" aria-label="${esc(t("Tags"))}">${data.choices.tags.map((tag) => `<label class="tag-pick"><input type="checkbox" name="tag" value="${esc(tag)}"><span>${esc(tagName(tag))}</span></label>`).join("")}</div>
      <label class="diary-text">${esc(t("Other tags"))} <input class="btn wide" name="more_tags" placeholder="${esc(t("comma separated"))}"></label>
      <p class="actions"><button class="btn primary" type="submit">${esc(t("Save note"))}</button>
        <button class="btn" type="button" data-note-cancel>${esc(t("Cancel"))}</button></p>
    </form>`;
}

export async function render(view, ctx) {
  const { query, meta, stale } = ctx;
  const share = meta?.data?.share;
  const write = !share || share.can_write;
  const today = meta.data.today;
  const period = pagePeriod({ screen: "diary", route: "#/diary", query, today, defaultValue: DEFAULT });
  const q = (query.get("q") || "").trim().slice(0, 200);
  const kind = ["note", "checkin"].includes(query.get("kind")) ? query.get("kind") : "";
  const params = { ...period.api(), ...(q ? { q, ...(kind ? { kind } : {}) } : {}) };
  const reply = await get("diary", params);
  if (stale()) return;
  document.title = `${t("Diary")} · ${t("Today")} · VibeSynergy`;
  const { data } = reply;
  view.innerHTML = `<div class="page-head"><div><h1>${esc(t("Diary"))}</h1>
      <p class="sub">${esc(t("Your notes and check-ins, day by day, with the workouts of each day."))}</p></div></div>
    <p class="sub">${esc(t("Check in on Today or with +."))} ${esc(t("Pain and complaints:"))} <a href="#/injuries">${esc(t("Health → Complaints"))}</a></p>
    <form class="filters diary-search" role="search" data-diary-search>
      <label class="diary-search-q"><span class="visually-hidden">${esc(t("Search the diary"))}</span><input class="btn" type="search" name="q" value="${esc(q)}" maxlength="200" autocomplete="off" placeholder="${esc(t("Search the diary"))}"></label>
      <label><span class="visually-hidden">${esc(t("Kind of entry"))}</span><select class="btn" name="kind" aria-label="${esc(t("Kind of entry"))}">
        <option value=""${kind ? "" : " selected"}>${esc(t("All entries"))}</option>
        <option value="note"${kind === "note" ? " selected" : ""}>${esc(t("Notes"))}</option>
        <option value="checkin"${kind === "checkin" ? " selected" : ""}>${esc(t("Check-ins"))}</option></select></label>
      <button class="btn" type="submit">${esc(t("Search"))}</button>
      ${q ? `<a class="btn" href="#/diary${periodOnly(query)}">${esc(t("Clear search"))}</a>` : ""}
    </form>
    <form class="filters">${period.html()}</form>
    ${write ? noteFormHtml(data, today) : ""}
    <div class="flash" role="status"></div>
    <section class="card" aria-labelledby="diary-days"><h2 id="diary-days">${esc(q ? t("Search results") : t("Day by day"))}</h2>
      <div data-diary-days>${historyHtml(data, write, meta.data)}</div></section>`;

  oneOpenPerGroup(view);
  view.querySelector("[data-diary-search]").addEventListener("submit", (event) => {
    event.preventDefault();
    const f = new FormData(event.target);
    const next = new URLSearchParams(query);
    next.delete("q");
    next.delete("kind");
    const word = String(f.get("q") || "").trim();
    if (word) next.set("q", word);
    if (word && f.get("kind")) next.set("kind", String(f.get("kind")));
    const qs = next.toString();
    location.hash = `#/diary${qs ? `?${qs}` : ""}`;
  });
  period.bind(view);
  bindDiaryTalk(view.querySelector("[data-diary-days]"));
  if (!write) return;

  const flash = (message, tone = "success") => {
    view.querySelector(".flash").innerHTML = message ? `<div class="notice ${tone}">${esc(message)}</div>` : "";
  };
  // Only the days are drawn again: the note form keeps what it holds.
  const redrawDays = async () => {
    const fresh = await get("diary", params);
    if (stale()) return;
    view.querySelector("[data-diary-days]").innerHTML = historyHtml(fresh.data, write, meta.data);
  };
  const form = view.querySelector("[data-diary-note]");
  const opener = view.querySelector("[data-note-open]");
  const show = (open, { focus = true } = {}) => {
    form.hidden = !open;
    opener.setAttribute("aria-expanded", String(open));
    if (open && focus) form.querySelector("[name=text]").focus();
  };
  opener.addEventListener("click", () => {
    flash("");
    show(form.hidden);
  });
  const cancel = () => {
    form.reset();
    dropForm(KEEP, "diary-note");
    show(false);
    opener.focus();
  };
  form.querySelector("[data-note-cancel]").addEventListener("click", cancel);
  form.addEventListener("keydown", (event) => {
    if (event.key === "Escape") cancel();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    flash("");
    const f = new FormData(form);
    const tags = [...f.getAll("tag"), ...String(f.get("more_tags") || "").split(",")].map((tag) => tag.trim()).filter(Boolean);
    try {
      await post("diary/note", { text: f.get("text"), date: f.get("date"), end: f.get("end") || null, tags });
      dropForm(KEEP, "diary-note");
      form.reset();
      show(false);
      await redrawDays();
      flash(t("Note saved."));
      opener.focus();
    } catch (error) {
      flash(error.message, "error");
    }
  });
  keepForms(view, KEEP, { reveal: () => show(true, { focus: false }) });

  // Delete a note: asks once on the button itself.
  view.querySelector("[data-diary-days]").addEventListener("click", async (event) => {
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

// The period and nothing of the search, for "Clear search".
function periodOnly(query) {
  const next = new URLSearchParams(query);
  next.delete("q");
  next.delete("kind");
  const qs = next.toString();
  return qs ? `?${qs}` : "";
}

// The text with every match of `q` (case-insensitive, parts of words) in <mark>.
export function highlight(text, q) {
  const raw = String(text ?? "");
  const needle = (q || "").trim().toLowerCase();
  if (!needle) return esc(raw);
  const lower = raw.toLowerCase();
  let out = "";
  let at = 0;
  for (let hit = lower.indexOf(needle); hit >= 0; hit = lower.indexOf(needle, at)) {
    out += `${esc(raw.slice(at, hit))}<mark>${esc(raw.slice(hit, hit + needle.length))}</mark>`;
    at = hit + needle.length;
  }
  return out + esc(raw.slice(at));
}

// A search result: one entry open at a time, the others a one-line summary (#334, #336).
function searchHtml(data, write, talk) {
  const q = data.query;
  const entries = [
    ...data.notes.map((n) => ({ date: n.start_date, kind: "note", item: n })),
    ...data.checkins.map((c) => ({ date: c.date, kind: "checkin", item: c })),
  ].sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
  if (!entries.length) return `<div class="empty">${esc(t("Nothing found for “{q}”.", { q }))}</div>`;
  const rows = entries.map(({ date, kind, item }) => {
    const text = kind === "note" ? item.text : item.note;
    const chip = kind === "note" ? t("note") : t("check-in");
    let body;
    if (kind === "note") {
      const tags = item.tags.map((tag) => tagChip(tag, tagName(tag))).join(" ");
      const remove = write ? ` · <button class="linkish" type="button" data-delete-note="${esc(item.id)}">${esc(t("Delete"))}</button>` : "";
      const activity = item.activity_id ? noteActivityHtml(item) : "";
      const discuss = diaryTalkButtonHtml(item, talk);
      body = `${tags} ${highlight(item.text, q)}<div class="sub">${esc(sourceName(item.source))}${remove}${discuss ? ` · ${discuss}` : ""}</div>${activity}`;
    } else {
      const scores = Object.entries(CHECKIN_LABELS)
        .filter(([k]) => item[k] !== null && item[k] !== undefined)
        .map(([k, [label]]) => `${esc(t(label))} <b>${item[k]}</b>`)
        .join(" · ");
      body = `${scores}<div>${highlight(item.note, q)}</div>`;
    }
    return `<li><details name="diary-hit" class="diary-hit"><summary><span class="when">${esc(shortDate(date))}</span>
      <span class="chip">${esc(chip)}</span> <span class="diary-hit-line">${highlight(oneLine(text, q), q)}</span></summary>
      <div class="diary-hit-body">${body}</div></details></li>`;
  });
  return `<p class="sub" role="status">${esc(t("{n} found for “{q}”.", { n: entries.length, q }))}</p><ul class="diary-history diary-hits">${rows.join("")}</ul>`;
}

// One line around the first match, for the closed row.
function oneLine(text, q, width = 120) {
  const flat = String(text || "").split(/\s+/).join(" ");
  if (flat.length <= width) return flat;
  const at = Math.max(0, flat.toLowerCase().indexOf(q.toLowerCase()) - Math.floor(width / 3));
  return `${at ? "…" : ""}${flat.slice(at, at + width)}${at + width < flat.length ? "…" : ""}`;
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
  return `<li class="diary-daynums"><span class="when">${esc(shortDate(date))}</span><div><span class="chip recovery">${esc(t("Day"))}</span> ${parts.join(" · ")}</div></li>`;
}

function historyHtml(data, write, talk) {
  if (data.query) return searchHtml(data, write, talk);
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
  if (!entries.length) return `<div class="empty">${t("No notes, check-ins or workouts in this period yet.")}</div>`;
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
        const bits = [item.distance_m ? km(item.distance_m) : null, item.moving_s ? hoursMinutes(item.moving_s) : null].filter(Boolean);
        const own = (notes || []).map((n) => `<li>${noteBody(n, write, talk)}</li>`).join("");
        return `<li>${day}<div><span class="chip">${t("workout")}</span> <a href="#/activity/${encodeURIComponent(item.group_id)}">${esc(item.name || sportName(item.sport))}</a>${bits.length ? ` · ${esc(bits.join(" · "))}` : ""}${own ? `<ul class="diary-event-notes">${own}</ul>` : ""}</div></li>`;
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
        return `<li>${day}<div><span class="chip recovery">${t("check-in")}</span> ${scores}${item.note ? `<div>${esc(item.note)}</div>` : ""}</div></li>`;
      }
      const range = item.end_date !== item.start_date ? ` – ${esc(shortDate(item.end_date))}` : "";
      // A standalone note can still be tied to an activity outside this page's events (e.g. an
      // edge case at the edge of the period): keep its own link back in that case.
      // It says which workout (date, sport, name) and links to it.
      const activity = item.activity_id && !byGroup[item.activity_id] ? noteActivityHtml(item) : "";
      return `<li>${day}${range ? `<span class="when">${range}</span>` : ""}<div>${noteBody(item, write, talk)}${activity}</div></li>`;
  }
}
