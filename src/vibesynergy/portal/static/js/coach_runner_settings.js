// Coach → Settings → Coach via API: run the AI coach inside VibeSynergy on your own API
// credits. Off by default. The API key is write-only: the page sends it once and only ever
// sees api_key_set. The switch, the monthly limit and the schedule save as you change them;
// "Test now" makes one real report right away.
// A model per task (#421): every task has its own provider, model and thinking level, chosen
// from the provider's fetched list, with a recommendation (kind of model, thinking level) as a
// quiet hint. A task's choices save at once; a suggestion shown is saved only when confirmed.
import { ApiError, get, post } from "./api.js";
import { clockOfText, esc, longDate, number, userDateTime } from "./format.js";
import { auditHtml } from "./harness_audit.js";
import { N, t } from "./i18n.js";
import { fallbackMore, fallbackText } from "./model_fallback.js";
import { modelNote, reasoningSpec, resolveLevel } from "./model_picker.js";
import { advicePlan, chosen, follows, levelOf, modelRoles, ownTasks, roleChoice, rolePlan, sameRun, taskSpec } from "./model_groups.js";
import { bindAutosave } from "./settings_autosave.js";
import { signInUrl } from "./sign_in_url.js";

export const PROVIDER_NAMES = { anthropic: "Anthropic (Claude)", openai: "OpenAI", google: "Google (Gemini)", xai: "xAI (Grok)", openrouter: "OpenRouter", compatible: N("OpenAI-compatible API"), local: N("Local server") };

const JOBS = {
  morning: N("Morning advice"),
  evening: N("Evening review"),
  weekly: N("Week review"),
  monthly: N("Month report"),
  block: N("Block review"),
  race: N("Race brief"),
  test: N("Test evaluation"),
  thresholds: N("Threshold check"),
  kb: N("Knowledge base care"),
  injury: N("Injury check"),
  checkin: N("Check-in reaction"),
  insight: N("Line under a public activity"),
  replan: N("Plan revision"),
};
const STATUS = {
  done: N("Done"),
  running: N("Running"),
  failed: N("Did not finish"),
  budget: N("Stopped: monthly limit reached"),
  skipped: N("Skipped"),
};
// The chip colour of a run's status on its task card.
const TONE = { done: "good", running: "", failed: "warning", budget: "warning", skipped: "" };
const REPORTS = ["morning", "evening", "weekly", "monthly", "block", "race", "thresholds", "kb"]; // on a clock
const WITH_REPORT = [...REPORTS, "test", "injury", "checkin"]; // write a mailed report: rules, Test now, Send again
const DAYS = [
  [N("Mon"), N("Monday")],
  [N("Tue"), N("Tuesday")],
  [N("Wed"), N("Wednesday")],
  [N("Thu"), N("Thursday")],
  [N("Fri"), N("Friday")],
  [N("Sat"), N("Saturday")],
  [N("Sun"), N("Sunday")],
];
// The providers' names, as in the maintainer's AI list (07-12-2026); the order comes from the server.
const TASK_NAMES = { morning: N("Morning advice"), evening: N("Evening review"), weekly: N("Week review"), monthly: N("Month report"), block: N("Block review"), race: N("Race brief"), test: N("Test evaluation"), thresholds: N("Threshold check"), kb: N("Knowledge base care"), injury: N("Injury check"), checkin: N("Check-in reaction"), insight: N("Line under a public activity"), replan: N("Plan revision"), chat: N("Chat"), plan_chat: N("Chat: helper model"), chat_summary: N("Chat summary"), advice_gate: N("Advice check"), catch_up: N("Catch up a missed report"), reply: N("Answer to your reply"), plan_review: N("Plan review"), plan_panel: N("Chair of the review"), panel_goal: N("Judge: does it reach the goal"), panel_safety: N("Judge: is it responsible"), panel_method: N("Judge: method and your wishes") };
// When an event task starts, in one line.
const EVENT_TEXT = {
  test: N("Starts when a planned test (run test, FTP, CSS) is done and synced. New thresholds come as a proposal you approve."),
  injury: N("Starts at once when you log pain or an injury for today, and makes a new version of today's advice. Counts toward the updates per day."),
  checkin: N("Starts a few minutes after you save your check-in after the morning advice, and makes a new version of today's advice. A check-in saved before it is read by the morning advice. Counts toward the updates per day."),
  reply: N("Starts when you reply to a report. It writes one short answer in the same thread, without a new version of the advice. Your reply also makes a new version of the advice, which carries out an approval or a change. Each answer counts toward the monthly limit."),
  plan_review: N("Runs after the morning advice when your plan or the rules changed, or after a week. What it finds goes to your AI coach: a text that is out of date is corrected, and for a change of your training you get one proposal to decide on."),
  plan_panel: N("Runs once after your plan was built or changed a lot, and when you ask for it under Build a plan. The outcome stands there. What has to change comes as one proposal to decide on."),
  chat: N("Answers when you send a message in the chat, which opens from the button at the top of every page. Each answer counts toward the monthly limit."),
  replan: N("Starts a few minutes after a race, an event, a plan setting, a new injury or a missed week changes what your season plan rests on, or after you comment on a plan revision. It revises your plan from the first week that changes and applies it at once; you can undo it or comment on it. It starts working once your season plan has its first revision."),
};
// What each task is for, in one line: the first thing on its card.
const PURPOSE = {
  morning: N("Today's advice: train as planned, easier or rest, with the reasons."),
  evening: N("A short look back at today and the advice for tomorrow."),
  injury: N("Reacts to pain or an injury you log, and adjusts today's advice."),
  checkin: N("Reacts to your check-in, and adjusts today's advice."),
  weekly: N("Looks back at the week and ahead to the next one."),
  monthly: N("A report of the past month."),
  block: N("Looks back at a phase of your plan when it ends."),
  race: N("A brief before each race: pacing, food and the last days."),
  test: N("Reads a test you did and proposes new thresholds."),
  thresholds: N("Checks whether your measured values still fit your thresholds."),
  replan: N("Revises your season plan when what it rests on changes."),
  plan_review: N("Looks at the coming two weeks of your plan with fresh eyes and says what does not fit."),
  plan_panel: N("Brings what the judges found together in one conclusion."),
  panel_goal: N("Looks whether your plan brings you to your goal."),
  panel_safety: N("Looks whether the load builds up in a responsible way."),
  panel_method: N("Looks whether your plan follows the method and what you chose."),
  chat: N("Answers you in the chat."),
  plan_chat: N("Builds or reshapes your plan when you ask for it in the chat."),
  chat_summary: N("Keeps a long conversation short."),
  advice_gate: N("Checks whether new data changes today's advice before a new version is made."),
  reply: N("Answers a reply you write under a report, in the same thread."),
  insight: N("Writes the line under a public activity."),
  kb: N("Keeps the knowledge base your AI coach reads up to date."),
  catch_up: N("Makes a report that did not run at all, once, late."),
};
// The Tasks page in groups, each task once; a task the server does not know is left out.
const GROUP_NAMES = { chat: N("Chat"), daily: N("Daily advice"), plan: N("Training plan"), panel: N("Internal review"), reviews: N("Reviews and races"), background: N("Background") };
const ROLE_NAMES = { main: N("Main model"), helper: N("Helper model") };
// The internal review has judges and a chair instead of a main and a helper model.
const PANEL_ROLES = { main: N("Judges"), helper: N("Chair") };
const roleName = (role) => (role.group === "panel" ? PANEL_ROLES : ROLE_NAMES)[role.role];

// Tasks that run as code, without a model: a switch and what they do.
const CODE_TASK_TEXT = {
  catch_up: N("If a report did not run at all today (the server was off, say), it is made once, late. A report that failed is not tried again; you already got a message about it."),
};
// What a task reads before it starts. The base (athlete, communication rule,
// injuries, coach memory) goes with every task and is said once above the cards.
const BASE_CONTEXT = ["athlete", "communication_rule", "safety", "coach_memory", "race_calendar", "coach_profile"];
const CONTEXT_NAMES = {
  today: N("today"),
  recovery: N("recovery"),
  plan_horizon: N("plan for the coming days"),
  plan_next_week: N("plan for next week"),
  week: N("this week"),
  weather: N("weather"),
  replies: N("your replies"),
  recent_reports: N("recent reports"),
  fitness: N("fitness"),
  activity: N("the activity"),
  test_result: N("the test result"),
  plan_match: N("what was planned that day"),
  insight_rewrite: N("the current public line and your corrections"),
  month: N("last month"),
  races: N("races"),
  block: N("the block that ends"),
  threshold_signals: N("measured values that differ from your thresholds"),
  kb_due: N("the articles longest without a check"),
  recent_words: N("your own words of the last days"),
  revision: N("the plan revision"),
  revision_comments: N("your comments on plan revisions"),
  kb_comments: N("your comments on knowledge-base changes"),
  day_thread: N("earlier versions of the advice"),
  done_laps: N("the laps you did"),
  coach_team: N("what other AI coaches said"),
  diary: N("your diary"),
  plan_methods: N("the training methods"),
  plan_season: N("your season plan"),
  plan_settings: N("your plan settings"),
  race_change: N("the changed race"),
  thresholds: N("your thresholds"),
  training_history: N("your training of the last weeks"),
};
// The kinds of model in a task's recommendation (#421); their meaning is one line above the tasks.
const KIND_PHRASE = { light: N("a light model"), medium: N("a medium model"), heavy: N("a heavy model") };
// The chat's own lines, with a one-line hint each.
const CHAT_TASK_HINTS = {
  panel_goal: N("Looks at the whole season on its own and does not see what the others say."),
  panel_safety: N("Looks at the whole season on its own and does not see what the others say."),
  panel_method: N("Looks at the whole season on its own and does not see what the others say."),
  plan_chat: N("The chat calls this model in when a question needs hard weighing or deep analysis, and it finishes that answer. Making or reshaping your plan starts on it. Choose a fast model for the chat and a strong one here."),
  chat_summary: N("Keeps a long conversation short by summarising the older messages. If this model cannot run, the chat's own model does it."),
  advice_gate: N("Before new data makes a new version of the advice, a light model reads the advice and the new data and answers whether it changes the advice. Only then the advice runs again. A note, pain, your check-in and a reply always make a new version. A change in the sleep check alone does not. Without a model chosen here, every change makes a new version, as before."),
};
// The thinking levels (#291, "Denkniveau"), from least to most; a model shows only those it takes.
const LEVEL_NAMES = { off: N("Off"), low: N("Low"), medium: N("Medium"), high: N("High"), xhigh: N("Extra high"), max: N("Maximum") };
// What VibeSynergy can steer of each provider's prompt cache (#260).
const CACHE_CONTROL_TEXT = {
  anthropic: N("Caches the same start of every request for up to an hour, and keeps it warm when that is cheaper."),
  openai: N("Caches the same start of a request on its own; VibeSynergy keeps that start the same and sends a cache key. The provider sets how long it lasts."),
  google: N("Caches the same start of a request on its own; VibeSynergy keeps that start the same. The provider sets how long it lasts."),
  xai: N("Caches the same start of a request on its own; VibeSynergy keeps that start the same and sends a conversation id. The provider sets how long it lasts."),
  openrouter: N("Passes each request to the model's own provider, which caches the same start of a request where it can; VibeSynergy keeps that start the same."),
  compatible: N("The cache of the service itself; VibeSynergy keeps the start of a request the same."),
  local: N("Your server's own cache. Switch on the cache hints if your server knows them."),
};
const TTL_CHOICES = [
  ["auto", N("Automatic, from how close your runs follow each other")],
  ["1h", N("1 hour")],
  ["5m", N("5 minutes")],
];

// Sign in instead of a key (#399): what came back (?signin= on the page address), and why a
// sign-in cannot start. Codes and tokens never reach the page.
const SIGNIN_OUTCOME = {
  ok: N("Signed in. Your AI coach now uses this account instead of the API key."),
  denied: N("The sign-in was cancelled."),
  state_invalid: N("This sign-in has expired; start again"),
  reauth: N("Sign in again"),
  network: N("The provider could not be reached"),
  token_failed: N("The provider did not hand out a token"),
  register_failed: N("The provider did not register VibeSynergy"),
  no_plan: N("Using your plan was not allowed in the sign-in"),
};
const SIGNIN_MISSING = {
  no_client_id: N("Signing in is not set up for this provider. The installer can set it up (see INSTALL.md); until then, use an API key."),
  no_endpoints: N("Signing in is not set up for this provider. The installer can set it up (see INSTALL.md); until then, use an API key."),
  switched_off: N("Signing in is switched off for this provider."),
  no_https_address: N("Signing in here needs the portal's own https address (see INSTALL.md); until then, use an API key."),
};

