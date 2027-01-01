// Functions in the chat with the AI coach (#382 step 3b): a conversation with a helpful form.
// One shared component for every place a function's form shows: the plan builder page, the
// chat's own menu, and the questions the AI coach asks inline (#417: one form, the same
// everywhere). The form comes from the server (coach_runner/functions.py: fields, groups,
// choices, prefill), prefilled with what the athlete saved. Its choices sit in closed groups,
// one open at a time, each with a one-line summary; the free text sits below them, then one
// button. After every choice the form asks the server for the option state of every field
// (one call, `fit`): an option that does not fit the answers before it is greyed with its
// reason written on the option itself (aria-disabled), never hidden. Opening the form never
// announces anything: a saved choice that no longer fits simply shows as not chosen, greyed
// with its reason. Only the athlete's own change moves a later choice: to the nearest that
// fits (or to "let the AI coach choose"), said in one plain line by that field. Only
// attributes and those lines change: no field is drawn again, so the typed text and the
// focus stay. The result of "make my plan" is a preview card of the concept with Doorvoeren
// and Concept; everything is set as text, never as HTML.
import { scrollOnOpen, oneOpenPerGroup } from "./accordion.js";
import { ApiError, get, post } from "./api.js";
import { dropUnsaved, keepUnsaved, markDirty, offerRestore, storedUnsaved } from "./dirty_forms.js";
import { DAYS, chipValues, chipsHtml, shortWeekday, toggleChip } from "./chips.js";
import { esc, hoursMinutes, km, shortDate, shortDay, sportName } from "./format.js";
import { N, language, t } from "./i18n.js";
import { noRaceHtml, openReady } from "./ready_link.js";
import { returning } from "./view_memory.js";

const COACH = "coach";
const PHASES = { base: N("Base"), build: N("Build"), peak: N("Peak"), taper: N("Taper"), race: N("Race week"), recovery: N("Recovery") };
const KINDS = { load: N("load week"), recovery: N("recovery week"), taper: N("taper"), race: N("race") };

