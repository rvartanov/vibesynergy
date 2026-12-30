// Training → Gear (#247): shoes, bikes and other equipment as an accordion. Each item is one
// closed row with its name and a one-line summary (how far it has gone against its
// lifetime, a warning or maintenance that is due); only one is open at a time. Open, it shows
// the details, your settings (status, lifetime, note) with their own Save button, and the
// maintenance. Nothing saves while you type; saving redraws only that item, so a field
// being typed in elsewhere is never drawn again. Totals are the source's (Strava).
//
// In your own portal (never behind a share link) also: what you can use (equipment.js), gear of your own (swim gear, a
// wetsuit; a new one opens with focus), the default gear per sport, and the one-time mapping
// of your gear to Garmin's (#114), closed once everything is matched.
import { oneOpenPerGroup, summarySpan } from "../accordion.js";
import { get, post } from "../api.js";
import { availableHtml, bindAvailable } from "../equipment.js";
import { esc, fromInput, inputQuestion, inputText, inputUnit, isNum, km, longDate, metresPerUnit, number, sportName } from "../format.js";
import { N, t } from "../i18n.js";
import { dropForm, formKey, inPlace, keepForms } from "../dirty_forms.js";

const KEEP = "gear"; // what is typed and not saved yet, in this tab
const KINDS = [
  ["shoes", N("Running shoes")],
  ["bike", N("Bikes")],
  ["swim", N("Swim gear")],
  ["other", N("Other gear")],
];
// Gear of your own, by the group it is listed in.
const OWN_KINDS = ["swim", "other", "bike", "shoes"].map((kind) => KINDS.find(([k]) => k === kind));
const STATUSES = [
  ["active", N("In use")],
  ["spare", N("Spare")],
  ["retired", N("Retired")],
];

const WARNINGS = {
  near: N("Close to its lifetime: time to look for a new one."),
  past: N("Past its lifetime: replace it soon."),
};
const WARNING_SHORT = { near: N("almost worn"), past: N("worn out") };

function lifeHtml(item) {
  if (!isNum(item.life_km) || !isNum(item.total_km)) return "";
  const text = t("{distance} of {life}", { distance: number(item.total_km * 1000 / metresPerUnit()), life: km(item.life_km * 1000, 0) });
  return `<p class="gear-life"><meter min="0" max="${item.life_km}" low="${0.75 * item.life_km}" high="${0.9 * item.life_km}" optimum="0" value="${Math.min(item.total_km, item.life_km)}" aria-label="${esc(t("Lifetime used"))}">${esc(text)}</meter> <span>${esc(text)}</span></p>`;
}

const SERVICE_STATE = {
  due: ["warning", N("Due now")],
  soon: ["advice", N("Due soon")],
  ok: ["success", N("Fine")],
};

function serviceEvery(svc) {
  return [svc.every_km ? t("every {distance}", { distance: km(svc.every_km * 1000, 0) }) : "", svc.every_days ? t("every {n} days", { n: number(svc.every_days) }) : ""].filter(Boolean).join(" · ");
}

function servicesHtml(item, id) {
  const rows = (item.services || []).map((svc) => {
    const [tone, label] = SERVICE_STATE[svc.state] || ["", ""];
    const last = svc.last_done ? t("last {date}", { date: longDate(svc.last_done) }) : "";
    return `<li data-service="${esc(svc.id)}"><b>${esc(svc.what)}</b> ${label ? `<span class="chip ${tone}">${esc(t(label))}</span>` : ""}
      <span class="sub">${esc([serviceEvery(svc), last].filter(Boolean).join(" · "))}</span>
      <button class="btn small" type="button" data-service-done="${esc(svc.id)}">${esc(t("Done today"))}</button>
      <button class="btn small" type="button" data-service-remove="${esc(svc.id)}" aria-label="${esc(t("Remove {what}", { what: svc.what }))}">${esc(t("Remove"))}</button></li>`;
  }).join("");
  return `<fieldset class="gear-services"><legend>${esc(t("Maintenance"))}</legend>
    ${rows ? `<ul class="plain-services">${rows}</ul>` : `<p class="sub">${esc(t("No maintenance yet. Add one, for example a chain every {distance}.", { distance: km(2000000, 0) }))}</p>`}
    <form class="gear-service-add" data-keep data-dirty-key="${id}-service">
      <label for="${id}-svc-what">${esc(t("What"))}</label><input id="${id}-svc-what" name="svc_what" maxlength="80">
      <label for="${id}-svc-km">${esc(t("Every … {unit}", { unit: inputUnit("distance") }))}</label><input id="${id}-svc-km" name="svc_km" inputmode="decimal">
      <label for="${id}-svc-days">${esc(t("Every … days"))}</label><input id="${id}-svc-days" name="svc_days" type="number" inputmode="numeric" min="1" step="1">
      <button class="btn" type="button" data-service-add>${esc(t("Add"))}</button>
      <p class="sub" role="status" aria-live="polite" data-service-status></p>
    </form></fieldset>`;
}

