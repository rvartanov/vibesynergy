// Coach → Conversations (#382 step 3c, #464): the chats with the AI coach, like a usual chat
// app. The list of chats is on the left and the open chat on the right (from 900 px); on a
// phone the list comes first and a chat opens full screen with a back link. The route
// `#/coach/chats/<id>` opens an extra chat, `#/coach/chats/main` the main chat (with
// `?message=<id>` at that message): the same chat
// window as the overlay (chat.js, one component, one session shown in two places). The main
// chat is always the first row and can be neither archived nor deleted. An extra chat is
// started with the "+" (a title is optional; without one the first message names it), can be
// archived (hidden, brought back at any time; one line with Undo follows) or deleted for good
// (one confirmation). Both are in the chat's own menu, not on the rows.
import { ApiError, get, post, remove } from "./api.js";
import { coachShell } from "./coach_tabs.js";
import { esc, userDateTime } from "./format.js";
import { t } from "./i18n.js";

let open = null; // the chat window of the conversation shown now
let note = null; // what the list says first after an archive or a delete: {kind, id}

function closeOpen() {
  open?.destroy();
  open = null;
}

window.addEventListener("hashchange", closeOpen);

function titleOf(session) {
  return session.title || t("New conversation");
}

function failure(error) {
  return error instanceof ApiError && error.code === "busy"
    ? t("The AI coach is still answering in this conversation.")
    : t(error.message || "This part could not load right now.");
}

function rowHtml(session, { main = false, current = false } = {}) {
  const when = session.last_used_at ? userDateTime(session.last_used_at) : "";
  const id = main ? "main" : String(session.id);
  const name = main ? t("Main chat") : titleOf(session);
  return `<li ${main ? "data-chats-main" : `data-chats-item="${esc(id)}"`}>
    <a class="chats-row" href="#/coach/chats/${esc(id)}"${current ? ' aria-current="page"' : ""}><strong>${esc(name)}</strong>
    <span class="sub">${esc(when)}</span></a></li>`;
}

function archivedRowHtml(session) {
  const id = String(session.id);
  return `<li data-chats-item="${esc(id)}"><a class="chats-row" href="#/coach/chats/${esc(id)}"><strong>${esc(titleOf(session))}</strong>
    <span class="sub">${esc(session.last_used_at ? userDateTime(session.last_used_at) : "")}</span></a>
    <button class="btn small" type="button" data-chats-restore="${esc(id)}">${esc(t("Bring back"))}</button></li>`;
}

function stateHtml(data) {
  if (!data.state) return data.agent ? `<p class="sub">${esc(t("Your own AI agent answers here."))}</p>` : "";
  const text = data.state === "budget" ? t("The AI coach reached its monthly limit.") : t("An AI coach is needed for the chat.");
  const link = data.state === "budget" ? t("Raise the limit") : t("Set up the AI coach");
  return `<p class="notice">${esc(text)} <a href="${esc(data.settings_link || "#/coach/settings")}">${esc(link)}</a></p>`;
}

function noteHtml() {
  if (!note) return "";
  const text = note.kind === "archived"
    ? `${esc(t("Archived."))} <button class="btn small" type="button" data-chats-undo="${esc(String(note.id))}">${esc(t("Undo"))}</button>`
    : esc(t("Deleted."));
  note = null;
  return text;
}

