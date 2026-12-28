// The chat with the AI coach (#382 step 3a): one window, the same on every page. It opens as
// an overlay from the button in the header; the page stays underneath and closing returns
// to it with nothing lost. One template, made once per page load: the message field is
// never drawn again (on a phone the keyboard would close), and what you type stays on this
// device until you send it, also when you close the window, change page or leave the app.
// The answer streams in (server-sent events); a closed page loses nothing: the turn runs on
// and its answer is there when you open the chat again.
// Functions (#382 step 3b, chat_function.js): the AI coach recognises "make my plan" from the
// athlete's words; a page's request block sends its form here (askChat); a question of the AI coach shows its form fields
// under the answer; a result shows as a card with Doorvoeren and Concept.
// Photos and files (#1014, chat_files.js): the plus next to Send, what waits above the message
// field, and the second tab with the files of every conversation.
// Extra sessions (#382 step 3c): the same window, made once per session in a page of its own
// (mountChat); the overlay is always the main session. One component, so a change to the
// chat is made here once.
import { askCards } from "./ask_card.js";
import { ApiError, get, post, url } from "./api.js";
import { esc, userDateTime } from "./format.js";
import { chipValues, chipsHtml, toggleChip } from "./chips.js";
import { changesNode, isTyped } from "./chat_changes.js";
import { fallbackHtml } from "./model_fallback.js";
import { hydratePublish, offerOpen } from "./publish_card.js";
import { hydrateEquipment } from "./equipment_card.js";
import { hydrateTexts } from "./texts_card.js";
import { chatTabs, fileField, fileList, messageFiles, openFile, problemText, removedLine } from "./chat_files.js";
import { chatFiles } from "./chat_files_api.js";
import { renderIntro } from "./chat_intro.js";
import { fullAiMark } from "./full_ai_mark.js";
import { N, t } from "./i18n.js";
import { isStructured, richTextHtml } from "./rich_text.js";
import { SHARED, currentAthlete } from "./session_state.js";
import { bindSpeech, readButton } from "./speech_chat.js";

const DRAFT_KEY = "vibesynergy-chat-draft";
const OPEN_KEY = "vibesynergy-chat-open"; // app.js reopens the chat after a reload
const MAX_CHARS = 4000;
const NEAR_BOTTOM = 80;
const OLDER_AT = 40;
// An AI agent answers the main chat (#844): how often the open chat looks for news, while a
// message waits for its answer and otherwise.
const NEWS_WAITING_MS = 4000;
const NEWS_IDLE_MS = 30000;

// What the AI coach is doing, per tool, in plain words (first match wins).
const DOING = [
  [/^chat_plan_model$/, N("Looking further into this")],
  [/^chat_workout_save$/, N("Saving the workout")],
  [/^chat_texts_propose$/, N("Writing the text")],
  [/^chat_equipment_form$/, N("Looking at your plan")],
  [/^chat_app_do$/, N("Doing this in the app")],
  [/^vibesynergy_plan_concept|^chat_function_/, N("Working on your plan")],
  [/^vibesynergy_plan_(session_set|session_move|session_skip|week_set|target_set|revision_revert)$/, N("Changing your plan")],
  [/^vibesynergy_chat_file$/, N("Looking at your file")],
  [/^vibesynergy_plan_settings_set$/, N("Changing your plan settings")],
  [/^vibesynergy_(race|event)_(add|update|delete|revert|set_priority)$/, N("Changing your races and events")],
  [/^vibesynergy_kb_(propose_change|upsert)$/, N("Changing the knowledge base")],
  [/^vibesynergy_coach_memory_write$/, N("Noting this in the AI coach's memory")],
  [/^vibesynergy_kb_|^vibesynergy_coach_(handbook|prompt|state)$|^vibesynergy_exercises$/, N("Reading the knowledge base")],
  [/^vibesynergy_(plan|week|calendar|workout_library|races|events|limits)/, N("Looking at your plan")],
  [/^vibesynergy_(activit|intervals|compare|similar|bests|training|volume|intensity|distribution)/, N("Looking at your training")],
  [/^vibesynergy_(sleep|recovery|today|day|notes|injuries|body|blood|checkin|baselines|trend|fitness)/, N("Looking at your recovery and diary")],
];
// A restart of the app interrupted the answer at a safe point (#422): what it made is kept,
// and a function the athlete started goes on below by itself, once.
const RESTART_KEPT = N("A restart of the app interrupted this answer. What I did so far is kept; ask me to go on.");
const RESTART_RESUMED = N("A restart of the app interrupted this answer. What I did so far is kept and I go on below.");
const NOTES = {
  max_rounds: N("I stopped here: this answer reached its step limit. Ask me to go on."),
  max_output: N("I stopped here: this answer reached its length limit. Ask me to go on."),
  max_input: N("I stopped here: this answer read as much as one answer may. Ask me to go on."),
  loop: N("I stopped here: I was going round in circles. What I did so far is kept; ask me to go on or put it differently."),
  context_full: N("I stopped here: this answer got too long to keep in mind at once. What I did so far is kept; ask me to go on."),
  monthly_cap: N("The AI coach reached its monthly limit, so this answer stopped."),
  stopped: N("Stopped."),
  error: N("The AI coach could not answer. Try again."),
  interrupted: N("This answer was cut off when the server restarted. Try again."),
  restart: RESTART_KEPT,
  restart_kept: RESTART_KEPT,
  restart_resumed: RESTART_RESUMED,
};
const PLAN_PARTIAL_RESUMED = N("The concept has {written} of {weeks} weeks so far.");
const RESUMED_TURN = N("Going on by itself after the restart.");