/** The closed row's one line: distance against the lifetime (or the distance), spare,
 * and what needs attention. */
export function gearSummary(item) {
  const parts = [];
  if (isNum(item.life_km) && isNum(item.total_km)) parts.push(t("{distance} of {life}", { distance: number(item.total_km * 1000 / metresPerUnit()), life: km(item.life_km * 1000, 0) }));
  else if (isNum(item.total_km)) parts.push(km(item.total_km * 1000, 0));
  if (item.status === "spare") parts.push(t("Spare"));
  if (WARNING_SHORT[item.warning_level]) parts.push(t(WARNING_SHORT[item.warning_level]));
  const due = (item.services || []).filter((svc) => svc.state === "due").length;
  if (due) parts.push(t("{n} maintenance due", { n: due }));
  if (!parts.length) parts.push(item.last_used ? t("last used {date}", { date: longDate(item.last_used) }) : t("not used yet"));
  return parts.join(" · ");
}

function itemId(item) {
  return `gear-${String(item.ref).replace(/[^a-zA-Z0-9_-]/g, "-")}`;
}

function itemHtml(item, { open = false, owner = true } = {}) {
  const facts = [];
  if (!isNum(item.life_km) && isNum(item.total_km)) facts.push(km(item.total_km * 1000, 0));
  facts.push(item.last_used ? t("last used {date}", { date: longDate(item.last_used) }) : t("not used since VibeSynergy started"));
  const chips = [
    item.used_last_30_days ? `<span class="chip success">${esc(t("Used in the last 30 days"))}</span>` : "",
  ].join("");
  const warning = WARNINGS[item.warning_level] ? `<p class="chip warning">${esc(t(WARNINGS[item.warning_level]))}</p>` : "";
  const due = (item.services || []).filter((svc) => svc.state === "due" || svc.state === "soon")
    .map((svc) => `<p class="chip ${svc.state === "due" ? "warning" : "advice"}">${esc(t(svc.state === "due" ? "{what}: due now" : "{what}: due soon", { what: svc.what }))}</p>`).join("");
  const model = [item.brand, item.model].filter(Boolean).join(" ");
  const id = itemId(item);
  const attention = item.warning_level || (item.services || []).some((svc) => svc.state === "due");
  return `<li class="gear-item" data-ref="${esc(item.ref)}" data-km="${isNum(item.total_km) ? item.total_km : ""}">
    <details class="collapsible gear-row" name="gear-items" data-gear-row${open ? " open" : ""}>
      <summary><span class="gear-what"><span class="gear-name">${esc(item.name || model || item.ref)}</span>
        <span class="sub" data-gear-summary>${attention ? `<span class="visually-hidden">${esc(t("Needs attention"))}: </span>` : ""}${esc(gearSummary(item))}</span></span></summary>
      <div class="gear-panel">
        ${model && model !== item.name ? `<p class="sub">${esc(model)}</p>` : ""}
        ${lifeHtml(item)}
        <p class="sub">${esc(facts.join(" · "))}</p>
        ${chips ? `<p>${chips}</p>` : ""}${warning}${due}
        ${owner ? `<form class="gear-form" data-gear-form data-keep data-dirty-key="${esc(id)}" aria-label="${esc(t("Your settings for this item"))}">
          <label for="${id}-status">${esc(t("Status"))}</label>
          <select class="btn" id="${id}-status" name="status">${STATUSES.map(([value, label]) => `<option value="${value}"${value === item.status ? " selected" : ""}>${esc(t(label))}</option>`).join("")}</select>
          <label for="${id}-life">${esc(t("Lifetime ({unit})", { unit: inputUnit("distance") }))}</label>
          <input id="${id}-life" name="life_km" inputmode="decimal" data-life-km="${esc(item.life_km)}" value="${esc(inputText("distance", isNum(item.life_km) ? item.life_km * 1000 : null))}" aria-describedby="${id}-life-hint">
          <p class="sub" id="${id}-life-hint">${esc(t("Near the end of its lifetime, the item gets a warning."))}</p>
          <label for="${id}-note">${esc(t("Note"))}</label>
          <textarea id="${id}-note" name="note" rows="2" maxlength="1000">${esc(item.note || "")}</textarea>
          <p class="actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
            <span class="sub" role="status" aria-live="polite" data-gear-status></span></p>
        </form>
        ${servicesHtml(item, id)}` : item.note ? `<p>${esc(item.note)}</p>` : ""}
      </div>
    </details>
  </li>`;
}

