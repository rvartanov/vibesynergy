// Health → Complaints (#461): tell the AI coach in your own words what hurts or that you are
// ill; the coach keeps the log. The page shows at a glance what is active (worst first: a
// quiet icon with its name, the trend, the latest score, since when and what it means for
// training, with a one-tap "today?" better / same / worse), then the log of entries with
// the words they came from, undo and a comment, and closed rows: Limits (#332, limits.js),
// the body map (a region filters the log) and the healed ones. Two quick buttons: "I'm ill"
// (cold, fever, stomach, other; a choice saves at once) and "Something hurts" (the text
// field). There is no form with sliders. Nothing saves while you type: the message goes to
// the coach with Send; the active list and the log are drawn again after a save, never the
// message field, and unsaved input survives a reload (dirty_forms.js). The warnings are
// fixed rules, not a diagnosis.
import { oneOpenPerGroup, shortText, summarySpan } from "../accordion.js";
import { get, post } from "../api.js";
import { alpha, crossedLimit, limitKeyHtml, limitLines, limitWords, mount, rangeColour, series, token, tooltipBase } from "../charts.js";
import { dropForm, keepForms } from "../dirty_forms.js";
import { complaintTitle, esc, isNum, number, shortDate, shortDay } from "../format.js";
import { iconSvg } from "../ds_icons.js";
import { N, language, t } from "../i18n.js";
import { bindLimits, limitsHtml } from "./limits.js";

const KEEP = "complaints";
const KINDS = { niggle: N("Niggle"), injury: N("Injury"), illness: N("Illness"), pain: N("Pain") };
const TIMING_LABELS = { during: N("During training"), after: N("After training"), morning: N("In the morning"), rest: N("At rest") };
const FLAG_CLASS = { stop: "danger", warn: "warning", info: "info" };
// The quick "I'm ill" choices: the stored title is the English word, shown translated.
const ILLNESSES = [["cold", N("Cold")], ["fever", N("Fever")], ["stomach", N("Stomach")], ["other", N("Other illness")]];
const TRENDS = {
  better: { glyph: "↘", label: N("better") },
  same: { glyph: "→", label: N("same") },
  worse: { glyph: "↗", label: N("worse") },
};
const COURSE = { better: "better", same: "stable", worse: "worse" };
const TREND_RANK = { worse: 0, same: 1, null: 1, better: 2 };
const LOG_STEP = 20;

// Body map: [x, y] per part on a 120 × 250 figure. Front view: the person's right is on the
// viewer's left. Back view: the person's left is on the viewer's left. `null` side = centre.
const FRONT = {
  head: [[60, 16]],
  neck: [[60, 34]],
  shoulder: [[36, 48, "right"], [84, 48, "left"]],
  chest: [[60, 58]],
  elbow: [[28, 84, "right"], [92, 84, "left"]],
  wrist: [[23, 108, "right"], [97, 108, "left"]],
  hand: [[20, 121, "right"], [100, 121, "left"]],
  abdomen: [[60, 88]],
  hip: [[45, 110, "right"], [75, 110, "left"]],
  groin: [[54, 122, "right"], [66, 122, "left"]],
  it_band: [[40, 146, "right"], [80, 146, "left"]],
  quad: [[50, 146, "right"], [70, 146, "left"]],
  knee: [[50, 172, "right"], [70, 172, "left"]],
  shin: [[50, 198, "right"], [70, 198, "left"]],
  ankle: [[50, 223, "right"], [70, 223, "left"]],
  foot: [[47, 236, "right"], [73, 236, "left"]],
  toe: [[44, 245, "right"], [76, 245, "left"]],
};
const BACK = {
  upper_back: [[60, 60]],
  lower_back: [[60, 96]],
  glute: [[50, 118, "left"], [70, 118, "right"]],
  hamstring: [[50, 148, "left"], [70, 148, "right"]],
  calf: [[50, 196, "left"], [70, 196, "right"]],
  achilles: [[50, 221, "left"], [70, 221, "right"]],
  heel: [[50, 238, "left"], [70, 238, "right"]],
};

const cap = (text) => text.charAt(0).toUpperCase() + text.slice(1);
const partName = (part) => (part === "it_band" ? t("IT band") : cap(t(part.replace(/_/g, " "))));
const formId = (item) => `complaint-${String(item.id).replace(/[^a-zA-Z0-9_-]/g, "-")}`;