// A turn stopped (#382 step 3c) while the plan was not whole yet: why, and how far it got.
const PLAN_PARTIAL = N("The plan is not finished: the concept has {written} of {weeks} weeks; {missing} still missing. What I wrote is kept; ask me to go on and I finish it.");

function noteText(note) {
  const partial = /^plan_partial:(\d+):(\d+)(?::(.*))?$/.exec(note || "");
  if (partial) {
    const [written, weeks] = [Number(partial[1]), Number(partial[2])];
    const why = NOTES[partial[3]] ? `${t(NOTES[partial[3]])} ` : "";
    if (partial[3] === "restart_resumed") return why + t(PLAN_PARTIAL_RESUMED, { written, weeks });
    return why + t(PLAN_PARTIAL, { written, weeks, missing: weeks - written });
  }
  return NOTES[note] ? t(NOTES[note]) : "";
}

const FUNCTION_TITLES = { plan: N("Make my plan"), daily: N("Today's advice"), session: N("Change a planned session"), activity: N("Feedback on an activity"), week: N("Review the week"), threshold: N("Plan a threshold test"), diary: N("Talk about a diary note"), race: N("Adjust the plan to a race change"), workout: N("Make or adjust a workout"), texts: N("Texts") };

function doing(tool) {
  const found = DOING.find(([pattern]) => pattern.test(tool));
  return found ? found[1] : N("Looking at your data");
}

// What you type stays on this device until you send it: one draft per session.
function draftKey(session) {
  return session ? `${DRAFT_KEY}-${session}` : DRAFT_KEY;
}

// A share link in the same tab is not the athlete: it sees no draft and leaves none.
const keeps = () => currentAthlete() !== SHARED;

function readDraft(session) {
  if (!keeps()) return "";
  try {
    return localStorage.getItem(draftKey(session)) || "";
  } catch {
    return "";
  }
}

