// Coach → Settings → Coach via API: run the AI coach inside VibeSynergy on your own API
// credits. Off by default. The API key is write-only: the page sends it once and only ever
// sees api_key_set. The switch, the monthly limit and the schedule save as you change them;
// "Test now" makes one real report right away (it costs like any run).
// Model levels (#382 step 3c): three levels (light, medium, heavy), each a provider, a
// model and a reasoning level; every task points to one, or keeps its own model. A level's
// choices save at once, its typed model name with its own Save button.
import { ApiError, get, post } from "./api.js";
import { esc, number, userDateTime } from "./format.js";
import { N, t } from "./i18n.js";
import { modelNote, reasoningSpec, resolveLevel } from "./model_picker.js";
import { bindAutosave } from "./settings_autosave.js";
import { signInUrl } from "./sign_in_url.js";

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
// The providers' names, as in the owner's AI list (07-12-2026); the order comes from the server.
const PROVIDER_NAMES = { anthropic: "Anthropic (Claude)", openai: "OpenAI", google: "Google (Gemini)", xai: "xAI (Grok)", openrouter: "OpenRouter", local: N("Local server") };
const TASK_NAMES = { morning: N("Morning advice"), evening: N("Evening review"), weekly: N("Week review"), monthly: N("Month report"), block: N("Block review"), race: N("Race brief"), test: N("Test evaluation"), thresholds: N("Threshold check"), kb: N("Knowledge base care"), injury: N("Injury check"), checkin: N("Check-in reaction"), insight: N("Line under a public activity"), replan: N("Plan revision"), chat: N("Chat with the AI coach"), catch_up: N("Catch up a missed report"), reply: N("Answer to your reply") };
// When an event task starts, in one line.
const EVENT_TEXT = {
  test: N("Starts when a planned test (run test, FTP, CSS) is done and synced. New thresholds come as a proposal you approve."),
  injury: N("Starts at once when you log pain or an injury for today, and makes a new version of today's advice. Counts toward the updates per day."),
  checkin: N("Starts a few minutes after you save your check-in after the morning advice, and makes a new version of today's advice. A check-in saved before it is read by the morning advice. Counts toward the updates per day."),
  chat: N("Answers when you send a message in the chat, which opens from the button at the top of every page. Each answer counts toward the monthly limit."),
  replan: N("Starts a few minutes after a race, an event, a plan setting, a new injury or a missed week changes what your season plan rests on, or after you comment on a plan revision. It revises your plan from the first week that changes and applies it at once; you can undo it or comment on it. It starts working once your season plan has its first revision."),
};
// Tasks that run as code, without a model: a switch and what they do.
const CODE_TASK_TEXT = {
  catch_up: N("If a report did not run at all today (the server was off, say), it is made once, late. A report that failed is not tried again; you already got a message about it."),
};
// What a task reads before it starts. The base (athlete, communication rule,
// injuries, coach memory) goes with every task and is said once above the cards.
const BASE_CONTEXT = ["athlete", "communication_rule", "safety", "coach_memory", "race_calendar"];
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
  plan_match: N("what was planned that day"),
  month: N("last month"),
  races: N("races"),
  block: N("the block that ends"),
  threshold_signals: N("measured values that differ from your thresholds"),
  kb_due: N("the articles longest without a check"),
  recent_words: N("your own words of the last days"),
  revision: N("the plan revision"),
  revision_comments: N("your comments on plan revisions"),
  kb_comments: N("your comments on knowledge-base changes"),
};
// The model levels (#382 step 3c) and the one-line hint of each.
const MODEL_LEVELS = { light: N("Light"), medium: N("Medium"), heavy: N("Heavy") };
const LEVEL_HINTS = {
  light: N("Short routine work: summaries, check-in reactions, the line under an activity. A small, cheap model is enough."),
  medium: N("The daily advice, the reviews and the chat. Your AI coach in the chat starts here."),
  heavy: N("Building or revising a plan and hard weighing. Your AI coach in the chat goes up to it when a question needs it."),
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

function providerHtml(p, data) {
  const set = (data.keys || {})[p];
  const linked = ((data.signin || {})[p] || {}).linked;
  const id = `coach-runner-key-${p}`;
  const url = p === "local"
    ? `<label for="coach-runner-local-url">${esc(t("Address of the local server"))}</label>
       <input class="btn" id="coach-runner-local-url" name="local_url" type="url" placeholder="http://localhost:11434/v1" value="${esc(data.local_url || "")}">`
    : "";
  // Folded once set up; the first time, Anthropic is open so the first key is one step away.
  const open = !data.api_key_set && p === "anthropic";
  const state = p === "local" && data.local_url ? data.local_url : linked ? t("Signed in") : set ? t("Key saved") : t("Not set");
  return `<details class="settings-field coach-task" name="coach-providers" data-autosave-skip${open ? " open" : ""}>
    <summary><strong>${esc(t(PROVIDER_NAMES[p] || p))}</strong> <span class="sub">${esc(state)}</span></summary>
    ${url}
    ${signinHtml(p, data)}
    <label for="${id}">${esc(p === "local" ? t("API key (if the server asks for one)") : t("API key"))}</label>
    <input class="btn" id="${id}" type="password" autocomplete="off" spellcheck="false" placeholder="${esc(set ? t("Saved. Type a new one to replace it.") : t("Not set"))}">
    <div class="settings-save"><button class="btn" type="button" data-key-save="${esc(p)}">${esc(t("Save key"))}</button>${set ? `<button class="btn" type="button" data-key-clear="${esc(p)}">${esc(t("Remove key"))}</button>` : ""}</div>
    <p class="sub" data-models-state="${esc(p)}">${esc(listStateText((data.catalog || {})[p]))}</p>
    <div class="settings-save"><button class="btn" type="button" data-models-refresh="${esc(p)}"${usable(p, data) ? "" : " disabled"}>${esc(t("Refresh model list"))}</button></div>
  </details>`;
}

// Whether a provider can be asked for its list: a key, or the local server's address.
function usable(p, data) {
  return p === "local" ? Boolean(data.local_url) : Boolean((data.keys || {})[p] || ((data.signin || {})[p] || {}).linked);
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

function datalistsHtml(data) {
  return (data.providers || []).map((p) => {
    const models = ((data.catalog || {})[p] || {}).models || [];
    return `<datalist id="coach-runner-models-${esc(p)}">${models.map((m) => `<option value="${esc(m.id)}"${m.name ? ` label="${esc(m.name)}"` : ""}></option>`).join("")}</datalist>`;
  }).join("");
}

function modelNoteText(data, provider, model) {
  const note = modelNote(data.catalog, provider, model);
  if (note.kind === "missing") return t("Not in the provider's list (any more). Pick another or refresh the list.");
  return note.name;
}

// The reasoning choice of a task or a model level: "Default (level)" and the levels the model
// takes. `fallback`: the default reasoning level.
function reasoningOptionsHtml(data, fallback, provider, model, chosen) {
  const spec = reasoningSpec(data.catalog, data.reasoning_hints, provider, model);
  const levels = data.reasoning_levels || Object.keys(LEVEL_NAMES);
  const sent = resolveLevel(spec, fallback, levels);
  // A stored level this model does not take shows as the nearest one it does (what runs).
  const shown = chosen ? resolveLevel(spec, chosen, levels) : "";
  const options = [`<option value="">${esc(t("Default ({level})", { level: t(LEVEL_NAMES[sent] || sent || "") }))}</option>`]
    .concat((spec.values || []).map((v) => `<option value="${esc(v)}"${shown === v ? " selected" : ""}>${esc(t(LEVEL_NAMES[v] || v))}</option>`));
  return { html: options.join(""), none: spec.kind === "none" || !(spec.values || []).length };
}

// The fields of a model choice (a level's, or a task's own): provider, model and reasoning.
// `slot` names the group for the picker; `names` the inputs' names for the card's autosave.
function pickerHtml(data, { slot, id, spec, fallback, names = null }) {
  const named = (part) => (names ? ` name="${esc(names[part])}"` : "");
  const reasoning = reasoningOptionsHtml(data, fallback, spec.provider, spec.model, spec.reasoning || "");
  return `<div class="model-pick" data-model-slot="${esc(slot)}" data-fallback="${esc(fallback)}">
    <label for="${id}-provider">${esc(t("Provider"))}</label>
    <select class="btn" id="${id}-provider" data-pick="provider"${named("provider")}>${spec.provider ? "" : `<option value="" selected>${esc(t("Choose a provider"))}</option>`}${(data.providers || []).map((p) => `<option value="${esc(p)}"${spec.provider === p ? " selected" : ""}>${esc(t(PROVIDER_NAMES[p] || p))}</option>`).join("")}</select>
    <label for="${id}-model">${esc(t("Model"))}</label>
    <input class="btn" id="${id}-model" data-pick="model"${named("model")}${spec.provider ? ` list="coach-runner-models-${esc(spec.provider)}"` : ""} value="${esc(spec.model || "")}" spellcheck="false" autocomplete="off" aria-describedby="${id}-model-note">
    <p class="sub" id="${id}-model-note" data-pick="note">${esc(modelNoteText(data, spec.provider, spec.model))}</p>
    <div data-pick="reasoning-field"${reasoning.none ? " hidden" : ""}>
      <label for="${id}-reasoning">${esc(t("Thinking level"))}</label>
      <select class="btn" id="${id}-reasoning" data-pick="reasoning"${named("reasoning")} aria-describedby="${id}-reasoning-hint">${reasoning.html}</select>
      <p class="sub" id="${id}-reasoning-hint">${esc(t("A higher thinking level can help a task with many constraints; it costs more and takes longer. Only the levels this model takes are listed."))}</p>
    </div>
  </div>`;
}

// The three model levels: each a model choice with one hint and a Save for the typed name.
function levelsHtml(data) {
  return (data.level_names || Object.keys(MODEL_LEVELS)).map((level) => {
    const spec = (data.levels || {})[level] || {};
    const id = `coach-level-${level}`;
    const fallback = (data.level_reasoning_defaults || {})[level] || "medium";
    return `<details class="settings-field coach-task" name="coach-levels" data-autosave-skip data-level="${esc(level)}">
      <summary><strong>${esc(t(MODEL_LEVELS[level] || level))}</strong> <span class="sub" data-level-line>${esc(levelLine(data, level))}</span></summary>
      <p class="sub">${esc(t(LEVEL_HINTS[level] || ""))}</p>
      ${pickerHtml(data, { slot: `level:${level}`, id, spec, fallback })}
      <div class="settings-save"><button class="btn" type="button" data-level-save="${esc(level)}">${esc(t("Save"))}</button></div>
      <div class="settings-save" data-level-suggest="${esc(level)}" hidden><button class="btn" type="button" data-level-use="${esc(level)}"></button></div>
    </details>`;
  }).join("");
}

// A level's line: its model and thinking level, or that a model is still to be chosen.
function levelLine(data, level) {
  const spec = (data.levels || {})[level] || {};
  if (!spec.model) return t("Choose a model");
  const reasoning = spec.reasoning || (data.level_reasoning_defaults || {})[level] || "";
  return [spec.model, reasoning ? t(LEVEL_NAMES[reasoning] || reasoning) : ""].filter(Boolean).join(" · ");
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
    return `<details class="settings-field coach-task" name="coach-tasks">
    <summary><strong>${name}</strong> <span class="sub">${esc(on ? t("On") : t("Off"))}</span></summary>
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
  const tier = spec.level || (data.task_level_defaults || {})[task] || "medium";
  const own = tier === "own";
  const level = own && spec.reasoning ? t(LEVEL_NAMES[spec.reasoning] || spec.reasoning) : "";
  const runsOn = own ? spec.model : t("{level} level", { level: t(MODEL_LEVELS[tier] || tier) });
  const line = [on ? t("On") : t("Off"), sched ? sched.time : t("after an event"), runsOn, level].filter(Boolean).join(" · ");
  const levels = [...Object.keys(MODEL_LEVELS), "own"];
  return `<details class="settings-field coach-task" name="coach-tasks">
    <summary><strong>${name}</strong> <span class="sub">${esc(line)}</span></summary>
    <label class="check"><input type="checkbox" role="switch" name="${switchName}"${on ? " checked" : ""}> ${esc(t("On"))}</label>
    <label for="${id}-level">${esc(t("Model level"))}</label>
    <select class="btn" id="${id}-level" name="task-level-${esc(task)}" aria-describedby="${id}-level-hint">${levels.map((l) => `<option value="${l}"${tier === l ? " selected" : ""}>${esc(l === "own" ? t("Own model for this task") : t(MODEL_LEVELS[l]))}</option>`).join("")}</select>
    <p class="sub" id="${id}-level-hint">${esc(task === "chat" ? t("Where the chat starts; your AI coach goes up to heavy when a question needs it.") : t("The level's model and reasoning, set above."))}</p>
    <div data-own-fields="${esc(task)}"${own ? "" : " hidden"}>
      ${pickerHtml(data, {
        slot: `task:${task}`,
        id,
        spec,
        fallback: (data.reasoning_defaults || {})[task] || "high",
        names: { provider: `task-provider-${task}`, model: `task-model-${task}`, reasoning: `task-reasoning-${task}` },
      })}
    </div>
    ${sched ? scheduleRowHtml(task, sched, data.enabled) : ""}
    ${!sched && EVENT_TEXT[task] ? `<p class="sub">${esc(t(EVENT_TEXT[task]))}</p>` : ""}
    ${!sched && WITH_REPORT.includes(task) ? `<div class="settings-save" data-autosave-skip><button class="btn" type="button" data-runner-test="${esc(task)}"${data.enabled ? "" : " disabled"}>${esc(t("Test now"))}</button></div>` : ""}
    ${loadsLine}
    <p class="sub">${esc(t("Last run"))}: ${lastRunHtml(task, run, data.enabled)}</p>
    ${rules}
  </details>`;
}

const TONE = { done: "good", running: "", failed: "warning", budget: "warning", skipped: "" };

function dollars(value) {
  return `$${number(value, 2)}`;
}

function usageLine(data) {
  const used = data.usage;
  const tokens = used.input_tokens + used.output_tokens + used.cache_write_tokens + used.cache_read_tokens;
  return t("{cost} of {cap} used this month · {runs} runs · {tokens} tokens", {
    cost: dollars(used.cost_usd),
    cap: dollars(data.monthly_cap_usd),
    runs: number(used.runs),
    tokens: number(tokens),
  });
}

// Only when something was off: context the coach had to do without, or a report
// outside its agreed length or type.
function harnessNote(harness) {
  if (!harness) return "";
  const missing = (harness.blocks || []).filter((b) => !b.ok).map((b) => b.name);
  const notes = [];
  if (missing.length) notes.push(t("Started without: {names}", { names: missing.join(", ") }));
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
  const cost = run.harness && run.harness.billing === "plan" ? t("included in your plan") : dollars(run.cost_usd);
  return `${status} · ${when} · ${esc(cost)}${report}${harnessNote(run.harness)}${mail}${again}`;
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
  const cost = !limited
    ? t("No daily limit: your monthly budget is the limit.")
    : advice.cost_per_run_usd == null
    ? t("The cost shows here after the first advice.")
    : t("About {each} per update: at most {day} a day, {month} a month.", {
      each: dollars(advice.cost_per_run_usd),
      day: dollars(advice.max_cost_per_day_usd),
      month: dollars(advice.max_cost_per_month_usd),
    });
  // The tick box saves at once; the number has its own Save button (typed fields never
  // save while you type). Neither is part of the card's autosave (#169).
  return `<div class="settings-field coach-update-limit" data-autosave-skip>
    <div class="coach-update-limit-row">
      <label class="check"><input type="checkbox" role="switch" name="advice_limited" aria-describedby="coach-runner-advice-hint"${limited ? " checked" : ""}> ${esc(t("Limit updates to"))}</label>
      <input class="btn" id="coach-runner-advice-max" name="advice_max_runs" type="number" min="0" max="${esc(String(advice.max_runs_limit ?? 1000))}" step="1" inputmode="numeric" aria-label="${esc(t("Updates per day"))}" aria-describedby="coach-runner-advice-hint" value="${esc(String(advice.max_runs ?? 10))}"${limited ? "" : " disabled"}>
      <span>${esc(t("per day"))}</span>
      <button class="btn" type="button" data-advice-limit-save${limited ? "" : " disabled"}>${esc(t("Save"))}</button>
    </div>
    <p class="sub" id="coach-runner-advice-hint">${esc(t("Over the limit the fixed rules give the advice; 0 switches updates off. Unticked: only your monthly budget limits them."))} ${esc(cost)} ${esc(t("Today: {n}.", { n: number(advice.runs_today ?? 0) }))}</p>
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

// The cost and cache report of the last days (#260), per task and provider.
function cacheReportHtml(data) {
  const report = data.cache_report || {};
  const rows = report.jobs || [];
  const head = [N("Task"), N("Model level"), N("Provider"), N("Thinking level"), N("Runs"), N("Input"), N("Cache written"), N("Cache read"), N("Cost"), N("From the cache")];
  const table = rows.length
    ? `<div class="table-wrap"><table>
      <caption class="visually-hidden">${esc(t("Cost and cache per task"))}</caption>
      <thead><tr>${head.map((h) => `<th scope="col">${esc(t(h))}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r) => `<tr><th scope="row">${esc(t(TASK_NAMES[r.job] || (r.job === "keep_warm" ? N("Keep warm") : r.job)))}</th><td>${esc(r.level ? t(r.level === "own" ? N("Own model") : MODEL_LEVELS[r.level] || r.level) : "–")}</td><td>${esc(t(PROVIDER_NAMES[r.provider] || r.provider))}</td><td>${esc(r.reasoning ? t(LEVEL_NAMES[r.reasoning] || r.reasoning) : "–")}</td><td>${esc(number(r.runs))}</td><td>${esc(number(r.input_tokens))}</td><td>${esc(number(r.cache_write_tokens))}</td><td>${esc(number(r.cache_read_tokens))}</td><td>${esc(dollars(r.cost_usd))}</td><td>${esc(percent(r.hit_rate))}</td></tr>`).join("")}</tbody>
    </table></div>`
    : `<p class="sub">${esc(t("No runs yet in this period."))}</p>`;
  const total = report.total || {};
  const warm = report.keep_warm || {};
  const decision = warm.last_decision;
  const lines = [];
  if (total.runs) lines.push(t("All tasks: {cost}, {share} of the prompt read from the cache.", { cost: dollars(total.cost_usd), share: percent(total.hit_rate) }));
  if (warm.calls) lines.push(t("Kept warm {n} times for {cost}; {used} were followed by a run, about {saved} saved.", { n: number(warm.calls), cost: dollars(warm.cost_usd), used: number(warm.followed_by_a_run), saved: dollars(warm.saved_usd) }));
  if (decision && decision.cost_usd != null) lines.push(t("Last keep-warm: {cost} against {write} to write the cache again.", { cost: `$${number(decision.cost_usd, 4)}`, write: `$${number(decision.write_cost_usd, 4)}` }));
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

function cardHtml(data) {
  const share = Math.min(1, data.usage.share || 0);
  return `
    <h2 id="coach-runner-title">${esc(t("Coach via API"))}</h2>
    <p class="sub">${esc(t("Let your AI coach run inside VibeSynergy on your own API key: the morning and evening advice, the Sunday week review and the line under a public activity. Each report comes by mail, and you can reply here."))}</p>
    <label class="check"><input type="checkbox" role="switch" name="enabled" aria-describedby="coach-runner-switch-hint"${data.enabled ? " checked" : ""}${data.api_key_set ? "" : " disabled"}> ${esc(t("Coach via API"))}</label>
    <p class="sub" id="coach-runner-switch-hint">${esc(!data.api_key_set ? t("Add an API key or sign in first.") : data.enabled ? t("On: your AI coach runs here on your API key.") : t("Off until you switch it on."))}</p>
    ${data.enabled ? `<div class="notice advice" role="note"><p>${esc(t("Turn off the routines in your AI app for the morning, the evening, the week review and after a workout. Otherwise your AI coach runs twice."))}</p></div>` : ""}
    <div class="settings-grid">
      <div class="settings-field">
        <label for="coach-runner-cap">${esc(t("Monthly limit in dollars"))}</label>
        <input class="btn" id="coach-runner-cap" name="monthly_cap_usd" type="number" min="1" max="1000" step="1" inputmode="numeric" aria-describedby="coach-runner-cap-hint" value="${esc(String(data.monthly_cap_usd))}">
        <p class="sub" id="coach-runner-cap-hint">${esc(t("You get a mail at 80%. At 100% your AI coach pauses until next month."))}</p>
      </div>
      ${adviceUpdatesHtml(data)}
      ${contactHtml(data)}
      <div class="settings-field" data-autosave-skip>
        <label for="coach-runner-name">${esc(t("Your name"))}</label>
        <input class="btn" id="coach-runner-name" name="athlete_name" maxlength="40" autocomplete="given-name" aria-describedby="coach-runner-name-hint" value="${esc(data.athlete_name && data.athlete_name !== "de atleet" ? data.athlete_name : "")}">
        <p class="sub" id="coach-runner-name-hint">${esc(t("How your AI coach addresses you in reports."))}</p>
      </div>
    </div>
    <h3 class="settings-subhead">${esc(t("AI providers"))}</h3>
    <p class="sub">${esc(t("Keys and sign-ins are kept encrypted and never shown again. Where a provider allows it, you can sign in with your account instead of a key."))}</p>
    <div class="settings-grid">${(data.providers || []).map((p) => providerHtml(p, data)).join("")}</div>
    <h3 class="settings-subhead">${esc(t("Model levels"))}</h3>
    <p class="sub">${esc(t("Three levels, each a model with a thinking level. Every task below uses one of them; a task can keep its own model instead."))}</p>
    ${(data.unchosen || []).length ? `<div class="notice advice" role="note" data-unchosen><p>${esc(t("Choose a model for each level. Until then, the tasks on a level without a model do not run."))}</p></div>` : ""}
    <div class="settings-grid">${levelsHtml(data)}</div>
    <h3 class="settings-subhead">${esc(t("Tasks"))}</h3>
    <p class="sub">${esc(t("Each task can be switched on or off and runs on a model level. Every task knows you, your injuries and what your AI coach remembers. Times are in {zone}. Test now makes one real report right away and mails it; it costs like any run.", { zone: data.timezone }))}</p>
    <p class="sub"><a href="#/coach/methods">${esc(t("Change what each report does"))}</a></p>
    <div class="settings-grid">${(data.registry || []).map((entry) => taskCardHtml(entry, data)).join("")}</div>
    ${datalistsHtml(data)}
    <h3 class="settings-subhead">${esc(t("This month"))}</h3>
    <p>${esc(usageLine(data))}</p>
    ${Object.values(data.signin || {}).some((x) => x.linked && x.plan) ? `<p class="sub">${esc(t("Runs on a signed-in account are included in your plan with the provider and count as $0 here; the monthly limit covers runs on an API key."))}</p>` : ""}
    <progress max="1" value="${esc(String(share))}" aria-label="${esc(t("Share of the monthly limit used"))}"></progress>
    <h3 class="settings-subhead">${esc(t("Cache and cost"))}</h3>
    <p class="sub">${esc(t("Every run starts with the same text about you and the tools. Read from the cache it costs a fraction; written again it costs more than once. A smaller model for a light task makes it cheaper."))}</p>
    ${cachingHtml(data)}
    <h4>${esc(t("Last {days} days", { days: number((data.cache_report || {}).days ?? 30) }))}</h4>
    ${cacheReportHtml(data)}
    <p class="sub" role="status" aria-live="polite" tabindex="-1" data-runner-status></p>`;
}

const cleanups = new WeakMap();

export async function coachRunnerSettings(el, stale) {
  const { data } = await get("coach-runner");
  if (stale() || !el.isConnected) return;
  draw(el, stale, data);
}

function draw(el, stale, data) {
  cleanups.get(el)?.();
  el.innerHTML = cardHtml(data);
  const status = el.querySelector("[data-runner-status]");
  const redraw = (next) => {
    if (!stale() && el.isConnected) draw(el, stale, next);
  };
  const say = (text) => {
    if (status.isConnected) status.textContent = text;
  };
  const autosave = bindAutosave(el, {
    statusEl: status,
    // A setting the server refused says why (e.g. a model not in the provider's list).
    onError: (error) => {
      if (!(error instanceof ApiError)) return false;
      say(t(error.message));
      return true;
    },
    save: async () => {
      const toggle = el.querySelector('input[name="enabled"]');
      const cap = Number(el.querySelector('input[name="monthly_cap_usd"]').value);
      const changes = {
        monthly_cap_usd: cap,
        schedule: scheduleFrom(el),
        tasks: Object.fromEntries([...el.querySelectorAll("[name^=task-level-]")].map((sel) => {
          const task = sel.name.slice("task-level-".length);
          const spec = { level: sel.value };
          const typed = el.querySelector(`[name="task-model-${task}"]`).value.trim();
          if (sel.value === "own" && typed) {
            // The task's own model, as before the levels. An emptied field (another
            // provider without a model list) waits for a name: nothing of it is saved yet.
            spec.provider = el.querySelector(`[name="task-provider-${task}"]`).value;
            spec.model = el.querySelector(`[name="task-model-${task}"]`).value.trim();
            const level = el.querySelector(`[name="task-reasoning-${task}"]`);
            spec.reasoning = level && !level.closest("[data-pick=reasoning-field][hidden]") ? level.value : "";
          }
          const on = el.querySelector(`[name="task-on-${task}"]`);
          if (on) spec.on = on.checked;
          return [task, spec];
        }).concat([...el.querySelectorAll("[name^=task-on-]")]
          .filter((box) => !el.querySelector(`[name="task-level-${box.name.slice("task-on-".length)}"]`))
          .map((box) => [box.name.slice("task-on-".length), { on: box.checked }]))),
        local_url: el.querySelector('[name="local_url"]')?.value.trim() ?? "",
        advice: {
          collapse_minutes: Number(el.querySelector('[name="advice_collapse_minutes"]').value),
        },
        caching: {
          keep_warm: el.querySelector('[name="caching_keep_warm"]').checked,
          ttl: el.querySelector('[name="caching_ttl"]').value,
          local_hints: el.querySelector('[name="caching_local_hints"]').checked,
        },
        contact: {
          on: el.querySelector('[name="contact_on"]').checked,
          start: el.querySelector('[name="contact_start"]').value,
          end: el.querySelector('[name="contact_end"]').value,
        },
      };
      if (!toggle.disabled) changes.enabled = toggle.checked;
      try {
        const { data: next } = await post("coach-runner/settings", changes);
        const wasOn = data.enabled;
        data = next;
        if (wasOn !== next.enabled) redraw(next);
      } catch (error) {
        say(t(error.message));
        throw error;
      }
    },
  });
  cleanups.set(el, () => autosave.unbind());
  bindModelPicker(el, data, say);
  bindLevels(el, data, say);
  bindSignin(el, data, say, redraw);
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
      if (!input.value.trim()) {
        say(t("Paste the key first."));
        input.focus();
        return;
      }
      try {
        const { data: next } = await post("coach-runner/key", { value: input.value, provider });
        input.value = "";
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

// The model levels (#382 step 3c): a task's level shows its own model fields only for "own";
// a level's provider and reasoning save at once, its typed model name with Save. Nothing is
// drawn again, so a field being typed in keeps its text and focus.
function bindLevels(el, data, say) {
  for (const select of el.querySelectorAll("[name^=task-level-]")) {
    select.addEventListener("change", () => {
      const own = el.querySelector(`[data-own-fields="${select.name.slice("task-level-".length)}"]`);
      if (own) own.hidden = select.value !== "own";
    });
  }
  for (const card of el.querySelectorAll("[data-level]")) {
    const level = card.dataset.level;
    const part = (name) => card.querySelector(`[data-pick="${name}"]`);
    const save = async (focus) => {
      const model = part("model").value.trim();
      if (!part("provider").value) {
        say(t("Choose a provider first."));
        part("provider").focus();
        return;
      }
      if (!model) {
        say(t("Give the model's name as the provider writes it."));
        part("model").focus();
        return;
      }
      const field = part("reasoning-field");
      const spec = { provider: part("provider").value, model, reasoning: field && !field.hidden ? part("reasoning").value : "" };
      say(t("Saving…"));
      try {
        const { data: next } = await post("coach-runner/settings", { levels: { [level]: spec } });
        data.levels = next.levels;
        data.level_reasoning_defaults = next.level_reasoning_defaults;
        data.unchosen = next.unchosen;
        card.querySelector("[data-level-line]").textContent = levelLine(data, level);
        if (!(next.unchosen || []).length) el.querySelector("[data-unchosen]")?.remove();
        suggest();
        say(t("Saved."));
      } catch (error) {
        say(t(error.message));
      }
      focus?.focus();
    };
    part("provider").addEventListener("change", () => {
      // The model picker (registered first) has put the provider's newest model in the
      // field, or emptied it when the provider has no list: then it waits for a name and Save.
      if (!part("model").value.trim()) {
        say(t("Give the model's name as the provider writes it."));
        return;
      }
      save();
    });
    part("reasoning").addEventListener("change", () => save());
    card.querySelector("[data-level-save]").addEventListener("click", (event) => save(event.currentTarget));
    // No model chosen yet: offer the newest model of the right class from the provider's
    // fetched list (the chosen provider, else the first one set up). Nothing runs on it
    // until it is chosen here.
    const offer = card.querySelector("[data-level-suggest]");
    const use = offer.querySelector("button");
    let suggested = null;
    const suggest = () => {
      const chosen = part("provider").value;
      const provider = chosen || (data.providers || []).find((p) => usable(p, data) && ((data.catalog || {})[p]?.suggested || {})[level]);
      const model = provider ? ((data.catalog || {})[provider]?.suggested || {})[level] : null;
      suggested = model ? { provider, model } : null;
      offer.hidden = !suggested || Boolean(((data.levels || {})[level] || {}).model);
      if (suggested) use.textContent = t("Use the suggestion: {model}", { model: `${t(PROVIDER_NAMES[provider] || provider)} · ${model}` });
    };
    use.addEventListener("click", () => {
      if (!suggested) return;
      const select = part("provider");
      select.querySelector('option[value=""]')?.remove();
      select.value = suggested.provider;
      part("model").value = suggested.model;
      part("model").dispatchEvent(new Event("input"));
      save(part("model"));
    });
    part("provider").addEventListener("change", suggest);
    card.addEventListener("models-updated", suggest);
    suggest();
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
    redraw(next);
    const status = el.querySelector("[data-runner-status]");
    status.textContent = t(SIGNIN_OUTCOME.ok);
    status.focus();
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

// The model picker (#295, #291): a provider's list for the model field, the reasoning levels
// of the chosen model, and the refresh of a list. Lists older than a few hours are fetched
// again in the background once per page load; the field is never redrawn while typed in.
const refreshed = new Set();

function bindModelPicker(el, data, say) {
  const pick = (slot, part) => slot.querySelector(`[data-pick="${part}"]`);
  const update = (slot, { pickModel = false } = {}) => {
    const provider = pick(slot, "provider")?.value;
    const input = pick(slot, "model");
    if (!provider || !input) return;
    input.setAttribute("list", `coach-runner-models-${provider}`);
    const models = ((data.catalog || {})[provider] || {}).models || [];
    if (pickModel && !models.some((m) => m.id === input.value.trim())) {
      // The provider's suggestion for this level (newest of the right class); without a list
      // the field is emptied, so the old provider's model is never saved under the new one:
      // a name is typed instead.
      const level = (slot.dataset.modelSlot || "").startsWith("level:") ? slot.dataset.modelSlot.slice(6) : "medium";
      const suggested = ((data.catalog || {})[provider]?.suggested || {})[level];
      input.value = suggested || (models.length ? models[0].id : "");
    }
    const model = input.value.trim();
    const note = pick(slot, "note");
    if (note) note.textContent = modelNoteText(data, provider, model);
    const field = pick(slot, "reasoning-field");
    const select = pick(slot, "reasoning");
    if (!field || !select) return;
    const options = reasoningOptionsHtml(data, slot.dataset.fallback || "high", provider, model, select.value);
    select.innerHTML = options.html;
    field.hidden = options.none;
  };
  const slots = () => [...el.querySelectorAll("[data-model-slot]")];
  for (const slot of slots()) {
    pick(slot, "provider").addEventListener("change", () => update(slot, { pickModel: true }));
    pick(slot, "model").addEventListener("input", () => update(slot));
  }
  const apply = (provider, list) => {
    data.catalog = { ...(data.catalog || {}), [provider]: list };
    const datalist = el.querySelector(`#coach-runner-models-${provider}`);
    if (datalist) {
      datalist.innerHTML = (list.models || []).map((m) => `<option value="${esc(m.id)}"${m.name ? ` label="${esc(m.name)}"` : ""}></option>`).join("");
    }
    const state = el.querySelector(`[data-models-state="${provider}"]`);
    if (state) state.textContent = listStateText(list);
    for (const slot of slots()) {
      if (pick(slot, "provider").value === provider) update(slot);
    }
    for (const card of el.querySelectorAll("[data-level]")) card.dispatchEvent(new Event("models-updated"));
  };
  const fetchList = async (provider, force) => {
    const { data: list } = await post("coach-runner/models", { provider, force });
    if (el.isConnected) apply(provider, list);
    return list;
  };
  for (const button of el.querySelectorAll("[data-models-refresh]")) {
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        const list = await fetchList(button.dataset.modelsRefresh, true);
        say(list.error ? t("Last refresh failed: {error}.", { error: t(list.error) }) : t("Model list refreshed."));
      } catch (error) {
        say(t(error.message));
      } finally {
        button.disabled = false;
      }
    });
  }
  for (const p of data.providers || []) {
    const list = (data.catalog || {})[p];
    if (!usable(p, data) || !list?.stale || refreshed.has(p)) continue;
    refreshed.add(p);
    fetchList(p, false).catch(() => {});
  }
}
