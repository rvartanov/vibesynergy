// Start page pieces: what is coming up and the editor that orders and hides the tiles.
// pages/dashboard.js places them (each in a tile of dash_tile.js); the numbers come from the
// portal API (vibesynergy.query.start_page).
import { get, post } from "./api.js";
import { addDays, esc, longDate, number, shortDay, sportName } from "./format.js";
import { N, t } from "./i18n.js";
import { withSportIcon } from "./symbols.js";
import { hardestFeel, plainName } from "./workout_read.js";
import { workoutRefHtml } from "./workout_ref.js";
import { workoutHtml } from "./workout_text.js";
import { complaintsAfterCheckin, DEFAULT_ORDER, moveVisible, orderChange, tiedBlock, toggleHidden, togglePinned } from "./start_layout.js";

const capitalise = (text) => (text ? text[0].toLocaleUpperCase() + text.slice(1) : text);

// Coming up ---------------------------------------------------------------------------------

function dayName(date, today) {
  if (date === today) return t("Today");
  if (date === addDays(today, 1)) return t("Tomorrow");
  return shortDay(date);
}

/** The next seven days of planned workouts and races. Resolves to the tile's closed line:
 * the next day with something on it. */
// `skipToday`: the advice block already lists today's plan (each value once).
export async function mountUpcoming(host, { today, stale, linkActivities = true, skipToday = false, after = "", load = () => get("upcoming") }) {
  let data;
  try {
    data = (await load()).data;
  } catch (error) {
    if (!stale() && host.isConnected) host.innerHTML = `<p class="notice error" role="alert">${esc(t("This part could not load"))}: ${esc(error.message)}</p>`;
    host.hidden = false;
    return t("This part could not load");
  }
  if (stale() || !host.isConnected) return "";
  const days = data.days.filter((day) => day.items.length && !(skipToday && day.date === today));
  if (!days.length) {
    host.innerHTML = `<p class="sub">${t("Nothing planned for the coming week.")}</p>`;
    host.hidden = Boolean(after); // the week view above already says what the week holds
    return t("Nothing planned for the coming week.");
  }
  // `after`: only the days beyond it (a view above already shows the days up to it); the line
  // is still the next day with something on it.
  const rest = after ? days.filter((day) => day.date > after) : days;
  host.hidden = !rest.length;
  host.innerHTML = rest.length
    ? `${after ? `<h3>${esc(t("After this week"))}</h3>` : ""}<ul class="dash-upcoming">${rest.map((day) => `<li>
      <span class="dash-upcoming-day">${esc(dayName(day.date, today))}</span>
      <ul>${day.items.map((item) => `<li>${itemHtml(item, linkActivities)}</li>`).join("")}</ul>
    </li>`).join("")}</ul>`
    : "";
  return upcomingLine(days[0], today);
}

/** The next day with something to do, today or later: what and when, how it should feel, and
 * the workout itself behind a tap. `card` false: a part of today's advice, which already says
 * today is free. Stays hidden without a planned workout or race. */
export async function mountNextWorkout(host, { today, stale, card = true, load = () => get("upcoming") }) {
  const data = await load().then((reply) => reply.data, () => null);
  const next = data?.next;
  if (stale() || !host?.isConnected || !next) return;
  const isToday = next.date === today;
  const race = next.items[0].kind === "race";
  const free = !data.days.some((day) => day.date === today && day.items.some((item) => item.kind !== "event"));
  const lead = isToday ? (race ? t("Today:") : t("Today's workout:"))
    : card && free ? (race ? t("Rest today. Next race:") : t("Rest today. Next workout:"))
      : race ? t("Next race:") : t("Next workout:");
  const when = isToday ? "" : `${capitalise(next.date === addDays(today, 1) ? t("Tomorrow") : longDate(next.date))}: `;
  host.innerHTML = `<div class="${card ? "card " : ""}next-workout"><p class="sub">${esc(lead)}</p>
    ${next.items.map((item, i) => nextItemHtml(item, i ? "" : when, card ? "h2" : "h3")).join("")}</div>`;
  host.hidden = false;
}

