// Unsaved input (#266). A form in the open page is "dirty" from its first input or change
// until it is saved, cancelled or the page is drawn again. While a form in the view is
// dirty, or is an editor that is open (`data-hold-refresh`), the page does not re-render or
// reload by itself (app.js): no automatic refresh, no reload at midnight and no module
// reload after a deploy; the "New version available" notice shows instead.
//
// The plan builder and the calendar item sheet also keep what you filled in, in this
// tab's sessionStorage, so that after any reload they can offer it back ("You had unsaved
// changes – restore them?"). It is dropped when you carry it out, save it as a draft or
// cancel.
import { esc } from "./format.js";
import { t } from "./i18n.js";
import { draftKey, tabStorage } from "./session_state.js";

const dirty = new Set();

/** `key`, own to the place `el` stands in: a page shown in the chat (`data-draft-place`) keeps
 * its input apart from the page itself and from other answers (#1049). */
export function inPlace(el, key) {
  const place = el?.closest?.("[data-draft-place]")?.dataset.draftPlace;
  return place ? `${key}@${place}` : key;
}

/** The key a form is known by: `data-dirty-key`, else its id; own to its place. */
export function formKey(form) {
  // The attribute, not `form.id`: a field named "id" hides that property.
  return inPlace(form, form?.dataset?.dirtyKey || form?.getAttribute?.("id") || "form");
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
  // An open sheet over the page (the calendar item sheet) holds it too.
  if (root.ownerDocument?.querySelector("dialog[open] form[data-hold-refresh]")) return true;
  // A page's form that is no <form> element (the plan form) names itself with data-dirty-key.
  for (const part of root.querySelectorAll(":not(form)[data-dirty-key]")) {
    if (dirty.has(part.dataset.dirtyKey)) return true;
  }
  return false;
}

/** Listen for input in `root` (once, at start). */
export function watchEdits(root) {
  const note = (event) => noteEdit(event.target);
  root.addEventListener("input", note, true);
  root.addEventListener("change", note, true);
}

// Fields you typed in, per dialog, until it closes. A dialog that keeps its content when it
// closes (the chat) has `data-keeps-input`; a form that keeps its input itself has `data-keep`.
const typedIn = new WeakMap();

/** Listen for input in dialogs (once, at start). */
export function watchDialogInput(doc) {
  const note = ({ target }) => {
    const dialog = target?.closest?.("dialog");
    if (!dialog || target.closest("form[data-keep]")) return;
    if (!typedIn.has(dialog)) typedIn.set(dialog, new Set());
    typedIn.get(dialog).add(target);
  };
  doc.addEventListener("input", note, true);
  doc.addEventListener("change", note, true);
  doc.addEventListener("close", (event) => typedIn.delete(event.target), true);
}

function changed(el) {
  if (el.type === "checkbox" || el.type === "radio") return el.checked !== el.defaultChecked;
  if (el.options) return el.selectedIndex !== Math.max(0, [...el.options].findIndex((option) => option.defaultSelected));
  return el.value !== el.defaultValue;
}

/** Whether closing `dialog` would lose input: a changed field in a form that is not stored
 * yet (Quick add turns Save off once it is), or a "Check and save" card that is open. */
export function dialogHolds(dialog) {
  if (dialog.dataset.keepsInput !== undefined) return false;
  if (dialog.querySelector("[data-say-card]")) return true;
  return [...(typedIn.get(dialog) || [])].some((el) => dialog.contains(el) && changed(el)
    && !el.closest("form[data-quick-form]")?.querySelector('[type="submit"]')?.disabled);
}

/** Keep unsaved input for `key` in this tab, under the signed-in athlete (survives a reload, not closing the tab; gone on logout). */
export function keepUnsaved(key, value, storage = tabStorage()) {
  try {
    storage.setItem(draftKey(key), JSON.stringify({ at: Date.now(), value }));
  } catch {
    // private mode or full: the page still works, only without restore
  }
}

export function storedUnsaved(key, storage = tabStorage()) {
  try {
    const raw = storage.getItem(draftKey(key));
    return raw ? JSON.parse(raw).value ?? null : null;
  } catch {
    return null;
  }
}

export function dropUnsaved(key, storage = tabStorage()) {
  try {
    storage.removeItem(draftKey(key));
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

// Pages with several small forms (Health → Complaints and Diary, #247) keep each form's
// input under one key per page: { [form key]: [[name, value or checked], …] }. A form's
// entry goes when it is saved or cancelled; the rest stays.

/** Keep one form's snapshot under the page's `key`. */
export function keepForm(key, form, snapshot, storage = tabStorage()) {
  const all = { ...(storedUnsaved(key, storage) || {}), [form]: snapshot };
  keepUnsaved(key, all, storage);
}

/** Forget one form's kept input (saved or cancelled); the page's key goes with the last. */
export function dropForm(key, form, storage = tabStorage()) {
  const all = { ...(storedUnsaved(key, storage) || {}) };
  delete all[form];
  if (Object.keys(all).length) keepUnsaved(key, all, storage);
  else dropUnsaved(key, storage);
  markClean(form);
}

const nameOf = (el) => el.name;

/** What a form holds: each named field's value (checkboxes and radios: checked), in order. */
export function snapshotOf(form, called = nameOf) {
  return [...form.elements]
    .filter((el) => called(el) && el.type !== "submit" && el.type !== "button")
    .map((el) => [called(el), el.type === "checkbox" || el.type === "radio" ? el.checked : el.value]);
}

/** Put a snapshot back into its form (fields matched by what they are `called`, in order). */
export function fillForm(form, snapshot, called = nameOf) {
  const seen = new Map();
  const fields = [...form.elements].filter((el) => called(el) && el.type !== "submit" && el.type !== "button");
  for (const [name, value] of snapshot || []) {
    const n = seen.get(name) || 0;
    seen.set(name, n + 1);
    const el = fields.filter((f) => called(f) === name)[n];
    if (!el) continue;
    if (el.type === "checkbox" || el.type === "radio") el.checked = Boolean(value);
    else el.value = value;
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }
}

/**
 * Keep what you type in the forms of `host` marked `data-keep` (key: `data-dirty-key`) in
 * this tab, and after a reload offer it back: Restore fills each form again, `reveal(form)`
 * opens what holds it (a closed row, a hidden form) and focus goes to the first one.
 * Call after every draw of the page; `offer: false` after redrawing one part of it.
 * `parts`: { [name]: put back } for input kept with `keepForm` whose form is not on the page
 * yet (the "Check and save" card): Restore gives each its own value.
 */
export function keepForms(host, key, { reveal = () => {}, offer = true, parts = {}, storage = tabStorage() } = {}) {
  const forms = [...host.querySelectorAll("form[data-keep]")];
  for (const form of forms) {
    const save = () => keepForm(key, formKey(form), snapshotOf(form), storage);
    form.addEventListener("input", save);
    form.addEventListener("change", save);
  }
  const kept = offer ? storedUnsaved(key, storage) : null;
  const waiting = forms.filter((form) => kept && Object.hasOwn(kept, formKey(form)));
  const later = Object.keys(parts).filter((name) => kept && Object.hasOwn(kept, name));
  if (!waiting.length && !later.length) return null;
  return offerRestore(host, key, {
    onRestore: () => {
      for (const form of waiting) {
        reveal(form);
        fillForm(form, kept[formKey(form)]);
        markDirty(formKey(form));
      }
      keepUnsaved(key, kept, storage);
      waiting[0]?.querySelector("input, select, textarea")?.focus();
      for (const name of later) parts[name](kept[name]);
    },
  });
}
