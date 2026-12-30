// The server cannot be reached (#1177): the app stays, says so in the page and goes on by itself
// once the server answers. Nothing is reloaded or sent again.
import { serverAnswers } from "./api.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";

// Calm: a few quick looks for a restart, then twice a minute, and only while you look.
const WAITS_S = [3, 5, 10, 20, 30];

/** A page part that could not be fetched, in the words of each browser. */
export const isImportFailure = (error) => /import|module script|dynamically imported/i.test(String(error?.message || error));

/** Whether `error` means that the server does not answer: it said so, or a part of the page
 * could not be fetched and the server does not answer now either. */
export async function connectionLost(error) {
  return error?.code === "no_connection" || (isImportFailure(error) && !(await serverAnswers()));
}

/** Call `back` once, when the server answers again. Returns a function that stops waiting. */
export function whenBack(back, { answers = serverAnswers, win = window, doc = document } = {}) {
  let turn = 0;
  let timer = null;
  let over = false;
  const stop = () => {
    over = true;
    clearTimeout(timer);
    win.removeEventListener("online", look);
    doc.removeEventListener("visibilitychange", look);
  };
  const plan = () => {
    clearTimeout(timer);
    timer = setTimeout(look, WAITS_S[Math.min(turn, WAITS_S.length - 1)] * 1000);
    turn += 1;
  };
  async function look() {
    clearTimeout(timer);
    if (over || doc.hidden) return; // looked at again when you come back
    const yes = await answers();
    if (over) return;
    if (!yes) return plan();
    stop();
    back();
  }
  win.addEventListener("online", look);
  doc.addEventListener("visibilitychange", look);
  plan();
  return stop;
}

let waiting = () => {};

/** Say in `view` that there is no connection, with Try again; `retry` draws the page. */
export function showNoConnection(view, retry) {
  waiting();
  view.innerHTML = `<div class="notice warning" role="alert" data-no-connection>
    <p>${esc(t("No connection to the server. This page opens by itself when the connection is back."))}</p>
    <p class="actions"><button class="btn primary" type="button" data-connection-retry>${esc(t("Try again"))}</button></p></div>`;
  const box = view.firstElementChild;
  const again = () => {
    waiting();
    if (box.isConnected) retry(); // else you went to another page meanwhile
  };
  waiting = whenBack(again);
  box.querySelector("button").addEventListener("click", again);
}