function signinHtml(p, data) {
  const s = (data.signin || {})[p];
  if (!s) return "";
  if (s.linked) {
    const used = s.last_used ? t("last used {when}", { when: userDateTime(s.last_used) }) : t("not used yet");
    const manage = s.manage_url ? ` <a href="${esc(s.manage_url)}" target="_blank" rel="noopener noreferrer">${esc(t("Manage usage"))}</a>` : "";
    return `<div class="settings-field" data-signin="${esc(p)}">
      <p>${esc(t("Signed in · {used}", { used }))}</p>
      <p class="sub">${esc(s.plan ? t("Used instead of the API key; the usage counts against your plan with the provider.") : t("Used instead of a typed API key; the usage is paid from your credit with the provider and counts toward the monthly limit."))}${manage}</p>
      <div class="settings-save"><button class="btn" type="button" data-signin-unlink="${esc(p)}">${esc(t("Unlink"))}</button></div>
    </div>`;
  }
  if (!s.available) {
    return `<p class="sub" data-signin="${esc(p)}">${esc(t(SIGNIN_MISSING[s.missing] || SIGNIN_MISSING.no_client_id))}</p>`;
  }
  return `<div class="settings-field" data-signin="${esc(p)}">
    ${s.reauth ? `<p><strong>${esc(t(SIGNIN_OUTCOME.reauth))}</strong></p>` : ""}
    <div class="settings-save"><button class="btn primary" type="button" data-signin-start="${esc(p)}">${esc(t("Sign in with {provider}", { provider: t(PROVIDER_NAMES[p] || p) }))}</button></div>
    <p class="sub">${esc(s.plan ? t("Or sign in with your account instead of a key; the usage then counts against your plan with the provider.") : t("Or sign in with your account: you approve VibeSynergy there and it gets a key of its own, paid from your credit."))}</p>
    ${s.flow === "device" ? `<p class="sub">${esc(t("This sign-in is not an official route for other apps and may stop working. An API key always works."))}</p>` : ""}
    <div data-signin-device="${esc(p)}" aria-live="polite"${s.pending ? "" : " hidden"}>${s.pending ? deviceHtml(p, s.pending) : ""}</div>
  </div>`;
}

// The device sign-in: the link and the short code to type there; the portal asks in the
// background until the account is linked. Nothing to paste, whichever device the browser is on.
function deviceHtml(p, pending) {
  return `<ol class="signin-steps">
      <li><a class="btn" href="${esc(pending.url)}" target="_blank" rel="noopener noreferrer">${esc(t("Open the sign-in page"))}</a></li>
      <li>${esc(t("Type this code there:"))}
        <p class="signin-code"><code data-signin-code="${esc(p)}">${esc(pending.code)}</code>
        <button class="btn" type="button" data-signin-copy="${esc(p)}">${esc(t("Copy code"))}</button></p></li>
    </ol>
    <p class="sub" role="status" data-signin-note="${esc(p)}">${esc(t("Waiting for you to sign in. This page carries on by itself."))}</p>
    <div class="settings-save" data-signin-retry="${esc(p)}" hidden><button class="btn primary" type="button" data-signin-again="${esc(p)}">${esc(t("Try again"))}</button></div>`;
}

// The providers reached at an address you give yourself: the setting, its label and an example.
const ADDRESSES = {
  compatible: { setting: "compatible_url", label: N("Address of the API"), example: "https://api.example.com/v1" },
  local: { setting: "local_url", label: N("Address of the local server"), example: "http://localhost:11434/v1" },
};

// The addresses as typed, for a save.
const typedAddresses = (el) => Object.fromEntries(Object.values(ADDRESSES).map(({ setting }) => [setting, el.querySelector(`[name="${setting}"]`)?.value.trim() ?? ""]));

function providerHtml(p, data) {
  const set = (data.keys || {})[p];
  const linked = ((data.signin || {})[p] || {}).linked;
  const id = `coach-runner-key-${p}`;
  const place = ADDRESSES[p];
  const address = place && data[place.setting];
  const url = place
    ? `${p === "compatible" ? `<p class="sub">${esc(t("Any service or gateway that speaks the OpenAI format (chat completions). Costs count only when the service reports them."))}</p>` : ""}
       <label for="coach-runner-url-${p}">${esc(t(place.label))}</label>
       <input class="btn" id="coach-runner-url-${p}" name="${place.setting}" type="url" placeholder="${place.example}" value="${esc(address || "")}">`
    : "";
  // Folded once set up; the first time, Anthropic is open so the first key is one step away.
  const open = !data.api_key_set && p === "anthropic";
  const state = address ? address : linked ? t("Signed in") : set ? t("Key saved") : t("Not set");
  return `<details class="settings-field coach-task" name="coach-providers" data-provider-card="${esc(p)}" data-autosave-skip${open ? " open" : ""}>
    <summary><strong>${esc(t(PROVIDER_NAMES[p] || p))}</strong> <span class="sub">${esc(state)}</span></summary>
    ${url}
    ${signinHtml(p, data)}
    <label for="${id}">${esc(place ? t("API key (if the server asks for one)") : t("API key"))}</label>
    <input class="btn" id="${id}" type="password" autocomplete="off" spellcheck="false" placeholder="${esc(set ? t("Saved. Type a new one to replace it.") : t("Not set"))}">
    <div class="settings-save"><button class="btn" type="button" data-key-save="${esc(p)}">${esc(place ? t("Save") : t("Save key"))}</button>${set ? `<button class="btn" type="button" data-key-clear="${esc(p)}">${esc(t("Remove key"))}</button>` : ""}</div>
    <p class="sub" data-models-state="${esc(p)}">${esc(listStateText((data.catalog || {})[p]))}</p>
    <div class="settings-save"><button class="btn" type="button" data-models-refresh="${esc(p)}"${usable(p, data) ? "" : " disabled"}>${esc(t("Refresh model list"))}</button></div>
  </details>`;
}

// Whether a provider can be asked for its list: a key, or the server's address.
function usable(p, data) {
  return ADDRESSES[p] ? Boolean(data[ADDRESSES[p].setting]) : Boolean((data.keys || {})[p] || ((data.signin || {})[p] || {}).linked);
}

// The provider's model list (#295): when it was fetched, or why the known list shows.
function listStateText(list) {
  if (!list) return "";
  const failed = list.error ? t("Last refresh failed: {error}.", { error: t(list.error) }) : "";
  if (list.source === "provider") {
    return [t("Model list from {when}.", { when: userDateTime(list.fetched_at) }), failed].filter(Boolean).join(" ");
  }
  return [failed, t("No model list yet. Refresh the list, or type a name.")].filter(Boolean).join(" ");
}

// The line under the model: its exact id when the list shows a display name, or that a
// saved model has left the provider's list (it keeps running until another is chosen).
function modelNoteText(data, provider, model) {
  const note = modelNote(data.catalog, provider, model);
  if (note.kind === "missing") return t("No longer in the provider's list; it keeps working until you choose another.");
  const level = listedModel(data, provider, model)?.level;
  if (level) return t("The thinking level is part of this name: {level}.", { level: t(LEVEL_NAMES[level] || level) });
  return note.kind === "name" && note.name && note.name !== model ? model : "";
}

// The recommendation of a task (#421): {kind, reasoning}; product configuration, shown as a
// hint and used for the suggestion, never applied by itself.
function recommended(data, task) {
  return (data.recommended || {})[task] || null;
}

// The suggestion of the provider's fetched list for a task: the newest model of the kind the
// task recommends, when the list lets that kind be told apart; else none (no guess).
function suggestedModel(data, provider, task) {
  const rec = recommended(data, task);
  return rec ? ((data.catalog || {})[provider]?.suggested || {})[rec.kind] || "" : "";
}

// The provider preselected for a task with nothing chosen: the first one set up whose list
// has a suggestion for it, else the first one set up. Shown, not saved.
function suggestedProvider(data, task) {
  const ready = (data.providers || []).filter((p) => usable(p, data));
  return ready.find((p) => suggestedModel(data, p, task)) || ready[0] || "";
}

function listedModel(data, provider, model) {
  return (((data.catalog || {})[provider] || {}).models || []).find((m) => m.id === model) || null;
}

// The model control (the AI list): a dropdown of the provider's fetched list, newest first,
// by display name, the suggested one marked. A saved model that left the list stays as its own
// option with a note. With nothing saved the suggestion is preselected (else "Choose a
// model"); it is saved only when the athlete confirms or changes it. Only a provider without
// any list gets a text field, with why and a refresh.
function modelControlHtml(data, { id, provider, model, task }) {
  const attrs = (more = "") => `class="btn" id="${esc(id)}" data-pick="model" aria-describedby="${esc(id)}-note${more}"`;
  if (!provider) {
    return `<select ${attrs()} disabled><option value="">${esc(t("Choose a provider first."))}</option></select>`;
  }
  const list = (data.catalog || {})[provider];
  const models = list?.models || [];
  if (!models.length) {
    const why = list?.error
      ? t("The model list could not be fetched ({error}). Type the model's name, or refresh the list.", { error: t(list.error) })
      : list?.source === "provider"
        ? t("This provider gives no model list. Type the model's name, or refresh the list.")
        : t("No model list yet. Refresh the list, or type a name.");
    return `<input ${attrs(` ${esc(id)}-why`)} value="${esc(model || "")}" spellcheck="false" autocomplete="off">
      <p class="sub" id="${esc(id)}-why" data-pick="why">${esc(why)}</p>
      <div class="settings-save"><button class="btn" type="button" data-pick="refresh"${usable(provider, data) ? "" : " disabled"}>${esc(t("Refresh model list"))}</button></div>`;
  }
  const suggestion = suggestedModel(data, provider, task);
  const chosen = model || suggestion;
  const options = [];
  if (!chosen) options.push(`<option value="" selected>${esc(t("Choose a model"))}</option>`);
  else if (!models.some((m) => m.id === chosen)) {
    options.push(`<option value="${esc(chosen)}" selected>${esc(t("{model} (no longer in the list)", { model: chosen }))}</option>`);
  }
  for (const m of models) {
    if (m.level && m.id !== chosen) continue; // the same model at a fixed level: offered once
    const label = m.id === suggestion ? t("{model} (recommended)", { model: m.name || m.id }) : m.name || m.id;
    options.push(`<option value="${esc(m.id)}"${m.id === chosen ? " selected" : ""}>${esc(label)}</option>`);
  }
  return `<select ${attrs()}>${options.join("")}</select>`;
}

// The thinking-level choice of a task: "Default (level)" and the levels the model takes.
// `fallback`: the task's default thinking level.
// Without one (a group's picker) the first option is the level advised for each task.
function reasoningOptionsHtml(data, fallback, provider, model, chosen) {
  const spec = reasoningSpec(data.catalog, data.reasoning_hints, provider, model);
  const levels = data.reasoning_levels || Object.keys(LEVEL_NAMES);
  const sent = resolveLevel(spec, fallback, levels);
  // A stored level this model does not take shows as the nearest one it does (what runs).
  const shown = chosen ? resolveLevel(spec, chosen, levels) : "";
  const first = fallback ? t("Default ({level})", { level: t(LEVEL_NAMES[sent] || sent || "") }) : t("As advised per task");
  const options = [`<option value="">${esc(first)}</option>`]
    .concat((spec.values || []).map((v) => `<option value="${esc(v)}"${shown === v ? " selected" : ""}>${esc(t(LEVEL_NAMES[v] || v))}</option>`));
  return { html: options.join(""), none: !model || spec.kind === "none" || !(spec.values || []).length };
}

// The thinking level a task runs on with this model and choice ("" = its default), or null
// when the model takes none.
function runsAt(data, task, provider, model, chosen) {
  const spec = reasoningSpec(data.catalog, data.reasoning_hints, provider, model);
  const levels = data.reasoning_levels || Object.keys(LEVEL_NAMES);
  return resolveLevel(spec, chosen || (data.reasoning_defaults || {})[task] || "high", levels);
}

const KIND_RANK = { light: 0, medium: 1, heavy: 2 };

