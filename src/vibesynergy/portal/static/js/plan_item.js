// A plan workout in the item sheet (#424 phase d2): a workout the plan builder made opens the
// same sheet as every other calendar item, with its calendar part (the origin line "From your
// plan, week 50", the date and the sport) and its workout part (what goes to the watch). What
// a plan item cannot have (Repeat, the race fields, switching the kind, deleting it as an
// item) is not there. Its date changes with the date chip and ✓; "Skip this session" takes it
// out of the plan (asked first, in the sheet). Both go through the plan model, as Move and
// Skip did (session_edit.js): a new plan version on the change log, and the calendar,
// intervals.icu and Garmin follow within minutes. The notice after it offers Undo (the move
// back) or Put back (the skip undone). A planned session that an item carries opens that
// item instead (calendar_item.js). Opened by `openItemSheet` with an id `plan:<session id>`.
import { sidePanelFits } from "./side_panel.js";
import { sessionChatRequest, sessionTalkButtonHtml } from "./session_chat.js";
import { post } from "./api.js";
import { esc, hoursMinutes, isNum, isoToday, km, shortDay } from "./format.js";
import { t } from "./i18n.js";
import { keyIcon } from "./calendar_icons.js";
import { sportIconHtml, sportName } from "./calendar_sport.js";
import { plainName } from "./workout_read.js";
import { workoutHtml } from "./workout_text.js";
import { mountSessionRoute } from "./session_route.js";
import { bindLibraryBoxes, libraryBoxHtml } from "./workout_library_save.js";

/** What a moved session now meets, in words: it informs, the move stands. */
export function clashText(clashes) {
  return clashes
    .map((c) =>
      c.kind === "same_sport"
        ? ` ${esc(t("Note: {name} is on that day too.", { name: c.name }))}`
        : ` ${esc(t("Note: {name} on {date} is hard too; hard sessions need easy time in between.", { name: c.name, date: shortDay(c.date) }))}`,
    )
    .join("");
}

/** The line under the title: where the item comes from, with the plan's week. */
export function planOriginText(item) {
  return isNum(item.plan_week) ? t("From your plan, week {n}", { n: item.plan_week }) : t("From your plan");
}

function sheetHtml(item, today) {
  const w = item.workout || {};
  // The length once: not again when the name already says it ("… 40 min · 40 min").
  const facts = [isNum(w.duration_s) && w.duration_s > 0 ? hoursMinutes(w.duration_s) : "", isNum(w.distance_m) && w.distance_m > 0 ? km(w.distance_m) : ""].filter((f) => f && !(w.name || "").includes(f)).join(" · ");
  const canMove = Boolean(item.can?.move);
  const day = canMove
    ? `<span class="item-chip item-day"><span aria-hidden="true" data-day-shown="date">${esc(shortDay(item.date))}</span><input type="date" name="date" value="${esc(item.date)}" min="${esc(today)}" aria-label="${esc(t("Date"))}" required></span>`
    : `<span>${esc(shortDay(item.date))}</span>`;
  return `<form data-dirty-key="plan-item-${esc(item.id)}" class="item-sheet-form" novalidate data-plan-item="${esc(item.id)}" aria-labelledby="item-sheet-title">
    <div class="item-head">
      <button class="item-round" type="button" data-item-close aria-label="${esc(t("Close without saving"))}">✕</button>
      <h2 id="item-sheet-title">${esc(plainName(item.title) || sportName(item.sport))}</h2>
      <button class="item-round item-ok" type="submit" aria-label="${esc(t("Save"))}"${canMove ? "" : " disabled"}>✓</button>
    </div>
    <div class="notice item-leave" data-item-leave role="group" aria-labelledby="item-leave-text" hidden>
      <p id="item-leave-text">${esc(t("You have unsaved changes here. Close without saving?"))}</p>
      <p class="actions"><button class="btn primary" type="button" data-item-leave-yes>${esc(t("Close without saving"))}</button>
      <button class="btn" type="button" data-item-leave-no>${esc(t("Keep editing"))}</button></p></div>
    <p class="item-eff item-pad item-origin" data-item-origin>${esc(planOriginText(item))}</p>
    <div class="item-block item-bar" data-kind-bar data-kind="workout">
      <div class="item-row"><span class="item-k">${esc(t("Date"))}</span><span class="item-v">${day}</span></div>
      <div class="item-row"><span class="item-k">${esc(t("Sport"))}</span><span class="item-v">${sportIconHtml(item.sport)}${esc(sportName(item.sport))}</span></div>
    </div>
    <p class="item-eff item-pad">${esc(canMove ? t("What you change here also updates your calendar and linked services, within minutes.") : t("A past day stays as it was."))}</p>
    <div class="item-block item-workout-main" data-workout-box>
      <div class="item-row"><span class="item-k">${esc(t("Workout"))}</span><span class="item-v">${esc([plainName(w.name), facts].filter(Boolean).join(" · "))}${w.key ? ` ${keyIcon(true)}` : ""}</span></div>
      ${w.description ? `<div class="item-workout-text">${workoutHtml(w.description, item.sport)}</div>` : ""}
      ${w.session_id && w.description ? libraryBoxHtml(w.session_id) : ""}
    </div>
    ${w.session_id ? `<div class="item-block" data-session-route role="group" aria-labelledby="session-route-title" hidden></div>` : ""}
    <div class="item-row">${sessionTalkButtonHtml(item, today)}</div>
    <p class="notice warning" data-item-error role="alert" hidden></p>
    ${item.can?.skip ? `<button class="item-dest" type="button" data-plan-skip>${esc(t("Skip this session"))}</button>` : ""}
    <div class="item-scope" data-plan-skip-ask role="group" aria-labelledby="plan-skip-text" hidden>
      <p id="plan-skip-text">${esc(t("Skip this session? It leaves your plan and linked services."))}</p>
      <button class="btn" type="button" data-plan-skip-yes>${esc(t("Skip this session"))}</button>
      <button class="btn" type="button" data-plan-skip-no>${esc(t("Cancel"))}</button>
    </div>
  </form>`;
}

