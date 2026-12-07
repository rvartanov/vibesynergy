// The chat with the AI coach (#382 step 3a): one window, the same on every page. It opens as
// an overlay from the button in the header; the page stays underneath and closing returns
// to it with nothing lost. One template, made once per page load: the message field is
// never drawn again (on a phone the keyboard would close), and what you type stays on this
// device until you send it, also when you close the window, change page or leave the app.
// The answer streams in (server-sent events); a closed page loses nothing: the turn runs on
// and its answer is there when you open the chat again.
// Functions (#382 step 3b, chat_function.js): "What do you want to do?" opens a function's
// form above the message field (the field stays the athlete's own words); a page's request
// block sends its form here (askChat); a question of the AI coach shows its form fields
// under the answer; a result shows as a card with Doorvoeren and Concept.
import { ApiError, get, post, url } from "./api.js";
import { esc, userDateTime } from "./format.js";
import { N, t } from "./i18n.js";

const DRAFT_KEY = "vibesynergy-chat-draft";
const OPEN_KEY = "vibesynergy-chat-open"; // app.js reopens the chat after a reload
const MAX_CHARS = 4000;
const NEAR_BOTTOM = 80;
const OLDER_AT = 40;

// What the AI coach is doing, per tool, in plain words (first match wins).
const DOING = [
  [/^vibesynergy_plan_concept|^chat_function_/, N("Working on your plan")],
  [/^vibesynergy_plan_(session_set|session_move|session_skip|week_set|target_set|revision_revert)$/, N("Changing your plan")],
  [/^vibesynergy_plan_settings_set$/, N("Changing your plan settings")],
  [/^vibesynergy_(race|event)_(add|update|delete|revert|set_priority)$/, N("Changing your races and events")],
  [/^vibesynergy_kb_(propose_change|upsert)$/, N("Changing the knowledge base")],
  [/^vibesynergy_coach_memory_write$/, N("Noting this in the AI coach's memory")],
  [/^vibesynergy_kb_|^vibesynergy_coach_(handbook|prompt|state)$|^vibesynergy_exercises$/, N("Reading the knowledge base")],
  [/^vibesynergy_(plan|week|calendar|workout_library|races|events|limits)/, N("Looking at your plan")],
  [/^vibesynergy_(activit|intervals|compare|similar|bests|training|volume|intensity|distribution)/, N("Looking at your training")],
  [/^vibesynergy_(sleep|recovery|today|day|notes|injuries|body|blood|checkin|baselines|trend|fitness)/, N("Looking at your recovery and diary")],
];
// What the AI coach changed or wrote in this answer, one short line each.
const DONE = [
  [/^vibesynergy_plan_/, N("Changed your plan")],
  [/^vibesynergy_(race|event)_/, N("Changed your races and events")],
  [/^vibesynergy_kb_propose_change$/, N("A change to the knowledge base")],
  [/^vibesynergy_coach_threshold_propose$/, N("Proposed new zones and thresholds")],
  [/^vibesynergy_coach_memory_write$/, N("Noted this in the AI coach's memory")],
  [/^vibesynergy_add_note$/, N("Added a note to your diary")],
  [/^vibesynergy_log_injury$/, N("Logged the complaint in your diary")],
];
const NOTES = {
  max_rounds: N("I stopped here: this answer reached its step limit. Ask me to go on."),
  max_output: N("I stopped here: this answer reached its length limit. Ask me to go on."),
  max_input: N("I stopped here: this answer read as much as one answer may. Ask me to go on."),
  monthly_cap: N("The AI coach reached its monthly limit, so this answer stopped."),
  stopped: N("Stopped."),
  error: N("The AI coach could not answer. Try again."),
  interrupted: N("This answer was cut off when the server restarted. Try again."),
};

let dialog = null;
let opener = null;
let state = null; // {running, firstSeq, hasMore, loading, source}
let followed = null; // a link closed the chat: its page's heading gets the focus
let panel = null; // the function form open above the message field: {data, answers}
const FUNCTION_TITLES = { plan: N("Make my plan") };

function doing(tool) {
  const found = DOING.find(([pattern]) => pattern.test(tool));
  return found ? found[1] : N("Looking at your data");
}

function done(tool) {
  const found = DONE.find(([pattern]) => pattern.test(tool));
  return found ? found[1] : N("Saved");
}

function readDraft() {
  try {
    return localStorage.getItem(DRAFT_KEY) || "";
  } catch {
    return "";
  }
}