function groupHtml(kind, label, items, owner) {
  if (!items.length) return "";
  return `<section class="card" aria-labelledby="gear-${kind}"><h2 id="gear-${kind}">${esc(t(label))} <span class="sub">(${items.length})</span></h2>
    <ul class="plain gear-list">${items.map((item) => itemHtml(item, { owner })).join("")}</ul></section>`;
}

export async function render(view, ctx) {
  const { stale } = ctx;
  document.title = `${t("Gear")} · ${t("Training")} · VibeSynergy`;
  const owner = !ctx.meta?.data?.share;
  const [{ data }, mapping, available] = await Promise.all([
    get("gear"),
    owner ? get("gear-map").then((r) => r.data, () => null) : Promise.resolve(null),
    owner ? get("gear-available").then((r) => r.data, () => null) : Promise.resolve(null),
  ]);
  if (stale()) return;
  const gear = data.gear || [];
  const inUse = gear.filter((g) => g.status !== "retired");
  const retired = gear.filter((g) => g.status === "retired");
  const groups = KINDS.map(([kind, label]) => groupHtml(kind, label, inUse.filter((g) => g.kind === kind), owner)).join("");
  view.innerHTML = `<div class="page-head"><div><h1>${esc(t("Gear"))}</h1>
      <p class="sub">${esc(t("How far your shoes and bikes have gone, and when it's time for new ones. Open an item to change it."))}</p></div></div>
    ${availableHtml(available)}
    ${owner ? ownHtml() : ""}
    ${gear.length ? groups : `<p class="empty">${esc(t("No gear yet. Connect Strava to see your shoes and bikes."))}</p>`}
    ${retired.length ? `<details class="collapsible card" name="gear-cards"><summary>${esc(t("Retired ({n})", { n: retired.length }))} ${summarySpan(retired.map((item) => item.name || item.ref).join(", "))}</summary><ul class="plain gear-list">${retired.map((item) => itemHtml(item, { owner })).join("")}</ul></details>` : ""}
    ${defaultsHtml(data, inUse)}
    ${mapping ? mapCardHtml(mapping) : ""}`;
  bindDefaults(view);
  oneOpen(view);
  if (available) bindAvailable(view, available);
  if (owner) bindOwn(view, ctx);
  if (mapping) bindMap(view.querySelector("[data-gear-map]"));
  if (owner) for (const li of view.querySelectorAll(".gear-item")) bindItem(li, view, ctx);
  const row = view.querySelector("[data-available]");
  if (row && ctx.query?.get("open") === "available") {
    row.open = true; // "Show all" on the small form in the chat (#256)
    row.querySelector("summary").focus();
  }
  if (owner) keepForms(view, inPlace(view, KEEP), { reveal: (form) => {
    for (let row = form.closest("details"); row; row = row.parentElement.closest("details")) row.open = true;
    if (form.matches("[data-gear-own]")) {
      form.hidden = false;
      view.querySelector("[data-gear-own-open]").setAttribute("aria-expanded", "true");
    }
  } });
  if (ctx.openRef) openItem(view, ctx.openRef);
}

// One item open at a time, also where <details name> is not supported: accordion.js.
const oneOpen = (view) => oneOpenPerGroup(view);

// Open an item (a new one, or the one just saved) with focus in its first field.
function openItem(view, ref, focus = "[name=status]") {
  const li = [...view.querySelectorAll(".gear-item")].find((el) => el.dataset.ref === ref);
  const row = li?.querySelector("[data-gear-row]");
  if (!row) return null;
  row.open = true;
  (li.querySelector(focus) || row.querySelector("summary")).focus();
  return li;
}