const isIllness = (item) => item.kind === "illness";
const titleOf = (item) => (isIllness(item) ? t(item.title) : complaintTitle(item));
const kindName = (item) => t(KINDS[item.kind] || item.kind || "");

function painColor(pain) {
  if (pain === null || pain === undefined) return token("muted");
  if (pain <= 3) return token("msg-success");
  if (pain <= 6) return token("msg-warning-border");
  return token("msg-danger");
}

function bodyMap(parts, view, injuries) {
  const open = injuries.filter((i) => i.status !== "resolved");
  const dots = Object.entries(parts)
    .flatMap(([part, spots]) =>
      spots.map(([x, y, side]) => {
        const s = side || "none";
        const hurt = open.find((i) => i.body_part === part && (i.side === s || i.side === "both" || (!side && i.side !== "none")));
        const label = `${side ? `${cap(t(side))} ` : ""}${partName(part).toLowerCase()}${hurt ? `, ${hurt.latest_pain ?? "?"}/10` : ""}`;
        const fill = hurt ? painColor(hurt.latest_pain) : "var(--surface)";
        return `<g class="body-dot${hurt ? " hurt" : ""}" data-part="${part}"${side ? ` data-side="${side}"` : ""} role="button" tabindex="0" aria-label="${esc(label)}"><title>${esc(label)}</title><circle cx="${x}" cy="${y}" r="${hurt ? 5.5 : 4}" style="fill:${fill}"/></g>`;
      }),
    )
    .join("");
  const [l, r] = view === "front" ? [t("R"), t("L")] : [t("L"), t("R")];
  return `<svg class="body-map" viewBox="0 0 120 252" width="160" height="336">
    <g class="silhouette">
      <circle cx="60" cy="16" r="12"/>
      <path d="M44 40 H76 Q84 40 84 50 L80 108 Q60 116 40 108 L36 50 Q36 40 44 40 Z"/>
      <path class="limb arm" d="M38 48 L28 84 L20 121"/><path class="limb arm" d="M82 48 L92 84 L100 121"/>
      <path class="limb leg" d="M50 110 L50 172 L50 232"/><path class="limb leg" d="M70 110 L70 172 L70 232"/>
    </g>
    <text x="6" y="248" class="side-mark">${l}</text><text x="108" y="248" class="side-mark">${r}</text>
    ${dots}</svg>`;
}


// A quiet icon with an accessible name: what kind of complaint it is.
function kindIcon(item) {
  const name = kindName(item);
  return `<span class="complaint-icon" role="img" aria-label="${esc(name)}" title="${esc(name)}">${iconSvg(isIllness(item) ? "battery-charging" : "activity", { size: 18 })}</span>`;
}

// The trend as a quiet icon with its name; nothing when the trend is not known.
function trendHtml(trend) {
  const def = TRENDS[trend];
  if (!def) return "";
  const label = t(def.label);
  return `<span class="complaint-trend ${trend}" role="img" aria-label="${esc(label)}" title="${esc(label)}">${def.glyph}</span>`;
}

// The pattern of an entry (#328) in a few words; only what was filled in.
function patternText(e) {
  const parts = [e.frequency, e.duration].filter(Boolean).map((w) => t(w));
  if (e.provoking?.length) parts.push(e.provoking.join(", "));
  return parts.join(", ");
}

// Worsening first, then the higher score, then the newest.
function byUrgency(a, b) {
  const rank = (i) => TREND_RANK[String(i.status_line?.trend ?? null)] ?? 1;
  return rank(a) - rank(b) || (b.latest_pain ?? -1) - (a.latest_pain ?? -1) || String(b.onset).localeCompare(String(a.onset));
}

