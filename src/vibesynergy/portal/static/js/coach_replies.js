// Replies to a coach report (Coach page and the report page a mail links to). A new reply
// is sent with its button; a reply the coach has not read yet can still be changed and
// saves as you type. The AI coach answers a reply in the same thread (#606); the next advice
// run also reads it, and "akkoord" or "ja" on a proposal approves it.
import { get, post } from "./api.js";
import { aiMark } from "./ai_mark.js";
import { dayDateTime, esc } from "./format.js";
import { t } from "./i18n.js";
import { bindAutosave } from "./settings_autosave.js";

export const REPLYABLE = new Set(["morning", "evening", "note"]);

function sharedReplyHtml(reply) {
  const when = esc(dayDateTime(reply.updated_at || reply.at));
  return `<li class="coach-reply${reply.by_coach ? " coach-reply-answer" : ""}"><p>${esc(reply.text)}</p>
    <p class="sub">${when}${reply.by_coach ? ` · ${aiMark()} ${esc(t("Answer from your AI coach"))}` : ""}</p></li>`;
}

function replyHtml(reply, answeredAt = "") {
  const id = esc(String(reply.id));
  const when = esc(dayDateTime(reply.updated_at || reply.at));
  if (reply.by_coach) {
    return `<li class="coach-reply coach-reply-answer"><p>${esc(reply.text)}</p>
      <p class="sub">${when} · ${aiMark()} ${esc(t("Answer from your AI coach"))}</p></li>`;
  }
  if (reply.read || (answeredAt && answeredAt >= reply.at)) {
    return `<li class="coach-reply"><p>${esc(reply.text)}</p>
      <p class="sub">${when} · ${esc(t("Read by your AI coach"))}</p></li>`;
  }
  return `<li class="coach-reply" data-reply-id="${id}">
    <label class="visually-hidden" for="reply-edit-${id}">${esc(t("Change your reply"))}</label>
    <textarea class="btn" id="reply-edit-${id}" rows="2" maxlength="4000" aria-describedby="reply-edit-${id}-hint">${esc(reply.text)}</textarea>
    <p class="sub" id="reply-edit-${id}-hint">${when} · ${esc(t("Not read yet. Changes save as you type."))}</p>
    <p class="sub" role="status" aria-live="polite" data-reply-edit-status></p>
  </li>`;
}

/** ``canAct`` false (a shared view): what was written, without a way to write. */
export function repliesHtml(entry, { canAct = true } = {}) {
  if (!entry?.id || !REPLYABLE.has(entry.entry_type)) return "";
  const id = esc(String(entry.id));
  const replies = entry.replies || [];
  if (!canAct) {
    return replies.length ? `<ul class="coach-reply-list">${replies.map((r) => sharedReplyHtml(r)).join("")}</ul>` : "";
  }
  // The AI coach has answered every reply written before its answer: those cannot be changed.
  const answeredAt = replies.filter((r) => r.by_coach).map((r) => r.at).sort().pop() || "";
  return `<div class="coach-replies" data-replies="${id}">
    ${replies.length ? `<ul class="coach-reply-list">${replies.map((r) => replyHtml(r, answeredAt)).join("")}</ul>` : ""}
    <label for="reply-new-${id}">${esc(t("Reply to your AI coach"))}</label>
    <textarea class="btn" id="reply-new-${id}" rows="2" maxlength="4000" aria-describedby="reply-new-${id}-hint"></textarea>
    <p class="sub" id="reply-new-${id}-hint">${esc(t("Your AI coach answers here, and reads it in the next update of the advice. Write “akkoord” to approve a proposal."))}</p>
    <div class="settings-save"><button class="btn" type="button" data-reply-send>${esc(t("Send reply"))}</button></div>
    <p class="sub" role="status" aria-live="polite" data-reply-status></p>
  </div>`;
}

function bindEdits(block) {
  for (const item of block.querySelectorAll("[data-reply-id]")) {
    const area = item.querySelector("textarea");
    bindAutosave(item, {
      statusEl: item.querySelector("[data-reply-edit-status]"),
      save: async () => {
        await post(`coach/replies/${item.dataset.replyId}`, { text: area.value });
      },
    });
  }
}

// After a reply, the AI coach's answer comes into the thread by itself: look every few
// seconds, for a couple of minutes, then stop (it stays in the thread for the next visit).
const WAIT_MS = 5000;
const WAIT_TRIES = 30;

async function waitForAnswer(block, entry, entryFor, tries = WAIT_TRIES) {
  const id = Number(block.dataset.replies);
  for (let i = 0; i < tries; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, WAIT_MS));
    if (!block.isConnected) return;
    const { data } = await get(`coach/replies/${id}`);
    if (data.some((r) => r.by_coach && !(entry.replies || []).some((x) => x.id === r.id))) {
      entry.replies = data;
      const fresh = document.createElement("div");
      fresh.innerHTML = repliesHtml(entry);
      const next = fresh.firstElementChild;
      // What you are typing in the box for a new reply stays, with the cursor where it was.
      const old = block.querySelector(`#reply-new-${CSS.escape(String(id))}`);
      const typing = old && document.activeElement === old ? [old.selectionStart, old.selectionEnd] : null;
      block.replaceWith(next);
      bindReplies(next.parentElement, entryFor);
      const area = next.querySelector("textarea[id^='reply-new-']");
      if (area) area.value = old?.value || "";
      if (area && typing) {
        area.focus({ preventScroll: true });
        area.setSelectionRange(...typing);
      }
      next.querySelector("[data-reply-status]").textContent = t("Your AI coach answered.");
      return;
    }
  }
}

// Wire every reply block under root. entryFor(id) returns the entry object to update.
export function bindReplies(root, entryFor) {
  for (const block of root.querySelectorAll("[data-replies]")) {
    bindEdits(block);
    const button = block.querySelector("[data-reply-send]");
    const area = block.querySelector(`#reply-new-${CSS.escape(block.dataset.replies)}`);
    const status = block.querySelector("[data-reply-status]");
    button.addEventListener("click", async () => {
      if (!area.value.trim()) {
        status.textContent = t("Write a reply first.");
        area.focus();
        return;
      }
      button.disabled = true;
      status.textContent = t("Saving…");
      try {
        const { data } = await post("coach/replies", { entry_id: Number(block.dataset.replies), text: area.value });
        const entry = entryFor(Number(block.dataset.replies));
        if (entry) entry.replies = [...(entry.replies || []), data];
        const fresh = document.createElement("div");
        fresh.innerHTML = repliesHtml(entry || { id: data.entry_id, entry_type: "note", replies: [data] });
        const next = fresh.firstElementChild;
        block.replaceWith(next);
        bindReplies(next.parentElement, entryFor);
        const nextStatus = next.querySelector("[data-reply-status]");
        nextStatus.textContent = data.answering
          ? t("Sent. Your AI coach is answering.")
          : t("Sent. Your AI coach reads it in the next update of the advice.");
        next.querySelector("textarea[id^='reply-new-']")?.focus();
        if (data.answering && entry) waitForAnswer(next, entry, entryFor).catch(() => {});
      } catch (error) {
        status.textContent = t(error.message);
        button.disabled = false;
      }
    });
  }
}
