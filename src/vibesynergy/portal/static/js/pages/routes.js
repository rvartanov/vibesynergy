// Training → Routes (#1000): all your routes, those of your workouts and those you made for any
// day, the newest first. Each is a closed row; open, it shows the same map, choices and Garmin line
// as at a workout. A route of your own also has a name to change, "Use for a workout" and Delete with
// Undo. "New route" asks run or ride and the length first; the rest starts from what you chose last.
// Below the list your places, to start from or to pass. Only the owner sees this page.
import { get, newReads, post } from "../api.js";
import { esc, fromInput, inputUnit, km, longDate, shortDay, sportName } from "../format.js";
import { t } from "../i18n.js";
import { routeStarts } from "../route_starts.js";
import { mountSessionRoute, routeFacts } from "../session_route.js";

const SPORTS = ["Run", "Ride"];

// The athlete's own words go to the AI coach's chat, which can make and change routes too.
async function askCoach(from, text) {
  const { askChat } = await import("../chat.js");
  await askChat(from, { text });
}

function deletedHtml(gone) {
  if (!gone.length) return "";
  return `<details class="collapsible card" name="routes"><summary>${esc(t("Deleted routes"))} <span class="sub">${gone.length}</span></summary>
    <p class="sub">${esc(t("They stay here for 30 days."))}</p>
    <ul class="route-start-list">${gone.map((r) => `<li class="route-start"><span class="route-start-name"><strong>${esc(r.name)}</strong> <span class="sub">${esc(sportName(r.sport))}</span></span><button class="btn small" type="button" data-own-restore="${esc(r.id)}" aria-label="${esc(t("Put back {name}", { name: r.name }))}">${esc(t("Put back"))}</button></li>`).join("")}</ul></details>`;
}

function rowHtml(row) {
  return `<details class="collapsible card" name="routes" data-route-row="${esc(row.id)}"><summary>${esc(row.name || sportName(row.sport))} <span class="sub">${esc([sportName(row.sport), routeFacts(row)].join(" · "))}</span></summary><div data-route-body></div></details>`;
}

function ownHtml(row) {
  return `<div class="settings-field"><label for="route-name">${esc(t("Name"))}</label>
      <div class="settings-save"><input class="btn" id="route-name" maxlength="60" autocomplete="off" value="${esc(row.name)}"><button class="btn" type="button" data-own-save>${esc(t("Save"))}</button></div></div>
    <p class="actions"><button class="btn" type="button" data-own-use aria-expanded="false">${esc(t("Use for a workout"))}</button>
      <button class="btn" type="button" data-own-delete>${esc(t("Delete"))}</button></p>
    <div data-own-sessions hidden></div>
    <p class="sub" role="status" data-own-status></p>`;
}

function newHtml() {
  return `<form class="card" data-new-form novalidate><h2>${esc(t("New route"))}</h2>
    <fieldset class="item-row"><legend class="visually-hidden">${esc(t("Sport"))}</legend><span class="item-k" aria-hidden="true">${esc(t("Sport"))}</span><span class="item-picks">${SPORTS.map((sport, i) => `<label class="item-pick"><input type="radio" name="new-sport" value="${sport}"${i ? "" : " checked"}><span>${esc(sportName(sport))}</span></label>`).join("")}</span></fieldset>
    <div class="item-row"><label class="item-k" for="new-length">${esc(t("Length ({unit})", { unit: inputUnit("distance") }))}</label><input id="new-length" class="session-route-length" inputmode="decimal" autocomplete="off"></div>
    <div class="item-row"><label class="item-k" for="new-wish">${esc(t("Or say it yourself"))}</label>
      <input id="new-wish" class="session-route-wish" autocomplete="off" placeholder="${esc(t("an easy hour, flat, and along the water"))}">
      <button class="btn" type="button" data-new-ask>${esc(t("Ask your AI coach"))}</button></div>
    <p class="actions"><button class="btn primary" type="submit">${esc(t("Continue"))}</button> <button class="btn" type="button" data-new-cancel>${esc(t("Cancel"))}</button></p></form>`;
}