function itemHtml(item, { canWrite, open = false, painRange = null }) {
  const id = formId(item);
  const resolved = item.status === "resolved";
  const line = item.status_line || {};
  const flags = (item.flags || [])
    .map((f) => `<p class="notice ${FLAG_CLASS[f.level] ?? "warning"}">${f.level === "stop" ? `<b>${esc(t("Stop."))}</b> ` : ""}${esc(f.message)}</p>`)
    .join("");
  const attention = (item.flags || []).some((f) => f.level === "stop" || f.level === "warn");
  const score = isNum(item.latest_pain) ? `<span class="complaint-score">${esc(t("{n}/10", { n: number(item.latest_pain) }))}</span>` : "";
  const since = resolved ? t("healed on {date}", { date: shortDate(item.resolved_on) }) : t("since {date}", { date: shortDate(item.onset) });
  const today = canWrite && !resolved
    ? `<div class="complaint-today" role="group" aria-label="${esc(t("How is it today?"))}"><span class="sub">${esc(t("today?"))}</span>
        ${["better", "same", "worse"].map((k) => `<button class="btn small" type="button" data-today="${k}">${esc(t(k))}</button>`).join("")}</div>`
    : "";
  const buttons = !canWrite
    ? ""
    : resolved
      ? `<button class="btn" type="button" data-status="active">${esc(t("Reopen"))}</button>`
      : `${item.status === "active" ? `<button class="btn" type="button" data-status="improving">${esc(t("Improving"))}</button>` : `<button class="btn" type="button" data-status="active">${esc(t("Worse again"))}</button>`}
         <button class="btn" type="button" data-status="resolved">${esc(t("Resolved"))}</button>`;
  const notes = canWrite
    ? `<form class="injury-notes" data-complaint-notes data-keep data-dirty-key="${esc(id)}-notes">
        <label class="visually-hidden" for="${id}-notes">${esc(t("Add a note"))}</label>
        <input class="btn" id="${id}-notes" name="notes" maxlength="1000" placeholder="${esc(t("Add a note: physio advice, diagnosis, return-to-run step"))}" required>
        <button class="btn" type="submit">${esc(t("Add"))}</button></form>`
    : "";
  const chart = !isIllness(item) && item.pain_log?.length
    ? `<div class="legend"><span><i style="background:var(--s2)"></i>${esc(t("Pain (0–10)"))}</span><span><i style="background:var(--s1)"></i><span class="load-name">${esc(t("Training load"))}</span></span></div>
       <div class="chart injury-chart" data-complaint-chart role="img" aria-label="${esc(t("Daily pain next to training"))}"></div>${limitKeyHtml(painRange, (v) => `${v}/10`)}`
    : "";
  return `<li class="complaint-item" data-id="${esc(item.id)}">
    <div class="complaint-main">${kindIcon(item)}
      <div class="complaint-what">
        <p class="complaint-line"><span class="gear-name">${esc(titleOf(item))}</span>${score}${trendHtml(line.trend)}
          ${attention ? `<span class="visually-hidden">${esc(t("Needs attention"))}</span>` : ""}</p>
        <p class="sub">${esc(since)}${item.status === "improving" ? ` · ${esc(t("improving"))}` : ""}</p>
        ${line.training && !resolved ? `<p class="complaint-training">${esc(line.training)}</p>` : ""}
      </div>
    </div>
    ${today}
    <details class="collapsible gear-row complaint-row" name="${resolved ? "complaints-healed" : "complaints"}" data-complaint-row${open ? " open" : ""}>
      <summary><span>${esc(t("Details"))}</span> ${summarySpan([chart ? t("Chart") : "", item.notes ? t("Notes") : "", buttons || notes ? t("Actions") : ""].filter(Boolean).join(" · ") || t("Nothing more."))}</summary>
      <div class="gear-panel">
        ${flags}${chart}
        ${buttons || notes ? `<div class="injury-actions">${buttons}${notes}</div>` : ""}
        ${item.notes ? `<pre class="injury-notes-text">${esc(item.notes)}</pre>` : ""}
        <p class="sub" role="status" aria-live="polite" data-complaint-status></p>
      </div>
    </details>
  </li>`;
}

// One entry of the log: the day, the complaint, what was logged, who wrote it, the words it
// came from (closed), undo and a comment.
function entryHtml(entry, canWrite) {
  const illness = entry.kind === "illness";
  const bits = [illness ? t("started") : "", isNum(entry.pain) ? t("{n}/10", { n: number(entry.pain) }) : "", patternText(entry), entry.course ? t(entry.course === "stable" ? "same" : entry.course) : "", entry.affects_movement ? t("changes how you move") : "", entry.note || ""].filter(Boolean);
  const who = entry.author === "coach" ? t("the AI coach") : entry.author === "user" ? t("you") : "";
  const key = `${esc(entry.injury_id)}|${esc(entry.date)}`;
  const comment = canWrite
    ? `<form class="entry-comment" data-entry-comment hidden><label class="visually-hidden" for="c-${key.replace(/\W/g, "-")}">${esc(t("Comment"))}</label>
        <input class="btn" id="c-${key.replace(/\W/g, "-")}" name="text" maxlength="500" required><button class="btn" type="submit">${esc(t("Save"))}</button></form>`
    : "";
  return `<li class="complaint-entry" data-entry="${key}">
    <p class="complaint-entry-line"><b>${esc(shortDay(entry.date))}</b> · ${esc(entry.title)}${bits.length ? ` · ${esc(bits.join(" · "))}` : ""}${who ? ` <span class="sub">(${esc(who)})</span>` : ""}</p>
    ${entry.source_text ? `<details class="collapsible" name="entry-words"><summary>${esc(t("Your words"))}</summary><p class="entry-words">${esc(entry.source_text)}</p></details>` : ""}
    ${canWrite ? `<p class="actions"><button class="btn small" type="button" data-entry-undo>${esc(t("Undo"))}</button>
      <button class="btn small" type="button" data-entry-comment-open aria-expanded="false">${esc(t("Add a comment"))}</button></p>${comment}` : ""}
  </li>`;
}