function keepDraft(session, text) {
  if (!keeps()) return;
  try {
    if (text) localStorage.setItem(draftKey(session), text);
    else localStorage.removeItem(draftKey(session));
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

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// The window's parts; `ids` keeps its element ids unique when the overlay and a session's
// page are both in the document. The overlay has its own head with Close.
function frameHtml(ids, { head }) {
  return `<div class="chat-frame">
    ${head ? `<div class="chat-head"><h2 id="${ids}-title"></h2><span class="chat-mode" data-chat-mode></span><button class="btn" type="button" data-chat-close></button></div>` : ""}
    <div data-chat-tabs></div>
    <div class="chat-log" id="${ids}-files" data-chat-files tabindex="0" hidden></div>
    <div class="chat-talk" id="${ids}-talk">
    <div class="chat-log" data-chat-log role="log" aria-live="off" tabindex="0"></div>
    <div class="chat-state" data-chat-state hidden></div>
    <div data-chat-live></div>
    <form class="chat-form" data-chat-form novalidate>
      <div id="${ids}-waiting" data-chat-waiting hidden></div>
      <label class="visually-hidden" for="${ids}-input" data-chat-label></label>
      <textarea id="${ids}-input" class="chat-input" data-chat-input rows="2" maxlength="${MAX_CHARS}" autocomplete="off"></textarea>
      <div class="chat-actions">
        <div data-chat-plus></div>
        <div data-chat-mic hidden></div>
        ${head ? "" : `<span class="chat-mode" data-chat-mode></span>`}
        <p class="sub chat-status" data-chat-status role="status" aria-live="polite"></p>
        <button class="btn" type="button" data-chat-stop hidden></button>
        <button class="btn primary" type="submit" data-chat-send></button>
      </div>
    </form>
    </div>
  </div>`;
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

function nearBottom(log) {
  return log.scrollHeight - log.scrollTop - log.clientHeight < NEAR_BOTTOM;
}

function messageNode(message, files) {
  const mine = message.role === "user";
  const node = el("article", `chat-msg ${mine ? "chat-mine" : "chat-coach"}`);
  node.dataset.chatId = String(message.id);
  node.dataset.chatSeq = String(message.seq);
  node.append(el("h3", "visually-hidden", mine ? t("You") : t("AI coach")));
  const sent = messageFiles(message.files, files);
  if (sent && mine) node.append(sent);
  // A turn that went on by itself after a restart: its own line, not the note to the AI coach.
  if (!mine && message.status !== "running" && isStructured(message.text || "")) {
    // An answer in the card notation (#501): escaped, then blocks; a plain answer stays text.
    const card = el("div", "chat-rich");
    card.innerHTML = richTextHtml(message.text, { level: 4 });
    node.append(card);
  } else {
    const words = el("p", "chat-text", mine && message.form?.resume_of ? t(RESUMED_TURN) : message.text || "");
    words.hidden = mine && !words.textContent; // only a photo or file was sent
    node.append(words);
  }
  if (sent && !mine) node.append(sent); // a file the AI coach made
  const doingLine = el("p", "sub chat-doing");
  doingLine.hidden = true;
  node.append(doingLine);
  if (mine && message.form?.function) {
    node.append(el("p", "sub chat-meta", t("With your choices for “{title}”", { title: t(FUNCTION_TITLES[message.form.function] || message.form.function) })));
  }
  const changes = changesNode(message.changes);
  if (changes) node.append(changes);
  for (const [index, item] of (message.tools || []).entries()) {
    if (!item.ok) continue;
    if (item.result?.kind === "activity_texts") {
      const slot = el("div", "chat-texts-slot");
      slot.dataset.chatTexts = JSON.stringify(item.result);
      node.append(slot);
    } else if (item.result?.kind === "equipment") {
      const slot = el("div", "chat-equipment-slot");
      slot.dataset.chatEquipment = JSON.stringify({ change: { ...item.result.change, ...item.result.saved }, message: message.id, index });
      node.append(slot);
    } else if (item.result?.kind === "chart") {
      const slot = el("div", "chat-chart-slot");
      slot.dataset.chatChart = JSON.stringify(item.result);
      node.append(slot);
    } else if (item.result?.kind === "part") {
      const slot = el("div", "chat-part-slot");
      slot.dataset.chatPart = JSON.stringify(item.result);
      slot.dataset.place = `${message.id}-${index}`; // the same after every opening of the chat
      node.append(slot);
    } else if (item.result?.kind === "exercises") {
      const slot = el("div", "chat-exercises-slot");
      slot.dataset.chatExercises = JSON.stringify(item.result);
      node.append(slot);
    } else if (item.result?.concept_id) {
      const slot = el("div", "chat-card-slot");
      slot.dataset.chatCard = String(item.result.concept_id);
      node.append(slot);
    } else if (item.form?.fields?.length || item.form?.questions?.length) {
      const slot = el("div", "chat-ask-slot");
      slot.dataset.chatAsk = JSON.stringify(item.form);
      node.append(slot);
    }
  }
  // Shown by the app itself, without the AI coach (#1053): one tap asks him about it.
  if ((message.tools || []).some((item) => item.app)) {
    const row = el("p", "chat-part-ask");
    const button = el("button", "btn small", t("What does this say?"));
    button.type = "button";
    button.dataset.chatAbout = "";
    row.append(button);
    node.append(row);
  }
  // The last preview of a place is the one the question is about.
  const offers = new Map((message.tools || []).filter((i) => i.ok && i.publish).map((i) => [i.publish.destination, i.publish]));
  for (const offer of offerOpen(message) ? offers.values() : []) {
    const slot = el("div", "chat-publish-slot");
    slot.dataset.chatPublish = JSON.stringify(offer);
    node.append(slot);
  }
  if (message.role !== "user") node.append(...askCards(message.tools));
  // The provider failed and the fallback model answered (#1062).
  for (const item of message.tools || []) {
    if (!item.fallback) continue;
    const said = el("div", "sub chat-note");
    said.innerHTML = fallbackHtml(item.fallback, "chat-fallback");
    node.append(said);
  }
  if (!mine && noteText(message.note)) node.append(el("p", "sub chat-note", noteText(message.note)));
  if (!mine && message.status === "running" && !message.text) {
    doingLine.hidden = false;
    doingLine.textContent = t("Thinking…");
  }
  const read = readButton(message);
  if (read) node.append(read);
  if (message.at) node.append(el("p", "sub chat-meta", userDateTime(message.at)));
  return node;
}

function pageContext() {
  const heading = document.querySelector("#view h1, #view h2");
  return { hash: location.hash || "#/", title: (heading?.textContent || "").trim().slice(0, 160) };
}

// One chat window over one session (`session`: an extra session's id; null: the main one).
// `root` holds the window; `close` (the overlay only) closes it when a link is followed.
function createView(root, { session = null, ids = "chat", head = false, close = null } = {}) {
  let state = null; // {running, firstSeq, hasMore, loading, source}
  const q = (selector) => root.querySelector(selector);
  const params = (more = {}) => (session ? { ...more, session } : more);
  // The last answer he can see here: a yes to publish or carry out something is one to that
  // answer, not to a newer one from another device.
  const seen = () => {
    const id = [...log.querySelectorAll(".chat-coach[data-chat-id]")].at(-1)?.dataset.chatId;
    return id ? { seen: id } : {};
  };
  const withSession = (body) => (session ? { ...body, session_id: session } : body);
  // The form fields' ids: the overlay's as they were, a session page's with its own start.
  const pre = ids === "chat" ? "" : `${ids}-`;

  root.innerHTML = frameHtml(ids, { head });
  const input = q("[data-chat-input]");
  input.value = readDraft(session);
  input.addEventListener("input", () => keepDraft(session, input.value));
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      q("[data-chat-form]").requestSubmit();
    }
  });
  q("[data-chat-form]").addEventListener("submit", (event) => {
    event.preventDefault();
    send();
  });
  q("[data-chat-stop]").addEventListener("click", stop);
  const log = q("[data-chat-log]");
  // Where the conversation was: a panel that is hidden forgets it.
  let place = { top: 0, end: true };
  log.addEventListener("scroll", () => {
    if (!log.clientHeight) return; // the other tab is open
    place = { top: log.scrollTop, end: nearBottom(log) };
    if (log.scrollTop < OLDER_AT) older();
  });

  const store = chatFiles(session);
  const field = fileField({
    host: q("[data-chat-waiting]"),
    plusHost: q("[data-chat-plus]"),
    store,
    say,
    photos: () => (state?.photos === false ? t("Your AI model cannot look at photos. You can choose another one in the settings of the AI coach.") : ""),
  });
  const files = { store, open: showFile };
  const texts = new Map(); // message id -> its text, for reading aloud
  const speech = bindSpeech({
    root,
    input,
    host: q("[data-chat-mic]"),
    log,
    say,
    keep: (text) => keepDraft(session, text),
    messageText: (id) => texts.get(id),
    liveHost: q("[data-chat-live]"),
    session,
    agent: () => Boolean(state?.agent),
    // A question said in a live conversation (#1048): a message like a typed one.
    ask: async (text) => {
      if (state?.running) return "busy";
      const taken = await sendMessage(text.slice(0, MAX_CHARS), null, { alone: true, live: true });
      return taken === true ? "answer" : taken || "failed";
    },
  });
  const list = fileList(q("[data-chat-files]"), files);
  const tabs = chatTabs(q("[data-chat-tabs]"), {
    ids,
    panels: { talk: q(`#${ids}-talk`), files: q("[data-chat-files]") },
    show: (id) => {
      if (id === "files") list.load();
      else if (place.end) toBottom();
      else log.scrollTop = place.top;
    },
  });

  function showFile(file, from) {
    const insert = async () => {
      field.set(await store.putIn(file.id));
      tabs.pick("talk");
      input.focus();
    };
    openFile(file, { store, from, insert: q("[data-chat-form]").hidden ? null : insert, removed });
  }

  // Gone everywhere: from the list, the message field and the messages on the screen.
  function removed(file) {
    for (const node of log.querySelectorAll(`[data-chat-file="${file.id}"]`)) node.replaceWith(removedLine(file));
    if (!q("[data-chat-files]").hidden) list.load();
    field.load().catch(() => {});
  }

  log.addEventListener("click", (event) => {
    // A link in an answer (an undo, a proposal) leads to its page: the overlay steps aside.
    const link = event.target.closest?.("a[href^='#/']");
    if (link && close) close({ same: link.getAttribute("href") === location.hash });
    if (event.target.closest?.("[data-chat-about]")) sendMessage(t("What does this say about me, and what should I do with it?"), null, { alone: true });
    const undo = event.target.closest?.("[data-chat-undo]");
    if (undo) undoChange(undo);
    const undoAll = event.target.closest?.("[data-chat-undo-all]");
    if (undoAll) undoEverything(undoAll);
    const answer = event.target.closest?.("[data-chat-ask-send]");
    if (answer) sendAsked(answer);
  });

  function label() {
    if (head) q(`#${ids}-title`).textContent = t("AI coach");
    if (head) q("[data-chat-close]").textContent = t("Close");
    q("[data-chat-label]").textContent = t("Your message to the AI coach");
    input.placeholder = t("Ask your AI coach");
    q("[data-chat-send]").textContent = t("Send");
    q("[data-chat-stop]").textContent = t("Stop");
    log.setAttribute("aria-label", t("Conversation with the AI coach"));
  }

  function say(text) {
    q("[data-chat-status]").textContent = text || "";
  }

  function toBottom() {
    log.scrollTop = log.scrollHeight;
  }

  function drawState(data) {
    const box = q("[data-chat-state]");
    const form = q("[data-chat-form]");
    // Full AI mode (#844): a quiet icon in the head, or next to + without a head.
    const mark = data.full_ai && data.full_ai !== "off" ? fullAiMark(data.full_ai) : null;
    q("[data-chat-mode]").replaceChildren(...(mark ? [mark] : []));
    if (!data.state) {
      // The athlete's own AI agent answers here (#643): a quiet note, the form stays open.
      const line = el("p", "sub", data.agent ? t("Your own AI agent answers here.") : "");
      box.replaceChildren(...(line.childNodes.length ? [line] : []));
      box.hidden = !line.childNodes.length;
      form.hidden = false;
      return;
    }
    const text = data.state === "budget" ? t("The AI coach reached its monthly limit.") : t("An AI coach is needed for the chat.");
    const p = el("p", "notice", `${text} `);
    const link = el("a", null, data.state === "budget" ? t("Raise the limit") : t("Set up the AI coach"));
    link.href = data.settings_link || "#/coach/settings";
    p.append(link);
    box.replaceChildren(p);
    box.hidden = false;
    form.hidden = true;
  }

  function drawMessages(messages, { prepend = false } = {}) {
    for (const message of messages) texts.set(String(message.id), message.text || "");
    const nodes = messages.map((message) => messageNode(message, files));
    if (prepend) {
      const before = log.scrollHeight;
      log.prepend(...nodes);
      log.scrollTop += log.scrollHeight - before;
    } else {
      log.append(...nodes);
    }
    if (!log.children.length) {
      // The introduction with example questions (#403), in every session's empty log.
      log.append(renderIntro(q("[data-chat-form]").hidden ? null : q("[data-chat-input]")));
    }
    hydrate();
  }

  // The result cards and the coach's questions: a card shows on the newest answer that
  // showed that concept (an older one says where it is); a question's form only on the last
  // message.
  async function hydrate() {
    // The chart code is only fetched for a chat that has a chart.
    if (log.querySelector("[data-chat-chart]:not([data-seen])")) {
      import("./chat_chart.js").then(({ hydrateCharts }) => hydrateCharts(log)).catch((error) => console.error("Chart failed to load", error));
    }
    if (log.querySelector("[data-chat-part]:not([data-seen])")) {
      import("./chat_parts.js").then(({ hydrateParts }) => hydrateParts(log)).catch((error) => console.error("Part failed to load", error));
    }
    if (log.querySelector("[data-chat-exercises]:not([data-seen])")) {
      import("./chat_exercises.js").then(({ hydrateExercises }) => hydrateExercises(log)).catch((error) => console.error("Exercises failed to load", error));
    }
    await Promise.all([hydrateTexts(log, { onDone: say }), hydratePublish(log)]);
    await hydrateEquipment(log, { onDone: say });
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
        slot.replaceChildren(cardNode(data.concept, { onDone: say, session }));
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
      if (ask.questions?.length) slot.append(questionsNode(ask.questions));
      if (!ask.fields?.length) continue;
      try {
        const data = await loadForm(ask.function, session);
        if (data.state) continue;
        const box = el("div", "chat-ask");
        box.dataset.function = ask.function;
        box.innerHTML = `${formHtml(data, data.prefill, { fields: ask.fields, prefix: `${pre}ask` })}<p class="actions"><button class="btn primary" type="button" data-chat-ask-send>${esc(t("Send my answers"))}</button></p>`;
        slot.append(box);
        bindForm(box, data, { prefix: `${pre}ask`, base: data.prefill, say });
        box.formData = data;
      } catch {
        // the athlete answers in words
      }
    }
  }

  // A push about one message (#844) opens the chat at its first line; an older message that
  // is not on the newest page leaves the chat at the end, as always.
  function showMessage(id) {
    const node = answerNode(id);
    if (node) log.scrollTop += node.getBoundingClientRect().top - log.getBoundingClientRect().top;
  }

  // The agent writes its answer outside this page, so an open chat looks for it. "Seen" shows
  // under your last message once the agent has it.
  let newsTimer = null;

  function lastMessage() {
    return [...log.querySelectorAll("[data-chat-seq]")].at(-1);
  }

  function drawSeen(seen) {
    q(".chat-seen")?.remove();
    const last = lastMessage();
    if (seen && last?.classList.contains("chat-mine")) last.append(el("p", "sub chat-seen", t("Seen")));
  }

  function watchNews() {
    clearTimeout(newsTimer);
    if (!state?.agent) return;
    const waits = lastMessage()?.classList.contains("chat-mine");
    newsTimer = setTimeout(readNews, waits ? NEWS_WAITING_MS : NEWS_IDLE_MS);
  }

  async function readNews() {
    const shown = root.isConnected && (root.tagName !== "DIALOG" || root.open);
    if (!shown) return; // opening the chat loads it again
    if (!document.hidden) {
      try {
        const { data } = await get("chat/news", { after: Number(lastMessage()?.dataset.chatSeq || 0) });
        const known = Number(lastMessage()?.dataset.chatSeq || 0);
        const fresh = data.messages.filter((message) => message.seq > known);
        if (fresh.length) {
          const stick = nearBottom(log);
          q(".chat-empty")?.remove();
          drawMessages(fresh);
          if (stick) toBottom();
          say(fresh.at(-1).role === "user" ? "" : t("The AI coach answered."));
          root.dispatchEvent(new CustomEvent("chat-answered"));
        }
        drawSeen(data.seen);
      } catch {
        // the next look tries again
      }
    }
    watchNews();
  }

  async function load({ at = null } = {}) {
    log.replaceChildren(el("p", "sub", t("Loading…")));
    closeStream();
    try {
      const { data } = await get("chat", params());
      state = { running: data.running, firstSeq: data.messages[0]?.seq ?? null, hasMore: data.has_more, loading: false, source: null, agent: data.agent, photos: data.photos };
      log.replaceChildren();
      drawState(data);
      drawMessages(data.messages);
      toBottom();
      if (at) showMessage(at);
      if (data.running) follow(data.running);
      setBusy(Boolean(data.running));
      const last = data.messages.at(-1);
      if (!data.running) speech.reloaded(last && last.role !== "user" ? last : null);
      drawSeen(data.seen);
      watchNews();
      field.load().catch((error) => say(problemText(error)));
      return data;
    } catch (error) {
      log.replaceChildren(el("p", "notice error", t(error.message || "This part could not load right now.")));
      return null;
    }
  }

  async function older() {
    if (!state || state.loading || !state.hasMore || state.firstSeq === null) return;
    state.loading = true;
    try {
      const { data } = await get("chat/messages", params({ before: state.firstSeq }));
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
    q("[data-chat-stop]").hidden = !busy;
  }

  // Until the app answers again, at most a minute; `waiting` once, when it does not at first.
  async function appAnswers(waiting) {
    for (let tries = 0; tries < 30; tries += 1) {
      const up = await fetch("version", { cache: "no-store" }).then((r) => r.ok, () => false);
      if (up) return;
      if (!tries) waiting();
      await new Promise((resolve) => setTimeout(resolve, 2000));
    }
  }

  function closeStream() {
    state?.source?.close();
    if (state) state.source = null;
  }

  function answerNode(id) {
    return q(`[data-chat-id="${id}"]`);
  }

  // Follow one answer as it is written: text, what the AI coach is doing, then the result.
  function follow(id) {
    closeStream();
    state.running = id;
    const source = new EventSource(url(`chat/messages/${id}/stream`));
    state.source = source;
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
        texts.set(String(message.id), message.text || "");
        node.replaceWith(messageNode(message, files));
        hydrate().then(() => { if (stick) toBottom(); });
        if (stick) toBottom();
      }
      setBusy(false);
      root.dispatchEvent(new CustomEvent("chat-answered"));
      say(message?.status === "done" ? t("The AI coach answered.") : noteText(message?.note));
      speech.answered(message);
    });
    source.addEventListener("error", () => {
      // The browser tries again by itself; a closed stream means that the turn is over, or
      // that the app restarts and something in front of it answered: wait, then read it.
      if (source.readyState === EventSource.CLOSED && state.source === source) {
        state.source = null;
        const mine = state;
        appAnswers(() => say(t("The app restarts. Your answer follows in a moment."))).then(() => {
          if (state === mine && !state.source) load();
        });
      }
    });
  }

  async function send() {
    const text = input.value.trim();
    if (!text && !field.files().length && !field.busy()) {
      say(t("Write a message first."));
      return;
    }
    speech.sending();
    if (await sendMessage(text)) {
      speech.sent();
      input.value = "";
      keepDraft(session, "");
    }
  }

  // Send a message (with a function's form) and follow the answer. True when it was taken.
  // What waits in the message field goes with it, but not with words from elsewhere on the
  // page (`alone`): the athlete did not see them together.
  async function sendMessage(text, form = null, { alone = false, show = null, live = false } = {}) {
    if (state?.running) {
      say(t("The AI coach is still answering. Wait for it, or stop it."));
      return false;
    }
    if (!alone && field.busy()) {
      say(t("Your file is still being added. Send it in a moment."));
      return false;
    }
    const going = alone ? [] : field.files().map((file) => file.id);
    const button = q("[data-chat-send]");
    button.disabled = true;
    say(t("Sending…"));
    try {
      const { data } = await post("chat/messages", withSession({ text, page: { ...pageContext(), ...seen(), ...(live ? { spoken: "live" } : {}) }, ...(form ? { form } : {}), ...(show ? { show } : {}), ...(going.length ? { files: going } : {}) }));
      say("");
      if (going.length) field.set(field.files().filter((file) => !going.includes(file.id)));
      q(".chat-empty")?.remove();
      for (const old of root.querySelectorAll(".chat-ask")) old.remove();
      if (state && state.firstSeq === null) state.firstSeq = data.message.seq;
      if (!data.answer) {
        // Your own AI agent answers (#643): nothing runs here; its answer shows when it is written.
        drawMessages([data.message]);
        toBottom();
        say(t("Your own AI agent answers here."));
        watchNews();
        root.dispatchEvent(new CustomEvent("chat-sent", { detail: data }));
        return "elsewhere";
      }
      drawMessages([data.message, data.answer]);
      toBottom();
      if (data.answer.status === "done") {
        // The app showed it by itself (#1053): there is no turn to follow.
        speech.answered(data.answer);
        root.dispatchEvent(new CustomEvent("chat-sent", { detail: data }));
        return true;
      }
      setBusy(true);
      follow(data.answer.id);
      root.dispatchEvent(new CustomEvent("chat-sent", { detail: data }));
      return true;
    } catch (error) {
      if (error instanceof ApiError && error.code === "busy") say(t("The AI coach is still answering. Wait for it, or stop it."));
      else if (error instanceof ApiError && (error.code === "off" || error.code === "budget")) load();
      else if (error instanceof ApiError && error.code === "gone") {
        say(problemText(error));
        field.load().catch(() => {});
      } else if (form) say((await import("./chat_function.js")).errorText(error));
      else say(t(error.message || "This part could not load right now."));
      return false;
    } finally {
      button.disabled = false;
    }
  }

  // The AI coach's own questions (#465): a few short questions with options (chips), under
  // its answer; the answers go back as his message, with what he typed in the message field.
  function questionsNode(questions) {
    const box = el("div", "chat-ask chat-questions");
    questions.forEach((q, n) => {
      const values = q.options.map((o) => [o, o, o]);
      box.insertAdjacentHTML("beforeend", chipsHtml(`${pre}q${n}`, [], { legend: q.question, none: null, values, single: !q.many }));
    });
    box.insertAdjacentHTML("beforeend", `<p class="actions"><button class="btn primary" type="button" data-chat-questions-send>${esc(t("Send my answers"))}</button></p>`);
    box.addEventListener("click", (event) => {
      if (toggleChip(event, say)) return;
      if (event.target.closest?.("[data-chat-questions-send]")) sendQuestions(box, questions);
    });
    return box;
  }

  async function sendQuestions(box, questions) {
    const lines = questions
      .map((q, n) => ({ q, picked: chipValues(box, `${pre}q${n}`) }))
      .filter((a) => a.picked.length)
      .map((a) => `${a.q.question} ${a.picked.join(", ")}`);
    const words = input.value.trim();
    if (!lines.length && !words) {
      say(t("Pick an answer or write one first."));
      return;
    }
    if (await sendMessage([...lines, words].filter(Boolean).join("\n"))) {
      input.value = "";
      keepDraft(session, "");
    }
  }

  // The answers to the AI coach's questions under its answer.
  async function sendAsked(button) {
    const box = button.closest(".chat-ask");
    const { readAnswers, settled } = await import("./chat_function.js");
    await settled(box);
    const asked = readAnswers(box, box.formData, `${pre}ask`, {});
    const text = [asked.request, input.value.trim()].filter(Boolean).join("\n");
    if (await sendMessage(text || t("Here are my answers."), { function: box.dataset.function, answers: asked })) {
      input.value = "";
      keepDraft(session, "");
    }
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

  // Undo one or more plan changes (newest first, so the state before the answer comes back).
  async function undoIds(ids) {
    for (const id of ids) await (isTyped(id) ? post("manual/undo", { id }) : post(`plan_chat_changes/${id}/undo`));
    root.dispatchEvent(new CustomEvent("chat-answered")); // the overview beside it reads again
  }

  async function undoChange(button) {
    button.disabled = true;
    try {
      await undoIds(button.dataset.chatUndo.split(","));
      button.replaceWith(el("span", "chip", t("Undone")));
    } catch (error) {
      button.disabled = false;
      say(t(error.message || "This part could not load right now."));
    }
  }

  // "Undo everything from this answer": one confirmation, then every change of the answer.
  async function undoEverything(button) {
    const ids = button.dataset.chatUndoAll.split(",");
    if (!window.confirm(t("Undo {n} changes from this answer?", { n: ids.length }))) return;
    button.disabled = true;
    try {
      await undoIds(ids);
      const fold = button.closest(".chat-changes-fold");
      for (const own of fold.querySelectorAll("[data-chat-undo]")) own.replaceWith(el("span", "chip", t("Undone")));
      button.remove();
    } catch (error) {
      button.disabled = false;
      say(t(error.message || "This part could not load right now."));
    }
  }

  // A concept kept before: the function active on it in this session and its card at the
  // end (no model call); an answer in words reworks it.
  async function showConcept(id, conceptId) {
    try {
      await post("chat/function", withSession({ function: id, concept_id: conceptId }));
      const { data } = await get(`chat/concepts/${conceptId}`);
      const { cardNode } = await import("./chat_function.js");
      const wrap = el("div", "chat-msg chat-coach chat-card-shown");
      wrap.append(cardNode(data.concept, { onDone: say, session }));
      log.append(wrap);
      toBottom();
      wrap.querySelector("button")?.focus();
    } catch (error) {
      say((await import("./chat_function.js")).errorText(error));
    }
  }

  // The focus after opening: the message field, or the way to set up the AI coach.
  function focus() {
    if (!q("[data-chat-form]").hidden) input.focus();
    else (q("[data-chat-state] a") || q("[data-chat-close]"))?.focus();
  }

  return {
    load,
    label,
    focus,
    talk: () => tabs.pick("talk"),
    sendMessage,
    showConcept,
    formShown: () => !q("[data-chat-form]").hidden,
    leave: speech.leave,
    destroy: () => {
      speech.destroy();
      clearTimeout(newsTimer);
      closeStream();
    },
  };
}