export async function render(view, { stale }) {
  document.title = `${t("Routes")} · ${t("Training")} · VibeSynergy`;
  view.innerHTML = `<div class="page-head"><div><h1>${esc(t("Routes"))}</h1><p class="sub">${esc(t("Your routes, also those of your workouts. Open one for the map, or make a new one for any day."))}</p></div></div>
    <p><button class="btn primary" type="button" data-new hidden>${esc(t("New route"))}</button></p>
    <div data-new-slot></div>
    <p role="status" data-routes-status>${esc(t("Loading…"))}</p>
    <div data-routes></div>
    <div data-routes-deleted></div>
    <section class="card" id="route-starts" hidden></section>`;
  const $ = (selector) => view.querySelector(selector);
  const say = (html) => { $("[data-routes-status]").innerHTML = html; };
  let rows = [];
  let freeOpen = () => {}; // the map of the open row
  let freeNew = () => {};
  let shown = ""; // the routes as the page has them
  let typed = null; // a name not saved yet, over a refresh

  const openRow = (id, focus = true) => {
    const row = $(`[data-route-row="${CSS.escape(id)}"]`);
    if (!row) return;
    row.open = true;
    if (focus) row.querySelector("summary").focus();
  };
  // True when it showed the list again; with `changedOnly` not when nothing changed.
  const load = async (open = null, changedOnly = false) => {
    const { data } = await get("routes");
    if (stale()) return false;
    const now = JSON.stringify([data.routes, data.deleted]);
    if (changedOnly && now === shown) return false;
    shown = now;
    const at = document.activeElement;
    const focus = !changedOnly || at === document.body || $("[data-routes]").contains(at);
    freeOpen();
    rows = data.routes;
    $("[data-new]").hidden = !data.on || Boolean($("[data-new-slot]").innerHTML);
    $("[data-routes]").innerHTML = rows.map(rowHtml).join("");
    $("[data-routes-deleted]").innerHTML = deletedHtml(data.deleted);
    if (!data.on && !rows.length) say(esc(t("Routes are not set up on this VibeSynergy.")));
    else say(rows.length ? "" : esc(t("No routes yet.")));
    if (open) openRow(open, focus);
    return true;
  };
  const failed = (error) => say(esc(t("Not done: {error}", { error: t(error.message) })));

  const closeNew = () => {
    freeNew();
    freeNew = () => {};
    if (!$("[data-new-slot]").innerHTML) return;
    $("[data-new-slot]").innerHTML = "";
    $("[data-new]").hidden = false;
  };
  const closeRows = (but = null) => {
    for (const row of view.querySelectorAll("[data-route-row][open]")) if (row !== but) row.open = false;
  };
  // Leaving the page frees the map and stops asking about Garmin.
  window.addEventListener("hashchange", () => {
    freeOpen();
    freeNew();
    document.removeEventListener("close", chatClosed, true);
    answering?.disconnect();
  }, { once: true });

  // The coach may change routes in the chat: show them as they are when it closes, or when an
  // answer still being written then is done. A new one opens in place of the form it was asked
  // from; what you are typing stays.
  const refresh = async () => {
    const known = new Set(rows.map((r) => r.id));
    const field = view.querySelector("#route-name");
    const row = view.querySelector("[data-route-row][open]")?.dataset.routeRow;
    typed = field && field.value !== field.defaultValue ? { row, name: field.value } : null;
    newReads(); // the coach changed something: not what was on its way before that
    try {
      if (!(await load(row, true))) return;
      const made = rows.find((r) => r.own && !known.has(r.id));
      if (made && $("[data-new-form]")) openRow(made.id);
    } catch (error) {
      failed(error);
    }
  };
  // A field you are in is never drawn again under your hands: then after you leave it.
  const refreshLater = () => {
    if (stale()) return;
    const at = document.activeElement;
    if (view.contains(at) && at.matches("input:not([type=radio], [type=checkbox])")) at.addEventListener("blur", refreshLater, { once: true });
    else refresh();
  };
  let answering = null; // waits for the answer the coach is still writing
  const chatClosed = (event) => {
    if (!event.target.matches?.("dialog.chat-dialog")) return;
    if (stale()) {
      document.removeEventListener("close", chatClosed, true);
      return;
    }
    refresh();
    answering?.disconnect();
    const stop = event.target.querySelector("[data-chat-stop]"); // there while it answers
    if (!stop || stop.hidden) return;
    answering = new MutationObserver(() => {
      if (!stop.hidden) return;
      answering.disconnect();
      // Open again: closing it refreshes.
      if (!event.target.open) refreshLater();
    });
    answering.observe(stop, { attributes: true, attributeFilter: ["hidden"] });
  };
  document.addEventListener("close", chatClosed, true); // a dialog's close does not bubble

  const fill = (el) => {
    const row = rows.find((r) => r.id === el.dataset.routeRow);
    const body = el.querySelector("[data-route-body]");
    body.innerHTML = `<div class="item-group" data-route-view></div>${row.own ? ownHtml(row) : `<p class="sub">${esc(t("The route of your workout on {date}.", { date: longDate(row.date) }))}</p>`}`;
    if (row.own && typed?.row === row.id) body.querySelector("#route-name").value = typed.name;
    typed = null;
    const askRow = (wish) => {
      const name = row.own ? `${row.name} (${routeFacts(row)})` : row.name || sportName(row.sport);
      askCoach(el.querySelector("summary"), row.own ? t("Make another line for my route {name}: {wish}", { name, wish }) : t("Make a route for {name} on {date}: {wish}", { name, date: shortDay(row.date), wish }));
    };
    const free = mountSessionRoute(body.querySelector("[data-route-view]"), row.id, askRow, {
      // A new length or climb shows in the closed row too.
      onRoute: ({ route }) => {
        Object.assign(row, { distance_m: route.distance_m, ascent_m: route.ascent_m });
        el.querySelector("summary .sub").textContent = [sportName(row.sport), routeFacts(row)].join(" · ");
      },
    });
    freeOpen = () => {
      free();
      freeOpen = () => {};
    };
  };
  // A details element's toggle event does not bubble.
  $("[data-routes]").addEventListener("toggle", (event) => {
    const el = event.target;
    if (!el.matches("[data-route-row]")) return;
    if (el.open) {
      // One route at a time: two would share the names of their choices.
      closeNew();
      closeRows(el);
      freeOpen();
      fill(el);
    } else if (el.querySelector("[data-route-view]")) {
      if (!view.querySelector("[data-route-row][open]")) freeOpen();
      el.querySelector("[data-route-body]").innerHTML = "";
    }
  }, true);

  const sessions = async (button, el, id) => {
    const box = el.querySelector("[data-own-sessions]");
    box.hidden = !box.hidden;
    button.setAttribute("aria-expanded", String(!box.hidden));
    if (box.hidden) return;
    const { data } = await get(`routes/${encodeURIComponent(id)}/sessions`);
    if (stale() || !box.isConnected) return;
    box.innerHTML = data.sessions.length
      ? `<ul class="route-start-list">${data.sessions.map((s) => `<li class="route-start"><span class="route-start-name"><strong>${esc(s.name || "")}</strong> <span class="sub">${esc(s.has_route ? t("{date}, has a route already", { date: longDate(s.date) }) : longDate(s.date))}</span></span><button class="btn small" type="button" data-own-session="${esc(s.id)}" aria-label="${esc(t("Use for {name}, {date}", { name: s.name || "", date: longDate(s.date) }))}">${esc(t("Use"))}</button></li>`).join("")}</ul>`
      : `<p class="sub">${esc(t("No planned workouts for this sport in the next two weeks."))}</p>`;
    box.querySelector("button")?.focus();
  };

  $("[data-routes]").addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    const el = event.target.closest("[data-route-row]");
    if (!button || !el) return;
    const id = el.dataset.routeRow;
    const path = `routes/${encodeURIComponent(id)}`;
    const tell = (text) => { if (el.isConnected) el.querySelector("[data-own-status]").textContent = text; };
    try {
      if (button.matches("[data-own-save]")) {
        const name = el.querySelector("#route-name").value.trim();
        if (!name) {
          tell(t("Give the route a name."));
          el.querySelector("#route-name").focus();
          return;
        }
        await post(path, { name });
        rows.find((r) => r.id === id).name = name;
        el.querySelector("summary").firstChild.textContent = `${name} `;
        tell(t("Saved."));
      } else if (button.matches("[data-own-use]")) {
        await sessions(button, el, id);
      } else if (button.matches("[data-own-session]")) {
        button.disabled = true;
        await post(`plan/session/${encodeURIComponent(button.dataset.ownSession)}/route/use`, { source_id: id });
        const undo = `plan/session/${encodeURIComponent(button.dataset.ownSession)}/route/undo`;
        el.querySelector("[data-own-status]").innerHTML = `${esc(t("This is now the route of your workout."))} <button class="btn small" type="button" data-own-undo="${esc(undo)}">${esc(t("Undo"))}</button>`;
        el.querySelector("[data-own-sessions]").hidden = true;
        const opener = el.querySelector("[data-own-use]");
        opener.setAttribute("aria-expanded", "false");
        opener.focus();
      } else if (button.matches("[data-own-undo]")) {
        await post(button.dataset.ownUndo);
        tell(t("Undone."));
        el.querySelector("[data-own-use]").focus();
      } else if (button.matches("[data-own-delete]")) {
        const { name } = rows.find((r) => r.id === id);
        await post(`${path}/delete`);
        await load();
        say(`${esc(t("Deleted: {name}.", { name }))} <button class="btn small" type="button" data-own-restore="${esc(id)}">${esc(t("Undo"))}</button>`);
        $("[data-own-restore]").focus();
      }
    } catch (error) {
      button.disabled = false;
      tell(t("Not done: {error}", { error: t(error.message) }));
    }
  });
  const restore = (event) => {
    const button = event.target.closest("[data-own-restore]");
    if (!button) return;
    closeNew();
    const id = button.dataset.ownRestore;
    post(`routes/${encodeURIComponent(id)}/restore`).then(() => load(id)).catch(failed);
  };
  for (const box of ["[data-routes-status]", "[data-routes-deleted]"]) $(box).addEventListener("click", restore);

  $("[data-new]").addEventListener("click", async () => {
    try {
      const { data } = await get("route-starts");
      if (stale()) return;
      if (!data.starts.length) {
        say(esc(t("Add a place to start from first.")));
        $("[data-start-add]")?.focus();
        return;
      }
    } catch (error) {
      failed(error);
      return;
    }
    closeRows();
    $("[data-new]").hidden = true;
    say("");
    $("[data-new-slot]").innerHTML = newHtml();
    $("[data-new-slot] input:checked").focus();
  });
  const askNew = () => {
    const wish = $("#new-wish").value.trim();
    if (!wish) {
      $("#new-wish").focus();
      return;
    }
    const sport = $('[name="new-sport"]:checked').value;
    askCoach($("[data-new-ask]"), t("Make a route without a workout ({sport}): {wish}", { sport: sportName(sport), wish }));
  };
  $("[data-new-slot]").addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.target.id !== "new-wish") return;
    event.preventDefault(); // Enter asks; it does not send the form
    askNew();
  });
  $("[data-new-slot]").addEventListener("click", (event) => {
    if (event.target.closest("[data-new-ask]")) askNew();
    if (!event.target.closest("[data-new-cancel]")) return;
    closeNew();
    $("[data-new]").focus();
  });
  $("[data-new-slot]").addEventListener("submit", async (event) => {
    event.preventDefault();
    const field = $("#new-length");
    const distance = fromInput("distance", field.value);
    if (!(distance > 0)) {
      say(esc(t("Fill in the length.")));
      field.focus();
      return;
    }
    const sport = $('[name="new-sport"]:checked').value;
    try {
      const { data } = await post("routes", { sport, name: `${sportName(sport)} ${km(distance)}` });
      if (stale()) return;
      say("");
      $("[data-new-slot]").innerHTML = `<section class="card" aria-label="${esc(t("New route"))}"><div data-new-view></div><p class="actions"><button class="btn" type="button" data-new-cancel>${esc(t("Cancel"))}</button></p></section>`;
      freeNew = mountSessionRoute($("[data-new-view]"), data.id, null, {
        distance,
        onRoute: () => {
          closeNew();
          load(data.id).catch(failed);
        },
      });
    } catch (error) {
      failed(error);
    }
  });

  routeStarts($("#route-starts"), { stale }).catch(() => { $("#route-starts").hidden = true; });
  await load().catch((error) => { if (!stale()) say(esc(t("Could not load: {error}", { error: error.message }))); });
}