// Every entry of every complaint, newest first, as plain rows to draw.
function entriesOf(injuries) {
  return injuries
    .flatMap((i) => (i.pain_log || []).map((e) => ({ ...e, injury_id: i.id, title: titleOf(i), kind: i.kind, body_part: i.body_part, side: i.side })))
    .sort((a, b) => String(b.date).localeCompare(String(a.date)) || String(a.title).localeCompare(String(b.title)));
}

const matchesSpot = (item, spot) => !spot || (item.body_part === spot.part && (!spot.side || item.side === spot.side || item.side === "both"));

function composerHtml(today) {
  return `<form class="card complaint-ask" data-complaint-ask data-keep data-dirty-key="complaint-ask" aria-label="${esc(t("Tell the AI coach how you feel"))}">
      <label class="visually-hidden" for="complaint-ask-text">${esc(t("Tell the AI coach how you feel"))}</label>
      <textarea class="btn wide" id="complaint-ask-text" name="text" rows="2" maxlength="4000" placeholder="${esc(t("Tell the AI coach how you feel…"))}"></textarea>
      <p class="actions"><button class="btn primary" type="submit">${esc(t("Send"))}</button>
        <button class="btn" type="button" data-ill-open aria-expanded="false" aria-controls="complaint-ill">${esc(t("I'm ill"))}</button>
        <button class="btn" type="button" data-hurts>${esc(t("Something hurts"))}</button></p>
      <div id="complaint-ill" class="complaint-ill" data-ill hidden>
        <p class="actions" role="group" aria-label="${esc(t("What kind of ill?"))}">${ILLNESSES.map(([k, label]) => `<button class="btn" type="button" data-ill-choice="${k}">${esc(t(label))}</button>`).join("")}</p>
        <label>${esc(t("Since"))} <input class="btn" type="date" name="since" value="${esc(today)}" max="${esc(today)}"></label>
      </div>
      <p class="sub" role="status" aria-live="polite" data-complaint-ask-status></p>
    </form>`;
}

export async function render(view, ctx) {
  const { meta, stale } = ctx;
  document.title = `${t("Complaints")} · ${t("Health")} · VibeSynergy`;
  const reply = await get("injuries", { lang: language() });
  if (stale()) return;
  const share = meta?.data?.share;
  const canWrite = !share || share.can_write;
  const today = meta?.data?.today || new Date().toISOString().slice(0, 10);
  const state = { data: reply.data, period: reply.meta.period, canWrite, spot: null, shown: LOG_STEP, openId: ctx.openId || null };
  const activeLimits = (reply.data.limits || []).filter((l) => l.status === "active").length;
  view.innerHTML = `<div class="page-head"><div><h1>${esc(t("Complaints"))}</h1>
      <p class="sub">${esc(t("Tell the AI coach what hurts or that you are ill. The AI coach keeps the log and says what it means for training."))}</p></div></div>
    ${canWrite ? `<div data-ask-host>${composerHtml(today)}</div>` : ""}
    <section class="card" aria-labelledby="complaints-now"><h2 id="complaints-now" data-now-title></h2>
      <p class="sub" role="status" aria-live="polite" data-now-status></p><div data-now></div></section>
    <details class="card collapsible" name="complaints-more" data-limits-row><summary><span>${esc(t("Limits ({n})", { n: activeLimits }))}</span> ${summarySpan(activeLimits ? t("The plan works around them.") : t("No limits."))}</summary>
      <div data-limits-host></div></details>
    <details class="card collapsible" name="complaints-more" data-map-row><summary><span>${esc(t("Body map"))}</span> ${summarySpan(t("Choose a spot to see only its entries in the log."))}</summary>
      <p class="sub">${esc(t("Choose a spot to see only its entries in the log."))}</p>
      <div class="body-maps" role="group" aria-label="${esc(t("Body map: choose a spot to filter the log"))}" data-map></div></details>
    <section class="card" aria-labelledby="complaints-log"><h2 id="complaints-log" tabindex="-1">${esc(t("Log"))}</h2>
      <p class="sub" role="status" aria-live="polite" data-log-status></p><div data-log></div></section>
    <div data-healed></div>
    <p class="sub">${esc(t(reply.data.note))}</p>`;
  const limitsHost = view.querySelector("[data-limits-host]");
  limitsHost.innerHTML = limitsHtml(reply.data.limits || [], { canWrite, openId: ctx.openLimit }).replace(/^<section class="card limits"/, '<section class="limits"');
  if (ctx.openLimit) view.querySelector("[data-limits-row]").open = true;
  draw(view, ctx, state);
  if (canWrite) {
    bindComposer(view, ctx, state);
    bindLimits(view, {
      post,
      dropForm,
      keepKey: KEEP,
      language,
      rerender: async (id, message) => {
        await render(view, { ...ctx, openId: null, openLimit: id });
        const said = view.querySelector("[data-limits-status]");
        if (said) said.textContent = message;
        view.querySelector(`.limit-item[data-limit-id="${CSS.escape(id)}"] summary`)?.focus();
      },
    });
    watchChat(view, ctx, state);
  }
  for (const host of [view.querySelector("[data-ask-host]"), limitsHost]) if (host) keepForms(host, KEEP, { reveal: (form) => reveal(view, form) });
}