function keepDraft(text) {
  try {
    if (text) localStorage.setItem(DRAFT_KEY, text);
    else localStorage.removeItem(DRAFT_KEY);
  } catch {
    // a private window: the text stays in the field until the page closes
  }
}

function markOpen(open) {
  try {
    if (open) sessionStorage.setItem(OPEN_KEY, "1");
    else sessionStorage.removeItem(OPEN_KEY);
  } catch {
    // nothing to remember
  }
}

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

function build() {
  const node = document.createElement("dialog");
  node.className = "chat-dialog";
  node.setAttribute("aria-labelledby", "chat-title");
  node.innerHTML = `<div class="chat-frame">
    <div class="chat-head"><h2 id="chat-title"></h2><button class="btn" type="button" data-chat-close></button></div>
    <div class="chat-log" data-chat-log role="log" aria-live="off" tabindex="0"></div>
    <div class="chat-state" data-chat-state hidden></div>
    <form class="chat-form" data-chat-form novalidate>
      <section class="chat-fn-panel" data-chat-fn-panel aria-labelledby="chat-fn-title" hidden></section>
      <label class="visually-hidden" for="chat-input" data-chat-label></label>
      <textarea id="chat-input" class="chat-input" rows="2" maxlength="${MAX_CHARS}" autocomplete="off"></textarea>
      <div class="chat-actions">
        <p class="sub chat-status" data-chat-status role="status" aria-live="polite"></p>
        <details class="chat-menu" name="chat-menu" data-chat-menu><summary data-chat-menu-label></summary>
          <div class="chat-menu-items"><button class="btn small" type="button" data-chat-fn="plan"></button></div></details>
        <button class="btn" type="button" data-chat-stop hidden></button>
        <button class="btn primary" type="submit" data-chat-send></button>
      </div>
    </form>
  </div>`;
  document.body.append(node);
  const input = node.querySelector("#chat-input");
  input.value = readDraft();
  input.addEventListener("input", () => keepDraft(input.value));
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      node.querySelector("[data-chat-form]").requestSubmit();
    }
  });
  node.querySelector("[data-chat-close]").addEventListener("click", () => node.close());
  node.querySelector("[data-chat-form]").addEventListener("submit", (event) => {
    event.preventDefault();
    send();
  });
  node.querySelector("[data-chat-stop]").addEventListener("click", stop);
  node.querySelector("[data-chat-fn]").addEventListener("click", (event) => {
    node.querySelector("[data-chat-menu]").open = false;
    openPanel(event.currentTarget.dataset.chatFn);
  });
  node.addEventListener("close", () => {
    markOpen(false);
    window.visualViewport?.removeEventListener("resize", fit);
    window.visualViewport?.removeEventListener("scroll", fit);
    if (followed) focusHeading(followed);
    else opener?.focus();
    followed = null;
  });
  const log = node.querySelector("[data-chat-log]");
  log.addEventListener("scroll", () => {
    if (log.scrollTop < OLDER_AT) older();
  });
  // A link in an answer (an undo, a proposal) leads to its page: the chat steps aside.
  log.addEventListener("click", (event) => {
    const link = event.target.closest?.("a[href^='#/']");
    if (link) {
      // Said now: by the time the window has closed the address has changed already.
      followed = { same: link.getAttribute("href") === location.hash };
      node.close();
    }
    const undo = event.target.closest?.("[data-chat-undo]");
    if (undo) undoChange(undo);
    const answer = event.target.closest?.("[data-chat-ask-send]");
    if (answer) sendAsked(answer);
  });
  return node;
}

function label() {
  dialog.querySelector("#chat-title").textContent = t("AI coach");
  dialog.querySelector("[data-chat-close]").textContent = t("Close");
  dialog.querySelector("[data-chat-label]").textContent = t("Your message to the AI coach");
  dialog.querySelector("#chat-input").placeholder = t("Ask your AI coach");
  dialog.querySelector("[data-chat-send]").textContent = t("Send");
  dialog.querySelector("[data-chat-stop]").textContent = t("Stop");
  dialog.querySelector("[data-chat-log]").setAttribute("aria-label", t("Conversation with the AI coach"));
  dialog.querySelector("[data-chat-menu-label]").textContent = t("What do you want to do?");
  dialog.querySelector("[data-chat-fn]").textContent = t("Make my plan");
}