async function fillList(side, selected, stale) {
  const { data } = await get("chat/sessions");
  if (stale() || !side.isConnected) return;
  const rows = [
    data.main ? rowHtml(data.main, { main: true, current: selected === "main" }) : "",
    ...data.sessions.map((s) => rowHtml(s, { current: selected === s.id })),
  ].join("");
  const archived = data.aside.map(archivedRowHtml).join("");
  side.innerHTML = `${stateHtml(data)}
    <div class="chats-head"><h2 id="chats-list-title">${esc(t("Your conversations"))}</h2>
      <details class="chats-start" name="chats-start"><summary class="btn small" aria-label="${esc(t("Start a conversation"))}"><span aria-hidden="true">+</span></summary>
        <form class="chats-new" data-chats-new novalidate>
          <label for="chats-title">${esc(t("Title (optional)"))}</label>
          <input class="btn" id="chats-title" name="title" maxlength="80" autocomplete="off" aria-describedby="chats-title-hint">
          <p class="sub" id="chats-title-hint">${esc(t("Without a title, your first message names it."))}</p>
          <p class="actions"><button class="btn primary" type="submit">${esc(t("Start"))}</button></p>
        </form></details></div>
    <ul class="chats-list" aria-labelledby="chats-list-title">${rows}</ul>
    ${data.sessions.length ? "" : `<p class="sub">${esc(t("No separate conversations yet. Your main chat opens from the button at the top of every page."))}</p>`}
    ${archived ? `<details class="collapsible" name="chats-aside"><summary><span>${esc(t("Archived"))}</span> <span class="sub">${esc(t("{n} conversations", { n: data.aside.length }))}</span></summary>
      <p class="sub">${esc(t("Archived conversations stay as they were; bring one back to go on with it."))}</p>
      <ul class="chats-list">${archived}</ul></details>` : ""}
    <p class="sub" role="status" aria-live="polite" data-chats-status>${noteHtml()}</p>`;
  const say = (text) => { side.querySelector("[data-chats-status]").textContent = text || ""; };
  side.querySelector("[data-chats-new]").addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = event.currentTarget.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      const { data: made } = await post("chat/sessions", { title: side.querySelector("#chats-title").value.trim() });
      location.hash = `#/coach/chats/${made.session.id}`;
    } catch (error) {
      button.disabled = false;
      say(failure(error));
    }
  });
  if (side.dataset.bound) return;
  side.dataset.bound = "1";
  side.addEventListener("click", async (event) => {
    const button = event.target.closest?.("[data-chats-restore], [data-chats-undo]");
    if (!button) return;
    const id = button.dataset.chatsRestore || button.dataset.chatsUndo;
    button.disabled = true;
    try {
      await post(`chat/sessions/${id}/restore`);
      await fillList(side, selected, stale);
      side.querySelector("[data-chats-status]").textContent = t("Brought back.");
      side.querySelector(`[data-chats-item="${id}"] a`)?.focus?.();
    } catch (error) {
      button.disabled = false;
      side.querySelector("[data-chats-status]").textContent = failure(error);
    }
  });
}

function emptyPane(pane) {
  pane.innerHTML = `<p class="sub chats-choose">${esc(t("Choose a conversation."))}</p>`;
}

// The menu of one conversation: archive or bring back at once, delete after one question.
function bindMenu(view, pane, session, id, stale) {
  const aside = Boolean(session.set_aside_at);
  const status = pane.querySelector("[data-chats-status]");
  const confirm = pane.querySelector("[data-chats-confirm]");
  pane.querySelector("[data-chats-toggle]").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      await post(`chat/sessions/${session.id}/${aside ? "restore" : "aside"}`);
      if (aside) fillChat(view, pane, id, stale);
      else {
        note = { kind: "archived", id: session.id };
        location.hash = "#/coach/chats";
      }
    } catch (error) {
      button.disabled = false;
      status.textContent = failure(error);
    }
  });
  pane.querySelector("[data-chats-delete]").addEventListener("click", () => {
    confirm.hidden = false;
    confirm.querySelector("[data-chats-delete-no]").focus();
  });
  pane.querySelector("[data-chats-delete-no]").addEventListener("click", () => {
    confirm.hidden = true;
    pane.querySelector("[data-chats-delete]").focus();
  });
  pane.querySelector("[data-chats-delete-yes]").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      await remove(`chat/sessions/${session.id}`);
      note = { kind: "deleted" };
      location.hash = "#/coach/chats";
    } catch (error) {
      button.disabled = false;
      status.textContent = failure(error);
    }
  });
}