// The quiet hint under a task's controls: what is recommended, and once, in plain words,
// when the chosen model or thinking level is clearly below it. The athlete decides.
function adviceText(data, task, provider, model, chosen, group = false) {
  const rec = recommended(data, task);
  if (!rec) return "";
  // By name, from the chosen provider's list, with the level that model really takes.
  const best = suggestedModel(data, provider, task);
  const what = best ? listedModel(data, provider, best)?.name || best : t(KIND_PHRASE[rec.kind] || rec.kind);
  const level = best ? resolveLevel(reasoningSpec(data.catalog, data.reasoning_hints, provider, best), rec.reasoning, data.reasoning_levels || Object.keys(LEVEL_NAMES)) : rec.reasoning;
  const line = [level ? t("Recommended: {kind}, thinking level {level}.", { kind: what, level: t(LEVEL_NAMES[level] || level).toLowerCase() }) : t("Recommended: {kind}.", { kind: what })];
  if (model) {
    const kind = listedModel(data, provider, model)?.kind;
    if (kind && KIND_RANK[kind] < KIND_RANK[rec.kind]) line.push(t("This model is lighter than recommended for this task."));
    const levels = data.reasoning_levels || Object.keys(LEVEL_NAMES);
    const at = runsAt(data, task, provider, model, chosen);
    if (!group && at && levels.indexOf(at) < levels.indexOf(rec.reasoning)) line.push(t("This thinking level is lower than recommended."));
  }
  return line.join(" ");
}

// Provider, model and thinking level of a task, together (#421: a model per task). Only
// providers that are set up can be chosen; the others show why not. Nothing saved: the
// suggestion is shown, not saved. Saves at once when the athlete changes it.
// `role`: the picker of a group (or of every task at once, "all"), on `choice`; `task` is
// then its first task, whose recommendation counts.
function pickerHtml(data, { task, id, role = "", choice = null }) {
  const spec = role ? choice || {} : (data.tasks || {})[task] || {};
  const saved = Boolean(spec.provider && spec.model);
  const provider = saved || spec.provider ? spec.provider : suggestedProvider(data, task);
  const model = saved ? spec.model : "";
  const shown = model || (provider ? suggestedModel(data, provider, task) : "");
  const fallback = role ? "" : (data.reasoning_defaults || {})[task] || "high";
  const reasoning = reasoningOptionsHtml(data, fallback, provider, shown, spec.reasoning || "");
  const providers = (data.providers || []).map((p) => {
    const ready = usable(p, data);
    const name = t(PROVIDER_NAMES[p] || p);
    return `<option value="${esc(p)}"${provider === p ? " selected" : ""}${ready || provider === p ? "" : " disabled"}>${esc(ready ? name : t("{provider} (not connected)", { provider: name }))}</option>`;
  });
  return `<div class="model-pick" data-model-slot="${esc(role || task)}" data-task="${esc(task)}"${role ? ` data-role="${esc(role)}"` : ""} data-fallback="${esc(fallback)}" data-autosave-skip${saved ? "" : " data-unsaved"}>
    <div class="model-pick-fields">
    <div><label for="${id}-provider">${esc(t("Provider"))}</label>
    <select class="btn" id="${id}-provider" data-pick="provider">${provider ? "" : `<option value="" selected>${esc(t("Choose a provider"))}</option>`}${providers.join("")}</select></div>
    <div><label for="${id}-model">${esc(t("Model"))}</label>
    <div data-pick="model-box">${modelControlHtml(data, { id: `${id}-model`, provider, model, task })}</div>
    <p class="sub" id="${id}-model-note" data-pick="note">${esc(modelNoteText(data, provider, shown))}</p></div>
    <div data-pick="reasoning-field"${reasoning.none ? " hidden" : ""}>
      <label for="${id}-reasoning">${esc(t("Thinking level"))}</label>
      <select class="btn" id="${id}-reasoning" data-pick="reasoning" aria-describedby="${id}-reasoning-hint">${reasoning.html}</select>
    </div>
    </div>
    <p class="sub" id="${id}-reasoning-hint"${role.endsWith(".helper") ? " hidden" : ""}>${esc(t("A higher thinking level can help a task with many constraints; it costs more and takes longer. Only the levels this model takes are listed."))}</p>
    <p class="sub" data-pick="advice">${esc(adviceText(data, task, provider, shown, spec.reasoning || "", Boolean(role)))}</p>
    <div class="settings-save" data-pick="confirm"${saved || role === "all" ? " hidden" : ""}><button class="btn primary" type="button" data-pick="use">${esc(t("Use this model"))}</button></div>
  </div>`;
}

// A task's own model: a switch, off while it follows its group. The only task of a role has
// none: the group's model is its model.
function ownModelHtml(data, task) {
  const role = roleOf(data, task);
  if (!role) return pickerHtml(data, { task, id: `coach-task-${task}` });
  const where = role.role === "helper" ? t("Runs on the helper model of its group.") : t("Runs on the main model of its group.");
  if (role.tasks.length === 1) return `<p class="sub">${esc(where)}</p>`;
  const own = !follows(data, task, roleChoice(data, role));
  return `<div data-own-slot="${esc(task)}" data-autosave-skip>
    <label class="check"><input type="checkbox" role="switch" data-own-model${own ? " checked" : ""}> ${esc(t("Own model for this task"))}</label>
    <p class="sub" data-own-follow${own ? " hidden" : ""}>${esc(where)}</p>
    <div data-own-box${own ? "" : " hidden"}>${pickerHtml(data, { task, id: `coach-task-${task}` })}</div>
  </div>`;
}

const roleOf = (data, task) => modelRoles(data).find((role) => role.tasks.includes(task));
const modelName = (data, spec) => listedModel(data, spec.provider, spec.model)?.name || spec.model;

// Who handles a task (#643): the built-in AI coach, the athlete's own AI agent over MCP, or both.
// Saves at once; the agent choices are greyed with their reason until an MCP
// connection that may write as a coach was made.
const HANDLER_NAMES = { builtin: "AI coach in VibeSynergy", mcp: "Your own AI agent", both: "Both" };
const HANDLER_MORE = "Your own AI agent skips the AI coach's run for this task and only records what is due; it does the task over MCP. Both lets either one do it; the first to write wins.";

function handlerOf(data, task) {
  return ((data.handler || {}).tasks || {})[task] || "builtin";
}

function handlerHtml(data, task) {
  const info = data.handler || {};
  if (!(task in (info.tasks || {}))) return "";
  const id = `coach-task-${task}-handler`;
  const now = handlerOf(data, task);
  const open = Boolean(info.connected);
  const option = (value) => `<option value="${value}"${now === value ? " selected" : ""}${value !== "builtin" && !open && now !== value ? " disabled" : ""}>${esc(t(HANDLER_NAMES[value]))}</option>`;
  const reason = open ? "" : `<p class="sub" id="${id}-reason" data-handler-reason>${esc(t("Connect your own AI agent over MCP first, with permission to write messages to you."))} <a href="#/settings/sharing">${esc(t("How to connect"))}</a></p>`;
  return `<div class="task-handler" data-handler-slot="${esc(task)}" data-autosave-skip>
    <label for="${id}">${esc(t("Who handles it"))}</label>
    <select class="btn" id="${id}" data-handler-pick aria-describedby="${id}-more${open ? "" : ` ${id}-reason`}">${["builtin", "mcp", "both"].map(option).join("")}</select>
    <p class="sub" id="${id}-more">${esc(t(HANDLER_MORE))}</p>${reason}
  </div>`;
}

// When the insight of a new activity is written. "Right away" is the default; "At a fixed
// time" has its own time field with a Save button (a typed field never saves while typing).
const TIMING_NAMES = { direct: "Right away", next_run: "With the next coach run", fixed: "At a fixed time" };
const TIMING_MORE = "Right away writes the insight as soon as the activity is complete, after a few quiet minutes in which a second copy of it can merge. The other two collect the day's insights in one run, which costs less.";

function timingOf(data) {
  const value = ((data.tasks || {}).insight || {}).timing;
  return value in TIMING_NAMES ? value : "direct";
}

function timingTime(data) {
  return ((data.tasks || {}).insight || {}).time || ((data.schedule || {}).evening || {}).time || "21:45";
}

function timingHtml(data, task) {
  if (task !== "insight") return "";
  const id = "coach-task-insight-timing";
  const now = timingOf(data);
  const option = (value) => `<option value="${value}"${now === value ? " selected" : ""}>${esc(t(TIMING_NAMES[value]))}</option>`;
  return `<div class="task-timing" data-timing-slot data-autosave-skip>
    <label for="${id}">${esc(t("When is the insight written"))}</label>
    <select class="btn" id="${id}" data-timing-pick aria-describedby="${id}-more">${Object.keys(TIMING_NAMES).map(option).join("")}</select>
    <p class="sub" id="${id}-more">${esc(t(TIMING_MORE))}</p>
    <div data-timing-time-field${now === "fixed" ? "" : " hidden"}>
      <label for="${id}-time">${esc(t("Time"))}</label>
      <input class="btn" id="${id}-time" name="insight_timing_time" type="time" step="60" value="${esc(timingTime(data))}" data-timing-time>
      <button class="btn" type="button" data-timing-save>${esc(t("Save"))}</button>
    </div>
  </div>`;
}

// A task's line in its summary: its model (display name) and thinking level, or that a model
// is still to be chosen.
function modelLine(data, task) {
  const spec = (data.tasks || {})[task] || {};
  if (handlerOf(data, task) === "mcp") return t(HANDLER_NAMES.mcp);
  if (!spec.provider || !spec.model) return t("Choose a model");
  const role = roleOf(data, task);
  if (role && follows(data, task, roleChoice(data, role))) return t("as its group");
  const name = modelName(data, spec);
  const at = runsAt(data, task, spec.provider, spec.model, spec.reasoning || "");
  return [t("own model"), name, at ? t(LEVEL_NAMES[at] || at) : ""].filter(Boolean).join(" · ");
}

// A group's line: its main and helper model, and how many tasks have a model of their own.
function groupLine(data, roles) {
  const names = roles.map((role) => {
    const choice = roleChoice(data, role);
    return choice ? modelName(data, choice) : t("Choose a model");
  });
  const own = roles.reduce((n, role) => n + ownTasks(data, role).length, 0);
  const line = [...new Set(names)].join(" + ");
  return own ? `${line} · ${own === 1 ? t("1 task with its own model") : t("{n} tasks with their own model", { n: number(own) })}` : line;
}

// The lines that follow another task (#421): the helper model and "Chat summary" after the
// chat's row, the advice check after the morning advice. A line with a switch shows it.
function chatTaskHtml(task, data) {
  const spec = (data.tasks || {})[task] || {};
  const switchable = task === "advice_gate";
  const on = spec.on !== false;
  const state = switchable ? `${esc(on ? t("On") : t("Off"))} · ` : "";
  return `<details class="settings-field coach-task" name="coach-tasks" data-task-card="${esc(task)}">
    <summary><strong>${esc(t(TASK_NAMES[task] || task))}</strong> <span class="sub">${state}<span data-task-line>${esc(modelLine(data, task))}</span></span></summary>
    ${purposeHtml(task)}
    ${switchable ? `<label class="check"><input type="checkbox" role="switch" name="task-on-${esc(task)}"${on ? " checked" : ""}> ${esc(t("On"))}</label>` : ""}
    <p class="sub">${esc(t(CHAT_TASK_HINTS[task] || ""))}</p>
    ${handlerHtml(data, task)}
    ${ownModelHtml(data, task)}
  </details>`;
}