// Draw one item again from the server (after a save or a maintenance change), open, without
// touching the others. An item that moved group (retired or back) redraws the page.
async function redrawItem(li, view, ctx, focus) {
  const ref = li.dataset.ref;
  const { data } = await get("gear");
  if (ctx.stale() || !li.isConnected) return null;
  const item = (data.gear || []).find((g) => g.ref === ref);
  const wasRetired = Boolean(li.closest("details:not([data-gear-row])"));
  if (!item || (item.status === "retired") !== wasRetired) {
    await render(view, { ...ctx, openRef: ref });
    return openItem(view, ref, focus);
  }
  const holder = document.createElement("ul");
  holder.innerHTML = itemHtml(item, { open: true });
  const fresh = holder.firstElementChild;
  li.replaceWith(fresh);
  bindItem(fresh, view, ctx);
  keepForms(fresh, inPlace(view, KEEP), { offer: false });
  fresh.querySelector(focus)?.focus();
  return fresh;
}

// Default gear per sport: new activities of that sport without gear count on it.
function defaultsHtml(data, inUse) {
  const sports = data.sports || [];
  if (!sports.length || !inUse.length) return "";
  const chosen = Object.fromEntries((data.defaults || []).map((d) => [d.sport, d.ref]));
  const rows = sports.map((sport) => {
    const id = `gear-default-${sport}`;
    const options = [`<option value="">${esc(t("None"))}</option>`, ...inUse.map((g) => `<option value="${esc(g.ref)}"${chosen[sport] === g.ref ? " selected" : ""}>${esc(g.name || g.ref)}</option>`)].join("");
    return `<li><label for="${esc(id)}">${esc(sportName(sport))}</label> <select class="btn" id="${esc(id)}" data-gear-default="${esc(sport)}">${options}</select></li>`;
  }).join("");
  const set = (data.defaults || []).length;
  return `<details class="collapsible card" name="gear-cards"><summary>${esc(t("Default gear per sport"))} ${summarySpan(set ? t("{n} set", { n: set }) : t("None set"))}</summary>
    <p class="sub">${esc(t("Activities from today on without gear count on this item. You can still change it per activity."))}</p>
    <ul class="plain gear-defaults">${rows}</ul><p class="sub" role="status" data-gear-default-status></p></details>`;
}

function bindDefaults(view) {
  const status = view.querySelector("[data-gear-default-status]");
  for (const select of view.querySelectorAll("[data-gear-default]")) {
    select.addEventListener("change", async () => {
      try {
        await post("gear-default", { sport: select.dataset.gearDefault, ref: select.value || null });
        status.textContent = t("Saved.");
      } catch (error) { status.textContent = t("Not saved: {error}", { error: error.message }); }
    });
  }
}

// How far a bike or a pair of shoes goes, in metres: thousands of kilometres, never a few.
const GEAR_RANGE = { min: 50000, max: 99999000 };

function bindItem(li, view, ctx) {
  const form = li.querySelector("[data-gear-form]");
  if (!form) return;
  const kept = inPlace(view, KEEP);
  const value = (name) => form.querySelector(`[name="${name}"]`).value.trim();
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const status = form.querySelector("[data-gear-status]");
    const button = form.querySelector("[type=submit]");
    const field = form.elements.life_km;
    const life = fromInput("distance", field.value, Number(field.dataset.lifeKm) * 1000, GEAR_RANGE);
    if (life !== null && !(life >= 1000 && life <= 99999000)) {
      status.classList.add("error-text");
      status.textContent = inputQuestion("distance", field.value, GEAR_RANGE) || t("Enter a distance between {min} and {max}.", { min: km(1000), max: km(99999000) });
      field.focus();
      return;
    }
    button.disabled = true;
    status.classList.remove("error-text");
    status.textContent = t("Saving…");
    try {
      await post(`gear/${encodeURIComponent(li.dataset.ref)}`, {
        status: value("status"),
        life_km: life === null ? null : life / 1000,
        note: value("note") || null,
      });
      dropForm(kept, formKey(form));
      const fresh = await redrawItem(li, view, ctx, "[type=submit]");
      const said = fresh?.querySelector("[data-gear-status]");
      if (said) said.textContent = t("Saved.");
    } catch (error) {
      button.disabled = false;
      status.classList.add("error-text");
      status.textContent = t("Not saved: {error}", { error: error.message });
    }
  });
  const km = Number(li.dataset.km) || null;
  const say = (text) => {
    const status = li.querySelector("[data-service-status]");
    if (status) status.textContent = text;
  };
  li.querySelector("[data-service-add]")?.addEventListener("click", async () => {
    const name = li.querySelector("[name=svc_what]");
    const what = name.value.trim();
    if (!what) {
      say(t("Say what the maintenance is, for example a new chain."));
      name.focus();
      return;
    }
    const field = li.querySelector("[name=svc_km]");
    const metres = fromInput("distance", field.value, null, GEAR_RANGE);
    if (metres !== null && !(metres > 0)) {
      say(inputQuestion("distance", field.value, GEAR_RANGE) || t("Give the distance as a number."));
      field.focus();
      return;
    }
    const everyKm = metres === null ? null : metres / 1000;
    const everyDays = Number(li.querySelector("[name=svc_days]").value) || null;
    try {
      await post(`gear/${encodeURIComponent(li.dataset.ref)}/service`, { what, every_km: everyKm, every_days: everyDays, km_now: km });
      dropForm(kept, formKey(li.querySelector(".gear-service-add")));
      await redrawItem(li, view, ctx, "[name=svc_what]");
    } catch (error) {
      say(error.message);
    }
  });
  for (const button of li.querySelectorAll("[data-service-done]")) {
    button.addEventListener("click", async () => {
      try {
        await post(`gear/service/${encodeURIComponent(button.dataset.serviceDone)}/done`, { km_now: km });
        await redrawItem(li, view, ctx, `[data-service-done="${CSS.escape(button.dataset.serviceDone)}"]`);
      } catch (error) {
        say(error.message);
      }
    });
  }
  for (const button of li.querySelectorAll("[data-service-remove]")) {
    button.addEventListener("click", async () => {
      try {
        await post(`gear/service/${encodeURIComponent(button.dataset.serviceRemove)}/remove`, {});
        await redrawItem(li, view, ctx, "[name=svc_what]");
      } catch (error) {
        say(error.message);
      }
    });
  }
}