// What a refusal of the server means, by its code (never its English text).
const ERRORS = {
  busy: N("The AI coach is still working on this plan. Wait for its answer."),
  changed: N("This plan changed after it was shown. Here is the newest version: look at it again."),
  revision_running: N("A plan revision is running now: apply this when it is done."),
  not_open: N("This concept was applied or discarded already."),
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
  const parts = [race.sport ? sportName(race.sport) : "", race.distance_km ? km(race.distance_km * 1000, Number.isInteger(race.distance_km) ? 0 : 1) : "", race.goal_time ? t("goal time {time}", { time: race.goal_time }) : ""].filter(Boolean);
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
  if (option.date) return [option.name, shortDay(option.date)].filter(Boolean).join(" · ");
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

// A closed group's one-line summary: its answers, or that the AI coach works it out (when
// one is on).
export function groupSummary(data, groupId, answers, isAsked = () => true) {
  const parts = data.fields
    .filter((f) => f.group === groupId && f.kind !== "text" && isAsked(f))
    .map((f) => answerText(f, answers || {}))
    .filter(Boolean);
  return parts.join(" · ") || (data.state === "off" ? t("Nothing chosen yet") : t("Open: your AI coach works it out"));
}

// The answers as one short line: "No race · 12 weeks · Running · 4 days a week · 6–8 h".
export function formSummary(data, answers) {
  const order = ["goal", "period", "sports", "extras", "days", "hours", "method"];
  return order
    .map((id) => data.fields.find((f) => f.id === id))
    .filter(Boolean)
    .map((f) => answerText(f, answers || {}))
    .filter(Boolean)
    .join(" · ") || (data.state === "off" ? t("Nothing chosen yet") : t("Nothing chosen: your AI coach works it out"));
}

// The short names of the fields, for the line that says a choice moved.
const FIELD_NAMES = {
  goal: N("Goal"), period: N("Period"), sports: N("Sports"), extras: N("Extras"),
  days: N("Training days"), hours: N("Time a week"), method: N("Method"),
};

// The one plain line by a field whose choice moved after the athlete's own change (#417):
// "Period is now 16 weeks, because no race is chosen."
export function changeLine(data, change) {
  const field = data.fields.find((f) => f.id === change.field);
  const name = t(FIELD_NAMES[change.field] || field?.label || change.field);
  const label = (value) => {
    const text = field ? valueLabel(field, value) : value;
    return change.field === "period" ? text.charAt(0).toLocaleLowerCase(language()) + text.slice(1) : text;
  };
  const reason = change.reason || {};
  const because = reason.because ? t(reason.because, { ...reason, choice: label(change.from) }) : reasonText(reason);
  if (change.to === COACH) return t("{field}: your AI coach chooses now, because {because}.", { field: name, because });
  if (change.to) return t("{field} is now {choice}, because {because}.", { field: name, choice: label(change.to), because });
  return t("{field}: your AI coach works it out now, because {because}.", { field: name, because });
}

// The line by a field (empty until a choice there moves).
const changeHtml = (id) => `<p class="sub fn-change" role="status" data-fn-change="${esc(id)}"></p>`;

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
  })}${facts}<ul class="sub fn-reasons" data-fn-reasons hidden></ul>${field.loose ? changeHtml(field.id) : ""}</div>`;
}

// The form's fields (all, or only `fields`) as HTML with the answers given: the choices in
// their groups (closed rows with a summary; `open`: the group drawn open, by default the
// first), the free text below them.
export function formHtml(data, answers, { fields = null, prefix = "fn", open = undefined } = {}) {
  // The plan settings (kind "settings") are no field of chips: the page adds their groups.
  const shown = data.fields.filter((f) => f.kind !== "settings" && (!fields || fields.includes(f.id)));
  const ids = new Set(shown.map((f) => f.id));
  // A field depends on another only where that one is asked in the same form.
  const html = (f) => fieldHtml({ ...f, when: Object.fromEntries(Object.entries(f.when || {}).filter(([k]) => ids.has(k))) }, answers, prefix);
  const choices = shown.filter((f) => f.kind !== "text");
  const text = shown.filter((f) => f.kind === "text").map(html).join("");
  const groups = (data.groups || []).filter((g) => choices.some((f) => f.group === g.id));
  const loose = choices.filter((f) => !groups.some((g) => g.id === f.group)).map((f) => html({ ...f, loose: true })).join("");
  const first = open === undefined ? groups[0]?.id : open;
  // The line that says a choice moved sits right below its group, so it is seen also when
  // the group is closed (a later group the athlete did not open).
  const grouped = groups.map((g) => {
    const mine = choices.filter((f) => f.group === g.id);
    return `<details class="collapsible fn-group" name="${esc(prefix)}-groups" data-fn-group="${esc(g.id)}" data-open-key="fn-${esc(g.id)}"${g.id === first ? " open" : ""}>
      <summary><span>${esc(t(g.title))}</span> <span class="sub" data-summary data-fn-group-summary>${esc(groupSummary(data, g.id, answers, (f) => ids.has(f.id) && asked(f, answers)))}</span></summary>
      <div class="fn-group-body">${mine.map(html).join("")}</div></details>
      <div class="fn-changes">${mine.map((f) => changeHtml(f.id)).join("")}</div>`;
  }).join("");
  return `<div class="fn-groups" data-fn-groups>${grouped}${loose}</div>${text}`;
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

// A greyed option carries its reason on itself, as a second line in the chip (part of its
// name, so it is heard as well as seen); an option that fits again loses it.
function markChip(chip, reason, label) {
  let why = chip.querySelector(".chip-why");
  if (!reason) {
    chip.removeAttribute("aria-disabled");
    why?.remove();
    delete chip.dataset.why;
    return;
  }
  const text = reasonText(reason);
  chip.setAttribute("aria-disabled", "true");
  chip.dataset.why = `${label}: ${text}`;
  if (!why) {
    why = document.createElement("span");
    why.className = "chip-why";
    const gap = document.createElement("span");
    gap.className = "visually-hidden";
    gap.textContent = ": ";
    why.append(gap, document.createElement("span"));
    chip.append(why);
  }
  why.lastElementChild.textContent = text;
}

// Says in the line by a field that its choice moved (empty text: the line goes).
function sayChange(root, field, text) {
  const line = root.querySelector(`[data-fn-change="${CSS.escape(field)}"]`);
  if (line && line.textContent !== text) line.textContent = text;
}

// The server's option state on the form: which fields are asked, which options are greyed
// and why (on the option), the answers it cleared, where they moved after the athlete's own
// change (`own`: then one line by each such field), the race's facts and the groups'
// summaries. Only attributes and these lines change; no field is drawn again.
export function applyFit(root, data, fit, prefix = "fn", base = {}, { own = false } = {}) {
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
  if (own) {
    for (const moved of fit.fallbacks || []) {
      if (moved.to) {
        for (const chip of root.querySelectorAll(`[data-chips="${prefix}-${moved.field}"] [data-chip-value]`)) {
          chip.setAttribute("aria-pressed", String(chip.dataset.chipValue === moved.to));
        }
      }
      sayChange(root, moved.field, changeLine(data, moved));
    }
  }
  for (const field of data.fields) {
    const host = root.querySelector(`[data-fn-field="${field.id}"]`);
    if (!host || field.kind === "text") continue;
    const states = fit.states?.[field.id] || {};
    const list = host.querySelector("[data-fn-reasons]");
    // Lines about the field itself (a race the AI coach weighs, a fixed moment on a day
    // left out), then why each greyed option does not fit.
    const items = (fit.notes?.[field.id] || []).map((note) => `<li>${esc(reasonText(note))}</li>`);
    host.querySelectorAll("[data-chip-value]").forEach((chip) => {
      markChip(chip, states[chip.dataset.chipValue], valueLabel(field, chip.dataset.chipValue));
    });
    const html = items.join("");
    if (list.innerHTML !== html) list.innerHTML = html;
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
  return answers;
}

// The form's last option state, once every choice made so far has its answer: a send waits
// for it, so what is sent is what the form showed.
export async function settled(root) {
  while (root?.fnPending) await root.fnPending;
}

const QUIET_MS = 150; // one call after a quick run of choices; the last one wins

// Chips toggle on click; after every choice the server gives the option state of the whole
// form (`fit`), and `changed(answers)` follows. A race chosen with no period yet takes "up to
// the race". The answers sent are the choices only: the typed text stays in the page, with
// the answers the form showed before the click (`before`), so a later choice his click made
// not fit moves to the nearest that does. A reply that an earlier one overtook is dropped.
export function bindForm(root, data, { prefix = "fn", base = {}, say = () => {}, changed = () => {} } = {}) {
  let goal = readAnswers(root, data, prefix, base).goal;
  let asking = 0;
  let timer = null;
  let done = null;
  // What the form showed before his last click (the server's answers), and whether a click
  // happened since: only then may a later choice move.
  let shown = null;
  let own = false;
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
    const before = own ? shown : null;
    own = false;
    try {
      const { data: fit } = await post(`chat/functions/${data.function.id}/fit`, { answers: choices, before });
      if (mine === asking && !timer) {
        shown = fit.answers;
        changed(applyFit(root, data, fit, prefix, base, { own: Boolean(before) }));
      }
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
    const group = event.target.closest?.(`[data-chips^="${prefix}-"]`);
    if (!group) return;
    // A greyed chip only says why: nothing changed, so nothing to ask.
    const greyed = event.target.closest?.("[data-chips] button")?.getAttribute("aria-disabled") === "true";
    if (!toggleChip(event, say) || greyed) return;
    // His own choice in a field: the line about an earlier move there has done its work.
    sayChange(root, group.dataset.chips.slice(prefix.length + 1), "");
    if (shown === null) shown = readAnswers(root, data, prefix, base);
    own = true;
    const now = readAnswers(root, data, prefix, base);
    if (now.goal !== goal && raceOf(data, now) && !now.period) {
      const race = root.querySelector(`[data-chips="${prefix}-period"] [data-chip-value="race"]`);
      race?.setAttribute("aria-pressed", "true");
    }
    goal = now.goal;
    changed(readAnswers(root, data, prefix, base));
    later();
  }, { signal: root.fnBinding.signal });
  // Choices put back from kept input (#340): the option state and the follow-ups are asked again.
  root.addEventListener("fn-recheck", () => {
    goal = readAnswers(root, data, prefix, base).goal;
    changed(readAnswers(root, data, prefix, base));
    later();
  }, { signal: root.fnBinding.signal });
  if (data.fit) {
    // Opening the form: the saved choices that no longer fit show as not chosen, greyed with
    // their reason; nothing is announced and nothing moves.
    const answers = applyFit(root, data, data.fit, prefix, base);
    shown = data.fit.answers;
    return answers;
  }
  later();
  return readAnswers(root, data, prefix, base);
}

// A function's form; `session`: the extra session it is asked in (else the main one).
export async function loadForm(id, session = null) {
  const { data } = await get(`chat/functions/${id}`, session ? { session } : {});
  return data;
}

// --- the result: a concept's preview card ---------------------------------------------------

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

// What the card leads with (#465): "Ready to apply", "2 choices for you", or what needs a look.
// The text of a finding is the server's (en and nl); here only the framing.
export function verdictText(card) {
  const v = card.verdict || {};
  if (v.state === "ready") return t("Ready to apply");
  if (v.state === "choices") return v.choices === 1 ? t("1 choice for you") : t("{n} choices for you", { n: v.choices });
  const why = v.unchecked || card.findings === null
    ? t("the plan checks could not run")
    : findingText({ found: (v.reasons || [])[0] || {} });
  return why ? t("Needs your look: {reason}", { reason: why }) : t("Needs your look");
}

function verdictLine(card) {
  const line = el("p", `fn-card-verdict fn-verdict-${card.verdict?.state || "needs_look"}`, verdictText(card));
  return line;
}

// The card's body for an open concept: what the plan is, what changes, what is left to
// weigh, and the two buttons.
function openBody(card, node, name) {
  node.append(verdictLine(card));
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
  // The technical findings are for reference only, behind "Details" (#465): the verdict above
  // says what to do; the AI coach settled the rest or asked it as a question.
  const findings = card.findings || [];
  if (findings.length) {
    const more = card.more_findings || 0;
    const box = el("details", "fn-card-part");
    box.setAttribute("name", name);
    box.append(el("summary", null, t("Details")));
    const fl = el("ul", "fn-card-findings");
    for (const f of findings) {
      const li = el("li", null, findingText(f));
      if (f.status === "accepted" && f.reason) li.append(" ", el("span", "sub", t("Accepted: {reason}", { reason: f.reason })));
      fl.append(li);
    }
    if (more) fl.append(el("li", "sub", t("and {n} more", { n: more })));
    box.append(fl);
    node.append(box);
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
    node.append(el("p", "sub", t("Discarded: this concept changed nothing.")));
  }
  node.append(status);
  return node;
}

// --- the plan form on a page ---------------------------------------------------------------

// The kept concepts as one quiet closed row below the form: each can be shown again; one left
// unfinished (a stop, an error, a limit) can only be discarded.
function keptHtml(list) {
  if (!list?.length) return "";
  const items = list.map((c) => `<li data-fn-item="${esc(c.id)}">${esc(c.title)}${c.kept ? "" : ` <span class="sub">(${esc(t("not finished"))})</span>`}
    ${c.kept ? `<button class="btn small" type="button" data-fn-show="${esc(c.id)}">${esc(t("Show"))}</button>` : ""}
    <button class="btn small" type="button" data-fn-discard="${esc(c.id)}">${esc(t("Discard"))}</button></li>`).join("");
  return `<details class="collapsible fn-kept-row" data-fn-kept><summary><span>${esc(t("Saved concepts"))}</span> <span class="sub" data-summary data-fn-kept-count>${esc(String(list.length))}</span></summary>
    <ul class="fn-kept">${items}</ul></details>`;
}

// The plan form on a page (#417, #433): one form, prefilled with what he saved. The choices
// in their groups (goal and period, sports, days and time, method), then the plan settings
// (tests and starting point, rhythm and taper, fixed moments, preferences, other races;
// plan_builder.js), all one accordion, one open at a time with a summary on the closed ones;
// below them a small field for anything to add in his own words; then one button. With an AI
// coach it opens the chat with the function active and sends the choices, the settings and
// the words together; the settings are saved when he applies the plan it shows. Without one
// the same button shows what the builder makes of these settings, to carry out or keep as a
// draft, and one line says how to set up the AI coach. Below, quietly: the concepts kept.
const ENDURANCE = ["swim", "ride", "run"];

// The plan's sport the choices say: the race's sports, or the sports picked without one.
function planSport(data, answers) {
  const sports = (raceOf(data, answers)?.sports || answers.sports || []).filter((s) => ENDURANCE.includes(s));
  if (sports.length === ENDURANCE.length) return "triathlon";
  return sports.length === 1 ? sports[0] : null;
}

// The form's input, kept in this tab (#340, dirty_forms.js): what the chips say and what was
// typed, with the plan settings' part, and what the saved settings were then.
const KEPT = "plan-form";

// Put kept answers back on the form's fields; the one in focus keeps what it holds.
function putAnswers(root, data, prefix, answers) {
  for (const field of data.fields) {
    const value = answers?.[field.id];
    if (value === undefined) continue;
    if (field.kind === "text") {
      const box = root.querySelector(`[data-fn-text][name="${field.id}"]`);
      if (box && box !== document.activeElement) box.value = value || "";
      continue;
    }
    const picked = new Set(Array.isArray(value) ? value : value ? [value] : []);
    for (const chip of root.querySelectorAll(`[data-chips="${prefix}-${field.id}"] [data-chip-value]`)) {
      chip.setAttribute("aria-pressed", String(picked.has(chip.dataset.chipValue)));
    }
    root.querySelector(`[data-chips="${prefix}-${field.id}"] [data-chip-none]`)?.setAttribute("aria-pressed", String(!picked.size));
  }
}

export async function mountRequest(host, id = "plan", back = returning()) {
  let data;
  try {
    data = await loadForm(id);
  } catch {
    host.remove();
    return;
  }
  if (!host.isConnected) return;
  const title = t(data.function.title);
  const answers = { ...data.prefill };
  // Without an AI coach the one button makes the builder's draft; it says so, and says the draft is one.
  const coachless = data.state
    ? `<p class="sub" data-fn-coachless>${esc(data.state === "budget"
      ? `${t("The AI coach reached its monthly limit.")} ${t("This makes a draft from your choices; your AI coach fine-tunes it.")}`
      : t("No AI coach is on. You get a draft plan based on your choices; to talk it over you need an AI coach."))}
      <a href="${esc(data.settings_link)}">${esc(data.state === "budget" ? t("Raise the limit") : t("Set up the AI coach"))}</a></p>`
    : "";
  host.innerHTML = `${formHtml(data, answers, { prefix: "req" })}
    <p class="actions"><button class="btn primary" type="button" data-fn-send>${esc(data.state ? t("Make a draft plan") : title)}</button></p>
    <p class="notice" id="fn-no-race" data-fn-no-race role="status" hidden></p>
    <p class="sub" role="status" data-fn-status></p>
    ${coachless}
    ${keptHtml(data.kept)}`;
  const say = (line) => { host.querySelector("[data-fn-status]").textContent = line || ""; };
  // Without an AI coach there is no plan without a race: the button is off and says why.
  const withoutRace = (now) => {
    const off = Boolean(data.state) && now.goal === "none";
    const button = host.querySelector("[data-fn-send]");
    const why = host.querySelector("[data-fn-no-race]");
    button.disabled = off;
    if (off) button.setAttribute("aria-describedby", why.id);
    else button.removeAttribute("aria-describedby");
    if (why.hidden === !off) return;
    why.hidden = !off;
    why.innerHTML = off ? noRaceHtml() : "";
  };
  // The choices work at once; the settings groups join them when they have loaded.
  let details = null;
  let touched = false; // you changed something here: only then is the input kept
  const keep = () => {
    if (!touched || !host.isConnected) return;
    keepUnsaved(KEPT, { answers: readAnswers(host, data, "req", answers), details: details?.state() ?? null, base: keptBase() });
    markDirty(KEPT);
    host.querySelector(`[data-unsaved-restore="${KEPT}"]`)?.remove(); // you started anew
  };
  const keptBase = () => JSON.stringify([data.prefill, details?.base ?? null]);
  // What the other choices say: the sport, the days left out and the method's defaults.
  const follow = (now) => {
    details?.sport(planSport(data, now));
    details?.extras(now.extras || []);
    details?.days(now.days);
    details?.method(now.method);
  };
  let shown = bindForm(host, data, { prefix: "req", base: answers, say, changed: (now) => { shown = now; follow(now); withoutRace(now); keep(); } });
  withoutRace(shown);
  host.dataset.dirtyKey = KEPT;
  host.addEventListener("input", () => { touched = true; keep(); });
  host.addEventListener("change", () => { touched = true; keep(); });
  const groups = host.querySelector("[data-fn-groups]");
  const { mountDetails } = await import("./plan_builder.js");
  details = await mountDetails(host, groups.lastElementChild, "req-groups");
  if (!host.isConnected) return;
  follow(shown);
  const kept = storedUnsaved(KEPT);
  if (kept?.answers) {
    const restore = (focus) => {
      putAnswers(host, data, "req", kept.answers);
      details?.restore(kept.details);
      host.dispatchEvent(new Event("fn-recheck"));
      touched = true;
      markDirty(KEPT);
      say(t("Your unsaved choices are back."));
      if (focus) host.querySelector("[data-fn-field] button, [data-fn-text]")?.focus();
    };
    const same = JSON.stringify({ a: kept.answers, d: kept.details }) === JSON.stringify({ a: readAnswers(host, data, "req", answers), d: details?.state() ?? null });
    if (same) dropUnsaved(KEPT);
    // Back from another app after the browser threw the page away: it stays as you left it,
    // when the saved settings are still the ones it was typed over; else it asks first (#266).
    else if (back && kept.base === keptBase()) restore(false);
    else offerRestore(host, KEPT, { onRestore: () => restore(true), onDiscard: () => host.querySelector("[data-fn-field] button")?.focus() });
  }
  host.querySelector("[data-fn-send]").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    await settled(host); // the option state of the last choice first
    const all = readAnswers(host, data, "req", answers);
    const own = details ? { details: details.read(all.goal) } : {};
    const done = () => { touched = false; dropUnsaved(KEPT); }; // carried out: nothing to keep
    if (data.state) {
      if (await makeConcept(button, data, { ...all, ...own }, say)) done();
      return;
    }
    done();
    const { askChat } = await import("./chat.js");
    askChat(button, { text: all.request || t("Make my plan with these choices."), form: { function: data.function.id, answers: { ...all, ...own } } });
  });
  host.addEventListener("click", async (event) => {
    if (event.target.closest?.("[data-ready-link]") && openReady()) {
      event.preventDefault();
      return;
    }
    const aside = event.target.closest?.("[data-fn-discard]");
    if (aside) {
      aside.disabled = true;
      try {
        await post(`chat/concepts/${aside.dataset.fnDiscard}/discard`);
        const item = aside.closest("li");
        const row = item.closest("[data-fn-kept]");
        item.remove();
        say(t("Discarded: this concept changed nothing."));
        const left = row.querySelectorAll("[data-fn-item]").length;
        if (left) row.querySelector("[data-fn-kept-count]").textContent = String(left);
        else row.remove();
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

// Without an AI coach: the builder's settings these answers stand for (the server says
// which), shown as what they change in the plan, to carry out or keep as a draft.
async function makeConcept(button, data, answers, say) {
  say(t("Working out what it changes…"));
  try {
    const { data: found } = await post(`chat/functions/${data.function.id}/settings`, { answers });
    const races = Object.entries(answers.details?.races || {}).map(([race, priority]) => ({ subject: "race", action: "change", id: race, values: { priority } }));
    const { outcomeText, previewChange } = await import("./plan_preview.js");
    const result = await previewChange({ edits: [{ subject: "settings", settings: found.settings }, ...races], opener: button });
    say(result.action === "cancel" ? "" : outcomeText(result));
    return result.action !== "cancel";
  } catch (error) {
    const { changeProblem } = await import("./plan_preview.js");
    say(error instanceof ApiError && error.code === "form" ? errorText(error) : t("Not saved: {error}", { error: changeProblem(error) }));
    return false;
  }
}