/**
 * Open the sheet of plan item `item` (from /api/calendar-items/<id>, with `today`). `say(html)` sets the
 * page's notice and `done()` draws the page again, as for every item; `opener` gets the
 * focus back. `keep({ date, wish })` stores what is typed in this tab and `forget()` drops it
 * (saved or closed); `restore` is what was kept, to fill in again.
 */
export function openPlanSheet(item, { opener = null, done = () => {}, say = () => {}, keep = () => {}, forget = () => {}, restore = null } = {}) {
  const today = item.today || isoToday();
  if (document.querySelector("dialog.item-sheet[open]")) return;
  const panel = sidePanelFits();
  const dialog = document.createElement("dialog");
  dialog.className = panel ? "item-sheet item-panel" : "item-sheet";
  dialog.setAttribute("aria-labelledby", "item-sheet-title");
  dialog.innerHTML = sheetHtml(item, today);
  document.body.append(dialog);
  const form = dialog.querySelector("form");
  bindLibraryBoxes(form);
  const sessionId = item.workout?.session_id;
  const routeBox = form.querySelector("[data-session-route]");
  const freeRoute = routeBox ? mountSessionRoute(routeBox, sessionId, async (wish) => {
    if (dirty()) {
      dialog.leave();
      return;
    }
    const { askChat } = await import("./chat.js");
    close();
    await askChat(opener, { text: t("Make a route for {name} on {date}: {wish}", { name, date: shortDay(item.date), wish }) });
  }) : () => {};
  const dateField = form.elements.date;
  const dirty = () => Boolean(dateField && dateField.value !== item.date);
  let gone = false;
  const cleanup = () => {
    if (gone) return;
    gone = true;
    freeRoute();
    dialog.remove();
    if (document.querySelector("dialog.item-sheet[open]")) return;
    document.body.classList.remove("item-panel-open");
    if (opener?.isConnected) opener.focus();
  };
  const close = () => {
    forget();
    dialog.close();
    cleanup();
  };
  const leaveBox = form.querySelector("[data-item-leave]");
  dialog.leave = () => {
    if (!dirty()) {
      close();
      return true;
    }
    leaveBox.hidden = false;
    leaveBox.querySelector("[data-item-leave-no]").focus();
    return false;
  };
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    dialog.leave();
  });
  dialog.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || dialog.matches(":modal")) return;
    event.preventDefault();
    dialog.leave();
  });
  dialog.addEventListener("close", cleanup);
  if (panel) {
    const head = document.querySelector("header.top");
    document.documentElement.style.setProperty("--item-panel-top", `${head ? head.offsetHeight : 0}px`);
    dialog.show();
    document.body.classList.add("item-panel-open");
  } else dialog.showModal();
  dialog.querySelector("[data-item-close]").focus();

  const fail = (text) => {
    const box = form.querySelector("[data-item-error]");
    box.textContent = text;
    box.hidden = !text;
  };
  const finish = async (html) => {
    say(html);
    close();
    await done();
  };
  const name = item.title || sportName(item.sport);

  const showDay = () => {
    const shown = form.querySelector('[data-day-shown="date"]');
    if (shown && dateField.value) shown.textContent = shortDay(dateField.value);
  };
  // The date and the words about the route; the route block loads later than the sheet.
  let waitingWish = restore?.wish || "";
  const remember = () => {
    const wish = form.querySelector("#route-wish")?.value.trim() ?? waitingWish;
    if (dirty() || wish) keep({ date: dateField?.value ?? null, wish });
    else forget();
  };
  if (restore?.date && dateField) {
    dateField.value = restore.date;
    showDay();
  }
  if (waitingWish && routeBox) {
    const late = new MutationObserver(() => {
      const field = routeBox.querySelector("#route-wish");
      if (!field) return;
      late.disconnect();
      field.value = waitingWish;
      waitingWish = "";
      routeBox.querySelector("[data-route-form]").hidden = false;
      routeBox.querySelector("[data-route-other]")?.setAttribute("aria-expanded", "true");
    });
    late.observe(routeBox, { childList: true, subtree: true });
  }
  form.addEventListener("input", remember);
  form.addEventListener("change", () => {
    showDay();
    remember();
    fail("");
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!dirty()) return close();
    const day = dateField.value;
    if (!day) return fail(t("Choose a date."));
    if (day < today) return fail(t("Choose today or a later day."));
    let clashes = [];
    try {
      clashes = (await post("plan/session/move", { session_id: sessionId, date: day })).data?.clashes || [];
    } catch (error) {
      return fail(t("Not saved: {error}", { error: t(error.message) }));
    }
    const undo = `<button class="btn small" type="button" data-plan-move="${esc(sessionId)}" data-plan-date="${esc(item.date)}">${esc(t("Undo"))}</button>`;
    await finish(`${esc(t("Moved: {name} to {date}. The calendar, intervals.icu and Garmin show it within minutes.", { name, date: shortDay(day) }))}${clashText(clashes)} ${undo}`);
  });
  dialog.addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    if (!button || !dialog.contains(button)) return;
    const ask = form.querySelector("[data-plan-skip-ask]");
    if (button.matches("[data-session-talk]")) {
      if (dirty()) {
        dialog.leave();
        return;
      }
      button.disabled = true;
      try {
        const { askChat } = await import("./chat.js");
        close();
        await askChat(opener, sessionChatRequest(item));
      } finally {
        button.disabled = false;
      }
    } else if (button.matches("[data-item-close]")) dialog.leave();
    else if (button.matches("[data-item-leave-yes]")) close();
    else if (button.matches("[data-item-leave-no]")) {
      leaveBox.hidden = true;
      (dateField || dialog.querySelector("[data-item-close]")).focus();
    } else if (button.matches("[data-plan-skip]")) {
      ask.hidden = false;
      ask.querySelector("[data-plan-skip-no]").focus();
    } else if (button.matches("[data-plan-skip-no]")) {
      ask.hidden = true;
      form.querySelector("[data-plan-skip]")?.focus();
    } else if (button.matches("[data-plan-skip-yes]")) {
      button.disabled = true;
      try {
        await post("plan/session/skip", { session_id: sessionId });
      } catch (error) {
        button.disabled = false;
        return fail(t("Not saved: {error}", { error: t(error.message) }));
      }
      const back = `<button class="btn small" type="button" data-plan-put-back="${esc(sessionId)}">${esc(t("Put back"))}</button>`;
      await finish(`${esc(t("Skipped: {name}. It leaves your plan and linked services.", { name }))} ${back}`);
    }
  });
}
