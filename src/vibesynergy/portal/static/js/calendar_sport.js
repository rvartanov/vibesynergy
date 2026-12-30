// The sport of a calendar item (#424 sport addendum): the Sport row under the kind, what the
// sport decides for a race (its distances, the climb, pool or open water, and for a
// multisport race the format, the standard distance and the legs), and the sport icon in the
// calendar. The distances and formats come from the KB article race-formats (the server's
// `race_formats`), never from here; this file only knows the names.
// Every choice is a real radio group: role="radiogroup" with role="radio" buttons and
// aria-checked, arrow keys move the choice, Tab leaves the group; each keeps its value in a
// hidden field, so the sheet's unsaved-input store keeps it too.
import { ICONS, iconSvg } from "./ds_icons.js";
import { distance, esc, fromInput, inputQuestion, inputText, inputUnit, number, parseDecimal } from "./format.js";
import { N, t } from "./i18n.js";

/** Every item sport, the six chips first (the server's `item_sports.SPORTS`). */
export const SPORT_LABELS = {
  run: N("Running"),
  trail: N("Trail"),
  ride: N("Cycling"),
  swim: N("Swimming"),
  strength: N("Strength"),
  multisport: N("Multisport"),
  treadmill: N("Treadmill running"),
  mtb: N("Mountain bike"),
  gravel: N("Gravel"),
  virtual_ride: N("Indoor cycling"),
  open_water: N("Open water swimming"),
  walk: N("Walking"),
  hike: N("Hiking"),
  yoga: N("Yoga or mobility"),
  rowing: N("Rowing"),
  nordic_ski: N("Cross-country skiing"),
  other: N("Other sport"),
};
const ALL = Object.keys(SPORT_LABELS);
const CHIPS = ALL.slice(0, 6);
const NO_RACE = ["strength", "yoga"];
/** The kinds that have a sport (the server's `item_sports.SPORT_KINDS`). */
export const SPORT_KINDS = ["race", "workout", "group_training", "coaching_session"];
export const hasSport = (kind) => SPORT_KINDS.includes(kind);

const LEG_LABELS = { swim: N("Swim"), ride: N("Bike"), run: N("Run"), rowing: N("Rowing"), transition: N("Transition"), other: N("Other leg") };
const FORMAT_LABELS = { triathlon: N("Triathlon"), duathlon: N("Duathlon"), aquathlon: N("Aquathlon"), swimrun: N("Swimrun"), other: N("Other format") };
const STANDARD_LABELS = { sprint: N("Sprint"), olympic: N("Olympic"), middle: N("Middle (half)"), full: N("Full"), standard: N("Standard"), long: N("Long") };
const ICON_OF = {
  run: "sport-shoe", trail: "sport-shoe", treadmill: "sport-shoe",
  ride: "bike", mtb: "bike", gravel: "bike", virtual_ride: "bike",
  swim: "waves", open_water: "waves", strength: "dumbbell", yoga: "person-standing",
  multisport: "repeat", walk: "footprints", hike: "footprints",
};

// A workout of the library has a sport of its own (run, ride, swim, strength, core, mobility,
// pilates, yoga); the item it goes on has one of the item sports. Core is strength work, and
// mobility, pilates and yoga are the item sport "Yoga or mobility".
const TEMPLATE_AS = { core: "strength", mobility: "yoga", pilates: "yoga" };
/** The item sport a library workout of `sport` goes on. */
export const itemSportOf = (sport) => TEMPLATE_AS[sport] || sport;
/** Whether a library workout of `sport` fits an item of `itemSport`. */
export const templateFits = (sport, itemSport) => itemSportOf(sport) === itemSport;

export const sportName = (sport) => t(SPORT_LABELS[sport] || SPORT_LABELS.other);

/** The sport's icon before a title in the calendar, with its name for a screen reader; ""
 * without a sport. */
export function sportIconHtml(sport, { size = 14 } = {}) {
  if (!sport) return "";
  const icon = ICON_OF[sport] && ICONS[ICON_OF[sport]] ? ICON_OF[sport] : "activity";
  return `<span class="sport-ic" data-sport-icon="${esc(sport)}">${iconSvg(icon, { size })}<span class="visually-hidden">${esc(sportName(sport))}: </span></span>`;
}

