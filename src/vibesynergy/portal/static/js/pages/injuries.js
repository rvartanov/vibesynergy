// Health → Complaints (#247): the one home of complaints and injuries. "Add a complaint"
// opens the form with the body map (it moved here from the diary). What hurts now is an
// accordion: each complaint is one closed row (title, latest pain, since when, its status);
// one is open at a time. Open, it shows the warnings, the pain next to the training of each
// day, a small form to log today's pain with its own Save button, the status buttons and
// the notes (physio advice, diagnosis, return-to-run step). Healed ones fold away below.
// Nothing saves while you type; a save redraws only that complaint, so a field being typed
// in elsewhere is never drawn again, and unsaved input survives a reload (dirty_forms.js).
// The warnings are fixed rules, not a diagnosis. Below them: Limits (#332, limits.js), what
// you train around for longer. #328 part two: an open complaint shows what today's rules make
// of it (which sports rest, what stays possible, how to resume), its professional assessment
// and earlier periods, each with a small form; the add form takes an approximate earlier
// start with a range of scores, never invented daily scores.
import { oneOpenPerGroup } from "../accordion.js";
import { get, post } from "../api.js";
import { alpha, mount, series, token, tooltipBase } from "../charts.js";
import { dropForm, keepForms, markClean } from "../dirty_forms.js";
import { complaintTitle, esc, isNum, longDate, number, shortDate } from "../format.js";
import { N, language, t } from "../i18n.js";
import { patternFieldsHtml, patternValues } from "../quicklog.js";
import { bindLimits, limitsHtml } from "./limits.js";

const KEEP = "complaints";
const KINDS = { niggle: N("Niggle"), injury: N("Injury"), illness: N("Illness") };
const TIMING_LABELS = { during: N("During training"), after: N("After training"), morning: N("In the morning"), rest: N("At rest") };
const FLAG_CLASS = { stop: "danger", warn: "warning", info: "info" };
// A professional's assessment (#328).
const ASSESSORS = { physiotherapist: N("A physiotherapist"), doctor: N("A doctor") };
const VERDICTS = { train: N("keep training"), avoid: N("keep training and avoid the movements named"), rest: N("rest") };
const scoreOptions = (picked = "") => `<option value="">–</option>${Array.from({ length: 11 }, (_, n) => `<option value="${n}"${String(n) === String(picked) ? " selected" : ""}>${n}</option>`).join("")}`;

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

function select(name, options, current, id) {
  return `<select class="btn" name="${name}" id="${id}">${options
    .map(([v, label]) => `<option value="${esc(v)}"${v === current ? " selected" : ""}>${esc(label)}</option>`)
    .join("")}</select>`;
}

/** The closed row's one line: the latest pain, since when, and how it goes. */
function complaintSummary(item) {
  const parts = [isNum(item.latest_pain) ? t("pain {n}/10", { n: number(item.latest_pain) }) : t("no pain logged")];
  parts.push(item.resolved_on ? t("healed on {date}", { date: shortDate(item.resolved_on) }) : t("since {date}", { date: onsetText(item, shortDate) }));
  if (item.status && item.status !== "resolved") parts.push(t(item.status));
  return parts.join(" · ");
}

// The start as exact as it was told (#328): a day, or "about <month>".
function onsetText(item, format = longDate) {
  if (item.onset_precision === "month") return t("about {month}", { month: monthText(item.onset) });
  if (item.onset_precision === "week") return t("about the week of {date}", { date: format(item.onset) });
  return format(item.onset);
}

function monthText(day) {
  return new Date(`${day}T00:00:00Z`).toLocaleDateString(language(), { month: "short", year: "numeric", timeZone: "UTC" });
}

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

