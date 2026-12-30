// One entry for a change applied without asking you first (#236): a plan revision (#229) or
// a change to a coaching text in the knowledge base. The server sends both in one shape
// (query/change_entry.py: subject, id, title, author, status, reason, cause, diff, undo,
// comments), so the coach feed and Coach → Methods & rules show them the same way: what
// changed, why, and two actions, "Herstellen" (undo) and "Commentaar geven" (a comment your
// AI coach reads at its next run).
import { post } from "./api.js";
import { dayDateTime, esc } from "./format.js";
import { N, t } from "./i18n.js";
import { coachTextHtml } from "./rich_text.js";
import { linesHtml } from "./kb_diff.js";

const FIELDS = {
  title: N("Title"),
  body_md: N("Text"),
  text: N("Text"),
  citation: N("Citation"),
  departs_from: N("Departs from"),
};
const UNDO_WHY = {
  reverted: N("Undone"),
  past_or_changed: N("Cannot undo: these sessions are in the past or have changed since."),
  changed_since: N("Changed since"),
  new_source: N("A new source stays"),
};
let counter = 0;

/** On what a knowledge-base change rests: your request, a source, your data or a setting. */
export function basisText(cause) {
  const basis = cause?.basis || {};
  const parts = [];
  if (cause?.requested_by_athlete) parts.push(t("You asked for it: {ref}", { ref: cause.request_ref || "" }));
  if (basis.kind === "source") parts.push(t("Based on a source in the knowledge base ({id}).", { id: basis.source_id || "" }));
  if (basis.kind === "own_data") parts.push(t("Based on your own data: {metric}, {period}.", { metric: basis.metric || "", period: basis.period || "" }));
  if (basis.kind === "settings") parts.push(t("Based on your setting: {setting}.", { setting: basis.setting || "" }));
  if (cause?.full_ai) parts.push(t("Changed by your AI coach in full AI mode."));
  if (basis.detail) parts.push(basis.detail);
  return parts.join(" ");
}

function linesOnly(lines) {
  const shown = (lines || []).filter((line) => line.op !== "more");
  const more = (lines || []).find((line) => line.op === "more");
  return linesHtml(shown) + (more ? `<p class="sub">${esc(t("… and {count} more changed lines", { count: more.text }))}</p>` : "");
}

/** A knowledge-base change's changed lines (not the whole article), field by field. */
function diffHtml(diff) {
  if (diff?.kind !== "lines") return "";
  return (diff.fields || [])
    .filter((field) => field.type === "text" && field.lines?.length)
    .map((field) => `<p class="sub">${esc(t(FIELDS[field.field] || field.field))}</p>${linesOnly(field.lines)}`)
    .join("");
}

function commentsHtml(comments) {
  if (!comments?.length) return "";
  return `<ul class="change-comments">${comments.map((comment) => `<li>
      <p><span class="sub">${esc(comment.author === "user" ? t("You") : t("AI coach"))} · ${esc(dayDateTime(comment.at))}</span><br>${esc(comment.text)}</p>
      ${comment.answer ? `<div class="change-answer"><p class="sub">${esc(t("Answer from your AI coach"))}</p>${coachTextHtml(comment.answer)}</div>` : ""}
    </li>`).join("")}</ul>`;
}

/**
 * The entry's body (only for a knowledge-base change: what changed and on what it rests;
 * a plan revision's feed text already says it) and the two actions with the comments.
 * ``canAct`` false (a read-only share) shows no buttons.
 */
export function changeEntryHtml(change, { canAct = true, body = true, link = true } = {}) {
  if (!change) return "";
  const n = ++counter;
  const key = `${change.subject}-${change.id}-${n}`;
  const kb = change.subject === "kb_change";
  const lines = kb && body
    ? `${diffHtml(change.diff)}
      ${basisText(change.cause) ? `<p class="sub">${esc(basisText(change.cause))}</p>` : ""}`
    : "";
  // A plan revision opens in the season overview: its weeks before and after (#229).
  const season = link && !kb && change.link
    ? `<p><a href="${esc(change.link)}">${esc(t("See it in your season overview"))}</a></p>`
    : "";
  const undo = change.undo || {};
  let state = "";
  if (!undo.available) state = `<span class="chip" id="change-undo-${key}">${esc(t(UNDO_WHY[undo.why] || UNDO_WHY.reverted))}</span>`;
  const restore = canAct && (undo.available || !kb)
    ? `<button class="btn" type="button" ${undo.available ? "data-change-revert" : "disabled"} aria-describedby="change-title-${key}${undo.available ? "" : ` change-undo-${key}`}">${esc(t("Restore the previous version"))}</button>`
    : "";
  const form = canAct
    ? `<details class="change-comment-form"><summary>${esc(t("Add a comment"))}</summary>
        <form data-dirty-key="change-comment-${key}" data-change-comment>
          <label for="change-comment-${key}">${esc(t("Your comment for your AI coach"))}</label>
          <textarea id="change-comment-${key}" name="text" rows="3" maxlength="2000" required></textarea>
          <p><button class="btn" type="submit">${esc(t("Send comment"))}</button></p>
        </form>
      </details>`
    : "";
  return `<div class="change-entry" data-change="${esc(change.subject)}" data-change-id="${esc(String(change.id))}">
    <span class="visually-hidden" id="change-title-${key}">${esc(change.title || "")}</span>
    ${lines}
    ${season}
    ${commentsHtml(change.comments)}
    <p class="actions">${state}${restore}</p>
    ${form}
    <p class="sub" data-change-status role="status" aria-live="polite" tabindex="-1"></p>
  </div>`;
}

const ERRORS = {
  changed_since: N("The text changed again since this change, so it was not restored. Open the change log to bring back an older version."),
  reverted: N("This change was already undone."),
  new_source: N("A new source stays"),
};

function errorText(error) {
  const known = ERRORS[error?.english];
  return known ? t(known) : t("Couldn't save. Check your connection and try again.");
}

/** Wire "Herstellen" and "Commentaar geven" under ``root``; ``refresh`` redraws after. */
export function bindChangeEntries(root, refresh) {
  // After the redraw the same entry says what happened, and keeps the keyboard focus.
  const after = async (subject, id, message) => {
    await refresh();
    // The page may draw a new container: look in the document, not the old ``root``.
    const again = document.querySelector(`[data-change="${subject}"][data-change-id="${id}"] [data-change-status]`);
    if (!again) return;
    again.textContent = message;
    again.focus();
  };
  for (const box of root.querySelectorAll("[data-change]")) {
    const { change: subject, changeId: id } = box.dataset;
    const path = `${subject}/${id}`;
    const status = box.querySelector("[data-change-status]");
    box.querySelector("[data-change-revert]")?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      status.textContent = t("Saving…");
      try {
        await post(`changes/${path}/revert`, {});
      } catch (error) {
        button.disabled = false;
        status.textContent = errorText(error);
        return;
      }
      await after(subject, id, t("Restored. The previous version is back."));
    });
    box.querySelector("[data-change-comment]")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const text = form.elements.text.value.trim();
      if (!text) {
        status.textContent = t("Write a comment first.");
        form.elements.text.focus();
        return;
      }
      const button = form.querySelector("button[type=submit]");
      button.disabled = true;
      status.textContent = t("Saving…");
      try {
        await post(`changes/${path}/comments`, { text });
      } catch (error) {
        button.disabled = false;
        status.textContent = errorText(error);
        return;
      }
      await after(subject, id, t("Your AI coach reads your comment at its next run."));
    });
  }
}
