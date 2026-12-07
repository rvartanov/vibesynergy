// Functions in the chat with the AI coach (#382 step 3b): a conversation with a helpful form.
// One shared component for every place a function's form shows: the plan builder page, the
// chat's own menu, and the questions the AI coach asks inline (#417: one form, the same
// everywhere). The form comes from the server (coach_runner/functions.py: fields, groups,
// choices, prefill). Its choices sit in closed groups, one open at a time, each with a
// one-line summary; the free text sits below them, then one button. After every choice the
// form asks the server for the option state of every field (one call, `fit`): an option that
// does not fit the answers before it is greyed with the reason (aria-disabled, its reason in
// a line it is described by), never hidden; a later choice that no longer fits is cleared
// with one short notice, never kept or replaced. Only attributes and those lines change: no
// field is drawn again, so the typed text and the focus stay. The result of "make my plan"
// is a preview card of the concept with Doorvoeren and Concept; everything is set as text,
// never as HTML.
import { scrollOnOpen, oneOpenPerGroup } from "./accordion.js";
import { ApiError, get, post } from "./api.js";
import { DAYS, chipValues, chipsHtml, shortWeekday, toggleChip } from "./chips.js";
import { esc, hoursMinutes, shortDate, sportName } from "./format.js";
import { N, language, t } from "./i18n.js";

const COACH = "coach";
const PHASES = { base: N("Base"), build: N("Build"), peak: N("Peak"), taper: N("Taper"), race: N("Race week"), recovery: N("Recovery") };
const KINDS = { load: N("load week"), recovery: N("recovery week"), taper: N("taper"), race: N("race") };

// What a refusal of the server means, by its code (never its English text).
const ERRORS = {
  busy: N("The AI coach is still working on this plan. Wait for its answer."),
  changed: N("This plan changed after it was shown. Here is the newest version: look at it again."),
  revision_running: N("A plan revision is running now: apply this when it is done."),
  not_open: N("This concept was applied or set aside already."),
  no_concept: N("This concept is not there any more."),
  no_function: N("This part could not load right now."),
  form: N("These choices could not be taken. Check them and send again."),
};

export function errorText(error) {
  // A form refused because choices do not fit (#417): name each with its reason.
  const cleared = error instanceof ApiError && error.code === "form" ? error.values?.cleared : null;
  if (cleared?.length) {
    const choices = cleared.map((c) => `${t(c.label || c.value)} (${reasonText(c.reason)})`).join("; ");
    return t("These choices do not fit: {choices}.", { choices });
  }
  const known = error instanceof ApiError && ERRORS[error.code];
  return t(known || "This part could not load right now.");
}

// --- the choices, and which fit ----------------------------------------------------------------

// Whether a field is asked with these answers (``when``: only while an earlier answer has
// this value; with a race, the sports follow from it). The server's `fit.asked` says the same.
export function asked(field, answers) {
  return Object.entries(field.when || {}).every(([key, value]) => (answers || {})[key] === value);
}

// What the chosen race already says (the athlete's own data): its sports, distance and goal
// time. Null without a race.
export function raceOf(data, answers) {
  const goal = (answers || {}).goal;
  if (!goal || goal === "none") return null;
  return (data.fields.find((f) => f.id === "goal")?.options || []).find((o) => o.value === goal) || null;
}

export function raceFacts(race) {
  if (!race) return "";
  const parts = [race.sport ? sportName(race.sport) : "", race.distance_km ? t("{km} km", { km: race.distance_km }) : "", race.goal_time ? t("goal time {time}", { time: race.goal_time }) : ""].filter(Boolean);
  return parts.length ? t("From the race: {facts}", { facts: parts.join(" · ") }) : "";
}

// Why an option does not fit, in the athlete's language (the server's English with its values).
export function reasonText(reason) {
  if (!reason?.text) return "";
  const values = { ...reason };
  if (Number.isInteger(reason.weekday)) values.day = t(DAYS[reason.weekday]);
  return t(reason.text, values);
}