// The window fits the part of the screen above the phone's keyboard: the visible part's
// height and where it starts (the page may scroll under an open keyboard).
function fit() {
  const viewport = window.visualViewport;
  if (!dialog || !viewport?.height) return;
  dialog.style.setProperty("--chat-height", `${Math.round(viewport.height)}px`);
  dialog.style.setProperty("--chat-top", `${Math.round(viewport.offsetTop)}px`);
}

// After a link in the chat: the focus goes to the main heading of the page it opens.
function focusHeading({ same }) {
  const view = document.getElementById("view");
  if (!view) return;
  const before = view.querySelector("h1");
  const take = () => {
    const heading = view.querySelector("h1");
    if (!heading || (heading === before && !same)) return false;
    if (!heading.hasAttribute("tabindex")) heading.setAttribute("tabindex", "-1");
    heading.focus();
    return true;
  };
  if (take()) return;
  const watch = new MutationObserver(() => {
    if (take()) watch.disconnect();
  });
  watch.observe(view, { childList: true, subtree: true });
  setTimeout(() => watch.disconnect(), 10000);
}

function say(text) {
  const status = dialog.querySelector("[data-chat-status]");
  status.textContent = text || "";
}

function nearBottom(log) {
  return log.scrollHeight - log.scrollTop - log.clientHeight < NEAR_BOTTOM;
}

function toBottom() {
  const log = dialog.querySelector("[data-chat-log]");
  log.scrollTop = log.scrollHeight;
}

function toolsList(tools) {
  const shown = (tools || []).filter((item) => item.ok && (item.write || item.undo || item.waiting));
  if (!shown.length) return null;
  const list = el("ul", "chat-tools");
  for (const item of shown) {
    const li = el("li", null, `${t(done(item.tool))} `);
    if (item.undo?.plan_chat_change && item.undone) {
      li.append(el("span", "chip", t("Undone")));
    } else if (item.undo?.plan_chat_change) {
      const button = el("button", "btn small", t("Undo"));
      button.type = "button";
      button.dataset.chatUndo = String(item.undo.plan_chat_change);
      li.append(button);
    } else if (item.link) {
      const words = item.waiting ? t("Waiting for you") : item.undo ? t("Undo or comment") : t("Show");
      const link = el("a", null, words);
      link.href = item.link;
      li.append(link);
    }
    list.append(li);
  }
  return list;
}

function messageNode(message) {
  const mine = message.role === "user";
  const node = el("article", `chat-msg ${mine ? "chat-mine" : "chat-coach"}`);
  node.dataset.chatId = String(message.id);
  node.dataset.chatSeq = String(message.seq);
  node.append(el("h3", "visually-hidden", mine ? t("You") : t("AI coach")));
  node.append(el("p", "chat-text", message.text || ""));
  const doingLine = el("p", "sub chat-doing");
  doingLine.hidden = true;
  node.append(doingLine);
  if (mine && message.form?.function) {
    node.append(el("p", "sub chat-meta", t("With your choices for “{title}”", { title: t(FUNCTION_TITLES[message.form.function] || message.form.function) })));
  }
  const tools = toolsList(message.tools);
  if (tools) node.append(tools);
  for (const item of message.tools || []) {
    if (!item.ok) continue;
    if (item.result?.concept_id) {
      const slot = el("div", "chat-card-slot");
      slot.dataset.chatCard = String(item.result.concept_id);
      node.append(slot);
    } else if (item.form?.fields?.length) {
      const slot = el("div", "chat-ask-slot");
      slot.dataset.chatAsk = JSON.stringify(item.form);
      node.append(slot);
    }
  }
  if (!mine && message.note && NOTES[message.note]) node.append(el("p", "sub chat-note", t(NOTES[message.note])));
  if (!mine && message.status === "running" && !message.text) {
    doingLine.hidden = false;
    doingLine.textContent = t("Thinking…");
  }
  const meta = [message.at ? userDateTime(message.at) : "", !mine && message.status !== "running" ? dollars(message.cost_usd) : ""].filter(Boolean);
  if (meta.length) node.append(el("p", "sub chat-meta", meta.join(" · ")));
  return node;
}