// Open what holds a form: a complaint's row (and the healed list), or a limit's row.
function reveal(view, form) {
  const limitRow = form.closest("[data-limit-row]");
  if (limitRow) {
    limitRow.open = true;
    form.closest("[data-limits-row]")?.setAttribute("open", "");
    return;
  }
  form.closest("[data-limits-row]")?.setAttribute("open", "");
  const row = form.closest("[data-complaint-row]");
  form.closest(".complaints-healed")?.setAttribute("open", "");
  if (row) row.open = true;
}

// The active list, the healed ones, the body map and the log, from the state. The message
// field and the limits are never drawn again here.
function draw(view, ctx, state) {
  const { data, canWrite } = state;
  const open = data.injuries.filter((i) => i.status !== "resolved").sort(byUrgency);
  const healed = data.injuries.filter((i) => i.status === "resolved");
  const rowOf = (i) => itemHtml(i, { canWrite, open: i.id === state.openId, painRange: data.pain_range });
  view.querySelector("[data-now-title]").textContent = t("Active ({n})", { n: open.length });
  view.querySelector("[data-now]").innerHTML = open.length
    ? `<ul class="plain gear-list complaint-list">${open.map(rowOf).join("")}</ul>`
    : `<p class="empty">${esc(t("Nothing hurts. Good."))}</p>`;
  view.querySelector("[data-healed]").innerHTML = healed.length
    ? `<details class="card collapsible complaints-healed" name="complaints-more"${healed.some((i) => i.id === state.openId) ? " open" : ""}><summary><span>${esc(t("Healed ({n})", { n: healed.length }))}</span> ${summarySpan(shortText(healed.map(titleOf).join(", ")))}</summary><ul class="plain gear-list complaint-list">${healed.map(rowOf).join("")}</ul></details>`
    : "";
  drawLog(view, state);
  view.querySelector("[data-map]").innerHTML = `<figure><figcaption>${esc(t("Front"))}</figcaption>${bodyMap(FRONT, "front", data.injuries)}</figure><figure><figcaption>${esc(t("Back"))}</figcaption>${bodyMap(BACK, "back", data.injuries)}</figure>`;
  bindMapDots(view, state);
  markSpot(view, state.spot);
  oneOpenPerGroup(view);
  for (const li of view.querySelectorAll(".complaint-item")) bindItem(li, view, ctx, state);
  for (const host of view.querySelectorAll("[data-now], [data-healed]")) keepForms(host, KEEP, { offer: false, reveal: (form) => reveal(view, form) });
}

