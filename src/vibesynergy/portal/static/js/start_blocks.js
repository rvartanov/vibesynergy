// Start page pieces: what is coming up, the editor that orders and hides the tiles, and
// folding a tile to its key line. pages/dashboard.js places them; the numbers come from the
// portal API (vibesynergy.query.start_page).
import { get, post } from "./api.js";
import { addDays, dayMonth, esc, number, sportName, weekday } from "./format.js";
import { t } from "./i18n.js";
import { withSportIcon } from "./symbols.js";
import { workoutRefHtml } from "./workout_ref.js";
import { BLOCKS, DEFAULT_ORDER, isFolded, moveVisible, orderChange, toggleHidden, togglePinned } from "./start_layout.js";

// Coming up ---------------------------------------------------------------------------------

function dayName(date, today) {
  if (date === today) return t("Today");
  if (date === addDays(today, 1)) return t("Tomorrow");
  return `${weekday(date)} ${dayMonth(date)}`;
}

// Folded, the tile keeps the next three days; open, the week.
const FOLDED_DAYS = 3;

/** The next seven days of planned workouts and races. */
// `skipToday`: the advice block already lists today's plan (each value once).
export async function mountUpcoming(host, { today, stale, linkActivities = true, skipToday = false }) {
  let data;
  try {
    data = (await get("upcoming")).data;
  } catch (error) {
    if (!stale() && host.isConnected) host.innerHTML = `<p class="notice error" role="alert">${esc(t("This part could not load"))}: ${esc(error.message)}</p>`;
    return;
  }
  if (stale() || !host.isConnected) return;
  const days = data.days.filter((day) => day.items.length && !(skipToday && day.date === today));
  if (!days.length) {
    host.innerHTML = `<p class="sub">${t("Nothing planned for the coming week.")}</p>`;
    return;
  }
  // Folded, the next three days stay visible: their date is within three days of today.
  const near = addDays(today, FOLDED_DAYS);
  host.innerHTML = `<ul class="dash-upcoming">${days.map((day) => `<li${day.date <= near ? ' class="dash-keep-line"' : ""}>
      <span class="dash-upcoming-day">${esc(dayName(day.date, today))}</span>
      <ul>${day.items.map((item) => `<li>${itemHtml(item, linkActivities)}</li>`).join("")}</ul>
    </li>`).join("")}</ul>`;
}

function itemHtml(item, linkActivities) {
  const title = esc(item.title || sportName(item.sport) || t("Workout"));
  if (item.kind === "race") return `<span class="chip race">${t("race")}</span> <b>${title}</b>`;
  if (item.kind === "event") return `<span class="chip info">${t("event")}</span> ${title}`;
  const done = item.status === "done" || item.status === "changed";
  const chip = done ? ` <span class="chip good">${t(item.status === "done" ? "done" : "≈ changed")}</span>` : item.status === "missed" ? ` <span class="chip warning">${t("missed")}</span>` : "";
  // Done, the title links to the activity; planned, it opens to its steps (#181).
  return workoutRefHtml(
    { ...item, title: item.title || sportName(item.sport) || t("Workout") },
    { note: chip, label: (html) => withSportIcon(item.sport, html), linkActivities },
  );
}

// Arranging the blocks ----------------------------------------------------------------------

/**
 * The editor for the start page's blocks: a checkbox per block to show or hide it, and Move
 * up / Move down buttons (no dragging needed), plus a reset. Each change saves at once to the
 * portal prefs; `onChange(prefs, change)` then lays out the page. `blocks` is what
 * arrangedBlocks() returned for this view. A block without data (`noData`) is left out of
 * the page and unticked here; ticking it pins it, so it stays even while it is empty.
 */
export function mountArrange(host, { blocks, prefs, onChange }) {
  let current = { ...prefs };
  let list = blocks.map((block) => ({ ...block }));
  // What a block moves past: the blocks that are on the page. A block left out for lack of
  // data is skipped, so a move always changes what you see (it can still be moved itself).
  const visible = (id) => list.filter((block) => !block.noData || block.id === id).map((block) => block.id);
  const edge = (id, step) => visible(id)[visible(id).indexOf(id) + step] === undefined;
  const draw = (focus) => {
    host.innerHTML = `
      <h2 id="dash-arrange-title">${t("Arrange the start page")}</h2>
      <p class="sub">${t("Choose which blocks show and in what order. Saved at once, the same on every device.")}</p>
      <ol class="menu-editor dash-arrange-list">${list.map((block) => `<li><div class="menu-row">
        <label class="check"><input type="checkbox" data-show="${esc(block.id)}"${block.hidden || block.noData ? "" : " checked"}${block.hint ? ` aria-describedby="arrange-hint-${esc(block.id)}"` : ""}> ${esc(t(block.label))}${block.noData && !block.hidden ? ` <span class="sub">(${esc(t("no data yet"))})</span>` : ""}</label>
        ${block.hint ? `<span class="sub menu-hint" id="arrange-hint-${esc(block.id)}">${esc(t(block.hint))}</span>` : ""}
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
      onChange(current, { changes });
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
    const block = list[to];
    const where = t("{name}: place {n} of {total}", { name: t(block.label), n: number(to + 1), total: number(list.length) });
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

// Folding a block ------------------------------------------------------------------

/**
 * Every tile on the start page folds to its key line: the heading becomes a disclosure
 * button. Most tiles start folded (start_layout.js `folded`); what you open or fold is
 * remembered per user (prefs.dashboard_expanded / dashboard_collapsed); a shared view folds
 * for the moment only. A line marked .dash-keep-line stays visible when folded. `onOpen(id)`
 * runs when a tile opens (a chart that is only drawn when it can be seen).
 */
export function bindCollapse(container, prefs, { canSave, onOpen = null }) {
  if (!container) return;
  for (const block of container.querySelectorAll(".dash-block[data-block]")) {
    const heading = block.querySelector("h2");
    if (!heading || heading.querySelector("[data-collapse]")) continue;
    const id = block.dataset.block;
    const byDefault = Boolean(BLOCKS.find((item) => item.id === id)?.folded);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "dash-collapse";
    button.dataset.collapse = id;
    button.append(...heading.childNodes);
    heading.append(button);
    const show = (folded) => {
      block.toggleAttribute("data-collapsed", folded);
      button.setAttribute("aria-expanded", String(!folded));
    };
    show(isFolded(prefs, id));
    if (!isFolded(prefs, id)) onOpen?.(id);
    button.addEventListener("click", async () => {
      const folded = !block.hasAttribute("data-collapsed");
      show(folded);
      if (!folded) onOpen?.(id);
      // A tile folded by default remembers being opened; any other, being folded.
      const key = byDefault ? "dashboard_expanded" : "dashboard_collapsed";
      const set = new Set(Array.isArray(prefs[key]) ? prefs[key] : []);
      if (folded !== byDefault) set.add(id);
      else set.delete(id);
      const list = DEFAULT_ORDER.filter((known) => set.has(known));
      prefs[key] = list;
      if (!canSave) return;
      try {
        await post("prefs", { changes: { [key]: list.length ? list : null } });
      } catch {
        // folding still works on this page; it is just not remembered
      }
    });
  }
}