function drawState(data) {
  const box = dialog.querySelector("[data-chat-state]");
  const form = dialog.querySelector("[data-chat-form]");
  if (!data.state) {
    box.hidden = true;
    box.replaceChildren();
    form.hidden = false;
    return;
  }
  const text = data.state === "budget" ? t("The AI coach reached its monthly limit.") : t("An AI coach is needed for the chat.");
  const p = el("p", "notice", `${text} `);
  const link = el("a", null, data.state === "budget" ? t("Raise the limit") : t("Set up the AI coach"));
  link.href = data.settings_link || "#/coach/settings";
  link.addEventListener("click", () => dialog.close());
  p.append(link);
  box.replaceChildren(p);
  box.hidden = false;
  form.hidden = true;
}

function drawMessages(messages, { prepend = false } = {}) {
  const log = dialog.querySelector("[data-chat-log]");
  const nodes = messages.map(messageNode);
  if (prepend) {
    const before = log.scrollHeight;
    log.prepend(...nodes);
    log.scrollTop += log.scrollHeight - before;
  } else {
    log.append(...nodes);
  }
  if (!log.children.length) {
    const empty = el("p", "sub chat-empty", t("Ask anything about your training, your plan or how you feel. What you ask the AI coach to change is done at once, and you can undo it."));
    log.append(empty);
  }
  hydrate();
}

// The result cards and the coach's questions: a card shows on the newest answer that showed
// that concept (an older one says where it is); a question's form only on the last message.
async function hydrate() {
  const log = dialog.querySelector("[data-chat-log]");
  const slots = [...log.querySelectorAll("[data-chat-card]")];
  const newest = new Map();
  for (const slot of slots) newest.set(slot.dataset.chatCard, slot);
  const { cardNode, formHtml, loadForm, bindForm } = await import("./chat_function.js");
  for (const slot of slots) {
    // An older card of the same concept, also one drawn before: only the line, no buttons.
    if (newest.get(slot.dataset.chatCard) !== slot) {
      if (slot.dataset.drawn !== "older") {
        slot.dataset.drawn = "older";
        slot.replaceChildren(el("p", "sub", t("A newer version of this plan is shown further down.")));
      }
      continue;
    }
    if (slot.dataset.drawn) continue;
    slot.dataset.drawn = "1";
    try {
      const { data } = await get(`chat/concepts/${slot.dataset.chatCard}`);
      slot.replaceChildren(cardNode(data.concept, { onDone: say }));
    } catch {
      slot.append(el("p", "sub", t("This plan preview could not load right now.")));
    }
  }
  const asks = [...log.querySelectorAll("[data-chat-ask]")];
  const lastMessage = log.querySelector(".chat-msg:last-of-type");
  for (const slot of asks) {
    if (slot.dataset.drawn) continue;
    slot.dataset.drawn = "1";
    if (!lastMessage?.contains(slot)) continue;
    const ask = JSON.parse(slot.dataset.chatAsk);
    try {
      const data = await loadForm(ask.function);
      if (data.state) continue;
      const box = el("div", "chat-ask");
      box.dataset.function = ask.function;
      box.innerHTML = `${formHtml(data, data.prefill, { fields: ask.fields, prefix: "ask" })}<p class="actions"><button class="btn primary" type="button" data-chat-ask-send>${esc(t("Send my answers"))}</button></p>`;
      slot.append(box);
      bindForm(box, data, { prefix: "ask", base: data.prefill, say });
      box.formData = data;
    } catch {
      // the athlete answers in words
    }
  }
}

async function load() {
  const log = dialog.querySelector("[data-chat-log]");
  log.replaceChildren(el("p", "sub", t("Loading…")));
  closeStream();
  try {
    const { data } = await get("chat");
    state = { running: data.running, firstSeq: data.messages[0]?.seq ?? null, hasMore: data.has_more, loading: false, source: null };
    log.replaceChildren();
    drawState(data);
    drawMessages(data.messages);
    toBottom();
    if (data.running) follow(data.running);
    setBusy(Boolean(data.running));
  } catch (error) {
    log.replaceChildren(el("p", "notice error", t(error.message || "This part could not load right now.")));
  }
}

async function older() {
  if (!state || state.loading || !state.hasMore || state.firstSeq === null) return;
  state.loading = true;
  try {
    const { data } = await get("chat/messages", { before: state.firstSeq });
    state.hasMore = data.has_more;
    if (data.messages.length) state.firstSeq = data.messages[0].seq;
    drawMessages(data.messages, { prepend: true });
  } catch {
    // the next scroll tries again
  } finally {
    state.loading = false;
  }
}

