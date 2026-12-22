// Full AI mode (#844): one AI coach follows the athlete all day. The card at the top of
// Settings → AI coach (the switch, who the AI coach is, and behind a tap what it may change)
// and the list on the Coach page of what it changed by itself. The icon in the chat is in
// full_ai_mark.js.
// The server decides everything (coach_runner/full_ai.py); the card shows its answer.
import { get, post } from "./api.js";
import { ago, dayDateTime, esc, longDate, number } from "./format.js";
import { N, t } from "./i18n.js";
import { planChangeText } from "./plan_change_text.js";
import { summarySpan } from "./accordion.js";

const LEVELS = [
  ["plan", N("My whole plan"), N("Sessions, weeks and targets, within your hours. A change to later weeks is one change with one Undo.")],
  ["days", N("Only the coming days"), N("Sessions in the days ahead, never more than the week's target. The rest waits for your yes.")],
  ["ask", N("Ask me first"), N("Every change to a session waits for your yes. It may only fill free slots.")],
];
const YOURS = [
  N("Goals, races and events"),
  N("Your days, hours, sports and other plan settings"),
  N("Sessions you set or changed yourself, and weeks you agreed to"),
  N("Thresholds and zones"),
  N("Saying that a complaint or limit is over"),
  N("Publishing, and your own texts"),
  N("This mode, your budget and your connections"),
];
const AWAY = {
  role: N("This AI coach is no longer your primary AI coach, so the mode is paused. Switch it off and on again to give it to your primary AI coach."),
  off: N("Your AI coach is switched off, so the mode is paused."),
  budget: N("Your AI coach reached its monthly limit, so the mode is paused."),
  disconnected: N("This app is no longer connected, so the mode is paused. Until it is back you get the advice of the fixed rules."),
  silent: N("Your AI coach has not been active for a while. Until it is back you get the advice of the fixed rules."),
};
const MAX_MESSAGES = 10;
const SHOWN = 5; // changes on the Coach page before "Show older changes"

const coachName = (spec) => (spec.coach?.app ? spec.coach.name || t("an AI app") : t("The AI coach in VibeSynergy"));

function costText(spec, cap) {
  if (spec.coach?.app) return t("No extra cost in VibeSynergy: your AI app uses your own subscription.");
  const found = spec.estimate;
  if (!found || found.monthly_usd === null) return t("What this costs a month is not known yet: your AI coach has not run in the last 30 days.");
  const text = t("About ${amount} a month: your runs of the last {days} days, plus one conversation for every message it may start.", { amount: number(found.monthly_usd, 0), days: number(found.days) });
  const over = cap && found.monthly_usd > cap
    ? t("That is more than your monthly limit of ${cap}; at the limit your AI coach stops.", { cap: number(cap, 0) })
    : t("Your monthly limit stays the maximum.");
  return `${text} ${over}`;
}

function cardHtml(data) {
  const spec = data.full_ai;
  const blocked = !spec.on && spec.refusal;
  const away = spec.state === "away" ? AWAY[spec.reason] || AWAY.silent : "";
  const link = spec.coach?.app || spec.reason === "role"
    ? `<a href="#/settings/sharing">${esc(t("Open Sharing"))}</a>`
    : `<a href="#/coach/settings?open=limits" data-open-row="limits">${esc(t("Open Limits and provider"))}</a>`;
  const level = LEVELS.find(([id]) => id === spec.level) || LEVELS[0];
  const seen = spec.last_active ? ` · ${esc(t("Last active: {when}", { when: ago(spec.last_active) }))}` : "";
  return `<h2 id="full-ai-title">${esc(t("Full AI mode"))}</h2>
    <label class="check${blocked ? " is-disabled" : ""}"><input type="checkbox" role="switch" name="full_ai_on" aria-describedby="full-ai-what${blocked ? " full-ai-why" : ""}"${spec.on ? " checked" : ""}${blocked ? " disabled" : ""}> ${esc(t("My AI coach follows me all day"))}</label>
    <p class="sub" id="full-ai-what">${esc(t(spec.level === "ask"
    ? "It messages you when something matters, answers you in the chat and proposes changes to your plan. You decide."
    : "It messages you when something matters, answers you in the chat and adjusts your plan by itself. You see every change and can undo it."))}</p>
    <p class="sub" data-full-ai-coach>${esc(t("AI coach: {name}", { name: coachName(spec) }))}${seen}</p>
    ${blocked ? `<p class="sub" id="full-ai-why">${esc(t(spec.refusal))} ${link}</p>` : ""}
    ${away ? `<p class="notice warning" data-full-ai-away>${esc(t(away))} ${link}</p>` : ""}
    <details data-full-ai-more data-refresh-key="full-ai-more"><summary><span>${esc(t("What it may change"))}</span> ${summarySpan(t(level[1]))}</summary>
      <fieldset class="settings-field"><legend>${esc(t("What it may change by itself"))}</legend>
        ${LEVELS.map(([id, name, more]) => `<div class="full-ai-level"><label class="check"><input type="radio" name="full_ai_level" value="${id}" aria-describedby="full-ai-${id}"${spec.level === id ? " checked" : ""}> ${esc(t(name))}</label>
          <p class="sub" id="full-ai-${id}">${esc(t(more))}</p></div>`).join("")}
      </fieldset>
      <h3 class="settings-subhead">${esc(t("What you always decide"))}</h3>
      <ul class="full-ai-yours">${YOURS.map((line) => `<li>${esc(t(line))}</li>`).join("")}</ul>
      <div class="settings-field"><label for="full-ai-messages">${esc(t("Messages it may start a day"))}</label>
        <select class="btn" id="full-ai-messages" name="full_ai_messages" aria-describedby="full-ai-messages-more">${Array.from({ length: MAX_MESSAGES + 1 }, (_, n) => `<option value="${n}"${n === spec.messages_per_day ? " selected" : ""}>${n}</option>`).join("")}</select>
        <p class="sub" id="full-ai-messages-more">${esc(t("Only inside your contact window. A message about a change to your plan does not count."))}</p></div>
      <h3 class="settings-subhead">${esc(t("Cost"))}</h3>
      <p class="sub" data-full-ai-cost>${esc(costText(spec, data.monthly_cap_usd))}</p>
    </details>
    <p class="sub" role="status" aria-live="polite" data-full-ai-status></p>`;
}