function optionLabel(fieldId, option) {
  if (fieldId === "goal" && option.name) return `${option.name} · ${shortDate(option.date)}${option.priority ? ` (${option.priority})` : ""}`;
  if (option.name) return option.name;
  if (option.label) return t(option.label, option.n ? { n: option.n } : {});
  return option.value;
}

function valueLabel(field, value) {
  if (field.id === "days") return t(DAYS[Number(value)] || value);
  const option = (field.options || []).find((o) => o.value === value);
  return option ? optionLabel(field.id, option) : value;
}

// One field's answer in a few words; "" when it is open.
function answerText(field, answers) {
  const value = answers[field.id];
  if (value === undefined || value === null || value === "" || (Array.isArray(value) && !value.length)) return "";
  if (field.id === "days") return value.length === 7 ? t("every day") : t("{n} days a week", { n: value.length });
  if (field.id === "method" && value === COACH) return t("AI coach chooses the method");
  return (Array.isArray(value) ? value : [value]).map((v) => valueLabel(field, v)).join(", ");
}

// A closed group's one-line summary: its answers, or that the AI coach works it out.
export function groupSummary(data, groupId, answers, isAsked = () => true) {
  const parts = data.fields
    .filter((f) => f.group === groupId && f.kind !== "text" && isAsked(f))
    .map((f) => answerText(f, answers || {}))
    .filter(Boolean);
  return parts.join(" · ") || t("Open: your AI coach works it out");
}

// The answers as one short line: "No race · 12 weeks · Running · 4 days a week · 6–8 h".
export function formSummary(data, answers) {
  const order = ["goal", "period", "sports", "extras", "days", "hours", "method"];
  return order
    .map((id) => data.fields.find((f) => f.id === id))
    .filter(Boolean)
    .map((f) => answerText(f, answers || {}))
    .filter(Boolean)
    .join(" · ") || t("Nothing chosen: your AI coach works it out");
}

// The one short notice for choices cleared because an earlier one changed what fits.
export function clearedNotice(data, cleared) {
  return (cleared || []).map((c) => {
    const field = data.fields.find((f) => f.id === c.field);
    const choice = field ? valueLabel(field, c.value) : c.value;
    return t("{choice} no longer fits and is cleared: {reason}", { choice, reason: reasonText(c.reason) });
  }).join(" ");
}

function fieldHtml(field, answers, prefix) {
  const key = `${prefix}-${field.id}`;
  if (field.kind === "text") {
    return `<label class="fn-text" for="${key}"><span>${esc(t(field.label))}</span><span class="sub field-help" id="${key}-hint">${esc(t(field.hint))}</span>
      <textarea id="${key}" class="chat-input fn-text-input" name="${esc(field.id)}" rows="2" maxlength="1000" aria-describedby="${key}-hint" data-fn-text></textarea></label>`;
  }
  const chosen = field.kind === "many" ? answers[field.id] || [] : answers[field.id] ? [answers[field.id]] : [];
  const values = field.id === "days"
    ? DAYS.map((d, i) => [String(i), shortWeekday(i), t(d)])
    : field.options.map((o) => [o.value, optionLabel(field.id, o), optionLabel(field.id, o), Boolean(o.alone)]);
  const hide = field.when && Object.keys(field.when).length && !asked(field, answers) ? " hidden" : "";
  const facts = field.id === "goal" ? '<p class="sub fn-facts" data-fn-facts hidden></p>' : "";
  return `<div class="fn-field" data-fn-field="${esc(field.id)}"${hide}>${chipsHtml(key, chosen, {
    legend: t(field.label),
    hint: t(field.hint),
    none: null,
    values,
    min: field.min || 0,
    single: field.kind === "one",
  })}${facts}<ul class="sub fn-reasons" data-fn-reasons hidden></ul></div>`;
}