// The form that adds a complaint (or logs pain on one at that spot): opened by its button.
function addHtml(data, today) {
  const c = data.choices;
  return `<p class="actions"><button class="btn" type="button" data-complaint-add-open aria-expanded="false" aria-controls="complaint-add">${esc(t("Add a complaint"))}</button></p>
    <form class="card diary-pain complaint-add" id="complaint-add" data-complaint-add data-keep data-dirty-key="complaint-add" aria-labelledby="complaint-add-title" hidden>
      <h2 id="complaint-add-title">${esc(t("Add a complaint"))}</h2>
      <div class="diary-pain-grid">
        <div class="body-maps" role="group" aria-label="${esc(t("Body map: choose where it hurts"))}">
          <figure><figcaption>${esc(t("Front"))}</figcaption>${bodyMap(FRONT, "front", data.injuries)}</figure>
          <figure><figcaption>${esc(t("Back"))}</figcaption>${bodyMap(BACK, "back", data.injuries)}</figure>
        </div>
        <div class="diary-pain-form settings-grid">
          <label>${esc(t("Where"))} ${select("body_part", [["", t("Choose on the map…")], ...c.body_parts.map((p) => [p, partName(p)])], "", "complaint-add-part")}</label>
          <label>${esc(t("Side"))} ${select("side", c.sides.map((s) => [s, s === "none" ? t("Centre / n.a.") : cap(t(s))]), "none", "complaint-add-side")}</label>
          <label>${esc(t("Pain today"))} <span class="pain-value">3/10</span><input type="range" name="pain" min="0" max="10" value="3"></label>
          <label>${esc(t("When"))} ${select("timing", c.timings.map((w) => [w, t(TIMING_LABELS[w])]), "after", "complaint-add-timing")}</label>
          <label>${esc(t("Kind"))} ${select("kind", c.kinds.map((k) => [k, cap(t(k))]), "niggle", "complaint-add-kind")}</label>
          <label>${esc(t("Date"))} <input class="btn" type="date" name="date" value="${esc(today)}" max="${esc(today)}"></label>
          <label class="check"><input type="checkbox" name="affects_movement"> ${esc(t("It changes how I move"))}</label>
          ${patternFieldsHtml(c, "complaint-add-more")}
          <details class="ql-pattern" name="complaint-add-more" data-complaint-add-earlier>
            <summary>${esc(t("It started earlier (optional)"))}</summary>
            <p class="sub">${esc(t("About when it started and how much it hurt in that time; no exact dates or daily scores needed."))}</p>
            <div class="settings-grid">
              <label>${esc(t("Started about"))} <input class="btn" type="month" name="period_start" max="${esc(today.slice(0, 7))}" placeholder="YYYY-MM"></label>
              <label>${esc(t("Pain from"))} <select class="btn" name="period_pain_low">${scoreOptions()}</select></label>
              <label>${esc(t("Pain up to"))} <select class="btn" name="period_pain_high">${scoreOptions()}</select></label>
            </div>
          </details>
          <label class="diary-text">${esc(t("Note"))} <input class="btn wide" name="note" maxlength="500" placeholder="${esc(t("e.g. tight after the long run"))}"></label>
          <p class="actions"><button class="btn primary" type="submit">${esc(t("Log pain"))}</button>
            <button class="btn" type="button" data-complaint-add-cancel>${esc(t("Cancel"))}</button></p>
          <p class="sub" role="status" aria-live="polite" data-complaint-add-status></p>
        </div>
      </div>
    </form>`;
}

// The pattern of an entry (#328) in a few words; only what was filled in.
function patternText(e) {
  const parts = [e.frequency, e.duration].filter(Boolean).map((w) => t(w));
  if (e.provoking?.length) parts.push(e.provoking.join(", "));
  return parts.join(", ");
}

