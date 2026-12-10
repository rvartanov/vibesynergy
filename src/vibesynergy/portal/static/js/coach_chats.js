// Coach → Conversations (#382 step 3c, #464): extra sessions with the AI coach next to the main
// chat. The main chat is always the first row of the list (it opens in the chat window, as from
// the button at the top of every page) and cannot be archived; here the athlete starts a
// separate conversation, with a title or named by its first message, and opens it in the same
// chat window (chat.js, one component). The AI coach in the main chat knows what was said
// here. A conversation can be archived (hidden, brought back at any time; one line with Undo
// follows). The title field is typed and has its own Start button.
import { ApiError, get, post } from "./api.js";
import { coachShell } from "./coach_tabs.js";
import { esc, userDateTime } from "./format.js";
import { t } from "./i18n.js";

let open = null; // the chat window of the conversation shown now

function closeOpen() {
  open?.destroy();
  open = null;
}

window.addEventListener("hashchange", closeOpen);

function titleOf(session) {
  return session.title || t("New conversation");
}

function mainHtml(session) {
  const when = session.last_used_at ? userDateTime(session.last_used_at) : "";
  return `<li data-chats-main><div><strong>${esc(t("Main chat"))}</strong>
    <p class="sub">${esc(t("Last activity {when}", { when }))} · ${esc(t("{n} messages", { n: session.messages ?? 0 }))}</p></div>
    <button class="btn small" type="button" data-chats-open-main>${esc(t("Open"))}</button></li>`;
}

function itemHtml(session, aside) {
  const when = session.last_used_at ? userDateTime(session.last_used_at) : "";
  const count = t("{n} messages", { n: session.messages ?? 0 });
  const action = aside
    ? `<button class="btn small" type="button" data-chats-restore="${esc(String(session.id))}">${esc(t("Bring back"))}</button>`
    : `<button class="btn small" type="button" data-chats-aside="${esc(String(session.id))}">${esc(t("Archive conversation"))}</button>`;
  const name = aside ? `<strong>${esc(titleOf(session))}</strong>` : `<a href="#/coach/chats/${esc(String(session.id))}">${esc(titleOf(session))}</a>`;
  return `<li data-chats-item="${esc(String(session.id))}"><div>${name}
    <p class="sub">${esc(t("Last activity {when}", { when }))} · ${esc(count)}</p></div>${action}</li>`;
}

function stateHtml(data) {
  if (!data.state) return "";
  const text = data.state === "budget" ? t("The AI coach reached its monthly limit.") : t("An AI coach is needed for the chat.");
  const link = data.state === "budget" ? t("Raise the limit") : t("Set up the AI coach");
  return `<p class="notice">${esc(text)} <a href="${esc(data.settings_link || "#/coach/settings")}">${esc(link)}</a></p>`;
}

async function fillList(el, stale) {
  const { data } = await get("chat/sessions");
  if (stale() || !el.isConnected) return;
  const list = (data.main ? mainHtml(data.main) : "") + data.sessions.map((s) => itemHtml(s, false)).join("");
  const aside = data.aside.map((s) => itemHtml(s, true)).join("");
  el.innerHTML = `${stateHtml(data)}
    <section class="card coach-section" aria-labelledby="chats-new-title">
      <h2 id="chats-new-title">${esc(t("Start a conversation"))}</h2>
      <form class="chats-new" data-chats-new novalidate>
        <label for="chats-title">${esc(t("Title (optional)"))}</label>
        <input class="btn" id="chats-title" name="title" maxlength="80" autocomplete="off" aria-describedby="chats-title-hint">
        <p class="sub" id="chats-title-hint">${esc(t("Without a title, your first message names it."))}</p>
        <p class="actions"><button class="btn primary" type="submit">${esc(t("Start"))}</button></p>
      </form>
    </section>
    <section class="card coach-section" aria-labelledby="chats-list-title">
      <h2 id="chats-list-title">${esc(t("Your conversations"))}</h2>
      <ul class="chats-list">${list}</ul>
      ${data.sessions.length ? "" : `<p class="sub">${esc(t("No separate conversations yet. Your main chat opens from the button at the top of every page."))}</p>`}
      ${aside ? `<details class="collapsible" name="chats-aside"><summary><span>${esc(t("Archived"))}</span> <span class="sub">${esc(t("{n} conversations", { n: data.aside.length }))}</span></summary>
        <p class="sub">${esc(t("Archived conversations stay as they were; bring one back to go on with it."))}</p>
        <ul class="chats-list">${aside}</ul></details>` : ""}
      <p class="sub" role="status" aria-live="polite" data-chats-status></p>
    </section>`;
  const status = el.querySelector("[data-chats-status]");
  const say = (text) => { status.textContent = text || ""; };
  el.querySelector("[data-chats-new]").addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = event.currentTarget.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      const { data: made } = await post("chat/sessions", { title: el.querySelector("#chats-title").value.trim() });
      location.hash = `#/coach/chats/${made.session.id}`;
    } catch (error) {
      button.disabled = false;
      say(t(error.message || "This part could not load right now."));
    }
  });
  if (el.dataset.bound) return;
  el.dataset.bound = "1";
  el.addEventListener("click", async (event) => {
    const main = event.target.closest?.("[data-chats-open-main]");
    if (main) {
      (await import("./chat.js")).openChat(main);
      return;
    }
    const button = event.target.closest?.("[data-chats-aside], [data-chats-restore], [data-chats-undo]");
    if (!button) return;
    const aside = Boolean(button.dataset.chatsAside);
    const id = button.dataset.chatsAside || button.dataset.chatsRestore || button.dataset.chatsUndo;
    button.disabled = true;
    try {
      await post(`chat/sessions/${id}/${aside ? "aside" : "restore"}`);
      await fillList(el, stale);
      const status = el.querySelector("[data-chats-status]");
      if (aside) {
        // One visible line with Undo; no "are you sure" before it.
        status.innerHTML = `${esc(t("Archived."))} <button class="btn small" type="button" data-chats-undo="${esc(String(id))}">${esc(t("Undo"))}</button>`;
      } else {
        status.textContent = t("Brought back.");
      }
      el.querySelector(aside ? "#chats-list-title" : `[data-chats-item="${id}"] a`)?.focus?.();
    } catch (error) {
      button.disabled = false;
      el.querySelector("[data-chats-status]").textContent = error instanceof ApiError && error.code === "busy"
        ? t("The AI coach is still answering in this conversation.")
        : t(error.message || "This part could not load right now.");
    }
  });
}