// The form's fields (all, or only `fields`) as HTML with the answers given: the choices in
// their groups (closed rows with a summary; `open`: the group drawn open, by default the
// first), the free text below them.
export function formHtml(data, answers, { fields = null, prefix = "fn", open = undefined } = {}) {
  const shown = data.fields.filter((f) => !fields || fields.includes(f.id));
  const ids = new Set(shown.map((f) => f.id));
  // A field depends on another only where that one is asked in the same form.
  const html = (f) => fieldHtml({ ...f, when: Object.fromEntries(Object.entries(f.when || {}).filter(([k]) => ids.has(k))) }, answers, prefix);
  const choices = shown.filter((f) => f.kind !== "text");
  const text = shown.filter((f) => f.kind === "text").map(html).join("");
  const groups = (data.groups || []).filter((g) => choices.some((f) => f.group === g.id));
  const loose = choices.filter((f) => !groups.some((g) => g.id === f.group)).map(html).join("");
  const first = open === undefined ? groups[0]?.id : open;
  const grouped = groups.map((g) => `<details class="collapsible fn-group" name="${esc(prefix)}-groups" data-fn-group="${esc(g.id)}"${g.id === first ? " open" : ""}>
      <summary><span>${esc(t(g.title))}</span> <span class="sub" data-summary data-fn-group-summary>${esc(groupSummary(data, g.id, answers, (f) => ids.has(f.id) && asked(f, answers)))}</span></summary>
      <div class="fn-group-body">${choices.filter((f) => f.group === g.id).map(html).join("")}</div></details>`).join("");
  // The cleared notice: a polite live region that is always there, so the line is read out
  // once when it is set; it stays until he closes it or the next clearing replaces it.
  const notice = `<div class="fn-notice" data-fn-notice-box><p class="sub" role="status" data-fn-notice></p>
      <button class="btn small" type="button" data-fn-notice-close hidden>${esc(t("Close this note"))}</button></div>`;
  return `<div class="fn-groups" data-fn-groups>${grouped}${loose}</div>${notice}${text}`;
}

// What the shown fields say now, on top of `base` (the prefill).
export function readAnswers(root, data, prefix = "fn", base = {}) {
  const out = { ...base };
  for (const field of data.fields) {
    const group = root.querySelector(`[data-chips="${prefix}-${field.id}"]`);
    if (field.kind === "text") {
      const box = root.querySelector(`[data-fn-text][name="${field.id}"]`);
      if (box) out[field.id] = box.value.trim();
      continue;
    }
    if (!group) continue;
    if (group.closest("[data-fn-field]")?.hidden) {
      delete out[field.id]; // not asked with these answers: it follows from them
      continue;
    }
    const picked = chipValues(root, `${prefix}-${field.id}`);
    out[field.id] = field.kind === "many" ? picked : picked[0] || null;
  }
  return out;
}