// The sport chosen last, per race or item: the suggestion for a new one.
const LAST = { race: "vs-last-race-sport", item: "vs-last-sport" };
// A sport picked from "More…": the seventh chip from then on.
const SEVENTH = "vs-seventh-sport";
const stored = (key) => {
  try {
    return globalThis.localStorage?.getItem(key) || "";
  } catch {
    return "";
  }
};
const store = (key, value) => {
  try {
    globalThis.localStorage?.setItem(key, value);
  } catch {
    /* private mode: nothing to keep */
  }
};
// The sport of the last race or item, "" when there was none.
function known(race) {
  const last = stored(race ? LAST.race : LAST.item);
  return ALL.includes(last) && !(race && NO_RACE.includes(last)) ? last : "";
}

/** The suggested sport of a new item or race: the last one used, else running. */
export function suggestedSport(race) {
  return known(race) || "run";
}
/** Keep the sport just saved, for the next suggestion. */
export function rememberSport(race, sport) {
  if (sport) store(race ? LAST.race : LAST.item, sport);
}

// One radio group: buttons with role="radio", the value in a hidden field `name`.
function radioGroup(name, pairs, current, { label, extra = "", tag = "" } = {}) {
  const radios = pairs.map(([value, text]) => {
    const on = String(value) === String(current ?? "");
    return `<button type="button" class="item-radio" role="radio" data-radio="${esc(value)}" aria-checked="${on}" tabindex="${on ? 0 : -1}"><span class="item-radio-tick" aria-hidden="true">✓</span>${esc(text)}${on && tag ? ` <span class="item-tag">${esc(tag)}</span>` : ""}</button>`;
  });
  const group = `<div class="item-radios" role="radiogroup" aria-label="${esc(label)}" data-group="${esc(name)}">${radios.join("")}</div>`;
  return `${extra ? `<div class="item-radios-wrap">${group}${extra}</div>` : group}<input type="hidden" name="${esc(name)}" value="${esc(current ?? "")}">`;
}

/** Set every radio group of `root` from its hidden field (after a restore, or a change). */
export function syncGroups(root) {
  for (const group of root.querySelectorAll("[data-group]")) {
    const value = root.querySelector(`input[name="${group.dataset.group}"]`)?.value ?? "";
    const radios = [...group.querySelectorAll('[role="radio"]')];
    if (!radios.some((r) => r.dataset.radio === value) && radios.length) radios.forEach((r, i) => (r.tabIndex = i ? -1 : 0));
    for (const r of radios) {
      const on = r.dataset.radio === value;
      r.setAttribute("aria-checked", String(on));
      if (radios.some((x) => x.dataset.radio === value)) r.tabIndex = on ? 0 : -1;
    }
  }
}

/** A click or arrow key on a radio: pick it (its hidden field gets the value and a change
 * event). True when it was one. */
export function pickRadio(event) {
  const radio = event.target.closest?.('[role="radio"]');
  const group = radio?.closest("[data-group]");
  if (!group) return false;
  const form = group.closest("form");
  let target = radio;
  if (event.type === "keydown") {
    const keys = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };
    if (!(event.key in keys) || event.altKey) return false;
    event.preventDefault();
    const radios = [...group.querySelectorAll('[role="radio"]')].filter((r) => !r.hidden);
    target = radios[(radios.indexOf(radio) + keys[event.key] + radios.length) % radios.length];
  }
  const input = form.querySelector(`input[name="${group.dataset.group}"]`);
  if (event.type === "keydown") target.focus();
  if (input.value === target.dataset.radio) return true;
  input.value = target.dataset.radio;
  syncGroups(group.parentElement);
  input.dispatchEvent(new Event("change", { bubbles: true }));
  return true;
}

/** The Sport row: six chips (a race has no strength) and the seventh one picked from
 * "More…", "suggested" on the prefilled choice until one is picked. An item from
 * RunSynergy shows its sport as text. */
export function sportRowHtml(v, { race, fromSource, suggested }) {
  if (fromSource) {
    return `<div class="item-block" data-sport-block><div class="item-row"><span class="item-k">${esc(t("Sport"))}</span><span class="item-v">${v.sport ? `${sportIconHtml(v.sport)}${esc(sportName(v.sport))}` : esc(t("None"))}</span></div><input type="hidden" name="sport" value="${esc(v.sport || "")}"></div>`;
  }
  const sport = v.sport || "";
  return `<div class="item-block" data-sport-block><div class="item-row item-big">
      <span class="item-k" id="item-sport-label">${esc(t("Sport"))}</span>
      <div data-sport-chips>${sportChipsHtml(sport, { race, suggested })}</div>
      <p class="item-eff" data-sport-hint${suggested ? "" : " hidden"}>${esc(!known(race) ? t("Running is filled in. Tap another sport to switch.") : race ? t("Suggested: the sport of your last race. Tap another to switch.") : t("Suggested: your last used sport. Tap another to switch."))}</p>
      <p class="item-eff" data-race-only>${esc(t("You cannot add strength competitions here."))}</p>
      <div class="item-all" data-sport-all role="group" aria-labelledby="item-sport-all" hidden>
        <p class="item-k" id="item-sport-all">${esc(t("All sports"))}</p>
        <div class="item-all-list">${ALL.map((s) => `<button type="button" class="btn item-all-pick" data-sport-pick="${esc(s)}"${race && NO_RACE.includes(s) ? " data-no-race" : ""}>${sportIconHtml(s)}${esc(sportName(s))}</button>`).join("")}</div>
        <p class="item-eff">${esc(t("A sport you pick here that is not in the row stands there as the seventh chip next time."))}</p>
      </div></div></div>`;
}

