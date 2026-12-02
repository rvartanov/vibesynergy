// Unsaved input (#266). A form in the open page is "dirty" from its first input or change
// until it is saved, cancelled or the page is drawn again. While a form in the view is
// dirty, or is an editor that is open (`data-hold-refresh`), the page does not re-render or
// reload by itself (app.js): no automatic refresh, no reload at midnight and no module
// reload after a deploy; the "New version available" notice shows instead.
//
// The plan builder and the race and event editor also keep what you filled in, in this
// tab's sessionStorage, so that after any reload they can offer it back ("You had unsaved
// changes – restore them?"). It is dropped when you carry it out, save it as a draft or
// cancel.
import { esc } from "./format.js";
import { t } from "./i18n.js";

const dirty = new Set();

/** The key a form is known by: `data-dirty-key`, else its id. */
export function formKey(form) {
  return form?.dataset?.dirtyKey || form?.id || "form";
}

// Filters on data pages (a period, a search) are not unsaved work: the page refreshes with them.
const FREE = "[data-refresh-free], form.filters";

/** Note an input or change event's target; returns whether it counted (inside a form). */
export function noteEdit(target) {
  const form = target?.closest?.("form");
  if (!form || form.closest(FREE)) return false;
  dirty.add(formKey(form));
  return true;
}

export function markDirty(key) {
  dirty.add(key);
}

/** Forget one form's input (`key`), or every form's (no key). */
export function markClean(key) {
  if (key === undefined) dirty.clear();
  else dirty.delete(key);
}

export function isDirty(key) {
  return key === undefined ? dirty.size > 0 : dirty.has(key);
}

/** Whether `root` (the page's view) holds input that an automatic refresh would throw away. */
export function holdsInput(root) {
  if (!root) return false;
  for (const form of root.querySelectorAll("form")) {
    if (form.hasAttribute("data-hold-refresh") || dirty.has(formKey(form))) return true;
  }
  return false;
}

/** Listen for input in `root` (once, at start). */
export function watchEdits(root) {
  const note = (event) => noteEdit(event.target);
  root.addEventListener("input", note, true);
  root.addEventListener("change", note, true);
}

const PREFIX = "vibesynergy-unsaved:";

/** Keep unsaved input for `key` in this tab (survives a reload, not closing the tab). */
export function keepUnsaved(key, value, storage = globalThis.sessionStorage) {
  try {
    storage.setItem(PREFIX + key, JSON.stringify({ at: Date.now(), value }));
  } catch {
    // private mode or full: the page still works, only without restore
  }
}

export function storedUnsaved(key, storage = globalThis.sessionStorage) {
  try {
    const raw = storage.getItem(PREFIX + key);
    return raw ? JSON.parse(raw).value ?? null : null;
  } catch {
    return null;
  }
}

export function dropUnsaved(key, storage = globalThis.sessionStorage) {
  try {
    storage.removeItem(PREFIX + key);
  } catch {
    // nothing kept
  }
  markClean(key);
}

/**
 * Offer stored input back at the top of `host`: Restore or Discard. `onRestore` puts it
 * back (and places focus); Discard drops it and calls `onDiscard` (to place focus).
 * Returns the prompt element.
 */
export function offerRestore(host, key, { onRestore, onDiscard = () => {}, before = host.firstChild }) {
  host.querySelector(`[data-unsaved-restore="${key}"]`)?.remove();
  const box = document.createElement("div");
  box.className = "notice";
  box.dataset.unsavedRestore = key;
  box.setAttribute("role", "region");
  box.setAttribute("aria-label", t("Unsaved changes"));
  box.innerHTML = `<p>${esc(t("You had unsaved changes – restore them?"))}</p>
    <p class="actions"><button class="btn primary" type="button" data-unsaved-yes>${esc(t("Restore"))}</button>
    <button class="btn" type="button" data-unsaved-no>${esc(t("Discard"))}</button></p>`;
  host.insertBefore(box, before);
  box.addEventListener("click", (event) => {
    const yes = event.target.closest("[data-unsaved-yes]");
    const no = event.target.closest("[data-unsaved-no]");
    if (!yes && !no) return;
    box.remove();
    if (yes) onRestore();
    else {
      dropUnsaved(key);
      onDiscard();
    }
  });
  return box;
}