function nextItemHtml(item, when, heading) {
  const name = plainName(item.title) || sportName(item.sport) || t("Workout");
  const feel = hardestFeel(item.workout, item.sport, { strides: item.strides });
  const steps = item.workout ? workoutHtml(item.workout, item.sport) : "";
  return `<${heading}>${withSportIcon(item.sport, esc(when + name))}</${heading}>
    ${feel ? `<p class="sub">${esc(feel)}</p>` : ""}
    ${steps ? `<details data-next-steps><summary class="btn" aria-label="${esc(`${t("Show the workout")}: ${name}`)}">${esc(t("Show the workout"))}</summary>${steps}</details>` : ""}`;
}

/** One day of Coming up as a line: "Tomorrow: Long run, Swim". */
export function upcomingLine(day, today) {
  const titles = day.items.map((item) => plainName(item.title) || sportName(item.sport) || t("Workout"));
  return `${dayName(day.date, today)}: ${titles.join(", ")}`;
}

function itemHtml(item, linkActivities) {
  const title = esc(item.title || sportName(item.sport) || t("Workout"));
  if (item.kind === "race") return `<span class="chip race">${t("race")}</span> <b>${title}</b>`;
  if (item.kind === "event") return `<span class="chip info">${t("event")}</span> ${item.training_on ? esc(t("{name} (workout moved to {date})", { name: item.title || "", date: shortDay(item.training_on) })) : title}`;
  const done = item.status === "done" || item.status === "changed";
  const chip = done ? ` <span class="chip good">${t(item.status === "done" ? "done" : "≈ changed")}</span>` : item.status === "missed" ? ` <span class="chip warning">${t("missed")}</span>` : "";
  // Done, the title links to the activity; planned, it opens to its steps (#181).
  return workoutRefHtml(
    { ...item, title: item.title || sportName(item.sport) || t("Workout") },
    { note: chip, label: (html) => withSportIcon(item.sport, html), linkActivities },
  );
}

// Arranging the blocks ----------------------------------------------------------------------

const TIED_HINT = N("Stays next to your check-in while a complaint is open.");

/**
 * The editor for the start page's blocks: a checkbox per block to show or hide it, and Move
 * up / Move down buttons (no dragging needed), plus a reset. Each change saves at once to the
 * portal prefs; `onChange(prefs, change)` then lays out the page and returns its blocks. `blocks` is what
 * arrangedBlocks() returned for this view. A block without data (`noData`) is left out of
 * the page and unticked here; ticking it pins it, so it stays even while it is empty. A
 * block that stays with the check-in (`tied`) has its move buttons greyed, with the reason.
 */