/**
 * The card in Settings → AI coach. `data` is the answer of `coach-runner`; a save tells the
 * page with a `runner-data` event, like the other parts. Returns a redraw for new data.
 */
export function fullAiCard(host, data) {
  let now = data;
  const draw = (next) => {
    now = next;
    const open = host.querySelector("[data-full-ai-more]")?.open;
    host.innerHTML = cardHtml(now);
    if (open) host.querySelector("[data-full-ai-more]").open = true;
  };
  const say = (text, error = false) => {
    const status = host.querySelector("[data-full-ai-status]");
    status.classList.toggle("error-text", error);
    status.textContent = text;
  };
  host.addEventListener("change", async (event) => {
    const field = event.target;
    const change = {
      full_ai_on: () => ({ on: field.checked }),
      full_ai_level: () => ({ level: field.value }),
      full_ai_messages: () => ({ messages_per_day: Number(field.value) }),
    }[field.name]?.();
    if (!change) return;
    say(t("Saving…"));
    try {
      const { data: next } = await post("coach-runner/settings", { full_ai: change });
      if (!host.isConnected) return;
      draw({ ...next, missing: now.missing });
      host.dispatchEvent(new CustomEvent("runner-data", { bubbles: true, detail: { data: now, part: "full-ai" } }));
      say(t("Saved."));
    } catch (error) {
      if (!host.isConnected) return;
      draw(now); // back to what is saved
      say(t(error.message || "Couldn't save. Check your connection and try again."), true);
    }
    const value = field.type === "radio" ? `[value="${field.value}"]` : "";
    host.querySelector(`[name="${field.name}"]${value}`)?.focus();
  });
  draw(data);
  return draw;
}

const REVISION_WHY = { past_or_changed: N("Cannot undo: these sessions are in the past or have changed since.") };

// A change to later weeks, by their Mondays (a revision's sessions have no week number).
function weeksText(weeks) {
  if (!weeks.length) return t("Plan revised");
  if (weeks.length === 1) return t("Your plan changed in the week of {date}.", { date: longDate(weeks[0]) });
  return t("Your plan changed in {n} weeks, from {from} to the week of {to}.", { n: weeks.length, from: longDate(weeks[0]), to: longDate(weeks.at(-1)) });
}

function changeHtml(item) {
  const what = item.kind === "revision" ? weeksText(item.weeks) : planChangeText(item.change);
  const why = item.kind === "revision" ? REVISION_WHY[item.undo_why] : item.undo_why;
  const undo = item.status === "undone"
    ? `<span class="sub">${esc(t("Undone."))}</span>`
    : item.undo_available
      ? `<button class="btn" type="button" data-full-ai-undo aria-label="${esc(t("Undo: {line}", { line: what }))}">${esc(t("Undo"))}</button>`
      : `<span class="sub">${esc(t(why || ""))}</span>`;
  return `<li data-full-ai-change="${esc(item.kind)}:${esc(String(item.id))}">
    <span class="sub inbox-when">${esc(dayDateTime(item.at))}</span>
    <span>${item.link ? `<a href="${esc(item.link)}">${esc(what)}</a>` : esc(what)}</span>
    ${item.why ? `<p class="sub">${esc(item.why)}</p>` : ""}
    <p class="actions">${undo}</p></li>`;
}

/** The Coach page's section: hidden without the mode and without changes. */
export async function fullAiChanges(section, stale) {
  const host = section.querySelector("[data-full-ai-changes]");
  const draw = async () => {
    const { data } = await get("coach/full-ai/changes");
    if (stale() || !section.isConnected) return;
    const { items } = data;
    section.hidden = !data.on && !items.length;
    const older = items.slice(SHOWN);
    const open = host.querySelector("details")?.open;
    host.innerHTML = `${items.length
      ? `<ul class="inbox-list">${items.slice(0, SHOWN).map(changeHtml).join("")}</ul>`
      : `<p class="empty">${esc(t("Nothing changed in the last {weeks} weeks.", { weeks: number(data.days / 7) }))}</p>`}
      ${older.length ? `<details${open ? " open" : ""}><summary>${esc(t("Show {n} older changes", { n: older.length }))}</summary><ul class="inbox-list">${older.map(changeHtml).join("")}</ul></details>` : ""}
      <p class="sub" role="status" aria-live="polite" tabindex="-1" data-full-ai-note></p>`;
  };
  host.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-full-ai-undo]");
    if (!button) return;
    const [kind, id] = button.closest("[data-full-ai-change]").dataset.fullAiChange.split(":");
    button.disabled = true;
    let said = t("Undone.");
    let failed = false;
    try {
      await post(kind === "revision" ? `plan/revisions/${id}/revert` : `plan_chat_changes/${id}/undo`, {});
    } catch (error) {
      failed = true;
      said = t(error.message || "Couldn't undo. Check your connection and try again.");
    }
    if (!failed) await draw().catch(() => {});
    else button.disabled = false;
    const note = host.querySelector("[data-full-ai-note]");
    if (!note) return;
    note.classList.toggle("error-text", failed);
    note.textContent = said;
    if (!failed) note.focus();
  });
  await draw();
}