function setBusy(busy) {
  if (state) state.running = busy ? state.running || true : null;
  dialog.querySelector("[data-chat-stop]").hidden = !busy;
}

function closeStream() {
  state?.source?.close();
  if (state) state.source = null;
}

function answerNode(id) {
  return dialog.querySelector(`[data-chat-id="${id}"]`);
}

// Follow one answer as it is written: text, what the AI coach is doing, then the result.
function follow(id) {
  closeStream();
  state.running = id;
  const source = new EventSource(url(`chat/messages/${id}/stream`));
  state.source = source;
  const log = dialog.querySelector("[data-chat-log]");
  let text = "";
  const parts = () => {
    const node = answerNode(id);
    return node && { text: node.querySelector(".chat-text"), doing: node.querySelector(".chat-doing") };
  };
  source.addEventListener("reset", () => {
    text = "";
    const p = parts();
    if (p) p.text.textContent = "";
  });
  source.addEventListener("delta", (event) => {
    const stick = nearBottom(log);
    text += JSON.parse(event.data).text || "";
    const p = parts();
    if (!p) return;
    p.text.textContent = text;
    p.doing.hidden = true;
    if (stick) toBottom();
  });
  source.addEventListener("tool", (event) => {
    const p = parts();
    if (!p) return;
    p.doing.hidden = false;
    p.doing.textContent = `${t(doing(JSON.parse(event.data).tool))}…`;
  });
  source.addEventListener("done", (event) => {
    source.close();
    if (state.source === source) state.source = null;
    const message = JSON.parse(event.data).message;
    const node = answerNode(id);
    if (message && node) {
      const stick = nearBottom(log);
      node.replaceWith(messageNode(message));
      hydrate().then(() => { if (stick) toBottom(); });
      if (stick) toBottom();
    }
    setBusy(false);
    say(message?.status === "done" ? t("The AI coach answered.") : t(NOTES[message?.note] || ""));
  });
  source.addEventListener("error", () => {
    // The browser tries again by itself; a closed stream means the turn is over: read it.
    if (source.readyState === EventSource.CLOSED && state.source === source) {
      state.source = null;
      load();
    }
  });
}

function pageContext() {
  const heading = document.querySelector("#view h1, #view h2");
  return { hash: location.hash || "#/", title: (heading?.textContent || "").trim().slice(0, 160) };
}

async function send() {
  const input = dialog.querySelector("#chat-input");
  const text = input.value.trim();
  const form = panel ? panelForm() : null;
  if (!text && !form) {
    say(t("Write a message first."));
    return;
  }
  if (await sendMessage(text || t("Make my plan with these choices."), form)) {
    input.value = "";
    keepDraft("");
    if (form) closePanel();
  }
}

// Send a message (with a function's form) and follow the answer. True when it was taken.
async function sendMessage(text, form = null) {
  if (state?.running) {
    say(t("The AI coach is still answering. Wait for it, or stop it."));
    return false;
  }
  const button = dialog.querySelector("[data-chat-send]");
  button.disabled = true;
  say(t("Sending…"));
  try {
    const { data } = await post("chat/messages", { text, page: pageContext(), ...(form ? { form } : {}) });
    say("");
    dialog.querySelector(".chat-empty")?.remove();
    for (const old of dialog.querySelectorAll(".chat-ask")) old.remove();
    if (state && state.firstSeq === null) state.firstSeq = data.message.seq;
    drawMessages([data.message, data.answer]);
    toBottom();
    setBusy(true);
    follow(data.answer.id);
    return true;
  } catch (error) {
    if (error instanceof ApiError && error.code === "busy") say(t("The AI coach is still answering. Wait for it, or stop it."));
    else if (error instanceof ApiError && (error.code === "off" || error.code === "budget")) load();
    else if (form) say((await import("./chat_function.js")).errorText(error));
    else say(t(error.message || "This part could not load right now."));
    return false;
  } finally {
    button.disabled = false;
  }
}

// The answers to the AI coach's questions under its answer.
async function sendAsked(button) {
  const box = button.closest(".chat-ask");
  const { readAnswers } = await import("./chat_function.js");
  const asked = readAnswers(box, box.formData, "ask", {});
  const input = dialog.querySelector("#chat-input");
  if (await sendMessage(input.value.trim() || t("Here are my answers."), { function: box.dataset.function, answers: asked })) {
    input.value = "";
    keepDraft("");
  }
}

