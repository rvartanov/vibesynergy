// Functions in the chat with the AI coach (#382 step 3b): a conversation with a helpful form.
// One shared component for every place a function's form shows: the quiet request block on
// a page (the plan builder), the chat's own menu, and the questions the AI coach asks inline.
// The form comes from the server (coach_runner/functions.py: fields, choices, prefill); its
// choices follow from earlier answers, and a choice that does not fit is greyed with the
// reason, not hidden. Only choices are clicked here: the one typed field is the athlete's
// own words, never redrawn while he types. The result of "make my plan" is a preview card
// of the concept with Doorvoeren and Concept; everything is set as text, never as HTML.
import { ApiError, get, post } from "./api.js";
import { DAYS, chipValues, chipsHtml, shortWeekday, toggleChip } from "./chips.js";
import { esc, hoursMinutes, shortDate, sportName } from "./format.js";
import { N, language, t } from "./i18n.js";

const ENDURANCE = ["run", "ride", "swim"];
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
  const known = error instanceof ApiError && ERRORS[error.code];
  return t(known || "This part could not load right now.");
}

// --- the choices, and which fit --------------------------------------------------------------

// The plan's sports as the methods name them: two or more endurance sports are a triathlon.
function builderSports(sports) {
  const picked = (sports || []).filter((s) => ENDURANCE.includes(s));
  return new Set(picked.length >= 2 ? [...picked, "triathlon"] : picked);
}

// Whether a field is asked with these answers (``when``: only while an earlier answer has
// this value; with a race, the sports follow from it).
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

// Whether one option fits the answers so far, and if not, why (English; the page translates).
export function optionState(fieldId, option, answers) {
  const a = answers || {};
  if (fieldId === "period" && option.needs?.goal === "race" && (!a.goal || a.goal === "none")) {
    return { disabled: true, reason: N("Pick a race first.") };
  }
  if (fieldId === "method" && option.value !== COACH) {
    if (option.incomplete) return { disabled: true, reason: N("Not complete in the knowledge base yet.") };
    const sports = builderSports(a.sports);
    if (option.sports?.length && sports.size && !option.sports.some((s) => sports.has(s))) {
      return { disabled: true, reason: N("Does not fit the sports you picked.") };
    }
    if (a.goal === "none" && option.no_race === false) return { disabled: true, reason: N("Needs a race.") };
  }
  return { disabled: false, reason: null };
}

function optionLabel(fieldId, option) {
  if (fieldId === "goal" && option.name) return `${option.name} · ${shortDate(option.date)}${option.priority ? ` (${option.priority})` : ""}`;
  if (option.name) return option.name;
  if (option.label) return t(option.label, option.n ? { n: option.n } : {});
  return option.value;
}

// The answers as one short line: "No race · 12 weeks · Running, Strength · 4 days · 6–8 h".
export function formSummary(data, answers) {
  const options = Object.fromEntries(data.fields.map((f) => [f.id, f.options]));
  const one = (id) => {
    const found = (options[id] || []).find((o) => o.value === answers[id]);
    return found ? optionLabel(id, found) : "";
  };
  const sports = (answers.sports || []).map((v) => t((options.sports?.find((o) => o.value === v) || {}).label || v));
  const days = answers.days || [];
  return [
    one("goal"),
    one("period"),
    sports.join(", "),
    days.length ? (days.length === 7 ? t("every day") : t("{n} days a week", { n: days.length })) : "",
    one("hours"),
    answers.method === COACH ? t("AI coach chooses the method") : one("method"),
  ].filter(Boolean).join(" · ") || t("Nothing chosen: your AI coach works it out");
}

function fieldHtml(field, answers, prefix) {
  const key = `${prefix}-${field.id}`;
  if (field.kind === "text") {
    return `<label class="fn-text" for="${key}">${esc(t(field.label))}<span class="sub field-help" id="${key}-hint">${esc(t(field.hint))}</span>
      <textarea id="${key}" class="chat-input" name="${esc(field.id)}" rows="2" maxlength="1000" aria-describedby="${key}-hint" data-fn-text></textarea></label>`;
  }
  const chosen = field.kind === "many" ? answers[field.id] || [] : answers[field.id] ? [answers[field.id]] : [];
  const values = field.id === "days"
    ? DAYS.map((d, i) => [String(i), shortWeekday(i), t(d)])
    : field.options.map((o) => [o.value, optionLabel(field.id, o), optionLabel(field.id, o)]);
  const hide = field.when && Object.keys(field.when).length && !asked(field, answers) ? " hidden" : "";
  const facts = field.id === "goal" ? '<p class="sub fn-facts" data-fn-facts hidden></p>' : "";
  return `<div class="fn-field" data-fn-field="${esc(field.id)}"${hide}>${chipsHtml(key, chosen, {
    legend: t(field.label),
    hint: t(field.hint),
    none: null,
    values,
    min: field.min || 0,
    single: field.kind === "one",
  })}${facts}<p class="sub fn-reasons" data-fn-reasons hidden></p></div>`;
}

