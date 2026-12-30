// A page that shows what the AI coach can change in the chat: read again when the chat closes,
// and once more when an answer that was still being written then is done. The page may have been
// opened (or drawn again) while the coach was already writing: that answer counts too.
import { changeCount, newReads } from "./api.js";

const FIELDS = "textarea, select, input:not([type=radio], [type=checkbox])";
const LEFT_MS = 300; // after leaving a field: the button you tap next still gets its tap

/**
 * `read()` gives the new data and `draw(data)` shows it. `gone()`: the page is no longer there.
 * `parts()`: the elements `draw` replaces. While you are in a field in one of them nothing is
 * drawn; it is read afresh after you leave it. Of several reads only the last one is drawn.
 * Returns a function that stops it.
 */
export function afterChat({ gone, read, draw, parts, failed = () => {} }) {
  let turn = 0;
  let field = null; // the one waited for
  let answer = null;
  let given = null; // the field the closing chat gave the focus back to, until you type in it

  const stop = () => {
    turn += 1;
    answer?.disconnect();
    document.removeEventListener("close", closed, true);
    document.removeEventListener("input", typed, true);
  };
  const ended = () => {
    if (gone()) stop();
    return gone();
  };
  // True while you are in a field that would be drawn again; then `refresh` follows after it.
  const typing = () => {
    const at = document.activeElement;
    if (!at?.matches?.(FIELDS) || at === given || !parts().some((part) => part?.contains(at))) return false;
    if (field !== at) {
      field = at;
      at.addEventListener("blur", () => {
        field = null;
        setTimeout(refresh, LEFT_MS);
      }, { once: true });
    }
    return true;
  };
  async function refresh() {
    if (ended() || typing()) return;
    turn += 1;
    const mine = turn;
    newReads(); // the coach changed something: not what was on its way before that
    try {
      let data;
      let before;
      do { // again when you saved something meanwhile: the answer may be from before that
        before = changeCount();
        data = await read();
      } while (before !== changeCount() && mine === turn && !gone());
      if (mine === turn && !ended() && !typing()) draw(data);
    } catch (error) {
      if (mine === turn && !ended()) failed(error);
    }
    if (mine === turn) given = null; // an answer that ends later waits for you to leave it
  }
  function typed(event) {
    if (event.target === given) given = null;
  }
  // Follow the answer in a chat that is closed; open again, closing it refreshes.
  const follow = (dialog) => {
    answer?.disconnect();
    const button = dialog.querySelector("[data-chat-stop]"); // there while the coach answers
    if (!button) return;
    let writing = !button.hidden;
    answer = new MutationObserver(() => {
      if (ended()) return;
      if (writing && button.hidden && !dialog.open) refresh();
      writing = !button.hidden;
    });
    answer.observe(button, { attributes: true, attributeFilter: ["hidden"] });
  };
  function closed(event) {
    if (!event.target.matches?.("dialog.chat-dialog") || ended()) return;
    given = document.activeElement;
    refresh();
    follow(event.target);
  }
  document.addEventListener("close", closed, true); // a dialog's close does not bubble
  document.addEventListener("input", typed, true);
  const chat = document.querySelector("dialog.chat-dialog");
  if (chat) follow(chat);
  return stop;
}
