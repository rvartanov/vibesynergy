// The login ran out while the portal is open: one notice with a link to log in again, on every
// page and over an open dialog, that comes back to the page you are on. What you typed is kept
// in this tab: forms that keep their own input offer it back themselves (dirty_forms.js), the
// others are kept here on the way out and filled in again on the way back.
import { formKey, isDirty, fillForm, keepUnsaved, dropUnsaved, markDirty, snapshotOf, storedUnsaved } from "./dirty_forms.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";

const KEPT = "login-again";

/** The login page's address that comes back to `place` (a location of this app). */
export function loginAddress(place = location) {
  return `/login?next=${encodeURIComponent(`${place.pathname}${place.search}${place.hash}`)}`;
}

// A password or a file is never kept. A password field with a Show button changes its type, so
// it says what it is itself (`data-secret`).
// Nor is a code to log in with.
const isSecret = (el) => ["password", "file"].includes(el.type) || el.dataset?.secret !== undefined || el.autocomplete === "one-time-code";

// Some fields have only an id.
const called = (el) => el.name || el.id;

/** What a form holds, as [name or id, value], without its secrets. */
export function typed(form) {
  const secret = new Set([...form.elements].filter(isSecret).map(called));
  return snapshotOf(form, called).filter(([name]) => !secret.has(name));
}

/** The page's forms that do not keep their input themselves (`data-keep`, or `data-keep-own` for
 * one that keepForms does not handle), as [id, form]. Forms without a key
 * of their own share one (formKey), so their id adds the field names; every id has the place
 * among equals. A form with a key may have more fields later (a list that loads). */
export function identified(root) {
  const seen = new Map();
  return [...root.querySelectorAll("form:not([data-keep], [data-keep-own])")].map((form) => {
    const own = form.dataset.dirtyKey || form.getAttribute("id");
    const names = own ? "" : [...form.elements].map((el) => el.name).filter(Boolean).join(",");
    const id = `${formKey(form)}|${names}`;
    const n = seen.get(id) || 0;
    seen.set(id, n + 1);
    return [`${id}|${n}`, form];
  });
}

// The open form of Quick add, which lies over the page: { form, values }. One that was just
// saved (Save is off) has nothing to keep.
function quickForm() {
  const form = document.querySelector("dialog[open] form[data-quick-form]");
  if (!form || form.querySelector('[type="submit"]').disabled) return null;
  return { form: form.dataset.quickForm, values: typed(form) };
}

/** Keep the input of the page's forms that do not do so themselves, and of Quick add. */
export function keepTyped(root, hash = location.hash) {
  const forms = identified(root).filter(([, form]) => isDirty(formKey(form)));
  keepUnsaved(KEPT, { hash, forms: Object.fromEntries(forms.map(([id, form]) => [id, typed(form)])), quick: quickForm() });
}

// Open the closed rows around `el`, so it is seen.
function reveal(el) {
  for (let part = el.closest("details"); part; part = part.parentElement?.closest("details")) part.open = true;
}

/** Back after logging in: fill the forms of this page again, also those that a section loads
 * later, as long as you are on this page, and show what the forms that keep
 * their own input offer back. Returns the form of Quick add to open again, if one was open. */
export function restoreTyped(root, hash = location.hash) {
  const kept = storedUnsaved(KEPT);
  if (!kept) return null;
  dropUnsaved(KEPT);
  if (kept.hash !== hash) return null;
  for (const offer of root.querySelectorAll("[data-unsaved-restore]")) reveal(offer);
  const waiting = new Map(Object.entries(kept.forms));
  const fill = () => {
    for (const [id, form] of identified(root)) {
      const values = waiting.get(id);
      if (!values) continue;
      waiting.delete(id);
      reveal(form);
      fillForm(form, values, called);
      markDirty(formKey(form));
      // For a form whose fields depend on each other (ready_plans.js, calendar_settings.js).
      form.dispatchEvent(new CustomEvent("vibesynergy-restored", { detail: values }));
    }
  };
  fill();
  if (waiting.size) {
    const late = new MutationObserver(() => {
      fill();
      if (!waiting.size) late.disconnect();
    });
    late.observe(root, { childList: true, subtree: true });
    window.addEventListener("hashchange", () => late.disconnect(), { once: true });
  }
  return kept.quick ?? null;
}

/** Show the notice as soon as a call says the login ran out (api.js). */
export function watchLogin(header, view) {
  let notice = null;
  let revoked = false;
  const place = () => {
    // A dialog makes the page behind it unreachable: the notice goes in the topmost one.
    const dialog = [...document.querySelectorAll("dialog[open]")].at(-1);
    if (dialog) {
      if (notice.parentElement !== dialog) dialog.prepend(notice);
      dialog.addEventListener("close", place, { once: true });
    } else if (notice.previousElementSibling !== header) header.after(notice);
  };
  window.addEventListener("vibesynergy-login-expired", (event) => {
    revoked ||= Boolean(event.detail?.revoked);
    if (!notice) {
      notice = document.createElement("div");
      notice.className = "notice warning login-notice";
      notice.setAttribute("role", "alert");
      notice.innerHTML = `<span>${esc(t("You are logged out."))}</span> <a class="btn primary" href="${esc(loginAddress())}">${esc(t("Log in again"))}</a>`;
      const link = notice.querySelector("a");
      window.addEventListener("hashchange", () => { link.href = loginAddress(); });
      link.addEventListener("click", () => {
        link.href = loginAddress();
        // A session that was ended elsewhere leaves nothing behind (session_state.js).
        if (!revoked) keepTyped(view);
      });
    }
    place();
  });
}