function painLogHtml(log) {
  if (!log?.length) return `<p class="sub">${esc(t("No pain logged yet."))}</p>`;
  const rows = [...log].reverse().slice(0, 21).map((e) => `<tr><th scope="row">${esc(shortDate(e.date))}</th>
    <td class="num">${isNum(e.pain) ? `${esc(number(e.pain))}/10` : "—"}</td>
    <td>${e.affects_movement ? esc(t("changes how you move")) : ""}</td><td>${esc([patternText(e), e.note].filter(Boolean).join(" · "))}</td></tr>`).join("");
  return `<div class="table-wrap"><table aria-label="${esc(t("Pain log"))}"><thead><tr><th scope="col">${esc(t("Day"))}</th><th scope="col" class="num">${esc(t("Pain"))}</th><th scope="col"><span class="visually-hidden">${esc(t("Movement"))}</span></th><th scope="col">${esc(t("Note"))}</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function itemHtml(item, { canWrite, open = false, choices }) {
  const id = formId(item);
  const resolved = item.status === "resolved";
  const kind = t(KINDS[item.kind] || item.kind || "");
  const facts = [kind, t("since {date}", { date: onsetText(item) })];
  if (item.resolved_on) facts.push(t("healed on {date}", { date: longDate(item.resolved_on) }));
  if (isNum(item.worst_pain)) facts.push(t("worst {n}/10", { n: number(item.worst_pain) }));
  const flags = (item.flags || [])
    .map((f) => `<p class="notice ${FLAG_CLASS[f.level] ?? "warning"}">${f.level === "stop" ? `<b>${esc(t("Stop."))}</b> ` : ""}${esc(f.message)}</p>`)
    .join("");
  const attention = (item.flags || []).some((f) => f.level === "stop" || f.level === "warn");
  const options = Array.from({ length: 11 }, (_, n) => `<option value="${n}">${n}</option>`).join("");
  const painForm = canWrite && !resolved
    ? `<form class="complaint-pain" data-complaint-pain data-keep data-dirty-key="${esc(id)}" aria-label="${esc(t("Log today's pain"))}">
        <label for="${id}-pain">${esc(t("Pain today"))}</label>
        <select class="btn" id="${id}-pain" name="pain" required><option value="">–</option>${options}</select>
        <label for="${id}-timing">${esc(t("When"))}</label>
        ${select("timing", choices.timings.map((w) => [w, t(TIMING_LABELS[w])]), "after", `${id}-timing`)}
        <label class="check"><input type="checkbox" name="affects_movement"> ${esc(t("It changes how I move"))}</label>
        ${patternFieldsHtml(choices)}
        <label for="${id}-note">${esc(t("Note"))}</label>
        <input class="btn" id="${id}-note" name="note" maxlength="500">
        <p class="actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
          <span class="sub" role="status" aria-live="polite" data-complaint-status></span></p>
      </form>`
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
  const sections = `${id}-sections`;
  const more = canWrite && !resolved ? `${assessmentFormHtml(item, id, sections)}${periodFormHtml(id, sections)}` : "";
  const chart = item.pain_log?.length
    ? `<div class="legend"><span><i style="background:var(--s2)"></i>${esc(t("Pain (0–10)"))}</span><span><i style="background:var(--s1)"></i><span class="load-name">${esc(t("Training load"))}</span></span></div>
       <div class="chart injury-chart" data-complaint-chart role="img" aria-label="${esc(t("Daily pain next to training"))}"></div>`
    : `<p class="sub">${esc(t("No pain logged yet."))}</p>`;
  return `<li class="complaint-item" data-id="${esc(item.id)}">
    <details class="collapsible gear-row complaint-row" name="${resolved ? "complaints-healed" : "complaints"}" data-complaint-row${open ? " open" : ""}>
      <summary><span class="gear-what"><span class="gear-name">${esc(complaintTitle(item))}</span>
        <span class="sub" data-complaint-summary>${attention ? `<span class="visually-hidden">${esc(t("Needs attention"))}: </span>` : ""}${esc(complaintSummary(item))}</span></span></summary>
      <div class="gear-panel">
        <p class="sub">${esc(facts.filter(Boolean).join(" · "))}</p>
        ${flags}${restrictionHtml(item)}${knownHtml(item)}${chart}${painForm}
        ${buttons || notes ? `<div class="injury-actions">${buttons}${notes}</div>` : ""}
        ${item.notes ? `<pre class="injury-notes-text">${esc(item.notes)}</pre>` : ""}
        <details class="collapsible" name="${esc(sections)}"><summary>${esc(t("Pain log ({n})", { n: (item.pain_log || []).length }))}</summary>${painLogHtml(item.pain_log)}</details>
        ${more}
      </div>
    </details>
  </li>`;
}

// What today's rules make of this complaint (#328): the same lines as the advice.
function restrictionHtml(item) {
  const lines = item.restriction?.lines || [];
  if (!lines.length) return "";
  return `<div class="notice info" data-complaint-restriction><b>${esc(t("Today"))}</b><ul class="sub advice-restrictions">${lines.map((line) => `<li>${esc(line)}</li>`).join("")}</ul></div>`;
}

// The professional's assessment and the earlier periods, as they were told (#328).
function knownHtml(item) {
  const out = [];
  const a = item.assessment;
  if (a) {
    const said = t("{who} assessed it on {date}: {verdict}.", { who: t(ASSESSORS[a.by] || a.by), date: longDate(a.on), verdict: t(VERDICTS[a.verdict] || a.verdict) });
    out.push(`<p class="sub" data-complaint-assessment>${esc(said)}${a.advice ? ` ${esc(t("Advice: {advice}", { advice: a.advice }))}` : ""}</p>`);
  }
  for (const span of item.spans || []) {
    const range = isNum(span.pain_low) && span.pain_low !== span.pain_high ? `${span.pain_low}–${span.pain_high}` : `${span.pain_high}`;
    const since = span.start_precision === "month" ? t("about {month}", { month: monthText(span.start) }) : longDate(span.start);
    const text = span.end
      ? t("Earlier: pain {range}/10 from {start} to {end}.", { range, start: since, end: longDate(span.end) })
      : t("Earlier: pain {range}/10 since {start}.", { range, start: since });
    out.push(`<p class="sub" data-complaint-span>${esc(text)}</p>`);
  }
  return out.join("");
}

function assessmentFormHtml(item, id, group) {
  const a = item.assessment || {};
  return `<details class="collapsible" name="${esc(group)}" data-complaint-section="assessment"><summary>${esc(t("Assessed by a professional"))}</summary>
    <form class="settings-grid" data-complaint-assessment-form data-keep data-dirty-key="${esc(id)}-assessment">
      <label>${esc(t("By"))} ${select("assessed_by", [["", "–"], ["physiotherapist", t("physiotherapist")], ["doctor", t("doctor")]], a.by || "", `${id}-assessed-by`)}</label>
      <label>${esc(t("Date"))} <input class="btn" type="date" name="assessed_on" value="${esc(a.on || "")}"></label>
      <label>${esc(t("Verdict"))} ${select("assessed_verdict", [["", "–"], ...Object.entries(VERDICTS).map(([v, label]) => [v, t(label)])], a.verdict || "", `${id}-assessed-verdict`)}</label>
      <label class="diary-text">${esc(t("Their advice"))} <input class="btn wide" name="assessed_advice" maxlength="1000" value="${esc(a.advice || "")}" placeholder="${esc(t("e.g. keep training, no overhead work for now"))}"></label>
      <p class="sub">${esc(t("A verdict to keep training lets radiating pain or night pain stop resting the whole day; red flags always rest."))}</p>
      <p class="actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button><span class="sub" role="status" aria-live="polite" data-section-status></span></p>
    </form></details>`;
}

function periodFormHtml(id, group) {
  return `<details class="collapsible" name="${esc(group)}" data-complaint-section="period"><summary>${esc(t("An earlier period"))}</summary>
    <form class="settings-grid" data-complaint-period-form data-keep data-dirty-key="${esc(id)}-period">
      <p class="sub">${esc(t("About when it started and how much it hurt in that time; no exact dates or daily scores needed."))}</p>
      <label>${esc(t("Started about"))} <input class="btn" type="month" name="period_start" required placeholder="YYYY-MM"></label>
      <label>${esc(t("Until (empty: still now)"))} <input class="btn" type="date" name="period_end"></label>
      <label>${esc(t("Pain from"))} <select class="btn" name="period_pain_low">${scoreOptions()}</select></label>
      <label>${esc(t("Pain up to"))} <select class="btn" name="period_pain_high" required>${scoreOptions()}</select></label>
      <p class="actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button><span class="sub" role="status" aria-live="polite" data-section-status></span></p>
    </form></details>`;
}

/** An earlier period from a form (#328): only what was filled in. */
function periodValues(f) {
  const out = {};
  if (!f.get("period_start")) return out;
  out.period_start = String(f.get("period_start"));
  if (f.get("period_end")) out.period_end = String(f.get("period_end"));
  for (const name of ["period_pain_low", "period_pain_high"]) {
    if (f.get(name) !== null && f.get(name) !== "") out[name] = Number(f.get(name));
  }
  return out;
}

export async function render(view, ctx) {
  const { meta, stale } = ctx;
  document.title = `${t("Complaints")} · ${t("Health")} · VibeSynergy`;
  const reply = await get("injuries", { lang: language() });
  if (stale()) return;
  const { data } = reply;
  const share = meta?.data?.share;
  const canWrite = !share || share.can_write;
  const today = meta?.data?.today || new Date().toISOString().slice(0, 10);
  const state = { data, period: reply.meta.period, canWrite };
  const open = data.injuries.filter((i) => i.status !== "resolved");
  const healed = data.injuries.filter((i) => i.status === "resolved");
  const list = (items) => `<ul class="plain gear-list complaint-list">${items.map((i) => itemHtml(i, { canWrite, open: i.id === ctx.openId, choices: data.choices })).join("")}</ul>`;
  view.innerHTML = `<div class="page-head"><div><h1>${esc(t("Complaints"))}</h1>
      <p class="sub">${esc(t("What hurts now and how it goes. Open a complaint to log today's pain or change how it goes."))}</p></div></div>
    ${canWrite ? addHtml(data, today) : ""}
    <section class="card" aria-labelledby="complaints-now"><h2 id="complaints-now">${esc(t("Now ({n})", { n: open.length }))}</h2>
      ${open.length ? list(open) : `<p class="empty">${esc(t("Nothing hurts. Good."))}</p>`}</section>
    ${healed.length ? `<details class="card collapsible complaints-healed"${healed.some((i) => i.id === ctx.openId) ? " open" : ""}><summary>${esc(t("Healed ({n})", { n: healed.length }))}</summary>${list(healed)}</details>` : ""}
    ${limitsHtml(data.limits || [], { canWrite, openId: ctx.openLimit })}
    <p class="sub">${esc(t(data.note))}</p>`;
  oneOpenPerGroup(view);
  for (const li of view.querySelectorAll(".complaint-item")) bindItem(li, view, ctx, state);
  if (canWrite) bindAdd(view, ctx, state);
  // Limits (#332) with the complaints: a share link with write access writes them too.
  if (canWrite) {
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
  }
  keepForms(view, KEEP, { reveal: (form) => reveal(view, form) });
  if (ctx.openId) {
    const li = itemFor(view, ctx.openId);
    (li?.querySelector(ctx.focus || "[name=pain]") || li?.querySelector("summary"))?.focus();
  }
}

const itemFor = (view, id) => [...view.querySelectorAll(".complaint-item")].find((el) => el.dataset.id === id);

// Open what holds a form: a complaint's row (and the healed list), a limit's row, or the
// add form.
function reveal(view, form) {
  if (form.matches("[data-complaint-add]")) {
    showAdd(view, true, { focus: false });
    return;
  }
  const limitRow = form.closest("[data-limit-row]");
  if (limitRow) {
    limitRow.open = true;
    return;
  }
  const row = form.closest("[data-complaint-row]");
  form.closest(".complaints-healed")?.setAttribute("open", "");
  if (row) row.open = true;
}

// The pain chart is drawn when its row opens (a closed row has no width to draw in).
function drawChart(li, state) {
  const el = li.querySelector("[data-complaint-chart]");
  if (!el || el.dataset.drawn) return;
  const item = state.data.injuries.find((i) => i.id === li.dataset.id);
  if (!item) return;
  el.dataset.drawn = "1";
  painChart(el, item, state.data.load, state.period);
}

// Draw one complaint again from the server, open, without touching the others. One that
// moved between now and healed redraws the page with it open.
async function redrawItem(li, view, ctx, state, focus) {
  const id = li.dataset.id;
  const reply = await get("injuries", { lang: language() });
  if (ctx.stale() || !li.isConnected) return null;
  state.data = reply.data;
  state.period = reply.meta.period;
  const item = reply.data.injuries.find((i) => i.id === id);
  const wasHealed = Boolean(li.closest(".complaints-healed"));
  if (!item || (item.status === "resolved") !== wasHealed) {
    await render(view, { ...ctx, openId: id, focus });
    return itemFor(view, id);
  }
  const holder = document.createElement("ul");
  holder.innerHTML = itemHtml(item, { canWrite: state.canWrite, open: true, choices: reply.data.choices });
  const fresh = holder.firstElementChild;
  li.replaceWith(fresh);
  bindItem(fresh, view, ctx, state);
  keepForms(fresh, KEEP, { offer: false });
  fresh.querySelector(focus)?.focus();
  return fresh;
}

function bindItem(li, view, ctx, state) {
  const row = li.querySelector("[data-complaint-row]");
  row.addEventListener("toggle", () => {
    if (row.open) drawChart(li, state);
  });
  if (row.open) drawChart(li, state);
  const id = li.dataset.id;
  const painForm = li.querySelector("[data-complaint-pain]");
  painForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const status = painForm.querySelector("[data-complaint-status]");
    const f = new FormData(painForm);
    if (f.get("pain") === "") {
      status.textContent = t("Choose today's pain first.");
      painForm.querySelector("[name=pain]").focus();
      return;
    }
    status.classList.remove("error-text");
    status.textContent = t("Saving…");
    try {
      const reply = await post("diary/injury", {
        injury_id: id,
        pain: Number(f.get("pain")),
        timing: f.get("timing"),
        affects_movement: f.get("affects_movement") === "on",
        note: String(f.get("note") || "").trim() || null,
        ...patternValues(painForm),
      });
      dropForm(KEEP, painForm.dataset.dirtyKey);
      const fresh = await redrawItem(li, view, ctx, state, "[data-complaint-pain] [type=submit]");
      const said = fresh?.querySelector("[data-complaint-status]");
      const stop = (reply.data.flags || []).find((x) => x.level === "stop");
      if (said) said.textContent = stop ? stop.message : t("Saved.");
    } catch (error) {
      status.classList.add("error-text");
      status.textContent = t("Not saved: {error}", { error: error.message });
    }
  });
  for (const button of li.querySelectorAll("[data-status]")) {
    button.addEventListener("click", async () => {
      try {
        await post("diary/injury", { injury_id: id, status: button.dataset.status });
        const fresh = await redrawItem(li, view, ctx, state, "[data-status]");
        const said = fresh?.querySelector("[data-complaint-status]");
        if (said) said.textContent = t("Marked {status}.", { status: t(button.dataset.status) });
      } catch (error) {
        say(li, error);
      }
    });
  }
  // The assessment and an earlier period (#328): each its own Save, a redraw of this row.
  const sectionForms = [
    ["[data-complaint-assessment-form]", (f) => {
      const out = {};
      for (const name of ["assessed_by", "assessed_on", "assessed_verdict", "assessed_advice"]) {
        if (String(f.get(name) || "").trim()) out[name] = String(f.get(name)).trim();
      }
      return out;
    }, "[data-complaint-section=assessment] > summary"],
    ["[data-complaint-period-form]", periodValues, "[data-complaint-section=period] > summary"],
  ];
  for (const [selector, values, focus] of sectionForms) {
    const form = li.querySelector(selector);
    form?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const status = form.querySelector("[data-section-status]");
      status.classList.remove("error-text");
      status.textContent = t("Saving…");
      try {
        await post("diary/injury", { injury_id: id, ...values(new FormData(form)) });
        dropForm(KEEP, form.dataset.dirtyKey);
        const fresh = await redrawItem(li, view, ctx, state, focus);
        const said = fresh?.querySelector("[data-complaint-status]");
        if (said) said.textContent = t("Saved.");
      } catch (error) {
        status.classList.add("error-text");
        status.textContent = t("Not saved: {error}", { error: error.message });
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
      await redrawItem(li, view, ctx, state, "[name=notes]");
    } catch (error) {
      say(li, error);
    }
  });
}

function say(li, error) {
  const status = li.querySelector("[data-complaint-status]");
  if (status) {
    status.classList.add("error-text");
    status.textContent = t("Not saved: {error}", { error: error.message });
  } else {
    li.querySelector(".gear-panel")?.insertAdjacentHTML("afterbegin", `<p class="notice error" role="alert">${esc(error.message)}</p>`);
  }
}

function showAdd(view, open, { focus = true } = {}) {
  const form = view.querySelector("[data-complaint-add]");
  const opener = view.querySelector("[data-complaint-add-open]");
  if (!form || !opener) return;
  form.hidden = !open;
  opener.setAttribute("aria-expanded", String(open));
  if (open && focus) form.querySelector(".body-dot")?.focus();
}

function bindAdd(view, ctx, state) {
  const form = view.querySelector("[data-complaint-add]");
  const opener = view.querySelector("[data-complaint-add-open]");
  if (!form || !opener) return;
  const status = form.querySelector("[data-complaint-add-status]");
  const partSelect = form.querySelector("[name=body_part]");
  const sideSelect = form.querySelector("[name=side]");
  const range = form.querySelector("[name=pain]");
  opener.addEventListener("click", () => showAdd(view, form.hidden));
  const cancel = () => {
    form.reset();
    range.dispatchEvent(new Event("input"));
    showSelection();
    dropForm(KEEP, "complaint-add");
    showAdd(view, false);
    opener.focus();
  };
  form.querySelector("[data-complaint-add-cancel]").addEventListener("click", cancel);
  form.addEventListener("keydown", (event) => {
    if (event.key === "Escape") cancel();
  });
  const showSelection = () => {
    for (const dot of form.querySelectorAll(".body-dot")) {
      dot.classList.toggle("selected", dot.dataset.part === partSelect.value && (dot.dataset.side || "none") === sideSelect.value);
    }
  };
  const pick = (part, side) => {
    partSelect.value = part;
    sideSelect.value = side || "none";
    const open = state.data.injuries.find((i) => i.status !== "resolved" && i.body_part === part && i.side === sideSelect.value);
    if (open) form.querySelector("[name=kind]").value = open.kind;
    partSelect.dispatchEvent(new Event("change", { bubbles: true }));
  };
  for (const dot of form.querySelectorAll(".body-dot")) {
    dot.addEventListener("click", () => pick(dot.dataset.part, dot.dataset.side));
    dot.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        pick(dot.dataset.part, dot.dataset.side);
      }
    });
  }
  partSelect.addEventListener("change", showSelection);
  sideSelect.addEventListener("change", showSelection);
  range.addEventListener("input", () => {
    form.querySelector(".pain-value").textContent = `${range.value}/10`;
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    status.classList.remove("error-text");
    const f = new FormData(form);
    if (!f.get("body_part")) {
      status.textContent = t("Choose where it hurts on the map or in the list.");
      partSelect.focus();
      return;
    }
    if (f.get("period_start") && f.get("period_pain_high") === "") {
      status.textContent = t("Give the highest pain of that time too.");
      form.querySelector("[name=period_pain_high]").focus();
      return;
    }
    status.textContent = t("Saving…");
    try {
      const reply = await post("diary/injury", {
        body_part: f.get("body_part"),
        side: f.get("side"),
        pain: Number(f.get("pain")),
        timing: f.get("timing"),
        kind: f.get("kind"),
        date: f.get("date"),
        affects_movement: f.get("affects_movement") === "on",
        note: String(f.get("note") || "").trim() || null,
        ...patternValues(form),
        ...periodValues(f),
      });
      dropForm(KEEP, "complaint-add");
      markClean("complaint-add");
      await render(view, { ...ctx, openId: reply.data.id });
      const fresh = itemFor(view, reply.data.id);
      const said = fresh?.querySelector("[data-complaint-status]");
      const stop = (reply.data.flags || []).find((x) => x.level === "stop");
      if (said) said.textContent = stop ? stop.message : t("Logged: {title}, {n}/10.", { title: complaintTitle(reply.data), n: f.get("pain") });
    } catch (error) {
      status.classList.add("error-text");
      status.textContent = t("Not saved: {error}", { error: error.message });
    }
  });
}

// Pain bars next to the daily training load, since the complaint started (at most the
// period the page has: the last 120 days), until it healed.
function painChart(el, injury, load, period) {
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
        if (e) lines.push(`${esc(t("Pain {n}/10", { n: e.pain }))} · ${esc(TIMING_LABELS[e.timing] ? t(TIMING_LABELS[e.timing]) : e.timing)}${e.affects_movement ? ` · ${esc(t("changes movement"))}` : ""}${e.note ? `<br>${esc(e.note)}` : ""}`);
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
        data: days.map((d) => (pain[d] ? { value: pain[d].pain, itemStyle: { color: pain[d].affects_movement ? token("msg-danger") : orange } } : null)),
        barMaxWidth: 12,
        z: 2,
      },
    ],
  });
}