// --- the overlay: always the main session ---------------------------------------------------

let dialog = null;
let main = null; // the main session's view in the overlay
let opener = null;
let followed = null; // a link closed the chat: its page's heading gets the focus

// The window fits the part of the screen above the phone's keyboard: the visible part's
// height and where it starts (the page may scroll under an open keyboard).
export function fitTo(node) {
  const viewport = window.visualViewport;
  if (!node || !viewport?.height) return;
  node.style.setProperty("--chat-height", `${Math.round(viewport.height)}px`);
  node.style.setProperty("--chat-top", `${Math.round(viewport.offsetTop)}px`);
}
const fit = () => fitTo(dialog);

function build() {
  const node = document.createElement("dialog");
  node.className = "chat-dialog";
  node.setAttribute("aria-labelledby", "chat-title");
  document.body.append(node);
  main = createView(node, {
    ids: "chat",
    head: true,
    close: (where) => {
      // Said now: by the time the window has closed the address has changed already.
      followed = where;
      node.close();
    },
  });
  node.querySelector("[data-chat-close]").addEventListener("click", () => node.close());
  for (const part of ["[data-chat-state]", "[data-chat-mode]"]) {
    node.querySelector(part).addEventListener("click", (event) => {
      if (event.target.closest?.("a")) node.close();
    });
  }
  node.addEventListener("close", () => {
    markOpen(false);
    main.leave();
    window.visualViewport?.removeEventListener("resize", fit);
    window.visualViewport?.removeEventListener("scroll", fit);
    if (followed) focusHeading(followed);
    else opener?.focus();
    followed = null;
  });
  return node;
}