function taskCardHtml(entry, data) {
  const task = entry.id;
  const id = `coach-task-${task}`;
  const name = esc(t(TASK_NAMES[task] || task));
  const loads = entry.context.filter((c) => !BASE_CONTEXT.includes(c)).map((c) => t(CONTEXT_NAMES[c] || c));
  const loadsLine = loads.length ? `<p class="sub">${esc(t("Reads first: {what}", { what: loads.join(", ") }))}</p>` : "";
  if (entry.status !== "live") {
    return `<section class="settings-field coach-task" aria-labelledby="${id}-title"><h4 id="${id}-title">${name}</h4>
      <p class="sub">${esc(t("Not built yet."))}</p>${loadsLine}</section>`;
  }
  const spec = data.tasks[task] || {};
  if (entry.runs === "code") {
    const on = spec.on !== false;
    return `<details class="settings-field coach-task" name="coach-tasks" data-task-card="${esc(task)}">
    <summary><strong>${name}</strong> <span class="sub">${esc(on ? t("On") : t("Off"))} · ${esc(t("no AI"))}</span></summary>
    ${purposeHtml(task)}
    <label class="check"><input type="checkbox" role="switch" name="task-on-${esc(task)}"${on ? " checked" : ""}> ${esc(t("On"))}</label>
    <p class="sub">${esc(t(CODE_TASK_TEXT[task] || ""))}</p>
  </details>`;
  }
  const sched = (data.schedule || {})[task];
  const on = sched ? sched.on : spec.on !== false;
  const switchName = sched ? `${task}-on` : `task-on-${task}`;
  const run = (data.last_runs || {})[task];
  const rules = WITH_REPORT.includes(task)
    ? `<details class="settings-more"><summary>${esc(t("Always added for {report}", { report: t(JOBS[task]).toLowerCase() }))}</summary><pre class="prompt-rules">${esc((data.rules || {})[task] || "")}</pre></details>`
    : "";
  const when = [on ? t("On") : t("Off"), sched ? clockOfText(sched.time) : t("after an event")].join(" · ");
  return `<details class="settings-field coach-task" name="coach-tasks" data-task-card="${esc(task)}">
    <summary><strong>${name}</strong> <span class="sub">${esc(when)} · <span data-task-line>${esc(modelLine(data, task))}</span></span></summary>
    ${purposeHtml(task)}
    <label class="check"><input type="checkbox" role="switch" name="${switchName}"${on ? " checked" : ""}> ${esc(t("On"))}</label>
    ${task === "morning" ? adviceUpdatesHtml(data) : ""}
    ${handlerHtml(data, task)}
    ${timingHtml(data, task)}
    ${ownModelHtml(data, task)}
    ${sched ? scheduleRowHtml(task, sched, data.enabled) : ""}
    ${!sched && EVENT_TEXT[task] ? `<p class="sub">${esc(t(EVENT_TEXT[task]))}</p>` : ""}
    ${!sched && WITH_REPORT.includes(task) ? `<div class="settings-save" data-autosave-skip><button class="btn" type="button" data-runner-test="${esc(task)}"${data.enabled ? "" : " disabled"}>${esc(t("Test now"))}</button></div>` : ""}
    ${loadsLine}
    <p class="sub">${esc(t("Last run"))}: ${lastRunHtml(task, run, data.enabled)}</p>
    ${task === "plan_review" ? foundHtml(data.plan_review || []) : ""}
    ${skippedHtml(data, task)}
    ${rules}
  </details>`;
}

// Every task, in its group. A group is one row with its models; open it has a picker for its
// main and its helper model, and its tasks. A task no group names yet goes under the last
// one, so a new task is never lost.
function tasksHtml(data) {
  const byId = new Map((data.registry || []).map((entry) => [entry.id, entry]));
  const chatLines = new Set(data.chat_tasks || []);
  const groups = data.groups || [];
  const placed = new Set(groups.flatMap((group) => Object.values(group.roles).flat()));
  const loose = [...byId.keys(), ...chatLines].filter((id) => !placed.has(id));
  const card = (id) => (byId.has(id) ? taskCardHtml(byId.get(id), data) : chatLines.has(id) ? chatTaskHtml(id, data) : "");
  const rows = groups.map((group, i) => {
    const ids = [...Object.values(group.roles).flat(), ...(i === groups.length - 1 ? loose : [])];
    return groupHtml(data, group.id, ids, ids.map(card).join(""));
  });
  return `<div class="coach-task-list">${allTasksHtml(data)}${rows.join("")}${fallbackHtml(data)}</div>`;
}

function groupHtml(data, group, ids, cards) {
  const roles = modelRoles(data).filter((role) => role.group === group);
  const own = roles.some((role) => ownTasks(data, role).length);
  const picks = roles.map((role) => `<div class="coach-group-role">
      <h3 class="settings-subhead">${esc(t(roleName(role)))}</h3>
      <p class="sub">${esc(t("For: {tasks}.", { tasks: role.tasks.map(taskName).join(", ") }))}${group === "chat" && role.role === "helper" ? ` ${esc(t("The main model also calls it in when a question needs more thought."))}` : ""}</p>
      ${pickerHtml(data, { task: role.tasks[0], id: `coach-group-${group}-${role.role}`, role: role.key, choice: roleChoice(data, role) })}
    </div>`).join("");
  return `<details class="settings-field coach-task" name="coach-groups" data-group-card="${esc(group)}">
    <summary><strong>${esc(t(GROUP_NAMES[group] || group))}</strong> <span class="sub"><span data-group-line>${esc(groupLine(data, roles))}</span></span></summary>
    ${group === "panel" ? `<p class="sub">${esc(t("Two or three judges look at a new or rebuilt plan, each with its own question, and the chair brings it together. They see more when they come from different providers: choose an own model at a judge below. Runs once the chair and at least two judges have a model."))}</p>` : ""}
    <div class="coach-group-roles">${picks}</div>
    <div class="settings-save" data-autosave-skip>
      <button class="btn" type="button" data-group-advice>${esc(t("Back to the recommendation"))}</button>
      <button class="btn" type="button" data-group-same${own ? "" : " hidden"}>${esc(t("No own models in this group"))}</button>
    </div>
    <div data-preview data-autosave-skip hidden></div>
    <h3 class="settings-subhead">${esc(t("Tasks"))}</h3>
    <div class="coach-task-list">${cards}</div>
  </details>`;
}

// Everything at once: the recommendation of one provider, or one model for every task.
function allTasksHtml(data) {
  const choice = roleChoice(data, modelRoles(data)[0] || { tasks: [] });
  return `<details class="settings-field coach-task" name="coach-groups" data-group-card="all">
    <summary><strong>${esc(t("All tasks at once"))}</strong> <span class="sub">${esc(t("the recommendation, or one model for everything"))}</span></summary>
    ${pickerHtml(data, { task: "", id: "coach-group-all", role: "all", choice })}
    <div class="settings-save" data-autosave-skip>
      <button class="btn" type="button" data-group-advice>${esc(t("Recommendation of this provider"))}</button>
      <button class="btn" type="button" data-all-one>${esc(t("This model for every task"))}</button>
    </div>
    <p class="sub">${esc(t("You first see what changes. Models you chose for one task are replaced too."))}</p>
    <div data-preview data-autosave-skip hidden></div>
  </details>`;
}

function fallbackLine(data) {
  const choice = data.fallback || {};
  return choice.model ? modelName(data, choice) : t("none chosen");
}

// One model for when the provider of a task gives an error (#1062).
function fallbackHtml(data) {
  const choice = data.fallback?.model ? data.fallback : null;
  return `<details class="settings-field coach-task" name="coach-groups" data-fallback-card>
    <summary><strong>${esc(t("Fallback model"))}</strong> <span class="sub" data-fallback-line>${esc(fallbackLine(data))}</span></summary>
    <p>${esc(t("When the provider of a task gives an error, this model takes over for that answer or report. You see it with the answer and among your notices."))}</p>
    <p class="sub">${esc(t("Choose a model of another provider. It then gets the same data as the model it replaces."))}</p>
    ${pickerHtml(data, { task: "", id: "coach-fallback", role: "fallback", choice })}
    <div class="settings-save" data-autosave-skip><button class="btn" type="button" data-fallback-off${choice ? "" : " hidden"}>${esc(t("No fallback model"))}</button></div>
  </details>`;
}

// What the plan review found and still holds: to read back, nothing to decide here.
function foundHtml(found) {
  if (!found.length) return "";
  const rows = found.map((f) => {
    const day = longDate(f.date);
    return `<li><strong>${esc(f.name ? `${f.name}, ${day}` : t("The week of {day}", { day }))}</strong><br>${esc(f.found)} ${esc(f.fix)}</li>`;
  });
  return `<details class="settings-more" name="review-found" data-review-found><summary>${esc(t("What your AI coach still looks at"))} <span class="sub">${esc(number(found.length))}</span></summary><ul class="sub">${rows.join("")}</ul></details>`;
}

function purposeHtml(task) {
  return PURPOSE[task] ? `<p data-task-purpose>${esc(t(PURPOSE[task]))}</p>` : "";
}

// Days a scheduled report did not run (the task register's missed-run check).
function skippedHtml(data, task) {
  const days = (data.missing || {})[task] || [];
  return days.length ? `<p class="safety-line">${esc(t("Skipped: {days}", { days: days.map((d) => longDate(d)).join(", ") }))}</p>` : "";
}

// How much ran this month. No amounts: a subscription has none per run (#1068).
function usageLine(data) {
  return t("{runs} runs this month", { runs: number(data.usage.runs) });
}

// Only when something was off: context the coach had to do without, or a report
// outside its agreed length or type.
function harnessNote(harness) {
  if (!harness) return "";
  const missing = (harness.blocks || []).filter((b) => !b.ok).map((b) => b.name);
  const notes = [];
  if (missing.length) notes.push(t("Started without: {names}", { names: missing.join(", ") }));
  if (harness.fallback) notes.push(fallbackText(harness.fallback, ({ provider, model }) => `${t(PROVIDER_NAMES[provider] || provider)} · ${model}`), ...fallbackMore(harness.fallback));
  if ((harness.contract || []).length) notes.push(t("Report longer than agreed or of the wrong kind"));
  return notes.length ? ` <span class="sub">${esc(notes.join(" · "))}</span>` : "";
}

function lastRunHtml(job, run, enabled) {
  if (!run) return esc(t("Not run yet"));
  const status = `<span class="chip ${TONE[run.status] || ""}">${esc(t(STATUS[run.status] || run.status))}</span>`;
  const when = esc(userDateTime(run.finished_at || run.started_at));
  const mail = run.mail_error === HELD
    ? ` <span class="sub">${esc(t("The report waits for your contact window."))}</span>`
    : run.mail_error ? ` <span class="sub">${esc(t("Report not mailed: set up mail under Settings → Alerts."))}</span>` : "";
  const report = run.entry_id ? ` · <a href="#/coach/report/${esc(String(run.entry_id))}">${esc(t("Open report"))}</a>` : "";
  const again = WITH_REPORT.includes(job)
    ? ` <span class="settings-save" data-autosave-skip>${run.entry_id ? `<button class="btn" type="button" data-runner-resend="${job}">${esc(t("Send again"))}</button>` : ""}<button class="btn" type="button" data-runner-test="${job}"${enabled ? "" : " disabled"}>${esc(t("Make again"))}</button></span>`
    : "";
  return `${status} · ${when}${report}${harnessNote(run.harness)}${mail}${again}`;
}

function scheduleRowHtml(job, spec, canTest) {
  const id = `coach-runner-${job}`;
  const days = job === "kb"
    ? `<label for="${id}-monthday">${esc(t("Day of the month"))}</label>
       <input class="btn" id="${id}-monthday" name="${job}-monthday" type="number" min="1" max="28" step="1" inputmode="numeric" value="${esc(String(spec.monthday || 15))}">
       <p class="sub">${esc(t("Checks five articles a month, the oldest first. Changes come as a proposal you approve."))}</p>`
    : job === "race"
    ? `<p class="sub">${esc(t("7 days and 1 day before each race on your calendar."))}</p>`
    : job === "block"
    ? `<p class="sub">${esc(t("On the Sunday a phase of your plan ends."))}</p>`
    : job === "thresholds"
    ? `<p class="sub">${esc(t("On Monday, only when a measured value no longer fits your thresholds; once per finding."))}</p>`
    : job === "monthly"
    ? `<label for="${id}-monthday">${esc(t("Day of the month"))}</label>
       <input class="btn" id="${id}-monthday" name="${job}-monthday" type="number" min="1" max="28" step="1" inputmode="numeric" value="${esc(String(spec.monthday || 1))}">`
    : job === "morning"
    ? `${dayPicks(job, spec)}<p class="sub">${esc(t("The fixed advice of the day. New data after it updates the advice during the day."))}</p>`
    : job === "evening"
    ? `${dayPicks(job, spec)}<p class="sub">${esc(t("Its advice is for tomorrow, and counts until the morning advice."))}</p>`
    : job === "weekly"
    ? `<label>${esc(t("Day"))} <select class="btn" name="${job}-day">${DAYS.map(([, long], i) => `<option value="${i}"${spec.days.includes(i) ? " selected" : ""}>${esc(t(long))}</option>`).join("")}</select></label>`
    : dayPicks(job, spec);
  return `<fieldset class="coach-task-when">
    <legend>${esc(t("When"))}</legend>
    <label for="${id}-time">${esc(t("Time"))}</label>
    <input class="btn" id="${id}-time" name="${job}-time" type="time" step="60" value="${esc(spec.time)}">
    ${days}
    <div class="settings-save" data-autosave-skip><button class="btn" type="button" data-runner-test="${job}"${canTest ? "" : " disabled"}>${esc(t("Test now"))}</button></div>
  </fieldset>`;
}

