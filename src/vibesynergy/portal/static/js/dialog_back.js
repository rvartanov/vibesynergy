// Back closes the topmost open dialog instead of changing the page behind it (#1177). While a
// dialog is open the history has one extra entry with the page's own address: Back lands on the
// page below it, so nothing is drawn again and the app is not left. Closed another way, the
// extra entry goes again. A dialog with input that closing would lose stays open and asks.
import { dialogHolds, watchDialogInput } from "./dirty_forms.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";

const PAGE = "vibesynergyPage"; // the page's own entry, with a dialog's entry above it
const DIALOG = "vibesynergyDialog"; // the extra entry
// Closing is often followed by a link or another dialog: those come first.
const SETTLE_MS = 250;
const LOST_MS = 1000; // a step in the history that never arrives

/** Close `dialog` the way Escape does; true when it is gone. */
export function closeByBack(dialog, ask = askFirst) {
  if (typeof dialog.leave === "function") return dialog.leave() || !dialog.open; // it asks itself
  if (dialogHolds(dialog)) {
    ask(dialog);
    return false;
  }
  return cancel(dialog);
}

/** What Escape does: the dialog's own `cancel` handler finishes what waits for it (the plan
 * preview answers its caller there); without one it just closes. */
export function cancel(dialog) {
  if (dialog.dispatchEvent(new Event("cancel", { cancelable: true })) && dialog.open) dialog.close();
  return !dialog.open;
}

function askFirst(dialog) {
  let box = dialog.querySelector(":scope > [data-back-ask]");
  if (!box) {
    box = document.createElement("div");
    box.className = "notice warning";
    box.dataset.backAsk = "";
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", t("Unsaved changes"));
    box.innerHTML = `<p>${esc(t("You have unsaved changes here. Close without saving?"))}</p>
      <p class="actions"><button class="btn primary" type="button" data-back-close>${esc(t("Close without saving"))}</button>
      <button class="btn" type="button" data-back-stay>${esc(t("Keep editing"))}</button></p>`;
    const from = dialog.contains(document.activeElement) ? document.activeElement : null;
    const away = () => box.remove();
    box.addEventListener("click", (event) => {
      if (event.target.closest("[data-back-close]")) cancel(dialog);
      else if (event.target.closest("[data-back-stay]")) {
        away();
        if (from?.isConnected) from.focus();
      }
    });
    dialog.addEventListener("close", away, { once: true });
    dialog.prepend(box);
  }
  box.scrollIntoView({ block: "nearest" });
  box.querySelector("[data-back-stay]").focus();
}

/** Listen once, at start, before the page is drawn. */
export function watchBack() {
  let stack = []; // open dialogs, in the order they opened
  let place = location.hash;
  let step = null; // a step of our own that is on its way
  let settling = null;
  const at = (mark) => Boolean(history.state?.[mark]);
  const go = (delta) => {
    clearTimeout(step);
    step = setTimeout(() => { step = null; sync(); }, LOST_MS);
    history.go(delta);
  };

  function sync() {
    stack = stack.filter((dialog) => dialog.open && dialog.isConnected);
    for (const dialog of document.querySelectorAll("dialog[open]")) if (!stack.includes(dialog)) stack.push(dialog);
    if (step) return; // looked at again when it has arrived
    clearTimeout(settling);
    if (stack.length && !at(DIALOG)) {
      place = location.hash;
      history.replaceState({ ...history.state, [PAGE]: true }, "");
      // The page below was never left: coming back to it must not scroll it to where it was
      // when the dialog opened, past what closing the dialog has put on it since.
      history.scrollRestoration = "manual";
      history.pushState({ [DIALOG]: true }, "");
    } else if (!stack.length && at(DIALOG)) {
      settling = setTimeout(() => {
        if (!step && at(DIALOG) && !document.querySelector("dialog[open]")) go(-1);
      }, SETTLE_MS);
    }
  }

  window.addEventListener("popstate", (event) => {
    const own = step;
    // Back on the page itself: from here on the browser keeps its place again.
    if (!event.state?.[DIALOG]) setTimeout(() => { if (!at(DIALOG)) history.scrollRestoration = "auto"; });
    clearTimeout(step);
    step = null;
    const before = place;
    place = location.hash;
    stack = stack.filter((dialog) => dialog.open && dialog.isConnected);
    if (!own && event.state?.[PAGE] && stack.length && before === place) {
      closeByBack(stack.at(-1));
      // It stays open, or there is another one below it: Back is for that one next.
      if (document.querySelector("dialog[open]")) go(1);
    } else if (!own && event.state?.[DIALOG] && !stack.length) {
      // An entry a link in a dialog left behind: go on in the direction you were going.
      go(before === place ? 1 : -1);
    } else sync();
  });
  watchDialogInput(document);
  const isDialog = (node) => node.localName === "dialog" || Boolean(node.querySelector?.("dialog"));
  new MutationObserver((changes) => {
    if (changes.some(({ type, target, removedNodes }) => (type === "attributes" ? target.localName === "dialog" : [...removedNodes].some(isDialog)))) sync();
  }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["open"] });
  window.addEventListener("hashchange", () => { place = location.hash; sync(); });
}