function sportChipsHtml(sport, { race, suggested }) {
  const seventh = stored(SEVENTH);
  const chips = [...CHIPS];
  for (const extra of [seventh, sport]) if (ALL.includes(extra) && !chips.includes(extra)) chips.push(extra);
  const shown = chips.filter((s) => !(race && NO_RACE.includes(s))).map((s) => [s, sportName(s)]);
  const more = `<button type="button" class="item-radio item-more-btn" data-sport-more aria-expanded="false">${esc(t("More…"))}</button>`;
  return radioGroup("sport", shown, sport, { label: t("Sport"), extra: more, tag: suggested ? t("suggested") : "" });
}

/** Draw the chips again (a race shows no strength; a sport from "More…" is a chip). */
export function redrawSportChips(form, { race, suggested = false, seventh = null }) {
  if (seventh && !CHIPS.includes(seventh)) store(SEVENTH, seventh);
  const box = form.querySelector("[data-sport-chips]");
  if (!box) return;
  const sport = form.elements.sport.value;
  box.innerHTML = sportChipsHtml(sport, { race, suggested });
  for (const b of form.querySelectorAll("[data-sport-pick]")) b.hidden = race && b.hasAttribute("data-no-race");
}

// A race: what the sport decides --------------------------------------------------------

const km = (metres) => distance(metres, metres % 1000 ? 1 : 0);
const distanceText = (metres, sport) => (sport === "swim" ? `${number(metres, 0)} m` : km(metres));

/** The fields of a race that its sport decides, drawn into [data-race-sport]. `state`
 * holds the values while the sheet is open: they stay when the sport changes and back. */
export function raceSportHtml(state, kb, { race = true } = {}) {
  const sport = state.sport;
  if (sport === "multisport") return multisportHtml(state, kb, { race });
  if (!race) return "";
  const rules = kb?.sports?.[sport] || {};
  const presets = rules.presets_m || [];
  const metres = state.distance_m;
  const preset = presets.find((p) => metres != null && Math.abs(p - metres) < 1);
  let pick = state.distancePick || (preset !== undefined ? String(preset) : metres != null ? "other" : "");
  const storedKm = parseDecimal(state.otherKm);
  let otherMetres = state.otherKm === undefined ? metres : storedKm === null ? null : storedKm * 1000;
  if (pick && pick !== "other" && !presets.some((p) => String(p) === pick)) {
    // A chip of the sport before: its distance stays, as Other (board 6: nothing is lost).
    otherMetres = Number(pick);
    pick = "other";
  }
  const other = pick === "other";
  const pairs = [...presets.map((p) => [String(p), distanceText(p, sport)]), ["other", t("Other distance")]];
  let html = `<div class="item-row item-big"><span class="item-k">${esc(t("Distance"))}</span>
      ${radioGroup("distance_pick", pairs, pick, { label: t("Distance") })}
      <label class="item-other" data-distance-other${other ? "" : " hidden"}><span>${esc(t("Distance ({unit})", { unit: inputUnit("distance") }))}</span> <input class="item-chip" name="distance_km" inputmode="decimal" value="${esc(other || state.otherKm ? inputText("distance", otherMetres) : "")}"></label></div>`;
  if (rules.elevation) {
    const unit = inputUnit("elevation");
    const label = rules.elevation_optional ? t("Elevation gain ({unit}, optional)", { unit }) : t("Elevation gain ({unit})", { unit });
    html += `<div class="item-row"><label class="item-k" for="item-elev">${esc(label)}</label><input class="item-chip" id="item-elev" name="elevation_m" inputmode="decimal" value="${esc(inputText("elevation", parseDecimal(state.elevation_m)))}"></div>`;
  }
  if (rules.water) {
    html += `<div class="item-row item-big"><span class="item-k">${esc(t("Water"))}</span>${radioGroup("water", [["pool", t("Pool")], ["open_water", t("Open water")]], state.water || "pool", { label: t("Water") })}</div>`;
  }
  return html;
}