function dayPicks(job, spec) {
  return `<fieldset class="day-picks"><legend>${esc(t("Days"))}</legend>${DAYS.map(([short, long], i) => `<label class="check"><input type="checkbox" name="${job}-days" value="${i}"${spec.days.includes(i) ? " checked" : ""}> <span aria-hidden="true">${esc(t(short))}</span><span class="visually-hidden">${esc(t(long))}</span></label>`).join("")}</fieldset>`;
}

// The advice during the day (#90): new data makes a new version, at most this many a day.
function adviceUpdatesHtml(data) {
  const advice = data.advice || {};
  const limited = advice.limited !== false;
  // The tick box saves at once; the number has its own Save button (typed fields never
  // save while you type). Neither is part of the card's autosave (#169).
  return `<div class="settings-field coach-update-limit" data-autosave-skip>
    <div class="coach-update-limit-row">
      <label class="check"><input type="checkbox" role="switch" name="advice_limited" aria-describedby="coach-runner-advice-hint"${limited ? " checked" : ""}> ${esc(t("Limit updates to"))}</label>
      <input class="btn" id="coach-runner-advice-max" name="advice_max_runs" type="number" min="0" max="${esc(String(advice.max_runs_limit ?? 1000))}" step="1" inputmode="numeric" aria-label="${esc(t("Updates per day"))}" aria-describedby="coach-runner-advice-hint" value="${esc(String(advice.max_runs ?? 10))}"${limited ? "" : " disabled"}>
      <span>${esc(t("per day"))}</span>
      <button class="btn" type="button" data-advice-limit-save${limited ? "" : " disabled"}>${esc(t("Save"))}</button>
    </div>
    <p class="sub" id="coach-runner-advice-hint">${esc(t("Over the limit the fixed rules give the advice; 0 switches updates off. Unticked: no daily limit."))} ${esc(t("Today: {n}.", { n: number(advice.runs_today ?? 0) }))}</p>
  </div>
  <div class="settings-field">
    <label for="coach-runner-advice-wait">${esc(t("Wait for more new data, in minutes"))}</label>
    <input class="btn" id="coach-runner-advice-wait" name="advice_collapse_minutes" type="number" min="1" max="60" step="1" inputmode="numeric" aria-describedby="coach-runner-advice-wait-hint" value="${esc(String(advice.collapse_minutes ?? 5))}">
    <p class="sub" id="coach-runner-advice-wait-hint">${esc(t("New data within this many quiet minutes makes one update, after the last of it."))}</p>
  </div>`;
}

// When an AI coach may reach you (#119): every AI coach, here and over MCP. Outside it the
// advice is still made and shown; its notice, push and mail wait until the window opens.
const HELD = "waiting for the contact window";

function contactHtml(data) {
  const c = data.contact || {};
  return `<fieldset class="settings-field coach-contact">
    <legend>${esc(t("Contact window"))}</legend>
    <label class="check"><input type="checkbox" role="switch" name="contact_on" aria-describedby="coach-contact-hint"${c.on !== false ? " checked" : ""}> ${esc(t("Only reach me between these times"))}</label>
    <div class="coach-contact-times">
      <label for="coach-contact-start">${esc(t("From"))}</label>
      <input class="btn" id="coach-contact-start" name="contact_start" type="time" step="60" value="${esc(c.start || "07:00")}">
      <label for="coach-contact-end">${esc(t("Until"))}</label>
      <input class="btn" id="coach-contact-end" name="contact_end" type="time" step="60" value="${esc(c.end || "23:00")}">
    </div>
    <p class="sub" id="coach-contact-hint">${esc(t("For every AI coach, in {zone}. Outside these times your AI coach still makes its advice and you see it here, but notices, pushes and mails wait until the window opens. Only today's advice to rest because you reported illness or serious pain comes at once.", { zone: c.timezone || data.timezone }))}${c.waiting ? ` ${esc(t("Waiting now: {n}.", { n: number(c.waiting) }))}` : ""}</p>
  </fieldset>`;
}

function percent(value) {
  return value == null ? "–" : `${number(value * 100, 0)}%`;
}