// --- the function form above the message field ------------------------------------------

function panelForm() {
  const host = dialog.querySelector("[data-chat-fn-panel]");
  const answers = panel.read(host);
  return { function: panel.data.function.id, answers };
}

async function openPanel(id) {
  const host = dialog.querySelector("[data-chat-fn-panel]");
  const fn = await import("./chat_function.js");
  let data;
  try {
    data = await fn.loadForm(id);
  } catch (error) {
    say(fn.errorText(error));
    return;
  }
  const fields = data.fields.filter((f) => f.kind !== "text").map((f) => f.id);
  host.innerHTML = `<div class="chat-fn-head"><h3 id="chat-fn-title">${esc(t(data.function.title))}</h3>
      <button class="btn small" type="button" data-chat-fn-close>${esc(t("Without the form"))}</button></div>
    <p class="sub">${esc(t("Your choices are filled in from your builder settings. What you leave open, your AI coach works out. Add anything else in your own words below."))}</p>
    <details class="collapsible fn-choices" name="chat-fn" open><summary><span>${esc(t("Your choices"))}</span> <span class="sub" data-fn-summary></span></summary>
    ${fn.formHtml(data, data.prefill, { fields, prefix: "panel" })}</details>`;
  const summary = host.querySelector("[data-fn-summary]");
  const show = (a) => { summary.textContent = fn.formSummary(data, a); };
  if (!host.dataset.bound) {
    host.dataset.bound = "1";
    host.addEventListener("click", (event) => {
      if (event.target.closest?.("[data-chat-fn-close]")) closePanel();
    });
  }
  show(fn.bindForm(host, data, { prefix: "panel", base: data.prefill, say, changed: show }));
  panel = { data, read: (root) => fn.readAnswers(root, data, "panel", data.prefill) };
  host.hidden = false;
  const input = dialog.querySelector("#chat-input");
  input.placeholder = t("Anything else? For example: no pool on Fridays.");
  host.querySelector("[data-chips] button")?.focus();
}

function closePanel() {
  const host = dialog.querySelector("[data-chat-fn-panel]");
  panel = null;
  host.hidden = true;
  host.replaceChildren();
  dialog.querySelector("#chat-input").placeholder = t("Ask your AI coach");
  dialog.querySelector("#chat-input").focus();
}

async function stop() {
  if (!state?.running) return;
  try {
    await post(`chat/messages/${state.running}/stop`);
    say(t("Stopping…"));
  } catch (error) {
    say(t(error.message || "This part could not load right now."));
  }
}

async function undoChange(button) {
  button.disabled = true;
  try {
    await post(`plan_chat_changes/${button.dataset.chatUndo}/undo`);
    button.replaceWith(el("span", "chip", t("Undone")));
  } catch (error) {
    button.disabled = false;
    say(t(error.message || "This part could not load right now."));
  }
}

// A page's request block (#382 step 3b): open the chat and send its words and form.
export async function askChat(from, { text = "", form = null } = {}) {
  await openChat(from);
  if (!dialog.querySelector("[data-chat-form]").hidden) await sendMessage(text, form);
}

// A concept kept before: open the chat with the function active on it and show its card at
// the end (no model call); an answer in words reworks it.
export async function showConcept(from, id, conceptId) {
  await openChat(from);
  try {
    await post("chat/function", { function: id, concept_id: conceptId });
    const { data } = await get(`chat/concepts/${conceptId}`);
    const { cardNode } = await import("./chat_function.js");
    const log = dialog.querySelector("[data-chat-log]");
    const wrap = el("div", "chat-msg chat-coach chat-card-shown");
    wrap.append(cardNode(data.concept, { onDone: say }));
    log.append(wrap);
    toBottom();
    wrap.querySelector("button")?.focus();
  } catch (error) {
    say((await import("./chat_function.js")).errorText(error));
  }
}

// Open the chat (from the header button). Focus goes to the message field.
export function openChat(from) {
  opener = from || opener;
  dialog = dialog || build();
  label();
  if (!dialog.open) dialog.showModal();
  markOpen(true);
  fit();
  window.visualViewport?.addEventListener("resize", fit);
  window.visualViewport?.addEventListener("scroll", fit);
  return load().then(() => {
    const input = dialog.querySelector("#chat-input");
    if (!dialog.querySelector("[data-chat-form]").hidden) input.focus();
    else dialog.querySelector("[data-chat-close]").focus();
  });
}