// Gear of your own: swim gear (pull buoy, paddles, fins), a wetsuit, a trainer (#114). The
// button opens a small form; the new item then opens in the list with focus.
function ownHtml() {
  return `<p class="actions"><button class="btn" type="button" data-gear-own-open aria-expanded="false" aria-controls="gear-own">${esc(t("Add gear of your own"))}</button></p>
    <form class="card gear-own" id="gear-own" data-gear-own data-keep data-dirty-key="gear-own" aria-labelledby="gear-own-title" hidden>
      <h2 id="gear-own-title">${esc(t("Gear of your own"))}</h2>
      <p class="sub" id="gear-own-help">${esc(t("Swim gear such as a pull buoy, paddles or fins, a wetsuit or a trainer. Link it to a workout on its page; it has no distance total."))}</p>
      <div class="gear-form">
        <label for="gear-own-name">${esc(t("Name"))}</label><input id="gear-own-name" name="own_name" maxlength="80" aria-describedby="gear-own-help">
        <label for="gear-own-kind">${esc(t("Kind"))}</label>
        <select class="btn" id="gear-own-kind" name="own_kind">${OWN_KINDS.map(([value, label]) => `<option value="${value}">${esc(t(label))}</option>`).join("")}</select>
        <p class="actions"><button class="btn primary" type="submit">${esc(t("Add"))}</button>
          <button class="btn" type="button" data-gear-own-cancel>${esc(t("Cancel"))}</button></p>
        <p class="sub" role="status" data-gear-own-status></p>
      </div></form>`;
}

function bindOwn(view, ctx) {
  const opener = view.querySelector("[data-gear-own-open]");
  const form = view.querySelector("[data-gear-own]");
  if (!opener || !form) return;
  const status = form.querySelector("[data-gear-own-status]");
  const name = form.querySelector("[name=own_name]");
  const show = (open) => {
    form.hidden = !open;
    opener.setAttribute("aria-expanded", String(open));
    if (open) name.focus();
  };
  opener.addEventListener("click", () => show(form.hidden));
  form.querySelector("[data-gear-own-cancel]").addEventListener("click", () => {
    form.reset();
    dropForm(inPlace(view, KEEP), formKey(form));
    show(false);
    opener.focus();
  });
  form.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    event.preventDefault(); // in the chat it would close the chat
    form.querySelector("[data-gear-own-cancel]").click();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    status.classList.remove("error-text");
    const text = name.value.trim();
    if (!text) {
      status.textContent = t("Give the gear a name first.");
      name.focus();
      return;
    }
    try {
      const reply = await post("gear-own", { name: text, kind: form.querySelector("[name=own_kind]").value });
      dropForm(inPlace(view, KEEP), formKey(form));
      await render(view, { ...ctx, openRef: reply.data.ref });
    } catch (error) {
      status.classList.add("error-text");
      status.textContent = t("Not saved: {error}", { error: error.message });
    }
  });
}