function drawLog(view, state) {
  const entries = entriesOf(state.data.injuries.filter((i) => matchesSpot(i, state.spot)));
  const filter = state.spot
    ? `<p class="actions"><span class="chip">${esc(`${state.spot.side ? `${cap(t(state.spot.side))} ` : ""}${partName(state.spot.part).toLowerCase()}`)}</span>
        <button class="btn small" type="button" data-spot-clear>${esc(t("Show all"))}</button></p>`
    : "";
  const shown = entries.slice(0, state.shown);
  view.querySelector("[data-log]").innerHTML = `${filter}${
    shown.length
      ? `<ul class="plain complaint-log">${shown.map((e) => entryHtml(e, state.canWrite)).join("")}</ul>`
      : `<p class="empty">${esc(state.spot ? t("No entries for this spot.") : t("Nothing logged yet."))}</p>`
  }${entries.length > shown.length ? `<p class="actions"><button class="btn" type="button" data-log-more>${esc(t("Show more"))}</button></p>` : ""}`;
  const log = view.querySelector("[data-log]");
  log.querySelector("[data-spot-clear]")?.addEventListener("click", () => setSpot(view, state, null));
  log.querySelector("[data-log-more]")?.addEventListener("click", () => {
    state.shown += LOG_STEP;
    drawLog(view, state);
    log.querySelector(`.complaint-entry:nth-child(${state.shown - LOG_STEP + 1}) button`)?.focus();
  });
  for (const li of log.querySelectorAll(".complaint-entry")) bindEntry(li, view, state);
}

function setSpot(view, state, spot) {
  state.spot = spot;
  state.shown = LOG_STEP;
  markSpot(view, spot);
  drawLog(view, state);
  view.querySelector("[data-log-status]").textContent = spot ? t("Showing the entries for this spot.") : t("Showing all entries.");
}

function markSpot(view, spot) {
  for (const dot of view.querySelectorAll("[data-map] .body-dot")) {
    dot.classList.toggle("selected", Boolean(spot) && dot.dataset.part === spot.part && (dot.dataset.side || null) === (spot.side || null));
    dot.setAttribute("aria-pressed", String(dot.classList.contains("selected")));
  }
}

function bindMapDots(view, state) {
  const pick = (dot) => {
    const same = state.spot && state.spot.part === dot.dataset.part && (state.spot.side || null) === (dot.dataset.side || null);
    setSpot(view, state, same ? null : { part: dot.dataset.part, side: dot.dataset.side || null });
  };
  for (const dot of view.querySelectorAll("[data-map] .body-dot")) {
    dot.addEventListener("click", () => pick(dot));
    dot.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        pick(dot);
      }
    });
  }
}

// Draw the data again from the server (the message field stays), then say what happened.
async function reload(view, ctx, state, { openId = state.openId, say = "", focus = null } = {}) {
  const reply = await get("injuries", { lang: language() });
  if (ctx.stale() || !view.isConnected) return;
  state.data = reply.data;
  state.period = reply.meta.period;
  state.openId = openId;
  draw(view, ctx, state);
  if (say) view.querySelector("[data-now-status]").textContent = say;
  if (focus) view.querySelector(focus)?.focus();
}

// The AI coach writes entries in the chat: draw again when the chat closes.
function watchChat(view, ctx, state) {
  const onClose = (event) => {
    if (!view.isConnected) {
      document.removeEventListener("close", onClose, true);
      return;
    }
    if (event.target?.classList?.contains("chat-dialog")) reload(view, ctx, state, { say: t("Updated.") });
  };
  document.addEventListener("close", onClose, true);
}

function bindComposer(view, ctx, state) {
  const form = view.querySelector("[data-complaint-ask]");
  const status = form.querySelector("[data-complaint-ask-status]");
  const ill = form.querySelector("[data-ill]");
  const opener = form.querySelector("[data-ill-open]");
  const field = form.querySelector("[name=text]");
  opener.addEventListener("click", () => {
    ill.hidden = !ill.hidden;
    opener.setAttribute("aria-expanded", String(!ill.hidden));
    if (!ill.hidden) ill.querySelector("[data-ill-choice]").focus();
  });
  form.querySelector("[data-hurts]").addEventListener("click", () => field.focus());
  for (const button of ill.querySelectorAll("[data-ill-choice]")) {
    button.addEventListener("click", async () => {
      const choice = ILLNESSES.find(([k]) => k === button.dataset.illChoice);
      status.classList.remove("error-text");
      status.textContent = t("Saving…");
      try {
        const since = form.querySelector("[name=since]").value;
        const reply = await post("diary/injury", { kind: "illness", title: choice[1], ...(since ? { date: since } : {}) });
        ill.hidden = true;
        opener.setAttribute("aria-expanded", "false");
        status.textContent = "";
        await reload(view, ctx, state, { openId: reply.data.id, say: t("Logged: {title}.", { title: t(choice[1]) }), focus: "[data-ill-open]" });
      } catch (error) {
        status.classList.add("error-text");
        status.textContent = t("Not saved: {error}", { error: error.message });
      }
    });
  }
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = field.value.trim();
    if (!text) {
      status.textContent = t("Write a few words first.");
      field.focus();
      return;
    }
    const { askChat } = await import("../chat.js");
    status.textContent = "";
    // The words go out first: without an AI coach (the chat shows the set-up notice) or
    // when the send fails they stay in the field and in the kept draft.
    if (await askChat(form.querySelector("[type=submit]"), { text })) {
      field.value = "";
      dropForm(KEEP, "complaint-ask");
    }
  });
}