// The cache report of the last days (#260), per task and provider.
function cacheReportHtml(data) {
  const report = data.cache_report || {};
  const rows = report.jobs || [];
  const head = [N("Task"), N("Model"), N("Provider"), N("Thinking level"), N("Runs"), N("Input"), N("Cache written"), N("Cache read"), N("From the cache")];
  const table = rows.length
    ? `<div class="table-wrap"><table>
      <caption class="visually-hidden">${esc(t("Cache per task"))}</caption>
      <thead><tr>${head.map((h) => `<th scope="col">${esc(t(h))}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r) => `<tr><th scope="row">${esc(t(TASK_NAMES[r.job] || (r.job === "keep_warm" ? N("Keep warm") : r.job)))}</th><td>${esc(r.model || "–")}</td><td>${esc(t(PROVIDER_NAMES[r.provider] || r.provider))}</td><td>${esc(r.reasoning ? t(LEVEL_NAMES[r.reasoning] || r.reasoning) : "–")}</td><td>${esc(number(r.runs))}</td><td>${esc(number(r.input_tokens))}</td><td>${esc(number(r.cache_write_tokens))}</td><td>${esc(number(r.cache_read_tokens))}</td><td>${esc(percent(r.hit_rate))}</td></tr>`).join("")}</tbody>
    </table></div>`
    : `<p class="sub">${esc(t("No runs yet in this period."))}</p>`;
  const total = report.total || {};
  const warm = report.keep_warm || {};
  const lines = [];
  if (total.runs) lines.push(t("All tasks: {share} of the prompt read from the cache.", { share: percent(total.hit_rate) }));
  if (warm.calls) lines.push(t("Kept warm {n} times; {used} were followed by a run.", { n: number(warm.calls), used: number(warm.followed_by_a_run) }));
  const rebuilds = (report.prefix_rebuilds || []).slice(-3).map((r) => t("Written again {when}: {what} changed.", { when: userDateTime(r.at), what: (r.changed || []).join(", ") }));
  const more = rebuilds.length
    ? `<details class="settings-more"><summary>${esc(t("When the shared start was written again"))}</summary><ul>${rebuilds.map((r) => `<li>${esc(r)}</li>`).join("")}</ul></details>`
    : "";
  return `${table}${lines.map((line) => `<p class="sub">${esc(line)}</p>`).join("")}${more}`;
}

function cachingHtml(data) {
  const c = data.caching || {};
  return `<div class="settings-grid">
      <div class="settings-field">
        <label class="check"><input type="checkbox" role="switch" name="caching_keep_warm" aria-describedby="coach-runner-warm-hint"${c.keep_warm !== false ? " checked" : ""}> ${esc(t("Keep the cache warm"))}</label>
        <p class="sub" id="coach-runner-warm-hint">${esc(t("Only where the provider allows it (see below), only in the hours of your contact window, only when a next run is expected within the hour and keeping it costs less than writing it again."))}</p>
      </div>
      <div class="settings-field">
        <label for="coach-runner-ttl">${esc(t("How long the cache lasts"))}</label>
        <select class="btn" id="coach-runner-ttl" name="caching_ttl">${TTL_CHOICES.map(([value, label]) => `<option value="${value}"${(c.ttl || "auto") === value ? " selected" : ""}>${esc(t(label))}</option>`).join("")}</select>
      </div>
      <div class="settings-field">
        <label class="check"><input type="checkbox" role="switch" name="caching_local_hints" aria-describedby="coach-runner-local-hint"${c.local_hints ? " checked" : ""}> ${esc(t("Cache hints for the local server"))}</label>
        <p class="sub" id="coach-runner-local-hint">${esc(t("Asks the server to keep the model and the start of the request in memory. Leave this off if your server refuses fields it does not know."))}</p>
      </div>
    </div>
    <ul class="sub">${(data.providers || []).map((p) => `<li><strong>${esc(t(PROVIDER_NAMES[p] || p))}</strong>: ${esc(t(CACHE_CONTROL_TEXT[p] || ""))}</li>`).join("")}</ul>`;
}

function scheduleFrom(el) {
  const out = {};
  for (const job of REPORTS) {
    if (job === "race" || job === "block" || job === "thresholds") {
      out[job] = {
        on: el.querySelector(`[name="${job}-on"]`).checked,
        time: el.querySelector(`[name="${job}-time"]`).value,
      };
      continue;
    }
    if (job === "monthly" || job === "kb") {
      out[job] = {
        on: el.querySelector(`[name="${job}-on"]`).checked,
        time: el.querySelector(`[name="${job}-time"]`).value,
        monthday: Number(el.querySelector(`[name="${job}-monthday"]`).value),
      };
      continue;
    }
    const days = job === "weekly"
      ? [Number(el.querySelector(`[name="${job}-day"]`).value)]
      : [...el.querySelectorAll(`[name="${job}-days"]:checked`)].map((box) => Number(box.value));
    out[job] = {
      on: el.querySelector(`[name="${job}-on"]`).checked,
      time: el.querySelector(`[name="${job}-time"]`).value,
      days,
    };
  }
  return out;
}

// Settings → AI coach → Tasks: every task in one place, with what it is for, its switch,
// when it runs and its model.
function tasksCardHtml(data) {
  return `${data.enabled ? "" : `<div class="notice advice" role="note" data-runner-off><p>${esc(t("Coach via API is off: no task runs until you switch it on."))} <a href="#/coach/settings?open=limits">${esc(t("Open Limits and provider"))}</a></p></div>`}
    <p class="sub">${esc(t("Choose a main model per group and, for heavier work, a helper model. Each task can be switched on or off, and can have a model of its own. Every task knows you, your injuries and what your AI coach remembers. Times are in {zone}. Test now makes one real report right away and mails it.", { zone: data.timezone }))}</p>
    <p class="sub">${esc(t("Kinds of model: light is fast and economical, for short tasks; medium is a good balance; heavy is the most thorough, for plans and analyses."))}</p>
    ${(data.unchosen || []).length ? `<div class="notice advice" role="note" data-unchosen><p>${esc(t("Choose a model for each group. Until then, a task without a model does not run."))}</p></div>` : ""}
    <p class="sub">${esc(usageLine(data))} <a href="#/coach/settings?open=advanced">${esc(t("Change what each report does"))}</a></p>
    ${tasksHtml(data)}
    <p class="sub" role="status" aria-live="polite" tabindex="-1" data-runner-status></p>`;
}

// Settings → AI coach → Limits and provider: the provider and its key, the monthly limit and the
// contact window. Money and contact are the athlete's own: typed values save with the Save
// button, the switch at once, and no AI sentence ever sets them.
function limitsHtml(data) {
  return `
    <label class="check"><input type="checkbox" role="switch" name="enabled" aria-describedby="coach-runner-switch-hint"${data.enabled ? " checked" : ""}${data.api_key_set ? "" : " disabled"}> ${esc(t("Coach via API"))}</label>
    <p class="sub" id="coach-runner-switch-hint">${esc(!data.api_key_set ? t("Add an API key or sign in first.") : data.enabled ? t("On: your AI coach runs here on your API key.") : t("Off until you switch it on."))}</p>
    ${data.enabled ? `<div class="notice advice" role="note"><p>${esc(t("Turn off the routines in your AI app for the morning, the evening, the week review and after a workout. Otherwise your AI coach runs twice."))}</p></div>` : ""}
    <h3 class="settings-subhead">${esc(t("AI providers"))}</h3>
    <p class="sub">${esc(t("Keys and sign-ins are kept encrypted and never shown again. Where a provider allows it, you can sign in with your account instead of a key."))}</p>
    <div class="settings-grid">${(data.providers || []).map((p) => providerHtml(p, data)).join("")}</div>
    <h3 class="settings-subhead">${esc(t("Contact and limit"))}</h3>
    <div class="settings-grid" data-limits-fields>
      ${contactHtml(data)}
    </div>
    <details class="settings-more" data-api-limit data-refresh-key="coach-api-limit"><summary>${esc(t("Monthly limit for API keys"))}</summary>
      <div class="settings-field">
        <div class="coach-update-limit-row">
          <label class="check"><input type="checkbox" role="switch" name="monthly_cap_on" aria-describedby="coach-runner-cap-hint"${data.monthly_cap_on === false ? "" : " checked"}> ${esc(t("Monthly limit in dollars"))}</label>
          <input class="btn" id="coach-runner-cap" name="monthly_cap_usd" type="number" min="1" max="1000" step="1" inputmode="numeric" aria-label="${esc(t("Monthly limit in dollars"))}" aria-describedby="coach-runner-cap-hint" value="${esc(String(data.monthly_cap_usd))}"${data.monthly_cap_on === false ? " disabled" : ""}>
          <button class="btn" type="button" data-cap-save${data.monthly_cap_on === false ? " disabled" : ""}>${esc(t("Save"))}</button>
        </div>
        <p class="sub" id="coach-runner-cap-hint">${esc(t("Only for use on an API key; a signed-in account does not count. You get a mail at 80%. At 100% your AI coach pauses until next month. Unticked: no monthly limit."))}</p>
      </div>
    </details>
    <div class="settings-save" data-autosave-skip><button class="btn primary" type="button" data-limits-save>${esc(t("Save"))}</button></div>
    <div class="settings-field" data-autosave-skip>
      <label for="coach-runner-name">${esc(t("Your name"))}</label>
      <input class="btn" id="coach-runner-name" name="athlete_name" maxlength="40" autocomplete="given-name" aria-describedby="coach-runner-name-hint" value="${esc(data.athlete_name && data.athlete_name !== "de atleet" ? data.athlete_name : "")}">
      <p class="sub" id="coach-runner-name-hint">${esc(t("How your AI coach addresses you in reports."))}</p>
    </div>
    <p class="sub" role="status" aria-live="polite" tabindex="-1" data-runner-status></p>`;
}

// Settings → AI coach → Advanced (the runner's part): the cache and what it saves. The coach
// prompts are listed under it by the page.
function advancedHtml(data) {
  return `
    ${auditHtml(data.audit, taskName)}
    <h3 class="settings-subhead">${esc(t("Prompt cache"))}</h3>
    <p class="sub">${esc(t("Every run starts with the same text about you and the tools. Read from the cache a run is faster and uses less of your plan or your key."))}</p>
    ${cachingHtml(data)}
    <h4>${esc(t("Last {days} days", { days: number((data.cache_report || {}).days ?? 30) }))}</h4>
    ${cacheReportHtml(data)}
    <p class="sub" role="status" aria-live="polite" tabindex="-1" data-runner-status></p>`;
}

/** A task's name as the Tasks list shows it. */
export const taskName = (id) => t(TASK_NAMES[id] || id);

/** The tasks that are on, of those with a switch, for a closed row. */
export function tasksSummary(data) {
  const live = (data.registry || []).filter((entry) => entry.status === "live");
  const on = live.filter((entry) => {
    const sched = (data.schedule || {})[entry.id];
    return sched ? sched.on : ((data.tasks || {})[entry.id] || {}).on !== false;
  });
  const line = t("{n} of {total} on", { n: number(on.length), total: number(live.length) });
  return (data.unchosen || []).length ? `${line} · ${t("choose a model")}` : line;
}

/** The provider of the chat's model, for a closed row. */
export function limitsSummary(data) {
  const pick = ((data.tasks || {}).chat || {}).provider;
  return data.api_key_set || data.enabled ? t(PROVIDER_NAMES[pick] || pick || "No provider") : t("Not set up");
}

const PARTS = { tasks: tasksCardHtml, limits: limitsHtml, advanced: advancedHtml };

const cleanups = new WeakMap();

// ``part``: "tasks" (every task's card), "limits" (provider, keys, monthly limit, contact
// window) or "advanced" (cache). ``given`` is what the page already fetched, so
// three parts of one page ask the server once.
export async function coachRunnerSettings(el, stale, part = "tasks", given = null) {
  const [{ data }, missing] = given
    ? [{ data: given.data }, given.missing || {}]
    : await Promise.all([get("coach-runner"), part === "tasks" ? missingRuns() : Promise.resolve({})]);
  if (stale() || !el.isConnected) return;
  draw(el, stale, { ...data, missing }, part);
}

/** Draw a part again with newer data (another part saved something it shows). */
export function coachRunnerRedraw(el, stale, part, data) {
  if (!el.isConnected || stale()) return;
  draw(el, stale, data, part);
}

// The missed-run check of the task register, per task; the page works without it.
async function missingRuns() {
  try {
    const { data } = await get("coach/tasks");
    return Object.fromEntries((data.tasks || []).filter((x) => (x.missing || []).length).map((x) => [x.id, x.missing]));
  } catch {
    return {};
  }
}

function draw(el, stale, data, part = "tasks") {
  cleanups.get(el)?.();
  // A save draws the page again: the cards you were in stay open.
  const open = [...el.querySelectorAll("details[data-task-card][open], details[data-group-card][open]")]
    .map((d) => (d.dataset.taskCard ? `[data-task-card="${d.dataset.taskCard}"]` : `[data-group-card="${d.dataset.groupCard}"]`));
  const provider = el.querySelector("details[data-provider-card][open]")?.dataset.providerCard;
  if (provider) open.push(`[data-provider-card="${provider}"]`);
  el.innerHTML = PARTS[part](data);
  for (const card of open) el.querySelector(`details${card}`)?.setAttribute("open", "");
  const status = el.querySelector("[data-runner-status]");
  // The page learns the new data: its closed rows say it in one line, its other parts redraw.
  const announce = (next) => el.dispatchEvent(new CustomEvent("runner-data", { bubbles: true, detail: { data: { ...next, missing: data.missing }, part } }));
  const redraw = (next) => {
    if (!stale() && el.isConnected) draw(el, stale, { ...next, missing: data.missing }, part);
    announce(next);
  };
  const say = (text) => {
    if (status.isConnected) status.textContent = text;
  };
  // Tasks and Advanced save as you change a switch, a time or a choice; Limits has its own
  // Save (money and contact are typed on purpose).
  const autosave = part === "limits" ? { unbind() {} } : bindAutosave(el, {
    statusEl: status,
    // A setting the server refused says why (e.g. a model not in the provider's list).
    onError: (error) => {
      if (!(error instanceof ApiError)) return false;
      say(t(error.message));
      return true;
    },
    save: async () => {
      const changes = part === "tasks"
        ? {
          schedule: scheduleFrom(el),
          // The event tasks' switches; a task's model saves on its own (``bindTasks``).
          tasks: Object.fromEntries([...el.querySelectorAll("[name^=task-on-]")]
            .map((box) => [box.name.slice("task-on-".length), { on: box.checked }])),
          advice: {
            collapse_minutes: Number(el.querySelector('[name="advice_collapse_minutes"]').value),
          },
        }
        : {
          caching: {
            keep_warm: el.querySelector('[name="caching_keep_warm"]').checked,
            ttl: el.querySelector('[name="caching_ttl"]').value,
            local_hints: el.querySelector('[name="caching_local_hints"]').checked,
          },
        };
      try {
        const { data: next } = await post("coach-runner/settings", changes);
        data = next;
        announce(next);
      } catch (error) {
        say(t(error.message));
        throw error;
      }
    },
  });
  cleanups.set(el, () => autosave.unbind());
  bindModelPicker(el, data, say);
  bindTasks(el, data, say);
  if (part === "limits") {
    bindSignin(el, data, say, redraw);
    bindLimits(el, data, say, redraw);
  }
  // The daily limit (#169): the tick box saves at once, the number with its Save button.
  const saveLimit = async (changes, focus) => {
    try {
      const { data: next } = await post("coach-runner/settings", { advice: changes });
      redraw(next);
      el.querySelector("[data-runner-status]").textContent = t("Saved.");
      if (focus) el.querySelector(focus)?.focus();
    } catch (error) {
      say(t(error.message));
    }
  };
  el.querySelector('[name="advice_limited"]')?.addEventListener("change", (event) =>
    saveLimit({ limited: event.target.checked }, '[name="advice_limited"]'));
  el.querySelector("[data-advice-limit-save]")?.addEventListener("click", () => {
    const input = el.querySelector('[name="advice_max_runs"]');
    if (!input.value.trim()) {
      say(t("Fill in a number first."));
      input.focus();
      return;
    }
    saveLimit({ max_runs: Number(input.value) }, "[data-advice-limit-save]");
  });
  el.querySelector('[name="athlete_name"]')?.addEventListener("change", async (event) => {
    const value = event.target.value.trim();
    try {
      await post("prefs", { changes: { athlete_name: value || null } });
      say(t("Saved."));
    } catch (error) {
      say(t(error.message));
    }
  });
  for (const button of el.querySelectorAll("[data-runner-resend]")) {
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        const { data: next } = await post("coach-runner/resend", { job: button.dataset.runnerResend });
        redraw(next);
        el.querySelector("[data-runner-status]").textContent = t("Sent again. Check your mail.");
      } catch (error) {
        button.disabled = false;
        say(t(error.message));
      }
    });
  }
  for (const button of el.querySelectorAll("[data-runner-test]")) {
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        const { data: next } = await post("coach-runner/test", { job: button.dataset.runnerTest });
        redraw(next);
        el.querySelector("[data-runner-status]").textContent = t("Test started. The report is in your mail in a few minutes and under Last run.");
      } catch (error) {
        button.disabled = false;
        say(t(error.message));
      }
    });
  }
  for (const button of el.querySelectorAll("[data-key-save]")) {
    button.addEventListener("click", async () => {
      const provider = button.dataset.keySave;
      const input = el.querySelector(`#coach-runner-key-${provider}`);
      const place = ADDRESSES[provider];
      const address = place && typedAddresses(el)[place.setting];
      const moved = place && address !== (data[place.setting] || "");
      if (!input.value.trim() && !moved) {
        if (place && address) return say(t("Saved."));
        if (place) {
          say(t("Type the address first."));
          return el.querySelector(`[name="${place.setting}"]`).focus();
        }
        say(t("Paste the key first."));
        input.focus();
        return;
      }
      try {
        // The address first: a key belongs to the server it is typed for.
        let next = null;
        if (moved) ({ data: next } = await post("coach-runner/settings", { [place.setting]: address }));
        if (input.value.trim()) ({ data: next } = await post("coach-runner/key", { value: input.value, provider }));
        input.value = "";
        if (place) refreshed.delete(provider); // its list of models is fetched again
        redraw(next);
        el.querySelector("[data-runner-status]").textContent = t("Saved.");
      } catch (error) {
        say(t(error.message));
      }
    });
  }
  for (const button of el.querySelectorAll("[data-key-clear]")) {
    button.addEventListener("click", async () => {
      try {
        const { data: next } = await post("coach-runner/key/clear", { provider: button.dataset.keyClear });
        redraw(next);
        el.querySelector("[data-runner-status]").textContent = t("Key removed.");
      } catch (error) {
        say(t(error.message));
      }
    });
  }
}

// Limits: the switches save at once; the amount of the monthly limit, the servers' addresses and the
// contact window save with the Save button.
function bindLimits(el, data, say, redraw) {
  const save = async (changes, focus) => {
    say(t("Saving…"));
    try {
      const { data: next } = await post("coach-runner/settings", changes);
      const limit = () => el.querySelector("[data-api-limit]");
      const open = limit()?.open; // the fold he works in stays open
      redraw(next);
      if (limit()) limit().open = Boolean(open);
      el.querySelector("[data-runner-status]").textContent = t("Saved.");
      if (focus) el.querySelector(focus)?.focus();
    } catch (error) {
      say(t(error.message));
    }
  };
  el.querySelector('input[name="enabled"]')?.addEventListener("change", (event) => save({ enabled: event.target.checked }, 'input[name="enabled"]'));
  // The monthly limit: its switch saves at once, the amount with the Save button beside it.
  el.querySelector('input[name="monthly_cap_on"]')?.addEventListener("change", (event) => save({ monthly_cap_on: event.target.checked }, 'input[name="monthly_cap_on"]'));
  el.querySelector("[data-cap-save]")?.addEventListener("click", () =>
    save({ monthly_cap_usd: Number(el.querySelector('input[name="monthly_cap_usd"]').value) }, "[data-cap-save]"));
  el.querySelector("[data-limits-save]")?.addEventListener("click", () => {
    const cap = el.querySelector('input[name="monthly_cap_usd"]');
    save({
      ...(cap.disabled ? {} : { monthly_cap_usd: Number(cap.value) }),
      ...typedAddresses(el),
      contact: {
        on: el.querySelector('[name="contact_on"]').checked,
        start: el.querySelector('[name="contact_start"]').value,
        end: el.querySelector('[name="contact_end"]').value,
      },
    }, "[data-limits-save]");
  });
}

