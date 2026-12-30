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

// A password or a file is never kept.
function typed(form) {
  const secret = new Set([...form.elements].filter((el) => ["password", "file"].includes(el.type)).map((el) => el.name));
  return snapshotOf(form).filter(([name]) => !secret.has(name));
}

/** Keep the input of the open forms that do not do so themselves, for this page. */
export function keepTyped(root = document, hash = location.hash) {
  const forms = [...root.querySelectorAll("form:not([data-keep])")].filter((form) => isDirty(formKey(form)));
  if (forms.length) keepUnsaved(KEPT, { hash, forms: Object.fromEntries(forms.map((form) => [formKey(form), typed(form)])) });
}

/** Back after logging in: fill the forms of this page again. */
export function restoreTyped(root, hash = location.hash) {
  const kept = storedUnsaved(KEPT);
  if (!kept) return;
  dropUnsaved(KEPT);
  if (kept.hash !== hash) return;
  for (const form of root.querySelectorAll("form:not([data-keep])")) {
    const key = formKey(form);
    if (!Object.hasOwn(kept.forms, key)) continue;
    for (let part = form.closest("details"); part; part = part.parentElement?.closest("details")) part.open = true;
    fillForm(form, kept.forms[key]);
    markDirty(key);
  }
}

/** Show the notice as soon as a call says the login ran out (api.js). */
export function watchLogin(header) {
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
        if (!revoked) keepTyped();
      });
    }
    place();
  });
}