/** The standard distance these legs are, or null (`race_formats.standard_of`). */
export function standardOf(kb, format, legs) {
  const table = kb?.formats?.[format];
  if (!table || !legs?.length) return null;
  for (const [name, distances] of Object.entries(table.standards || {})) {
    const same = table.legs.length === legs.length && table.legs.every((leg, i) => leg === legs[i].sport && (leg === "transition" ? true : Number(distances[i]) === Number(legs[i].distance_m)));
    if (same) return name;
  }
  return null;
}

/** The legs of a standard distance, or of the format with empty distances ("custom"). */
export function legsOf(kb, format, standard) {
  const table = kb?.formats?.[format];
  if (!table) return null;
  const distances = standard && standard !== "custom" ? table.standards?.[standard] : null;
  return table.legs.map((sport, i) => ({ sport, distance_m: sport === "transition" || !distances ? null : distances[i], goal_time: null }));
}

// A leg's name: its own key first ("leg: Run" is "Lopen", where "Run" alone is a verb).
function legLabel(sport) {
  const name = LEG_LABELS[sport] || LEG_LABELS.other;
  const own = t(`leg: ${name}`);
  return own === `leg: ${name}` ? t(name) : own;
}

function legName(legs, i) {
  const leg = legs[i];
  const name = legLabel(leg.sport);
  if (leg.sport !== "transition") return name;
  return `${name} ${legs.slice(0, i + 1).filter((l) => l.sport === "transition").length}`;
}
const seconds = (text) => {
  const m = /^(\d{1,3}):([0-5]\d):([0-5]\d)$/.exec(String(text || "").trim());
  return m ? Number(m[1]) * 3600 + Number(m[2]) * 60 + Number(m[3]) : null;
};
const clock = (s) => `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;

function multisportHtml(state, kb, { race }) {
  const formats = Object.keys(kb?.formats || {});
  const format = race ? state.format || "" : "";
  const table = kb?.formats?.[format];
  const legs = state.legs || [];
  const standards = Object.keys(table?.standards || {});
  const customised = format && legs.length && !state.standard;
  let html = "";
  if (race) {
    html += `<div class="item-row item-big"><span class="item-k">${esc(t("Format"))}</span>${radioGroup("race_format", formats.map((f) => [f, t(FORMAT_LABELS[f] || f)]), format, { label: t("Format") })}</div>`;
    if (standards.length) {
      const pairs = [...standards.map((s) => [s, t(STANDARD_LABELS[s] || s)]), ["custom", t("Custom distance")]];
      html += `<div class="item-row item-big"><span class="item-k">${esc(t("Standard distance"))}</span>${radioGroup("race_standard", pairs, state.standard || "", { label: t("Standard distance") })}
        <p class="item-eff">${esc(t('From the knowledge base. Fills in the legs below. "Custom distance": you fill in the distance of each leg yourself.'))}</p></div>`;
    } else if (format) html += `<p class="item-eff item-pad">${esc(t("Own legs: no standard distance."))}</p>`;
  }
  if (!legs.length) return html;
  const editing = state.editLegs || format === "other" || !race;
  const rows = legs.map((leg, i) => {
    const name = legName(legs, i);
    const kind = leg.sport === "swim" ? "swimLeg" : "distance";
    const unit = inputUnit(kind);
    const value = inputText(kind, leg.distance_m);
    const field = leg.sport === "transition" ? "" : `<label class="item-leg-dist"><span class="visually-hidden">${esc(t("Distance of {leg}", { leg: name }))}</span><input class="item-chip" data-leg-distance="${i}" inputmode="decimal" value="${esc(value)}"> ${unit}</label>`;
    const tools = editing
      ? `<div class="item-leg-tools">
          <button class="btn small" type="button" data-leg-up="${i}" aria-label="${esc(t("Move {leg} up", { leg: name }))}"${i ? "" : " disabled"}>↑ ${esc(t("Up"))}</button>
          <button class="btn small" type="button" data-leg-down="${i}" aria-label="${esc(t("Move {leg} down", { leg: name }))}"${i < legs.length - 1 ? "" : " disabled"}>↓ ${esc(t("Down"))}</button>
          ${legs.length > 2 ? `<button class="btn small danger" type="button" data-leg-remove="${i}" aria-label="${esc(t("Remove {leg}", { leg: name }))}">${esc(t("Remove"))}</button>` : ""}</div>`
      : "";
    return `<li class="item-leg" data-leg="${i}" tabindex="-1"><span class="item-leg-name">${editing ? `${i + 1}. ` : ""}${esc(name)}</span>${field}${tools}</li>`;
  });
  const total = legs.reduce((sum, l) => sum + (Number(l.distance_m) || 0), 0);
  const add = editing
    ? `<div class="item-row"><button class="btn small" type="button" data-leg-add aria-expanded="false">${esc(t("+ Add a leg"))}</button>
        <div class="item-leg-add" data-leg-choices role="group" aria-label="${esc(t("Add a leg"))}" hidden>${(kb?.leg_sports?.length ? kb.leg_sports : Object.keys(LEG_LABELS)).map((s) => `<button class="btn small" type="button" data-leg-new="${esc(s)}">${esc(legLabel(s))}</button>`).join("")}</div></div>`
    : "";
  const label = customised ? `<span class="item-tag">${esc(t("Customised"))}</span>` : "";
  const edit = race && format !== "other" ? `<button class="btn small" type="button" data-legs-edit aria-expanded="${editing}">${esc(t("Edit"))}</button>` : "";
  html += `<div class="item-row item-big"><div class="item-legs-head"><span class="item-k" id="item-legs-label">${esc(t("Legs"))}</span>${label}${edit}</div>
      <ol class="item-legs" aria-labelledby="item-legs-label">${rows.join("")}</ol>
      <p class="item-eff">${esc(t("Total"))}: ${esc(total ? km(total) : "–")}</p></div>${add}`;
  return html;
}

/** The goal time per leg, behind Details under the total goal time: a hint only, the
 * total leads (the maintainer's choice). */
export function legGoalsHtml(state) {
  const legs = state.legs || [];
  if (!legs.length) return "";
  let html = "";
  const sum = legs.reduce((s, l) => s + (seconds(l.goal_time) || 0), 0);
  const goal = seconds(state.goal_time);
  const hint = sum && goal ? (sum === goal ? t("The legs add up to {sum}; that is the total.", { sum: clock(sum) }) : t("The legs add up to {sum}; the total is {total}. The total leads.", { sum: clock(sum), total: clock(goal) })) : "";
  html += `<details name="item-leg-goals" class="item-row item-big item-leg-goals" data-leg-goals${state.goalsOpen ? " open" : ""}><summary>${esc(t("Details: goal time per leg"))}</summary>
      ${legs.map((leg, i) => `<div class="item-row"><label class="item-k" for="item-leg-goal-${i}">${esc(legName(legs, i))}</label><input class="item-chip" id="item-leg-goal-${i}" data-leg-goal="${i}" inputmode="numeric" placeholder="0:30:00" value="${esc(leg.goal_time || "")}"></div>`).join("")}
      <p class="item-eff" data-leg-goal-hint aria-live="polite">${esc(hint)}</p></details>`;
  return html;
}

/** The typed values of the legs back into `state` (before drawing again or saving). */
export function readLegs(root, state) {
  for (const input of root.querySelectorAll("[data-leg-distance]")) {
    const leg = state.legs?.[Number(input.dataset.legDistance)];
    if (!leg) continue;
    const kind = leg.sport === "swim" ? "swimLeg" : "distance";
    const metres = fromInput(kind, input.value, leg.distance_m);
    leg.distance_m = metres;
    leg.ask = inputQuestion(kind, input.value);
  }
  for (const input of root.querySelectorAll("[data-leg-goal]")) {
    const leg = state.legs?.[Number(input.dataset.legGoal)];
    if (leg) leg.goal_time = input.value.trim() || null;
  }
  const goals = root.querySelector("[data-leg-goals]");
  if (goals) state.goalsOpen = goals.open;
}

/** The legs as the server stores them, or a problem: a leg goal time that is no time. */
export function legsForSave(state) {
  const legs = (state.legs || []).map((l) => ({ sport: l.sport, distance_m: l.sport === "transition" ? null : l.distance_m, goal_time: l.goal_time || null }));
  if (legs.some((leg) => leg.distance_m != null && !(leg.distance_m > 0))) return { problem: state.legs.find((leg) => leg.ask)?.ask || t("Give the distance as a number.") };
  const bad = legs.find((l) => l.goal_time && seconds(l.goal_time) === null);
  return bad ? { problem: t("Hours, minutes and seconds, for example 3:30:00.") } : { legs };
}

export { distanceText, legName };