// A task's model choice (#421): provider, model and thinking level save at once when the
// athlete changes them; a suggestion only shown is saved with "Use this model". "All
// tasks at once" and a group's buttons show what would change first, then apply.
function bindTasks(el, data, say) {
  const pick = (slot, part) => slot.querySelector(`[data-pick="${part}"]`);
  const specOf = (slot) => {
    const field = pick(slot, "reasoning-field");
    return {
      provider: pick(slot, "provider").value,
      model: pick(slot, "model").value.trim(),
      reasoning: field && !field.hidden ? pick(slot, "reasoning").value : "",
    };
  };
  const saveTasks = async (tasks, group_models = {}) => {
    say(t("Saving…"));
    const { data: next } = await post("coach-runner/settings", Object.keys(group_models).length ? { tasks, group_models } : { tasks });
    return next;
  };
  // A task gets a model of its own (or follows its group again): the group keeps its choice.
  const groupKept = (task) => {
    const role = roleOf(data, task);
    const choice = role && roleChoice(data, role);
    return choice ? { [role.key]: choice } : {};
  };
  // The closed rows say it again after a save that does not draw the page.
  const lines = () => {
    const roles = modelRoles(data);
    for (const card of el.querySelectorAll("[data-task-card]")) {
      const line = card.querySelector("[data-task-line]");
      if (line) line.textContent = modelLine(data, card.dataset.taskCard);
    }
    for (const card of el.querySelectorAll("[data-group-card]")) {
      const mine = roles.filter((role) => role.group === card.dataset.groupCard);
      const line = card.querySelector("[data-group-line]");
      if (line) line.textContent = groupLine(data, mine);
      const same = card.querySelector("[data-group-same]");
      if (same) same.hidden = !mine.some((role) => ownTasks(data, role).length);
    }
  };
  // A picker shows what was saved for it, in place. One you are working in is left alone.
  const show = (key, spec) => {
    const slot = el.querySelector(`[data-model-slot="${key}"]`);
    if (!slot) return;
    const now = specOf(slot);
    const same = now.provider === spec.provider && now.model === spec.model;
    if (!same && slot.contains(document.activeElement)) return;
    if (!same) {
      pick(slot, "provider").value = spec.provider;
      slot.dispatchEvent(new CustomEvent("model-set", { detail: spec.model }));
    }
    if (!pick(slot, "reasoning").contains(document.activeElement)) {
      pick(slot, "reasoning").value = spec.reasoning || "";
      slot.dispatchEvent(new CustomEvent("model-set", { detail: spec.model }));
    }
    delete slot.dataset.unsaved;
    pick(slot, "confirm").hidden = true;
  };
  // Saves a plan ({tasks, group_models}) and updates only what it changed: another field you
  // meanwhile type in keeps its text. `reset`: every task in it follows its group again.
  const savePlan = async (plan, text, { reset = false } = {}) => {
    try {
      const next = await saveTasks(plan.tasks, plan.group_models);
      Object.assign(data, { tasks: next.tasks, group_models: next.group_models, unchosen: next.unchosen });
      if (!el.isConnected) return false;
      for (const [task, spec] of Object.entries(plan.tasks)) {
        show(task, spec);
        const own = reset && el.querySelector(`[data-own-slot="${task}"]`);
        if (!own) continue;
        own.querySelector("[data-own-model]").checked = false;
        own.querySelector("[data-own-box]").hidden = true;
        own.querySelector("[data-own-follow]").hidden = false;
      }
      for (const [key, spec] of Object.entries(plan.group_models)) show(key, spec);
      lines();
      if (!(next.unchosen || []).length) el.querySelector("[data-unchosen]")?.remove();
      el.dispatchEvent(new CustomEvent("runner-data", { bubbles: true, detail: { data, part: "tasks" } }));
      say(text);
      return true;
    } catch (error) {
      say(t(error.message));
      return false;
    }
  };
  const saveFallback = async (spec) => {
    say(t("Saving…"));
    try {
      const { data: next } = await post("coach-runner/settings", { fallback: spec });
      data.fallback = next.fallback;
      if (!el.isConnected) return;
      const card = el.querySelector("[data-fallback-card]");
      const slot = card.querySelector("[data-role]");
      const on = Boolean(next.fallback?.model);
      card.querySelector("[data-fallback-line]").textContent = fallbackLine(data);
      card.querySelector("[data-fallback-off]").hidden = !on;
      // Off: what stands in the fields is a choice again that nothing runs on.
      if (on) delete slot.dataset.unsaved;
      else slot.dataset.unsaved = "";
      pick(slot, "confirm").hidden = on;
      el.dispatchEvent(new CustomEvent("runner-data", { bubbles: true, detail: { data, part: "tasks" } }));
      say(on ? t("Saved.") : t("There is no fallback model now."));
    } catch (error) {
      say(t(error.message));
    }
  };
  el.querySelector("[data-fallback-off]")?.addEventListener("click", async () => {
    await saveFallback({});
    el.querySelector("[data-fallback-card] > summary")?.focus();
  });
  for (const slot of el.querySelectorAll("[data-own-slot]")) {
    const task = slot.dataset.ownSlot;
    slot.querySelector("[data-own-model]").addEventListener("change", (event) => {
      const own = event.target.checked;
      const role = roleOf(data, task);
      const choice = roleChoice(data, role);
      slot.querySelector("[data-own-box]").hidden = !own;
      slot.querySelector("[data-own-follow]").hidden = own;
      if (own || !choice || follows(data, task, choice)) return;
      savePlan({ tasks: { [task]: taskSpec(data, task, choice) }, group_models: groupKept(task) }, t("Saved."));
    });
  }
  for (const slot of el.querySelectorAll("[data-handler-slot]")) {
    const task = slot.dataset.handlerSlot;
    const select = slot.querySelector("[data-handler-pick]");
    const change = async (value, before) => {
      try {
        const next = await saveTasks({ [task]: { handler: value } });
        data.tasks = next.tasks;
        data.handler = next.handler;
        data.unchosen = next.unchosen;
        lines();
        el.dispatchEvent(new CustomEvent("runner-data", { bubbles: true, detail: { data, part: "tasks" } }));
        say(t("Saved."));
        if (before !== value) {
          const undo = Object.assign(document.createElement("button"), { type: "button", className: "btn small", textContent: t("Undo") });
          undo.addEventListener("click", async () => {
            select.value = before;
            held = before;
            await change(before, before);
          });
          el.querySelector("[data-runner-status]")?.append(" ", undo);
        }
      } catch (error) {
        select.value = before;
        held = before;
        say(t(error.message));
      }
    };
    let held = select.value;
    select.addEventListener("change", () => {
      const before = held;
      held = select.value;
      change(select.value, before);
    });
  }
  for (const slot of el.querySelectorAll("[data-timing-slot]")) {
    const select = slot.querySelector("[data-timing-pick]");
    const field = slot.querySelector("[data-timing-time-field]");
    const input = slot.querySelector("[data-timing-time]");
    const change = async (changes, before) => {
      try {
        const next = await saveTasks({ insight: changes });
        data.tasks = next.tasks;
        el.dispatchEvent(new CustomEvent("runner-data", { bubbles: true, detail: { data, part: "tasks" } }));
        say(t("Saved."));
        const now = timingOf(data);
        select.value = now;
        field.hidden = now !== "fixed";
        input.value = timingTime(data);
        if (before.timing !== now || before.time !== timingTime(data)) {
          const undo = Object.assign(document.createElement("button"), { type: "button", className: "btn small", textContent: t("Undo") });
          undo.addEventListener("click", () => change({ timing: before.timing, time: before.time }, before));
          el.querySelector("[data-runner-status]")?.append(" ", undo);
        }
      } catch (error) {
        select.value = before.timing;
        field.hidden = before.timing !== "fixed";
        say(t(error.message));
      }
    };
    const current = () => ({ timing: timingOf(data), time: timingTime(data) });
    select.addEventListener("change", () => {
      const before = current();
      field.hidden = select.value !== "fixed";
      change(select.value === "fixed" ? { timing: "fixed", time: input.value || before.time } : { timing: select.value }, before);
    });
    slot.querySelector("[data-timing-save]").addEventListener("click", () => {
      if (!input.value) {
        say(t("Give the time as hours and minutes, e.g. 21:45."));
        input.focus();
        return;
      }
      change({ timing: "fixed", time: input.value }, current());
    });
  }
  for (const slot of el.querySelectorAll("[data-model-slot]")) {
    const task = slot.dataset.task;
    const role = modelRoles(data).find((one) => one.key === slot.dataset.role);
    const save = async (focus) => {
      if (slot.dataset.role === "all") return; // its buttons show first what changes
      const spec = specOf(slot);
      if (!spec.provider) {
        say(t("Choose a provider first."));
        pick(slot, "provider").focus();
        return;
      }
      if (!spec.model) {
        say(t("Give the model's name as the provider writes it."));
        pick(slot, "model").focus();
        return;
      }
      if (slot.dataset.role === "fallback") {
        await saveFallback(spec);
        return;
      }
      if (role) {
        await savePlan(rolePlan(data, role, spec), t("Saved."));
        return;
      }
      try {
        const next = await saveTasks({ [task]: spec }, groupKept(task));
        data.tasks = next.tasks;
        data.group_models = next.group_models;
        data.unchosen = next.unchosen;
        delete slot.dataset.unsaved;
        pick(slot, "confirm").hidden = true;
        lines();
        if (!(next.unchosen || []).length) el.querySelector("[data-unchosen]")?.remove();
        // The page's closed rows say it in one line.
        el.dispatchEvent(new CustomEvent("runner-data", { bubbles: true, detail: { data, part: "tasks" } }));
        say(t("Saved."));
      } catch (error) {
        say(t(error.message));
      }
      focus?.focus();
    };
    // The model picker (bound first) has filled the new provider's suggestion, or emptied the
    // model when the provider has no list. That is a suggestion, not a choice: nothing is
    // saved until "Use this model" or a model picked from the list.
    pick(slot, "provider").addEventListener("change", () => {
      slot.dataset.unsaved = "";
      pick(slot, "confirm").hidden = false;
      if (!pick(slot, "model").value.trim()) say(t("Choose a model"));
    });
    pick(slot, "reasoning").addEventListener("change", () => {
      // A level for a saved model saves; for a suggestion it waits for the confirmation.
      if (!("unsaved" in slot.dataset) && pick(slot, "model").value.trim()) save();
    });
    slot.addEventListener("change", (event) => {
      if (event.target.matches?.('select[data-pick="model"]') && event.target.value) save();
    });
    slot.addEventListener("focusout", (event) => {
      // A typed name (a provider without a list) saves when the field is left.
      if (event.target.matches?.('input[data-pick="model"]') && event.target.value.trim()) save();
    });
    pick(slot, "use").addEventListener("click", (event) => save(event.currentTarget));
  }
  for (const card of el.querySelectorAll("[data-group-card]")) {
    const all = card.dataset.groupCard === "all";
    const roles = modelRoles(data).filter((role) => all || role.group === card.dataset.groupCard);
    const slot = card.querySelector("[data-role]");
    card.querySelector("[data-group-advice]").addEventListener("click", (event) => {
      const provider = pick(slot, "provider").value;
      if (!provider) {
        say(t("Choose a provider first."));
        return;
      }
      const { plan, missing } = advicePlan(data, roles, provider);
      preview(card, plan, event.currentTarget, missing);
    });
    card.querySelector("[data-group-same]")?.addEventListener("click", (event) => {
      const plan = { tasks: {}, group_models: {} };
      for (const role of roles) {
        const choice = roleChoice(data, role);
        if (choice) merge(plan, rolePlan(data, role, choice, { all: true }));
      }
      preview(card, plan, event.currentTarget);
    });
    card.querySelector("[data-all-one]")?.addEventListener("click", (event) => {
      const spec = specOf(slot);
      if (!spec.provider || !spec.model) {
        say(t("Choose a model first."));
        return;
      }
      const plan = { tasks: {}, group_models: {} };
      for (const role of roles) merge(plan, rolePlan(data, role, spec, { all: true }));
      preview(card, plan, event.currentTarget);
    });
  }

  function merge(plan, part) {
    Object.assign(plan.tasks, part.tasks);
    Object.assign(plan.group_models, part.group_models);
  }

  // What would change, per task, before anything is saved; Apply saves them all at once.
  function preview(card, plan, from, missing = []) {
    const box = card.querySelector("[data-preview]");
    const changes = Object.entries(plan.tasks).filter(([task, spec]) => {
      const now = (data.tasks || {})[task] || {};
      return !chosen(now) || !sameRun(data, task, now, spec);
    });
    const say1 = (task, spec) => {
      const at = levelOf(data, task, spec);
      return [modelName(data, spec), at ? t(LEVEL_NAMES[at] || at) : ""].filter(Boolean).join(" · ");
    };
    const rows = changes.map(([task, spec]) => {
      const now = (data.tasks || {})[task] || {};
      return `<li>${esc(taskName(task))}: ${esc(now.model ? say1(task, now) : t("no model"))} → ${esc(say1(task, spec))}</li>`;
    });
    const skipped = missing.length
      ? `<p class="sub">${esc(t("No model of the recommended kind in this provider's list for: {tasks}. These stay as they are.", { tasks: missing.flatMap((role) => role.tasks).map(taskName).join(", ") }))}</p>`
      : "";
    box.innerHTML = changes.length
      ? `<p>${esc(changes.length === 1 ? t("This changes 1 task:") : t("This changes {n} tasks:", { n: number(changes.length) }))}</p><ul>${rows.join("")}</ul>${skipped}
        <div class="settings-save"><button class="btn primary" type="button" data-preview-apply>${esc(t("Apply"))}</button><button class="btn" type="button" data-preview-cancel>${esc(t("Cancel"))}</button></div>`
      : `${missing.length && !Object.keys(plan.tasks).length ? "" : `<p class="sub">${esc(t("Nothing changes: every task already runs on this."))}</p>`}${skipped}<div class="settings-save"><button class="btn" type="button" data-preview-cancel>${esc(t("Close"))}</button></div>`;
    box.hidden = false;
    box.querySelector("[data-preview-cancel]").addEventListener("click", () => {
      box.hidden = true;
      box.innerHTML = "";
      from.focus();
    });
    box.querySelector("[data-preview-apply]")?.addEventListener("click", async () => {
      const saved = changes.length === 1 ? t("Saved.") : t("Saved for {n} tasks.", { n: number(changes.length) });
      if (!(await savePlan(plan, saved, { reset: true }))) return;
      box.hidden = true;
      box.innerHTML = "";
      (from.hidden ? card.querySelector("summary") : from).focus();
    });
    box.querySelector("button")?.focus();
  }
}