// The server's option state on the form: which fields are asked, which options are greyed
// and why, the answers it cleared (with one short notice), the race's facts and the groups'
// summaries. Only attributes and these lines change; no field is drawn again.
export function applyFit(root, data, fit, prefix = "fn", base = {}) {
  for (const field of data.fields) {
    const host = root.querySelector(`[data-fn-field="${field.id}"]`);
    if (!host || !Object.keys(field.when || {}).length) continue;
    const controlled = Object.keys(field.when).every((k) => root.querySelector(`[data-fn-field="${k}"]`));
    if (controlled && fit.asked && field.id in fit.asked) host.hidden = !fit.asked[field.id];
  }
  for (const c of fit.cleared || []) {
    const chip = root.querySelector(`[data-chips="${prefix}-${c.field}"] [data-chip-value="${CSS.escape(c.value)}"]`);
    chip?.setAttribute("aria-pressed", "false");
  }
  for (const field of data.fields) {
    const host = root.querySelector(`[data-fn-field="${field.id}"]`);
    if (!host || field.kind === "text") continue;
    const states = fit.states?.[field.id] || {};
    const list = host.querySelector("[data-fn-reasons]");
    // Lines about the field itself (a race the AI coach weighs, a fixed moment on a day
    // left out), then why each greyed option does not fit.
    const items = (fit.notes?.[field.id] || []).map((note) => `<li>${esc(reasonText(note))}</li>`);
    host.querySelectorAll("[data-chip-value]").forEach((chip, i) => {
      const reason = states[chip.dataset.chipValue];
      if (!reason) {
        chip.removeAttribute("aria-disabled");
        chip.removeAttribute("aria-describedby");
        delete chip.dataset.why;
        return;
      }
      const id = `${prefix}-${field.id}-why-${i}`;
      const why = `${valueLabel(field, chip.dataset.chipValue)}: ${reasonText(reason)}`;
      chip.setAttribute("aria-disabled", "true");
      chip.setAttribute("aria-describedby", id);
      chip.dataset.why = why;
      items.push(`<li id="${esc(id)}">${esc(why)}</li>`);
    });
    list.innerHTML = items.join("");
    list.hidden = !items.length;
  }
  const answers = readAnswers(root, data, prefix, base);
  const facts = root.querySelector("[data-fn-facts]");
  if (facts) {
    facts.textContent = raceFacts(raceOf(data, answers));
    facts.hidden = !facts.textContent;
  }
  for (const group of root.querySelectorAll("[data-fn-group]")) {
    const line = group.querySelector("[data-fn-group-summary]");
    const shown = (f) => {
      const host = group.querySelector(`[data-fn-field="${f.id}"]`);
      return Boolean(host) && !host.hidden;
    };
    if (line) line.textContent = groupSummary(data, group.dataset.fnGroup, answers, shown);
  }
  if (fit.cleared?.length) showNotice(root, clearedNotice(data, fit.cleared));
  return answers;
}

function showNotice(root, text) {
  const notice = root.querySelector("[data-fn-notice]");
  if (!notice) return;
  notice.textContent = text;
  const close = root.querySelector("[data-fn-notice-close]");
  if (close) close.hidden = !text;
}

// The form's last option state, once every choice made so far has its answer: a send waits
// for it, so what is sent is what the form showed.
export async function settled(root) {
  while (root?.fnPending) await root.fnPending;
}

const QUIET_MS = 150; // one call after a quick run of choices; the last one wins

// Chips toggle on click; after every choice the server gives the option state of the whole
// form (`fit`), and `changed(answers)` follows. A race chosen with no period yet takes "up to
// the race". The answers sent are the choices only: the typed text stays in the page. A
// reply that an earlier one overtook is dropped.
export function bindForm(root, data, { prefix = "fn", base = {}, say = () => {}, changed = () => {} } = {}) {
  let goal = readAnswers(root, data, prefix, base).goal;
  let asking = 0;
  let timer = null;
  let done = null;
  // A host drawn again (the chat's panel) is bound once: the earlier binding goes.
  root.fnBinding?.abort();
  root.fnBinding = new AbortController();
  root.fnPending = null;
  oneOpenPerGroup(root);
  scrollOnOpen(root, "details.fn-group");
  const refresh = async () => {
    timer = null;
    const mine = ++asking;
    const { request, ...choices } = readAnswers(root, data, prefix, base);
    try {
      const { data: fit } = await post(`chat/functions/${data.function.id}/fit`, { answers: choices });
      if (mine === asking && !timer) changed(applyFit(root, data, fit, prefix, base));
    } catch {
      // the choices stand; the server checks them again when they are sent
    } finally {
      if (mine === asking && !timer) {
        root.fnPending = null;
        done?.();
      }
    }
  };
  const later = () => {
    clearTimeout(timer);
    if (!root.fnPending) root.fnPending = new Promise((resolve) => { done = resolve; });
    timer = setTimeout(refresh, QUIET_MS);
  };
  root.addEventListener("click", (event) => {
    const close = event.target.closest?.("[data-fn-notice-close]");
    if (close && root.contains(close)) {
      showNotice(root, "");
      root.querySelector("[data-fn-group] > summary, [data-chips] button")?.focus();
      return;
    }
    if (!event.target.closest?.(`[data-chips^="${prefix}-"]`)) return;
    // A greyed chip only says why: nothing changed, so nothing to ask.
    const greyed = event.target.closest?.("[data-chips] button")?.getAttribute("aria-disabled") === "true";
    if (!toggleChip(event, say) || greyed) return;
    const now = readAnswers(root, data, prefix, base);
    if (now.goal !== goal && raceOf(data, now) && !now.period) {
      const race = root.querySelector(`[data-chips="${prefix}-period"] [data-chip-value="race"]`);
      race?.setAttribute("aria-pressed", "true");
    }
    goal = now.goal;
    changed(readAnswers(root, data, prefix, base));
    later();
  }, { signal: root.fnBinding.signal });
  if (data.fit) return applyFit(root, data, data.fit, prefix, base);
  later();
  return readAnswers(root, data, prefix, base);
}