export function mountArrange(host, { blocks, prefs, onChange }) {
  let current = { ...prefs };
  let list = blocks.map((block) => ({ ...block }));
  const isTied = (block) => tiedBlock(list)?.id === block.id;
  // What a block moves past: the blocks that are on the page. A block left out for lack of
  // data is skipped, so a move always changes what you see (it can still be moved itself).
  const visible = (id) => list.filter((block) => (!block.noData && !isTied(block)) || block.id === id).map((block) => block.id);
  const edge = (id, step) => tiedBlock(list)?.id === id || visible(id)[visible(id).indexOf(id) + step] === undefined;
  const draw = (focus) => {
    host.innerHTML = `
      <h2 id="dash-arrange-title">${t("Arrange the start page")}</h2>
      <p class="sub">${t("Choose which blocks show and in what order. Saved at once, the same on every device.")}</p>
      <ol class="menu-editor dash-arrange-list">${list.map((block) => `<li><div class="menu-row">
        <label class="check"><input type="checkbox" data-show="${esc(block.id)}"${block.hidden || block.noData ? "" : " checked"}${block.hint ? ` aria-describedby="arrange-hint-${esc(block.id)}"` : ""}> ${esc(t(block.label))}${block.noData && !block.hidden ? ` <span class="sub">(${esc(t("no data yet"))})</span>` : ""}</label>
        ${block.hint ? `<span class="sub menu-hint" id="arrange-hint-${esc(block.id)}">${esc(t(isTied(block) ? TIED_HINT : block.hint))}</span>` : ""}
        <span class="menu-move">
          <button class="btn small" type="button" data-move="-1" data-id="${esc(block.id)}" aria-label="${esc(t("Move {name} up", { name: t(block.label) }))}"${edge(block.id, -1) ? " disabled" : ""}>↑</button>
          <button class="btn small" type="button" data-move="1" data-id="${esc(block.id)}" aria-label="${esc(t("Move {name} down", { name: t(block.label) }))}"${edge(block.id, 1) ? " disabled" : ""}>↓</button>
        </span></div></li>`).join("")}</ol>
      <div class="save-row"><button class="btn" type="button" data-arrange-reset>${t("Back to the default layout")}</button>
        <span class="sub" data-arrange-status role="status" aria-live="polite"></span></div>`;
    if (focus) {
      const target = host.querySelector(focus.selector);
      // At the top or bottom the button just used is disabled: keep focus on its partner.
      (target && !target.disabled ? target : host.querySelector(focus.fallback))?.focus();
    }
  };
  const status = (text) => {
    const el = host.querySelector("[data-arrange-status]");
    if (el) el.textContent = text;
  };
  const save = async (changes, announce, focus) => {
    try {
      const reply = await post("prefs", { changes });
      current = reply.data;
      list = onChange(current, { changes }) || list; // the order the page has now
      draw(focus);
      status(announce);
    } catch (error) {
      status(t("Not saved: {error}", { error: error.message }));
    }
  };
  host.addEventListener("click", (event) => {
    if (event.target.closest("[data-arrange-reset]")) {
      list = list
        .map((block) => ({ ...block, hidden: false }))
        .sort((a, b) => DEFAULT_ORDER.indexOf(a.id) - DEFAULT_ORDER.indexOf(b.id));
      list = complaintsAfterCheckin(list);
      save({ dashboard_order: null, dashboard_hidden: null, dashboard_pinned: null }, t("Back to the default layout."), { selector: "[data-arrange-reset]" });
      return;
    }
    const button = event.target.closest("button[data-move]");
    if (!button || button.disabled) return;
    const { id } = button.dataset;
    const step = Number(button.dataset.move);
    const shown = visible(id);
    const other = shown[shown.indexOf(id) + step];
    if (other === undefined) return;
    const order = moveVisible(current.dashboard_order, shown, id, step);
    const at = list.findIndex((block) => block.id === id);
    const to = list.findIndex((block) => block.id === other);
    [list[at], list[to]] = [list[to], list[at]];
    list = complaintsAfterCheckin(list);
    const block = list.find((item) => item.id === id);
    const where = t("{name}: place {n} of {total}", { name: t(block.label), n: number(list.indexOf(block) + 1), total: number(list.length) });
    save({ dashboard_order: orderChange(order) }, where, {
      selector: `button[data-move="${step}"][data-id="${id}"]`,
      fallback: `button[data-move="${-step}"][data-id="${id}"]`,
    });
  });
  host.addEventListener("change", (event) => {
    const box = event.target.closest("input[data-show]");
    if (!box) return;
    const id = box.dataset.show;
    const block = list.find((item) => item.id === id);
    // A block left out for lack of data is unticked: ticking it pins it, so it shows
    // although it is empty. Any other block is simply shown or hidden.
    const pin = Boolean(block.noData) && box.checked;
    const hidden = toggleHidden(current.dashboard_hidden, id, box.checked);
    const pinned = pin ? togglePinned(current.dashboard_pinned, id, true) : null;
    block.hidden = !box.checked;
    if (pin) block.noData = false;
    const name = t(block.label);
    save(
      { dashboard_hidden: hidden.length ? hidden : null, ...(pinned ? { dashboard_pinned: pinned } : {}) },
      box.checked ? t("{name} is shown.", { name }) : t("{name} is hidden.", { name }),
      { selector: `input[data-show="${id}"]` },
    );
  });
  draw();
}