// The mapping card: open while something is left to match, closed once all is matched.
function mapCardHtml(m) {
  const left = m.items.filter((item) => !item.saved).length;
  if (left || !m.items.length || !m.garmin_collected) {
    return `<section class="card gear-map" aria-labelledby="gear-map-title" data-gear-map>${mapHtml(m)}</section>`;
  }
  return `<details class="card collapsible gear-map-done" name="gear-cards"><summary>${esc(t("Gear on Strava and Garmin"))} <span class="sub">· ${esc(t("all matched"))}</span></summary>
    <div class="gear-map" data-gear-map>${mapHtml(m, { heading: false })}</div></details>`;
}

// The one-time mapping to Garmin's gear list (#114). Strava's items are their own Strava
// slot; a suggestion is only used once you save it.
function mapHtml(m, { heading = true } = {}) {
  const head = `${heading ? `<h2 id="gear-map-title">${esc(t("Gear on Strava and Garmin"))}</h2>` : ""}
    <p class="sub">${esc(t("Match each item once with its Garmin item, so the gear you link on a workout can go to Garmin too. A Strava bike or pair of shoes is its own Strava item. Gear without a match stays in VibeSynergy."))}</p>`;
  if (!m.items.length) return `${head}<p class="sub">${esc(t("No gear to match yet."))}</p>`;
  if (!m.garmin_collected) return `${head}<p class="sub">${esc(t("There is no Garmin gear list yet. It comes in with the next Garmin sync."))}</p>`;
  const accept = m.suggested
    ? `<div class="ql-actions"><button class="btn primary" type="button" data-gear-map-accept>${esc(t("Use the suggested matches ({n})", { n: m.suggested }))}</button></div>`
    : "";
  const rows = m.items.map((item, index) => {
    const id = `gear-map-${index}`;
    const suggested = m.garmin.find((g) => g.uuid === item.suggestion);
    const choice = item.saved ? (item.garmin || "none") : "";
    const option = (value, label) => `<option value="${esc(value)}"${value === choice ? " selected" : ""}>${esc(label)}</option>`;
    const where = item.strava ? t("On Strava") : t("Only in VibeSynergy");
    const hint = suggested && !item.saved
      ? `<p class="sub" id="${id}-hint">${esc(t("Suggested: {name}", { name: suggested.name }))}</p>`
      : "";
    return `<li><label for="${id}">${esc(item.name)} <span class="sub">(${esc(where)})</span></label>
      <select class="btn" id="${id}" data-gear-map-ref="${esc(item.ref)}"${hint ? ` aria-describedby="${id}-hint"` : ""}>
        ${item.saved ? "" : option("", t("Not matched yet"))}
        ${option("none", t("Not on Garmin"))}
        ${m.garmin.map((g) => option(g.uuid, g.name)).join("")}
      </select>${hint}</li>`;
  }).join("");
  return `${head}${accept}<ul class="plain gear-map-list">${rows}</ul><p class="sub" role="status" data-gear-map-status></p>`;
}

function bindMap(box) {
  const redraw = (data, message, focus) => {
    box.innerHTML = mapHtml(data, { heading: Boolean(box.closest("section")) });
    bindMap(box);
    const status = box.querySelector("[data-gear-map-status]");
    if (status && message) status.textContent = message;
    if (focus) box.querySelector(focus)?.focus();
  };
  const fail = (error) => {
    const status = box.querySelector("[data-gear-map-status]");
    if (!status) return;
    status.classList.add("error-text");
    status.textContent = t("Not saved: {error}", { error: error.message });
  };
  box.querySelector("[data-gear-map-accept]")?.addEventListener("click", async () => {
    try {
      const reply = await post("gear-map", { accept_suggestions: true });
      redraw(reply.data, t("Saved."), "[data-gear-map-ref]");
    } catch (error) { fail(error); }
  });
  for (const select of box.querySelectorAll("[data-gear-map-ref]")) {
    select.addEventListener("change", async () => {
      if (!select.value) return;
      const ref = select.dataset.gearMapRef;
      try {
        const reply = await post("gear-map", { choices: { [ref]: select.value === "none" ? null : select.value } });
        redraw(reply.data, t("Saved."), `[data-gear-map-ref="${CSS.escape(ref)}"]`);
      } catch (error) { fail(error); }
    });
  }
}