// A function's form; `session`: the extra session it is asked in (else the main one).
export async function loadForm(id, session = null) {
  const { data } = await get(`chat/functions/${id}`, session ? { session } : {});
  return data;
}

// --- the result: a concept's preview card ---------------------------------------------------

function dollars(value) {
  if (value === null || value === undefined) return "";
  if (value > 0 && value < 0.01) return "< $0.01";
  return `$${Number(value).toFixed(2)}`;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function perSport(sports) {
  return Object.entries(sports || {}).map(([sport, n]) => `${sportName(sport)} ${n}`).join(", ");
}

function weekLine(w) {
  const parts = [
    t("Week of {day}", { day: shortDate(w.monday) }),
    [w.phase && PHASES[w.phase] ? t(PHASES[w.phase]) : "", w.kind && KINDS[w.kind] ? t(KINDS[w.kind]) : ""].filter(Boolean).join(", "),
    w.minutes ? hoursMinutes(w.minutes * 60) : "",
    perSport(w.sports) || t("no sessions"),
  ];
  return parts.filter(Boolean).join(" · ");
}

function findingText(f) {
  const found = f.found || {};
  return (language() === "nl" ? found.nl : found.en) || found.en || found.nl || "";
}

// The card's body for an open concept: what the plan is, what changes, what is left to
// weigh, and the two buttons.
function openBody(card, node, name) {
  const weeks = card.weeks || [];
  const total = Object.values(card.sports || {}).reduce((a, b) => a + b, 0);
  node.append(el("p", null, t("{weeks} weeks, {n} sessions: {sports}.", { weeks: weeks.length, n: total, sports: perSport(card.sports) || t("none") })));
  const c = card.changes || {};
  node.append(el("p", "sub", card.first_plan
    ? t("This becomes your first plan.")
    : t("Against your present plan: {added} added, {changed} changed, {moved} moved, {removed} taken out.", c)));
  const list = el("details", "fn-card-part");
  list.setAttribute("name", name);
  list.append(el("summary", null, t("Week by week")));
  const ul = el("ul", "fn-card-weeks");
  for (const w of weeks) ul.append(el("li", null, weekLine(w)));
  list.append(ul);
  node.append(list);
  const findings = card.findings || [];
  if (card.findings === null) {
    node.append(el("p", "sub", t("The plan checks could not run on this concept.")));
  } else if (findings.length) {
    const more = card.more_findings || 0;
    const box = el("details", "fn-card-part");
    box.setAttribute("name", name);
    box.append(el("summary", null, t("{n} points to weigh", { n: findings.length + more })));
    const fl = el("ul", "fn-card-findings");
    for (const f of findings) fl.append(el("li", null, findingText(f)));
    if (more) fl.append(el("li", "sub", t("and {n} more", { n: more })));
    box.append(fl);
    node.append(box);
  } else {
    node.append(el("p", "sub", t("The plan checks found nothing to weigh.")));
  }
  if (card.left_out?.length) node.append(el("p", "sub", t("{n} items moved into the past and are left out.", { n: card.left_out.length })));
  if (card.changed_since_open?.length) node.append(el("p", "sub", t("Your plan changed since this concept was made: {n} items. The concept overwrites or keeps them as it shows.", { n: card.changed_since_open.length })));
}

// A concept's preview card. `onDone(text)` after Doorvoeren or Concept; `session`: the extra
// session it is shown in (else the main one).
export function cardNode(card, { onDone = () => {}, session = null } = {}) {
  const node = el("section", "fn-card");
  const titleId = `fn-card-${card.id}-title`;
  node.setAttribute("aria-labelledby", titleId);
  node.dataset.concept = String(card.id);
  const head = el("h4", null, card.title || t("Plan preview"));
  head.id = titleId;
  node.append(head);
  node.append(el("p", "sub", t("From {start} to {end}", { start: shortDate(card.start), end: shortDate(card.end) })));
  const status = el("p", "sub fn-card-status");
  status.setAttribute("role", "status");
  status.tabIndex = -1; // focus lands here after Draft
  if (card.status === "open") {
    openBody(card, node, `fn-card-${card.id}`);
    const actions = el("p", "actions");
    const apply = el("button", "btn primary", t("Carry out"));
    apply.type = "button";
    const keep = el("button", "btn", t("Draft"));
    keep.type = "button";
    actions.append(apply, keep);
    node.append(actions, el("p", "sub", t("Carry out changes your plan at once, with an undo. Draft keeps it for later; nothing changes.")));
    const act = async (path, button) => {
      apply.disabled = keep.disabled = true;
      status.textContent = t("Saving…");
      try {
        const where = session ? { session_id: session } : {};
        const { data } = await post(`chat/concepts/${card.id}/${path}`, path === "apply" ? { version: card.version, ...where } : where);
        const fresh = await get(`chat/concepts/${card.id}`).then((r) => r.data.concept, () => null);
        const next = cardNode(fresh || { ...card, status: path === "apply" ? "submitted" : "open", revision: data.revision }, { onDone, session });
        if (path === "keep") next.querySelector(".fn-card-status").textContent = t("Kept as a draft. You find it again on the plan builder page.");
        node.replaceWith(next);
        next.querySelector(path === "apply" ? "[data-fn-undo]" : ".fn-card-status")?.focus?.();
        onDone(path === "apply" ? t("Your plan is changed.") : t("Kept as a draft."));
      } catch (error) {
        if (error instanceof ApiError && (error.code === "changed" || error.code === "not_open")) {
          // What he saw is not what is there now: show the concept as it is.
          const fresh = await get(`chat/concepts/${card.id}`).then((r) => r.data.concept, () => null);
          if (fresh) {
            const next = cardNode(fresh, { onDone, session });
            next.querySelector(".fn-card-status").textContent = errorText(error);
            node.replaceWith(next);
            next.querySelector(".fn-card-status").focus();
            return;
          }
        }
        apply.disabled = keep.disabled = false;
        status.textContent = errorText(error);
        button.focus();
      }
    };
    apply.addEventListener("click", () => act("apply", apply));
    keep.addEventListener("click", () => act("keep", keep));
  } else if (card.status === "submitted") {
    const line = el("p", null, card.revision ? t("Applied to your plan.") : t("Applied: it changed nothing in your plan."));
    node.append(line);
    if (card.revision && card.undone) {
      node.append(el("span", "chip", t("Undone")));
    } else if (card.revision) {
      const undo = el("button", "btn small", t("Undo"));
      undo.type = "button";
      undo.dataset.fnUndo = String(card.revision);
      undo.addEventListener("click", async () => {
        undo.disabled = true;
        try {
          await post(`plan/revisions/${card.revision}/revert`);
          undo.replaceWith(el("span", "chip", t("Undone")));
          status.textContent = t("Your plan is back as it was.");
        } catch (error) {
          undo.disabled = false;
          status.textContent = errorText(error);
        }
      });
      node.append(undo);
    }
  } else {
    node.append(el("p", "sub", t("Set aside: this concept changed nothing.")));
  }
  if (card.cost_usd) node.append(el("p", "sub", t("Building this plan cost {cost}.", { cost: dollars(card.cost_usd) })));
  node.append(status);
  return node;
}

// --- the request block on a page -----------------------------------------------------------

// The plan form on a page (#417): one form. The choices in their groups, one open at a time
// with a summary on the closed ones; below them a small field for anything to add in his own
// words; then one button that opens the chat with the function active and sends the choices
// and the words together. Without an AI coach it says so and links to the setting. Concepts
// kept from the chat can be shown again.
export async function mountRequest(host, id = "plan") {
  let data;
  try {
    data = await loadForm(id);
  } catch {
    host.remove();
    return;
  }
  if (!host.isConnected) return;
  const title = t(data.function.title);
  if (data.state) {
    host.innerHTML = `<h2 id="fn-request-title">${esc(title)}</h2>
      <p class="sub">${esc(data.state === "budget" ? t("The AI coach reached its monthly limit.") : t("An AI coach is needed to make your plan in a conversation."))}
      <a href="${esc(data.settings_link)}">${esc(data.state === "budget" ? t("Raise the limit") : t("Set up the AI coach"))}</a></p>`;
    return;
  }
  const answers = { ...data.prefill };
  // Kept concepts can be shown again; one left unfinished (a stop, an error, a limit) can
  // only be set aside.
  const kept = (data.kept || []).map((c) => `<li data-fn-item="${esc(c.id)}">${esc(c.title)}${c.kept ? "" : ` <span class="sub">(${esc(t("not finished"))})</span>`}
    ${c.kept ? `<button class="btn small" type="button" data-fn-show="${esc(c.id)}">${esc(t("Show"))}</button>` : ""}
    <button class="btn small" type="button" data-fn-discard="${esc(c.id)}">${esc(t("Set aside"))}</button></li>`).join("");
  host.innerHTML = `<h2 id="fn-request-title">${esc(title)}</h2>
    <p class="sub">${esc(t("Choose what you want; what you leave open, your AI coach works out. You see the plan first, then apply it or keep it as a concept."))}</p>
    ${formHtml(data, answers, { prefix: "req" })}
    <p class="actions"><button class="btn primary" type="button" data-fn-send>${esc(title)}</button></p>
    <p class="sub" role="status" data-fn-status></p>
    ${kept ? `<h3>${esc(t("Concepts from the chat"))}</h3><ul class="fn-kept">${kept}</ul>` : ""}`;
  const say = (line) => { host.querySelector("[data-fn-status]").textContent = line || ""; };
  bindForm(host, data, { prefix: "req", base: answers, say });
  host.querySelector("[data-fn-send]").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    await settled(host); // the option state of the last choice first
    const all = readAnswers(host, data, "req", answers);
    const { askChat } = await import("./chat.js");
    askChat(button, { text: all.request || t("Make my plan with these choices."), form: { function: data.function.id, answers: all } });
  });
  host.addEventListener("click", async (event) => {
    const aside = event.target.closest?.("[data-fn-discard]");
    if (aside) {
      aside.disabled = true;
      try {
        await post(`chat/concepts/${aside.dataset.fnDiscard}/discard`);
        const item = aside.closest("li");
        const list = item.parentElement;
        item.remove();
        say(t("Set aside: this concept changed nothing."));
        if (!list.children.length) {
          list.previousElementSibling?.remove();
          list.remove();
        }
        host.querySelector("[data-fn-send]")?.focus();
      } catch (error) {
        aside.disabled = false;
        say(errorText(error));
      }
      return;
    }
    const button = event.target.closest?.("[data-fn-show]");
    if (!button) return;
    const { showConcept } = await import("./chat.js");
    showConcept(button, id, Number(button.dataset.fnShow));
  });
}