// One chat in the pane: the extra session `id`, or the main chat ("main").
async function fillChat(view, pane, id, stale, at = null) {
  const isMain = id === "main";
  pane.innerHTML = `<p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p>`;
  let session = { id: null, title: t("Main chat"), set_aside_at: null };
  if (!isMain) {
    let data;
    try {
      ({ data } = await get("chat", { session: id }));
    } catch (error) {
      if (stale() || !pane.isConnected) return;
      pane.innerHTML = `<div class="notice error" role="alert"><p>${esc(error instanceof ApiError && error.code === "no_session" ? t("There is no such conversation.") : t(error.message || "This part could not load right now."))}</p>
        <p><a href="#/coach/chats">${esc(t("All conversations"))}</a></p></div>`;
      return;
    }
    session = data.session;
  }
  if (stale() || !pane.isConnected) return;
  const aside = Boolean(session.set_aside_at);
  const heading = () => {
    view.querySelector("h1").textContent = titleOf(session);
    document.title = `${titleOf(session)} · ${t("Coach")} · VibeSynergy`;
  };
  heading();
  const menu = isMain ? "" : `<details class="chats-menu" name="chats-menu"><summary class="btn small" aria-label="${esc(t("More"))}"><span aria-hidden="true">⋯</span></summary>
      <div class="chats-menu-items">
        <button class="btn small" type="button" data-chats-toggle>${esc(aside ? t("Bring back") : t("Archive conversation"))}</button>
        <button class="btn small danger" type="button" data-chats-delete>${esc(t("Delete conversation"))}</button>
        <div class="chats-confirm" data-chats-confirm hidden role="group" aria-label="${esc(t("Delete conversation"))}">
          <p>${esc(t("Delete this conversation? This cannot be undone."))}</p>
          <p class="actions"><button class="btn small danger" type="button" data-chats-delete-yes>${esc(t("Delete conversation"))}</button>
            <button class="btn small" type="button" data-chats-delete-no>${esc(t("Cancel"))}</button></p>
        </div></div></details>`;
  pane.innerHTML = `<p class="chats-nav"><a class="chats-back" href="#/coach/chats"><span aria-hidden="true">‹</span> ${esc(t("All conversations"))}</a>${menu}</p>
    ${aside ? `<p class="notice">${esc(t("This conversation is archived. Bring it back to go on with it."))}</p>` : ""}
    <p class="sub" role="status" aria-live="polite" data-chats-status></p>
    <section class="chat-embed" aria-label="${esc(t("Conversation with the AI coach"))}" data-chats-window></section>`;
  // Before the messages load: the menu shows at once, so it works at once.
  if (!isMain) bindMenu(view, pane, session, id, stale);
  const host = pane.querySelector("[data-chats-window]");
  const { mountChat } = await import("./chat.js");
  if (stale() || !host.isConnected) return; // left, or drawn again after "Bring back"
  closeOpen();
  open = mountChat(host, isMain ? null : session.id);
  await open.load({ at });
  if (aside) host.querySelector("[data-chat-form]").hidden = true;
  // The title follows the first message when none was given.
  host.addEventListener("chat-sent", async () => {
    if (isMain || session.title) return;
    try {
      const { data: fresh } = await get("chat", { session: id, limit: 1 });
      session.title = fresh.session.title;
      heading();
    } catch {
      // the title shows at the next visit
    }
  });
}

export async function renderChats(view, { args = [], query, stale }) {
  closeOpen();
  const number = Number(args[0]);
  const selected = args[0] === "main" ? "main" : Number.isInteger(number) && number > 0 ? number : null;
  const el = coachShell(view, "chats", { intro: t("A separate conversation with your AI coach, next to the main chat. Your AI coach in the main chat knows what you discussed here.") });
  el.innerHTML = `<div class="chats-split${selected ? " has-chat" : ""}">
    <nav class="chats-side" aria-label="${esc(t("Conversations"))}" data-chats-side><p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p></nav>
    <div class="chats-pane" data-chats-pane></div></div>`;
  const side = el.querySelector("[data-chats-side]");
  const pane = el.querySelector("[data-chats-pane]");
  const chat = selected ? fillChat(view, pane, selected, stale, Number(query?.get("message")) || null) : Promise.resolve(emptyPane(pane));
  try {
    await fillList(side, selected, stale);
  } catch (error) {
    if (!stale() && el.isConnected) {
      side.innerHTML = `<div class="notice error" role="alert"><p>${esc(t(error.message || "This part could not load right now."))}</p></div>`;
    }
  }
  await chat;
}