// The form's fields (all, or only `fields`) as HTML, with the answers given.
export function formHtml(data, answers, { fields = null, prefix = "fn" } = {}) {
  const shown = data.fields.filter((f) => !fields || fields.includes(f.id));
  const ids = new Set(shown.map((f) => f.id));
  // A field depends on another only where that one is asked in the same form.
  return shown.map((f) => fieldHtml({ ...f, when: Object.fromEntries(Object.entries(f.when || {}).filter(([k]) => ids.has(k))) }, answers, prefix)).join("");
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

// Grey out what does not fit the answers now, with the reason next to it; a chosen choice
// that no longer fits is let go (left open for the AI coach, never another picked for him).
// A field asked only with another answer shows or hides; the race's own facts show under
// it. Only attributes and these lines change: no field is drawn again.
export function refreshStates(root, data, prefix = "fn", base = {}) {
  let answers = readAnswers(root, data, prefix, base);
  for (const field of data.fields) {
    const host = root.querySelector(`[data-fn-field="${field.id}"]`);
    if (!host || !Object.keys(field.when || {}).length) continue;
    const controlled = Object.keys(field.when).every((k) => root.querySelector(`[data-fn-field="${k}"]`));
    if (controlled) host.hidden = !asked(field, answers);
  }
  answers = readAnswers(root, data, prefix, base);
  const race = raceOf(data, answers);
  const facts = root.querySelector("[data-fn-facts]");
  if (facts) {
    facts.textContent = raceFacts(race);
    facts.hidden = !facts.textContent;
  }
  for (const field of data.fields) {
    if (field.kind !== "one") continue;
    const host = root.querySelector(`[data-fn-field="${field.id}"]`);
    if (!host) continue;
    // The race's sports count for the methods that fit.
    const effective = race?.sports ? { ...answers, sports: race.sports } : answers;
    const reasons = [];
    for (const option of field.options) {
      const chip = host.querySelector(`[data-chip-value="${CSS.escape(option.value)}"]`);
      const state = optionState(field.id, option, effective);
      if (!chip) continue;
      chip.disabled = state.disabled;
      if (state.disabled) reasons.push(`${optionLabel(field.id, option)}: ${t(state.reason)}`);
    }
    const chosen = field.options.find((o) => o.value === answers[field.id]);
    if (chosen && optionState(field.id, chosen, effective).disabled) {
      for (const chip of host.querySelectorAll("[data-chip-value]")) chip.setAttribute("aria-pressed", "false");
      answers = readAnswers(root, data, prefix, base);
    }
    const line = host.querySelector("[data-fn-reasons]");
    line.textContent = reasons.length ? `${t("Not now:")} ${reasons.join(" · ")}` : "";
    line.hidden = !reasons.length;
  }
  return answers;
}

// Chips toggle on click; the fields that follow from the answer change with it (a race
// sets the period to "up to the race"), then the states and `changed(answers)` follow.
export function bindForm(root, data, { prefix = "fn", base = {}, say = () => {}, changed = () => {} } = {}) {
  let goal = readAnswers(root, data, prefix, base).goal;
  root.addEventListener("click", (event) => {
    if (!event.target.closest?.(`[data-chips^="${prefix}-"]`)) return;
    if (!toggleChip(event, say)) return;
    const now = readAnswers(root, data, prefix, base);
    if (now.goal !== goal && raceOf(data, now)) {
      const period = root.querySelector(`[data-chips="${prefix}-period"]`);
      for (const chip of period?.querySelectorAll("[data-chip-value]") || []) chip.setAttribute("aria-pressed", String(chip.dataset.chipValue === "race"));
    }
    goal = now.goal;
    changed(refreshStates(root, data, prefix, base));
  });
  return refreshStates(root, data, prefix, base);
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

// A quiet block: the athlete's own words, the choices (closed, with a one-line summary),
// and one button that opens the chat with the function active. Without an AI coach it says
// so and links to the setting. Concepts kept from the chat can be shown again.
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
  const text = data.fields.find((f) => f.kind === "text");
  // Kept concepts can be shown again; one left unfinished (a stop, an error, a limit) can
  // only be set aside.
  const kept = (data.kept || []).map((c) => `<li data-fn-item="${esc(c.id)}">${esc(c.title)}${c.kept ? "" : ` <span class="sub">(${esc(t("not finished"))})</span>`}
    ${c.kept ? `<button class="btn small" type="button" data-fn-show="${esc(c.id)}">${esc(t("Show"))}</button>` : ""}
    <button class="btn small" type="button" data-fn-discard="${esc(c.id)}">${esc(t("Set aside"))}</button></li>`).join("");
  host.innerHTML = `<h2 id="fn-request-title">${esc(title)}</h2>
    <p class="sub">${esc(t("Tell your AI coach what you want; it makes the plan with you in the chat, and you apply it or keep it as a concept."))} ${esc(t("What you leave open, your AI coach works out."))}</p>
    ${text ? fieldHtml(text, answers, "req") : ""}
    <details class="collapsible fn-choices" name="fn-request">
      <summary><span>${esc(t("Your choices"))}</span> <span class="sub" data-fn-summary></span></summary>
      ${formHtml(data, answers, { prefix: "req", fields: data.fields.filter((f) => f.kind !== "text").map((f) => f.id) })}
    </details>
    <p class="actions"><button class="btn primary" type="button" data-fn-send>${esc(title)}</button></p>
    <p class="sub" role="status" data-fn-status></p>
    ${kept ? `<h3>${esc(t("Concepts from the chat"))}</h3><ul class="fn-kept">${kept}</ul>` : ""}`;
  const say = (line) => { host.querySelector("[data-fn-status]").textContent = line || ""; };
  const summary = host.querySelector("[data-fn-summary]");
  const show = (a) => { summary.textContent = formSummary(data, a); };
  show(bindForm(host, data, { prefix: "req", base: answers, say, changed: show }));
  host.querySelector("[data-fn-send]").addEventListener("click", async (event) => {
    const all = readAnswers(host, data, "req", answers);
    const { askChat } = await import("./chat.js");
    askChat(event.currentTarget, { text: all.request || t("Make my plan with these choices."), form: { function: data.function.id, answers: all } });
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