async function fillSession(view, id, stale) {
  const el = coachShell(view, "chats");
  el.innerHTML = `<p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p>`;
  let data;
  try {
    ({ data } = await get("chat", { session: id }));
  } catch (error) {
    if (stale() || !el.isConnected) return;
    el.innerHTML = `<div class="notice error" role="alert"><p>${esc(error instanceof ApiError && error.code === "no_session" ? t("There is no such conversation.") : t(error.message || "This part could not load right now."))}</p>
      <p><a href="#/coach/chats">${esc(t("All conversations"))}</a></p></div>`;
    return;
  }
  if (stale() || !el.isConnected) return;
  const session = data.session;
  const aside = Boolean(session.set_aside_at);
  view.querySelector("h1").textContent = titleOf(session);
  document.title = `${titleOf(session)} · ${t("Coach")} · VibeSynergy`;
  el.innerHTML = `<p class="chats-nav"><a href="#/coach/chats">${esc(t("All conversations"))}</a>
      <button class="btn small" type="button" data-chats-toggle>${esc(aside ? t("Bring back") : t("Archive conversation"))}</button></p>
    ${aside ? `<p class="notice">${esc(t("This conversation is archived. Bring it back to go on with it."))}</p>` : ""}
    <p class="sub" role="status" aria-live="polite" data-chats-status></p>
    <section class="chat-embed" aria-label="${esc(t("Conversation with the AI coach"))}" data-chats-window></section>`;
  const host = el.querySelector("[data-chats-window]");
  const { mountChat } = await import("./chat.js");
  if (stale() || !el.isConnected) return;
  closeOpen();
  open = mountChat(host, session.id);
  await open.load();
  if (aside) host.querySelector("[data-chat-form]").hidden = true;
  // The title follows the first message when none was given.
  host.addEventListener("chat-sent", async () => {
    if (session.title) return;
    try {
      const { data: fresh } = await get("chat", { session: id, limit: 1 });
      session.title = fresh.session.title;
      view.querySelector("h1").textContent = titleOf(session);
      document.title = `${titleOf(session)} · ${t("Coach")} · VibeSynergy`;
    } catch {
      // the title shows at the next visit
    }
  });
  el.querySelector("[data-chats-toggle]").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      await post(`chat/sessions/${session.id}/${aside ? "restore" : "aside"}`);
      if (aside) fillSession(view, id, stale);
      else location.hash = "#/coach/chats";
    } catch (error) {
      button.disabled = false;
      el.querySelector("[data-chats-status]").textContent = error instanceof ApiError && error.code === "busy"
        ? t("The AI coach is still answering in this conversation.")
        : t(error.message || "This part could not load right now.");
    }
  });
}

export async function renderChats(view, { args = [], stale }) {
  closeOpen();
  const id = Number(args[0]);
  if (args[0] && Number.isInteger(id) && id > 0) return fillSession(view, id, stale);
  const el = coachShell(view, "chats", { intro: t("A separate conversation with your AI coach, next to the main chat. Your AI coach in the main chat knows what you discussed here.") });
  el.innerHTML = `<p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p>`;
  try {
    await fillList(el, stale);
  } catch (error) {
    if (!stale() && el.isConnected) {
      el.innerHTML = `<div class="notice error" role="alert"><p>${esc(t(error.message || "This part could not load right now."))}</p></div>`;
    }
  }
}