// Sign in instead of a key (#399). OpenAI: the card shows a link and a short code, and asks
// the server every few seconds until the account is linked or the code runs out (a plain
// line and Try again). Another provider sends the browser to its sign-in page and back to
// /auth/callback (?signin= says how it went). Unlink asks once (it touches access).
const timers = new Set();
const reason = (error) => t(SIGNIN_OUTCOME[error.code] || error.message);

function stopPolling() {
  for (const id of timers) clearTimeout(id);
  timers.clear();
}

function bindSignin(el, data, say, redraw) {
  stopPolling();
  const outcome = new URLSearchParams(location.hash.split("?")[1] || "").get("signin");
  if (outcome) {
    say(t(SIGNIN_OUTCOME[outcome] || N("The sign-in did not finish. Try again.")));
    history.replaceState(null, "", location.pathname + location.search + "#/coach/settings");
  }
  const box = (provider) => el.querySelector(`[data-signin-device="${provider}"]`);
  const note = (provider) => el.querySelector(`[data-signin-note="${provider}"]`);
  const finishLink = (next, provider) => {
    refreshed.delete(provider); // a new account has its own list of models
    whenIdle(el, () => {
      redraw(next);
      const status = el.querySelector("[data-runner-status]");
      status.textContent = t(SIGNIN_OUTCOME.ok);
      status.focus();
    });
  };
  const stopWith = (provider, message) => {
    const line = note(provider);
    if (line) line.textContent = message;
    const retry = el.querySelector(`[data-signin-retry="${provider}"]`);
    if (retry) {
      retry.hidden = false;
      retry.querySelector("button").focus();
    }
  };
  const poll = (provider, interval, until) => {
    const id = setTimeout(async () => {
      timers.delete(id);
      if (!el.isConnected || !box(provider) || box(provider).hidden) return;
      if (Date.now() > until) {
        stopWith(provider, t("The code has expired. Try again for a new one."));
        return;
      }
      try {
        const { data } = await post("coach-runner/signin/poll", { provider });
        if (!el.isConnected) return;
        if (data.state === "linked") {
          finishLink(data.overview, provider);
        } else if (data.state === "expired") {
          stopWith(provider, t("The code has expired. Try again for a new one."));
        } else {
          poll(provider, interval, until);
        }
      } catch (error) {
        if (!el.isConnected) return;
        stopWith(provider, reason(error));
      }
    }, interval * 1000);
    timers.add(id);
  };
  const show = (provider, pending, focus = true) => {
    const area = box(provider);
    area.innerHTML = deviceHtml(provider, pending);
    area.hidden = false;
    if (focus) area.querySelector("a").focus();
    area.querySelector(`[data-signin-copy="${provider}"]`).addEventListener("click", async () => {
      let done = false;
      try {
        await navigator.clipboard.writeText(pending.code);
        done = true;
      } catch {
        // no clipboard here: the code is on the screen to read
      }
      note(provider).textContent = done ? t("Code copied. Type it on the sign-in page.") : t("Type the code on the sign-in page.");
    });
    area.querySelector(`[data-signin-again="${provider}"]`).addEventListener("click", () => begin(provider).catch((error) => say(reason(error))));
    poll(provider, pending.interval || 5, Date.now() + (pending.expires_in || 900) * 1000);
  };
  const begin = async (provider) => {
    const { data } = await post("coach-runner/signin/start", { provider });
    if (data.mode === "device") {
      show(provider, data);
      return;
    }
    const url = signInUrl(data.url, window.location.origin);
    if (!url) throw new Error("The sign-in address must start with https://");
    window.location.assign(url);
  };
  for (const button of el.querySelectorAll("[data-signin-start]")) {
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await begin(button.dataset.signinStart);
      } catch (error) {
        say(reason(error));
      } finally {
        button.disabled = false;
      }
    });
  }
  // A sign-in that was waiting when the page loaded carries on.
  for (const area of el.querySelectorAll("[data-signin-device]:not([hidden])")) {
    const provider = area.dataset.signinDevice;
    const pending = ((data.signin || {})[provider] || {}).pending;
    if (pending) show(provider, pending, false);
  }
  for (const button of el.querySelectorAll("[data-signin-unlink]")) {
    button.addEventListener("click", async () => {
      if (!window.confirm(t("Unlink this account? Your AI coach then uses the API key, if one is saved."))) return;
      button.disabled = true;
      try {
        const { data: next } = await post("coach-runner/signin/unlink", { provider: button.dataset.signinUnlink });
        redraw(next);
        const done = next.unlinked && next.unlinked.revoked
          ? t("Unlinked. The provider no longer gives VibeSynergy access.")
          : t("Unlinked here. To end the access at the provider too, disconnect VibeSynergy in your account settings there.");
        el.querySelector("[data-runner-status]").textContent = done;
      } catch (error) {
        say(t(error.message));
        button.disabled = false;
      }
    });
  }
}

// Runs `fn` now, or, while a control `fn` draws again (`fields` inside `scope`) has the
// focus, once the focus has left it: a list or sign-in that arrives never redraws a control
// in use.
function whenIdle(scope, fn, fields = "select, input, textarea") {
  const busy = () => {
    const active = document.activeElement;
    return active && scope.contains(active) && active.matches(fields);
  };
  if (!busy()) {
    fn();
    return;
  }
  const field = document.activeElement;
  field.addEventListener("focusout", () => setTimeout(() => scope.isConnected && whenIdle(scope, fn, fields)), { once: true });
}

// The model picker (#295, #291): a provider's list for the model field, the reasoning levels
// of the chosen model, and the refresh of a list. Lists older than a few hours are fetched
// again in the background once per page load; the field is never redrawn while typed in.
const refreshed = new Set();

function bindModelPicker(el, data, say) {
  const pick = (slot, part) => slot.querySelector(`[data-pick="${part}"]`);
  // `value`: the model to show (else what the control holds); `pickModel`: a new provider,
  // so its suggestion (or first model) unless the value is on its list; `rebuild`: the
  // control is drawn again from the current list (a dropdown, or the text field without one).
  const update = (slot, { pickModel = false, rebuild = false, value = null } = {}) => {
    const provider = pick(slot, "provider")?.value || "";
    const control = pick(slot, "model");
    if (!control) return;
    const task = slot.dataset.task || "";
    const models = ((data.catalog || {})[provider] || {}).models || [];
    let model = value ?? control.value.trim();
    if (pickModel && !models.some((m) => m.id === model)) {
      // The new provider's suggestion for this task, else "Choose a model"; without a list
      // the field is emptied, so the old provider's model is never saved under the new one.
      model = suggestedModel(data, provider, task);
    }
    if (pickModel || rebuild || value !== null) {
      const focused = document.activeElement === control;
      pick(slot, "model-box").innerHTML = modelControlHtml(data, { id: control.id, provider, model, task });
      if (focused) pick(slot, "model").focus();
      model = pick(slot, "model").value.trim();
    }
    const note = pick(slot, "note");
    if (note) note.textContent = modelNoteText(data, provider, model);
    const field = pick(slot, "reasoning-field");
    const select = pick(slot, "reasoning");
    if (!field || !select) return;
    const options = reasoningOptionsHtml(data, slot.dataset.role ? "" : slot.dataset.fallback || "high", provider, model, select.value);
    select.innerHTML = options.html;
    field.hidden = options.none;
    const advice = pick(slot, "advice");
    if (advice) advice.textContent = adviceText(data, task, provider, model, field.hidden ? "" : select.value, Boolean(slot.dataset.role));
  };
  const slots = () => [...el.querySelectorAll("[data-model-slot]")];
  for (const slot of slots()) {
    pick(slot, "provider").addEventListener("change", () => update(slot, { pickModel: true }));
    pick(slot, "reasoning").addEventListener("change", () => update(slot));
    // The model control is drawn again when its list changes, so it is listened to here.
    slot.addEventListener("change", (event) => {
      if (event.target.matches?.('select[data-pick="model"]')) update(slot);
    });
    slot.addEventListener("input", (event) => {
      if (event.target.matches?.('input[data-pick="model"]')) update(slot);
    });
    slot.addEventListener("model-set", (event) => update(slot, { value: event.detail }));
    slot.addEventListener("click", async (event) => {
      const button = event.target.closest?.('[data-pick="refresh"]');
      if (!button) return;
      await refresh(button, pick(slot, "provider").value);
    });
  }
  const apply = (provider, list) => {
    data.catalog = { ...(data.catalog || {}), [provider]: list };
    const state = el.querySelector(`[data-models-state="${provider}"]`);
    if (state) state.textContent = listStateText(list);
    for (const slot of slots()) {
      // A control in use is never drawn again under the athlete: it waits until left.
      if (pick(slot, "provider").value === provider) whenIdle(slot, () => update(slot, { rebuild: true }), '[data-pick="model"], [data-pick="reasoning"]');
    }
  };
  const fetchList = async (provider, force) => {
    const { data: list } = await post("coach-runner/models", { provider, force });
    if (el.isConnected) apply(provider, list);
    return list;
  };
  async function refresh(button, provider) {
    button.disabled = true;
    try {
      const list = await fetchList(provider, true);
      say(list.error ? t("Last refresh failed: {error}.", { error: t(list.error) }) : t("Model list refreshed."));
    } catch (error) {
      say(t(error.message));
    } finally {
      if (button.isConnected) button.disabled = false;
    }
  }
  for (const button of el.querySelectorAll("[data-models-refresh]")) {
    button.addEventListener("click", () => refresh(button, button.dataset.modelsRefresh));
  }
  for (const p of data.providers || []) {
    const list = (data.catalog || {})[p];
    if (!usable(p, data) || !list?.stale || refreshed.has(p)) continue;
    refreshed.add(p);
    fetchList(p, false).catch(() => {});
  }
}