// A page's request block (#382 step 3b): open the chat and send its words and form. True
// once the message went out; false when it did not (no AI coach set up: the chat then shows
// the notice with the link to set it up), so the caller keeps the words.
export async function askChat(from, { text = "", form = null } = {}) {
  await openChat(from);
  if (!main.formShown()) return false;
  return main.sendMessage(text, form, { alone: true });
}

// A concept kept before: open the chat with the function active on it and show its card at
// the end (no model call); an answer in words reworks it.
export async function showConcept(from, id, conceptId) {
  await openChat(from);
  await main.showConcept(id, conceptId);
}

// Open the chat (from the header button). Focus goes to the message field.
export function openChat(from) {
  opener = from || opener;
  dialog = dialog || build();
  main.label();
  main.talk();
  if (!dialog.open) dialog.showModal();
  markOpen(true);
  fit();
  window.visualViewport?.addEventListener("resize", fit);
  window.visualViewport?.addEventListener("scroll", fit);
  return main.load().then(() => main.focus());
}

// A session in a page of its own (#382 step 3c; null: the main one, #464): the same window in `host`. Returns
// its view (`load`, `focus`, `destroy`).
export function mountChat(host, session) {
  const view = createView(host, { session, ids: session ? `chat-s${session}` : "chat-pane" });
  view.label();
  return view;
}