function bindEntry(li, view, state) {
  const [injuryId, day] = li.dataset.entry.split("|");
  const say = (text) => {
    view.querySelector("[data-log-status]").textContent = text;
  };
  li.querySelector("[data-entry-undo]")?.addEventListener("click", async () => {
    try {
      await post("diary/injury/entry", { injury_id: injuryId, date: day, action: "undo" });
      await reload(view, { stale: () => false }, state, { say: "" });
      say(t("Entry undone."));
      view.querySelector("#complaints-log")?.focus();
    } catch (error) {
      say(t("Not saved: {error}", { error: error.message }));
    }
  });
  const open = li.querySelector("[data-entry-comment-open]");
  const form = li.querySelector("[data-entry-comment]");
  open?.addEventListener("click", () => {
    form.hidden = !form.hidden;
    open.setAttribute("aria-expanded", String(!form.hidden));
    if (!form.hidden) form.querySelector("input").focus();
  });
  form?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = String(new FormData(form).get("text") || "").trim();
    if (!text) return;
    try {
      await post("diary/injury/entry", { injury_id: injuryId, date: day, action: "comment", text });
      await reload(view, { stale: () => false }, state, {});
      say(t("Comment saved."));
    } catch (error) {
      say(t("Not saved: {error}", { error: error.message }));
    }
  });
}

// The pain chart is drawn when its row opens (a closed row has no width to draw in).
function drawChart(li, state) {
  const el = li.querySelector("[data-complaint-chart]");
  if (!el || el.dataset.drawn) return;
  const item = state.data.injuries.find((i) => i.id === li.dataset.id);
  if (!item) return;
  el.dataset.drawn = "1";
  painChart(el, item, state.data.load, state.period, state.data.pain_range);
}

function bindItem(li, view, ctx, state) {
  const row = li.querySelector("[data-complaint-row]");
  row.addEventListener("toggle", () => {
    if (row.open) drawChart(li, state);
  });
  if (row.open) drawChart(li, state);
  const id = li.dataset.id;
  const say = (text, error = false) => {
    const status = li.querySelector("[data-complaint-status]");
    status.classList.toggle("error-text", error);
    status.textContent = text;
  };
  for (const button of li.querySelectorAll("[data-today]")) {
    button.addEventListener("click", async () => {
      const item = state.data.injuries.find((i) => i.id === id);
      const kind = button.dataset.today;
      try {
        // The score of the last entry carries on: only the course is new.
        await post("diary/injury", {
          injury_id: id,
          course: COURSE[kind],
          ...(isNum(item?.latest_pain) ? { pain: item.latest_pain } : {}),
        });
        await reload(view, ctx, state, { say: t("Saved: {title}, {how} today.", { title: titleOf(item), how: t(kind) }) });
        view.querySelector(`.complaint-item[data-id="${CSS.escape(id)}"] [data-today="${kind}"]`)?.focus();
      } catch (error) {
        say(t("Not saved: {error}", { error: error.message }), true);
      }
    });
  }
  for (const button of li.querySelectorAll("[data-status]")) {
    button.addEventListener("click", async () => {
      try {
        await post("diary/injury", { injury_id: id, status: button.dataset.status });
        await reload(view, ctx, state, { openId: id, say: t("Marked {status}.", { status: t(button.dataset.status) }) });
      } catch (error) {
        say(t("Not saved: {error}", { error: error.message }), true);
      }
    });
  }
  const notes = li.querySelector("[data-complaint-notes]");
  notes?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = String(new FormData(notes).get("notes") || "").trim();
    if (!text) return;
    try {
      await post("diary/injury", { injury_id: id, notes: text });
      dropForm(KEEP, notes.dataset.dirtyKey);
      await reload(view, ctx, state, { openId: id, say: t("Saved."), focus: `.complaint-item[data-id="${CSS.escape(id)}"] [name=notes]` });
    } catch (error) {
      say(t("Not saved: {error}", { error: error.message }), true);
    }
  });
}

// One day's pain bar: past a limit in its colour with stripes (never colour alone).
function painBar(entry, range, plain) {
  const hit = crossedLimit(entry.pain, range);
  const tone = entry.affects_movement ? "danger" : hit?.tone;
  if (!tone) return { value: entry.pain, itemStyle: { color: plain } };
  const colour = rangeColour(tone);
  return { value: entry.pain, itemStyle: { color: colour, decal: { symbol: "rect", symbolSize: 0.6, rotation: Math.PI / 4, dashArrayX: [1, 0], dashArrayY: [2, 3], color: alpha(token("surface"), 0.55) } } };
}

// Pain bars next to the daily training load, since the complaint started (at most the
// period the page has: the last 120 days), until it healed. A day at or over a pain limit
// of the safety floor (#218) takes the limit's colour and a striped pattern, the limits are
// dashed lines and the tooltip names them; pain that changes how you move is danger.
function painChart(el, injury, load, period, painRange = null) {
  const start = [injury.onset, period.start].sort()[1];
  const end = injury.resolved_on && injury.resolved_on < period.end ? injury.resolved_on : period.end;
  const days = [];
  for (let d = new Date(`${start}T00:00:00Z`); d.toISOString().slice(0, 10) <= end; d.setUTCDate(d.getUTCDate() + 1)) {
    days.push(d.toISOString().slice(0, 10));
  }
  const pain = Object.fromEntries(injury.pain_log.map((e) => [e.date, e]));
  const iLoad = load.columns.indexOf("activity.load");
  const iTime = load.columns.indexOf("activity.duration");
  const byDay = Object.fromEntries(load.rows.map((r) => [r[0], r]));
  const hasLoad = iLoad >= 0 && load.rows.some((r) => r[iLoad] !== null);
  const loadName = hasLoad ? t("Training load") : t("Training time (min)");
  const loadValue = (d) => {
    const row = byDay[d];
    if (!row) return 0;
    return hasLoad ? row[iLoad] ?? 0 : Math.round((row[iTime] ?? 0) / 60);
  };
  const muted = token("muted");
  const orange = series(2);
  const loads = days.map(loadValue);
  const anyLoad = loads.some((v) => v > 0);
  const legendName = el.parentElement.querySelector(".load-name");
  if (legendName) legendName.textContent = anyLoad ? loadName : t("No training in this period");
  mount(el, {
    grid: { left: 36, right: 44, top: 12, bottom: 28 },
    tooltip: {
      ...tooltipBase(),
      trigger: "axis",
      formatter: (items) => {
        const d = items[0].axisValue;
        const e = pain[d];
        const lines = [`<b>${esc(shortDate(d))}</b>`];
        const words = e ? limitWords(crossedLimit(e.pain, painRange)) : "";
        if (e) lines.push(`${esc(t("Pain {n}/10", { n: e.pain }))} · ${esc(TIMING_LABELS[e.timing] ? t(TIMING_LABELS[e.timing]) : e.timing)}${e.affects_movement ? ` · ${esc(t("changes movement"))}` : ""}${words ? `<br>${esc(words)}` : ""}${e.note ? `<br>${esc(e.note)}` : ""}`);
        lines.push(`${esc(loadName)} ${esc(number(loadValue(d)))}`);
        return lines.join("<br>");
      },
    },
    xAxis: { type: "category", data: days, axisLabel: { color: muted, formatter: (d) => shortDate(d), hideOverlap: true }, axisLine: { lineStyle: { color: token("axis") } } },
    yAxis: [
      { type: "value", min: 0, max: 10, interval: 2, axisLabel: { color: muted }, splitLine: { lineStyle: { color: token("grid") } } },
      { type: "value", min: 0, show: anyLoad, axisLabel: { color: muted }, splitLine: { show: false } },
    ],
    series: [
      {
        name: loadName,
        type: "line",
        yAxisIndex: 1,
        data: loads,
        showSymbol: false,
        lineStyle: { width: 1.5, color: series(1) },
        areaStyle: { color: alpha(series(1), 0.08) },
        z: 1,
      },
      {
        name: t("Pain"),
        type: "bar",
        data: days.map((d) => (pain[d] ? painBar(pain[d], painRange, orange) : null)),
        barMaxWidth: 12,
        markLine: limitLines(painRange),
        z: 2,
      },
    ],
  });
}
