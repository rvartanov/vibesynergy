// Planning & progress → Build a plan: what a new plan is built for and how. The goal
// is one of your races or a new one; the sport is running, triathlon, cycling or swimming,
// every distance or a custom one, and its type. The training methods come from the knowledge
// base (#253): only those that fit the sport and distance are offered; the chosen one has a
// closed card right under the choice that says how VibeSynergy applies it (#252). Choosing
// one fills in its defaults, and an option it excludes is greyed out with the reason. The builder's choices have a one-line explanation
// from the knowledge base too. Filled in from the current plan. "Build on your recent training"
// (#251, on by default) starts the plan from where you are instead of from zero. The choices
// follow from each other (#339, plan_choices.js): the main race decides the sport, the sport
// the methods; "No race" offers only a method that works without one (stay fit, #287). Strength,
// mobility (#126) and core & stability (#250) are three ticks next to the test weeks: the
// method places them (how often and when). Fixed moments (#249) are every kind of session that is
// always in your week, with load, time of day and how often.
// They are an accordion: one closed row each with a summary ("Thu · evening — Pilates 60' ·
// easy · every week"), one open at a time; a new one opens with focus in its first field.
// Your edits stay on the page until you choose Save (#245): then a preview shows what they
// would change in your season plan, and you carry them out, keep them as a draft or cancel
// (plan_preview.js). Open drafts of these settings are listed above the form.
// Mixed-sport seasons (#254): every race in the season is listed with its priority (or the
// one VS proposes); a B or C race in another sport than the goal's gets a race block, and per
// such sport you choose whether to train it and with which sport method. One Save covers the
// settings and the race priorities together.
// The form is six sections (#270, #339), each a closed row with a one-line summary and the
// first open: Doel en sport, Methode, Uren en trainingsdagen, Vaste momenten, Voorkeuren,
// Wedstrijden. They are one accordion (#334): opening one closes the others and
// scrolls it into view. Weekday choices are toggle chips (aria-pressed) with "Geen
// voorkeur"; options show only when they apply; Save stays at the bottom of the screen.
// Voorkeuren holds the day preferences (#335: swim days, the long run and long ride): soft,
// named in the preview when not met. Two sessions on one day are the method's (#339).
// What you fill in is also kept in this tab (#266, dirty_forms.js): after a reload the
// builder offers it back, until you carry it out or save it as a draft. While the form has
// unsaved input the page never refreshes by itself.
import { firstOpen, oneOpenPerGroup, scrollOnOpen } from "./accordion.js";
import { get } from "./api.js";
import { DAYS, chipsHtml, chipValues, shortWeekday, toggleChip } from "./chips.js";
import { dropUnsaved, keepUnsaved, markDirty, offerRestore, storedUnsaved } from "./dirty_forms.js";
import { esc, hoursMinutes, shortDate, weekday } from "./format.js";
import { N, locale, t } from "./i18n.js";
import { allowedSports, allowedTypes, fitChoices, fits, offeredMethods as methodsOnOffer, sportFromName, triathlonByName } from "./plan_choices.js";
import { prefConflicts } from "./plan_prefs_check.js";
import { returning } from "./view_memory.js";
import { UNUSED_PREF_KEYS, bindDrafts, blockText, changeProblem, draftsHtml, loadDrafts, outcomeText, previewChange, startPointText, unusedText } from "./plan_preview.js";

const LABELS = {
  run: N("Running"),
  triathlon: N("Triathlon"),
  ride: N("Cycling"),
  swim: N("Swimming"),
  time_trial: N("Time trial"),
  road_race: N("Road race"),
  gran_fondo: N("Gran fondo"),
  "750m": "750 m",
  "1500m": "1500 m",
  "3800m": "3800 m",
  "5k": "5 km",
  gravel: N("Gravel"),
  mtb: N("Mountain bike"),
  open_water: N("Open water"),
  pool: N("Pool"),
  "10k": "10 km",
  half: N("Half marathon"),
  marathon: N("Marathon"),
  ultra: N("Ultra"),
  super_sprint: N("Super sprint"),
  sprint: N("Sprint"),
  olympic: N("Olympic"),
  middle: N("Middle distance (70.3)"),
  full: N("Full distance"),
  custom: N("Custom"),
  road: N("Road"),
  trail: N("Trail"),
  cross: N("Cross"),
  offroad: N("Off-road"),
  friel: N("Friel periodisation"),
  polarised: N("Polarised (80/20)"),
  pyramidal: N("Pyramidal"),
  "3:1": N("3 load weeks, 1 recovery week"),
  "2:1": N("2 load weeks, 1 recovery week"),
  none: N("No fixed rhythm (the method decides)"),
  block: N("Blocks (one hard week, then lighter weeks)"),
};
const label = (key) => t(LABELS[key] || key);
// Fixed moments (#249): every kind the plan knows, grouped, with load, time of day, how
// often, whether it counts toward the week's hours and whether it stays in race week. The
// defaults per kind (load, counting) come from the server (choices.fixed.kinds).
const FIXED_GROUPS = [
  [N("Running"), [["run", N("Road run")], ["trail_run", N("Trail run")], ["coaching", N("Giving a training")]]],
  [N("Cycling"), [["ride", N("Road ride")], ["mountain_bike", N("Mountain bike")], ["virtual_ride", N("Indoor ride")]]],
  [N("Swimming"), [["swim", N("Pool swim")], ["open_water", N("Open water swim")]]],
  [N("Strength & classes"), [["strength", N("Strength")], ["pilates", N("Pilates")], ["core", N("Core & stability")], ["yoga", N("Yoga")], ["group_class", N("Group class")], ["mobility", N("Mobility")]]],
  [N("Other"), [["walk", N("Walk")], ["hike", N("Hike")], ["workout", N("Other workout")]]],
];
const FIXED_TIMES = { morning: N("Morning"), afternoon: N("Afternoon"), evening: N("Evening") };
const FIXED_LOADS = { easy: N("Easy"), moderate: N("Moderate"), hard: N("Hard") };
const FIXED_FREQUENCIES = { weekly: N("Every week"), biweekly: N("Every other week"), optional: N("Sometimes (optional)") };
const pick = (values, current) => Object.entries(values).map(([v, l]) => `<option value="${v}"${v === current ? " selected" : ""}>${esc(t(l))}</option>`).join("");

// A new moment, or one whose kind changed, starts from that kind's defaults.
function kindDefaults(kind, c) {
  const found = c.fixed?.kinds?.[kind] || {};
  return { load: found.load || "moderate", counts_toward_hours: Boolean(found.counts_toward_hours) };
}

// The one-line summary of a closed moment (#266 follow-up): "Mon · evening — Pilates 60' ·
// easy · every week".
const FIXED_OFTEN = { weekly: N("every week"), biweekly: N("every other week"), optional: N("sometimes") };
const KIND_NAMES = Object.fromEntries(FIXED_GROUPS.flatMap(([, items]) => items));

export function fixedSummary(m) {
  const lower = (key, values) => (values[key] ? t(values[key]).toLowerCase() : "");
  const what = (m.name || "").trim() || t(KIND_NAMES[m.kind] || "Fixed moment");
  const when = [shortWeekday(Number(m.day) || 0), lower(m.time || "evening", FIXED_TIMES)].filter(Boolean).join(" · ");
  const rest = [`${what} ${Math.round(Number(m.minutes) || 60)}'`, lower(m.load || "moderate", FIXED_LOADS), lower(m.frequency || "weekly", FIXED_OFTEN)].filter(Boolean).join(" · ");
  return `${when} — ${rest}`;
}

// A closed row per moment; one is open at a time (a named <details> group, and the toggle
// handler in mountBuilder for browsers without it). `open` is the index shown open.
function fixedHtml(m, i, open) {
  const id = `fixed-${i}`;
  const kinds = FIXED_GROUPS.map(([group, items]) => `<optgroup label="${esc(t(group))}">${items.map(([k, l]) => `<option value="${k}"${k === m.kind ? " selected" : ""}>${esc(t(l))}</option>`).join("")}</optgroup>`).join("");
  const biweekly = m.frequency === "biweekly";
  const title = t("Fixed moment {n}", { n: i + 1 });
  return `<details class="fixed-moment collapsible" name="fixed-moments" data-fixed="${i}"${i === open ? " open" : ""}>
    <summary><b>${esc(title)}</b> <span class="sub" data-fixed-summary>${esc(fixedSummary(m))}</span></summary>
    <fieldset class="settings-field"><legend class="visually-hidden">${esc(title)}</legend>
      <label>${esc(t("Kind"))} <select class="btn" name="fixed_kind">${kinds}</select></label>
      <label>${esc(t("Name"))} <input class="btn" name="fixed_name" maxlength="80" value="${esc(m.name)}"></label>
      <label>${esc(t("Day"))} <select class="btn" name="fixed_day">${DAYS.map((d, j) => `<option value="${j}"${j === m.day ? " selected" : ""}>${esc(t(d))}</option>`).join("")}</select></label>
      <label>${esc(t("Time of day"))} <select class="btn" name="fixed_time">${pick(FIXED_TIMES, m.time || "evening")}</select></label>
      <label>${esc(t("Minutes"))} <input class="btn" type="number" min="10" max="300" step="5" name="fixed_minutes" value="${esc(m.minutes)}"></label>
      <label>${esc(t("Load"))} <select class="btn" name="fixed_load">${pick(FIXED_LOADS, m.load || "moderate")}</select></label>
      <label>${esc(t("How often"))} <select class="btn" name="fixed_frequency" aria-describedby="${id}-often">${pick(FIXED_FREQUENCIES, m.frequency || "weekly")}</select></label>
      ${biweekly ? `<label>${esc(t("Every other week from"))} <input class="btn" type="date" name="fixed_start" required value="${esc(m.start || "")}"></label>` : ""}
      <label class="check"><input type="checkbox" name="fixed_counts"${m.counts_toward_hours ? " checked" : ""}> <span>${esc(t("Counts toward the week's hours"))}</span></label>
      <label class="check"><input type="checkbox" name="fixed_race_week"${m.in_race_week ? " checked" : ""}> <span>${esc(t("Also in race week"))}</span></label>
      <p class="sub" id="${id}-often">${esc(t("Sometimes: not planned. If you do it, the AI coach adjusts that week."))}</p>
      <button class="btn" type="button" data-fixed-remove="${i}">${esc(t("Remove"))}</button>
    </fieldset></details>`;
}

// Fixed moments (#249): sessions that are always in your week, such as a group training.
function fixedSectionHtml(s, c, open = null) {
  const rows = (s.fixed || []).map((m, i) => fixedHtml(m, i, open)).join("");
  const max = c.fixed?.max || 10;
  return `<p class="sub">${esc(t("Sessions that are always there, like a group training. A fixed moment takes the place of a session of the same kind that day; a class comes on top. Every moment gets a complete workout."))}</p>
    <div class="fixed-moments" data-fixed-list>${rows}</div>
    ${(s.fixed || []).length < max ? `<button class="btn" type="button" data-fixed-add>${esc(t("Add a fixed moment"))}</button>` : ""}`;
}

// Weekday choices as compact toggle chips (#270): chips.js, shared with the chat's forms.
const hasChips = (form, key) => Boolean(form.querySelector(`[data-chips="${key}"]`));
const chipDays = (form, key) => chipValues(form, key).map(Number);

// Strength, mobility (#126) and core & stability (#250): three ticks in the method's section
// (#339). Always there for every method; greyed out with the reason only where the method
// excludes it. How often and when come from the method (its [mobility] and [core]).
const LIGHT = {
  mobility: {
    toggle: N("Mobility"),
    intro: N("Short sessions for hips, ankles, back and shoulders. They count as light training: never on a hard day and never in place of another session."),
    missing: N("Your training method has no mobility sessions yet. Until your AI coach adds them, the plan has none."),
  },
  core: {
    toggle: N("Core & stability"),
    intro: N("Sessions for a stable trunk and hips: planks, anti-rotation and hip work on a mat. They count as light to moderate training: never on a hard day and never in place of another session."),
    missing: N("Your training method has no core and stability sessions yet. Until your AI coach adds them, the plan has none."),
  },
};

function lightTick(key, s, c) {
  const text = LIGHT[key];
  const addon = addonOf(s, c, key);
  const excluded = addon?.mode === "excludes";
  const on = Boolean(s[key]?.on) && !excluded;
  const notes = [
    excluded ? t("Does not fit {method}: {reason}", { method: methodName(c, s.method), reason: addon.reason || "" }) : addon?.mode === "includes" ? t("Part of the method") : "",
    t(text.intro),
    c[key]?.defaults || excluded ? "" : t(text.missing),
    c.help?.options?.[key] || "",
  ].filter(Boolean).map((x) => `<br><span class="sub">${esc(x)}</span>`).join("");
  return `<label class="check${excluded ? " is-disabled" : ""}"><input type="checkbox" name="${key}_on"${on ? " checked" : ""}${excluded ? " disabled" : ""}> <span>${esc(t(text.toggle))}${notes}</span></label>`;
}

// Only on or off is chosen; what was chosen before (#126, #268) is no longer used and goes
// with this save (#339).
function collectLight(key, form) {
  const box = form.elements[`${key}_on`];
  return { on: Boolean(box?.checked) && !box.disabled };
}

// Training methods (#252, #253) -----------------------------------------------------------
const MODES = { includes: N("Part of the method"), recommends: N("Recommended"), allows: N("Possible"), excludes: N("Does not fit") };
const ADDONS = {
  strength: N("Strength training"), core: N("Core & stability"), mobility: N("Mobility"), tests: N("Tests"),
  doubles: N("Two sessions on one day"), bricks: N("Bricks"), strides: N("Strides"), hills: N("Hills"),
  lactate_testing: N("Lactate measuring"), low_hr_cap: N("Heart-rate ceiling"), race_pace_blocks: N("Race-pace blocks"), open_water: N("Open water"),
};
const methodInfo = (c, id) => c.method_info?.[id] || { id, name: label(id) };
const methodName = (c, id) => methodInfo(c, id).name || label(id);

// The methods on offer for this sport, distance and main race (#339, plan_choices.js).
function offeredMethods(s, c) {
  return methodsOnOffer(s, c.method_info, c.methods || []);
}

// What the chosen method says about an option: includes, recommends, allows or excludes.
function addonOf(s, c, key) {
  return methodInfo(c, s.method).addons?.[key] || null;
}

function cardSectionHtml(section) {
  const items = (section.items || []).map((x) => `<li>${esc(x)}</li>`).join("");
  return `<h3>${esc(section.title)}</h3>${section.text ? `<p>${esc(section.text)}</p>` : ""}${items ? `<ul>${items}</ul>` : ""}`;
}

// The description of the chosen method only, right under the choice and closed (#252):
// choosing another method redraws the form, so the card always follows the choice.
function methodCardHtml(s, c) {
  const id = s.method;
  if (!id) return "";
  const info = methodInfo(c, id);
  const body = info.card_complete && (info.card || []).length
    ? info.card.map(cardSectionHtml).join("")
    : `<p class="sub">${esc(t("The description of this method is missing in the knowledge base."))}</p>`;
  const modes = c.help?.modes || {};
  const addons = Object.entries(info.addons || {}).map(([key, a]) => `<li><b>${esc(t(ADDONS[key] || key))}</b>: ${esc(t(MODES[a.mode] || a.mode))}${a.reason ? ` · <span class="sub">${esc(a.reason)}</span>` : modes[a.mode] ? ` · <span class="sub">${esc(modes[a.mode])}</span>` : ""}</li>`).join("");
  const missing = (info.missing || []).length && !info.builtin
    ? `<p class="sub">${esc(t("Not complete in the knowledge base: {list}", { list: info.missing.slice(0, 6).join(", ") }))}</p>` : "";
  const link = info.builtin ? "" : `<p><a href="#/coach/knowledge/${encodeURIComponent(info.slug || `method-${id}`)}">${esc(t("Read the whole method"))}</a></p>`;
  return `<details class="collapsible method-card" data-method-card="${esc(id)}">
    <summary>${esc(t("About {method}", { method: info.name || label(id) }))}</summary>
    ${body}${addons ? `<h3>${esc(t("What it includes"))}</h3><ul>${addons}</ul>` : ""}${missing}${link}</details>`;
}

// Methods that would fit but miss part of their article in the knowledge base.
function missingMethodsHtml(s, c) {
  const ids = offeredMethods(s, c);
  const not = (c.unavailable || []).filter((m) => !ids.includes(m.id) && fits(m, s.sport, s.distance));
  return not.length
    ? `<p class="sub" data-methods-missing>${esc(t("Not available yet, because the knowledge base misses part of it: {list}.", { list: not.map((m) => m.name).join(", ") }))}</p>` : "";
}

// One line from the knowledge base under a choice (#252); nothing without the article.
function helpLine(c, key, id) {
  const text = c.help?.options?.[key];
  return text ? `<p class="sub field-help" id="${esc(id)}">${esc(text)}</p>` : "";
}

function described(c, key, id) {
  return c.help?.options?.[key] ? ` aria-describedby="${esc(id)}"` : "";
}

// A switch for an add-on: greyed out with the reason when the method excludes it, with
// "part of the method" when it includes it, and its explanation from the KB.
function addonCheck(s, c, key, name, text) {
  const addon = addonOf(s, c, key);
  const excluded = addon?.mode === "excludes";
  const note = excluded
    ? t("Does not fit {method}: {reason}", { method: methodName(c, s.method), reason: addon.reason || "" })
    : addon?.mode === "includes" ? t("Part of the method") : "";
  const help = c.help?.options?.[key] || "";
  const sub = [note, help].filter(Boolean).map((x) => `<br><span class="sub">${esc(x)}</span>`).join("");
  return `<label class="check${excluded ? " is-disabled" : ""}"><input type="checkbox" name="${name}"${s[name] && !excluded ? " checked" : ""}${excluded ? " disabled" : ""}> <span>${esc(text)}${sub}</span></label>`;
}

// Choosing a method fills in its defaults (#253).
function withMethodDefaults(settings, c) {
  const info = methodInfo(c, settings.method);
  const d = info.defaults || {};
  const out = { ...settings };
  if (info.rhythms?.length) out.rhythm = info.rhythms.includes(d.rhythm) ? d.rhythm : info.rhythms[0];
  if (Number.isFinite(Number(d.taper_weeks))) out.taper_weeks = Number(d.taper_weeks);
  for (const key of ["strength", "tests"]) if (typeof d[key] === "boolean") out[key] = d[key];
  for (const key of ["mobility", "core"]) if (typeof d[key] === "boolean") out[key] = { on: d[key] };
  for (const key of ["strength", "tests"]) if (info.addons?.[key]?.mode === "excludes") out[key] = false;
  for (const key of ["mobility", "core"]) if (info.addons?.[key]?.mode === "excludes") out[key] = { on: false };
  // A tick the method recommends or includes, without a default of its own, starts ticked.
  for (const key of ["strength", "mobility", "core"]) {
    if (typeof d[key] === "boolean" || !["includes", "recommends"].includes(info.addons?.[key]?.mode)) continue;
    if (key === "strength") out.strength = true;
    else out[key] = { on: true };
  }
  return out;
}

function options(values, current) {
  return values.map((v) => `<option value="${esc(v)}"${String(v) === String(current) ? " selected" : ""}>${esc(label(v))}</option>`).join("");
}

// The sports and types the main race allows (#339, plan_choices.js).
function allowedSportsOf(race, s, c) {
  return allowedSports(s.goal?.none ? null : race?.sport, c.race_sports || {}, Object.keys(c.sports));
}

function allowedTypesOf(race, s, c, types) {
  return allowedTypes(s.goal?.none ? null : race?.sport, c.race_types || {}, types);
}

// No method on offer: for "No race" only a method that works without one (#287).
function noMethodHtml(s, ids) {
  if (ids.length) return "";
  const text = s.goal?.none
    ? t("No training method for this sport works without a race; choose a race or another sport.")
    : t("No training method fits this sport and distance.");
  return `<p class="notice warning" data-no-method>${esc(text)}</p>`;
}

function methodOptions(s, c) {
  return offeredMethods(s, c).map((id) => `<option value="${esc(id)}"${id === s.method ? " selected" : ""}>${esc(methodName(c, id))}</option>`).join("");
}

const rhythmKey = (r) => ({ "3:1": "rhythm_3_1", "2:1": "rhythm_2_1", none: "rhythm_none", block: "rhythm_block" })[r] || "rhythm_3_1";

// The races in the season (#254) ---------------------------------------------------------
const RACE_SPORTS = { run: N("Running"), trail: N("Trail"), ride: N("Cycling"), swim: N("Swimming"), triathlon: N("Triathlon"), duathlon: N("Duathlon"), other: N("Other") };
const SPORT_WORDS = { run: N("sport.running"), ride: N("sport.cycling"), swim: N("sport.swimming") };

function seasonRacesHtml(data) {
  const goal = data.settings?.goal?.race;
  const rows = (data.season_races || []).map((x, i) => {
    const r = { ...x, goal: x.id === goal };
    const sport = r.sport ? t(RACE_SPORTS[r.sport] || r.sport) : "–";
    const km = r.distance_km ? ` · ${r.distance_km} km` : "";
    const value = r.goal ? "A" : r.picked ?? (r.priority || (x.goal ? "" : r.proposed) || "");
    const id = `season-race-${i}`;
    const proposed = !r.priority && r.proposed && !r.goal && !x.goal ? `<span class="sub" id="${id}-note">${esc(t("proposed by VibeSynergy"))}</span>` : "";
    const choice = r.goal
      ? `<span>${esc(t("A (your goal)"))}</span>`
      : `<label><span class="visually-hidden">${esc(t("Priority of {name}", { name: r.title }))}</span><select class="btn" name="season_race" data-race="${esc(r.id)}"${proposed ? ` aria-describedby="${id}-note"` : ""}>
          <option value=""${value === "" ? " selected" : ""}>${esc(t("No priority"))}</option>
          ${["A", "B", "C"].map((p) => `<option${p === value ? " selected" : ""}>${p}</option>`).join("")}</select></label> ${proposed}`;
    return `<tr><th scope="row">${esc(r.title)}<div class="sub">${esc(shortDate(r.date))} · ${esc(sport)}${esc(km)}</div></th>
      <td>${choice}</td><td>${r.block ? esc(t("own block")) : "–"}</td></tr>`;
  }).join("");
  if (!rows) return "";
  return `<h3 id="builder-season-races">${esc(t("Races in your season"))}</h3>
    <p class="sub">${esc(t("Your goal race sets the season. Mark the others B or C; VibeSynergy proposes a priority for races without one. A B or C race in another sport gets its own block of that sport."))}</p>
    <div class="table-wrap"><table class="builder-season-races" aria-labelledby="builder-season-races">
      <thead><tr><th scope="col">${esc(t("Race"))}</th><th scope="col">${esc(t("Priority"))}</th><th scope="col">${esc(t("Block"))}</th></tr></thead>
      <tbody>${rows}</tbody></table></div>`;
}

function blockSportsHtml(s, c) {
  return (c.block_sports || []).map((b) => {
    const word = t(SPORT_WORDS[b.sport] || b.sport);
    const chosen = (s.sport_methods || {})[b.sport] || b.chosen || b.suggested;
    const methods = (b.methods || []).map((m) => `<option value="${esc(m.id)}"${m.id === chosen ? " selected" : ""}>${esc(m.name)}</option>`).join("");
    const on = (s.block_sports || {})[b.sport] !== false && b.on !== false;
    return `<fieldset class="settings-field" data-block-sport="${esc(b.sport)}"><legend>${esc(t("Train {sport} for your other races", { sport: word }))}</legend>
      <p class="sub">${esc(t("For: {races}.", { races: (b.races || []).join(", ") }))}</p>
      <label class="check"><input type="checkbox" name="block_on_${esc(b.sport)}"${on ? " checked" : ""}> <span>${esc(t("Add {sport} blocks to the plan", { sport: word }))}<br><span class="sub">${esc(t("Off: only the race itself, with easy days around it."))}</span></span></label>
      ${methods ? `<label>${esc(t("Method for {sport}", { sport: word }))} <select class="btn" name="block_method_${esc(b.sport)}">${methods}</select></label>` : `<p class="sub">${esc(t("No sport method for {sport} in the knowledge base yet: the blocks use the season method's own sessions.", { sport: word }))}</p>`}
    </fieldset>`;
  }).join("");
}

// The race priorities you changed (or accepted from the proposal) as race edits.
function raceEdits(form, data) {
  const out = [];
  const stored = new Map((data.season_races || []).map((r) => [r.id, r]));
  // The goal race is the A race of the season.
  const goal = stored.get(form.elements.goal?.value);
  if (goal && goal.priority !== "A") out.push({ subject: "race", action: "change", id: goal.id, values: { priority: "A" } });
  for (const select of form.querySelectorAll('[name="season_race"]')) {
    const race = stored.get(select.dataset.race);
    if (!race || (race.priority || "") === select.value) continue;
    out.push({ subject: "race", action: "change", id: race.id, values: { priority: select.value } });
  }
  return out;
}

// Day preferences (#270, trimmed in #335) ---------------------------------------------------
// All optional and soft: the plan follows them when the method's spacing and hard-day rules
// allow, otherwise the nearest day that fits, named in the preview. A fixed moment wins. Only
// the swim days and the long-session day per sport with one, plus at most sessions a day: the
// method places the rest, and the AI coach moves a single session. Every day preference is
// several weekdays or none; each is a closed row with its choice ("Long run: Sat or Sun").
const PREF_DAYS = {
  swim_days: [N("Swim days"), N("Also the days the pool is open.")],
  long_run_days: [N("Long run"), ""],
  long_ride_days: [N("Long ride"), ""],
};
// Day choices that contradict the rest days (#290 F19): warned before you build.
const CONFLICTS = {
  long_rest: N("{sport}: a long-session day is a rest day ({days}). The rest day wins."),
  swim_rest: N("{sport}: a swim day is a rest day ({days}). The rest day wins."),
};

// The plan's own sports: a triathlon has all three.
const planSports = (s) => (s.sport === "triathlon" ? ["swim", "ride", "run"] : [s.sport].filter((x) => ["swim", "ride", "run"].includes(x)));

// The preferences that apply to these settings (#270: show options only when they apply).
function prefKeys(s) {
  const sports = planSports(s);
  return [sports.includes("swim") && "swim_days", sports.includes("run") && "long_run_days", sports.includes("ride") && "long_ride_days"].filter(Boolean);
}

const lower = (x) => String(x).toLocaleLowerCase(locale());
const orList = (items) => items.join(` ${t("or")} `);

function prefChoice(key, value) {
  if (!value?.length) return t("no preference");
  return orList(value.map((d) => lower(shortWeekday(Number(d)))));
}

// Preference rows are an accordion (#247): one named group, one row open at a time.
function prefRowHtml(key, value, openKey, s) {
  const [title, own] = PREF_DAYS[key];
  // The brick goes with the long ride (#335): said where there is one.
  const hint = key === "long_ride_days" && s.sport === "triathlon" ? N("The brick goes with it, unless a fixed moment says otherwise.") : own;
  return `<details class="collapsible pref-row" name="builder-prefs" data-pref-row="${key}" data-open-key="pref-${key}"${openKey === `pref-${key}` ? " open" : ""}>
    <summary>${esc(t(title))} <span class="sub" data-pref-summary="${key}">${esc(prefChoice(key, value))}</span></summary>
    ${chipsHtml(`pref-${key}`, value, { legend: t(title), hint: hint ? t(hint) : "", hideLegend: true })}</details>`;
}

function unusedHtml(c) {
  const text = unusedText(c.preferences?.unused);
  if (!text) return "";
  return `<div class="notice" data-pref-unused><p>${esc(t("No longer used: {list}. The plan ignores these choices now; your next Save removes them.", { list: text }))}</p></div>`;
}

function prefsHtml(s, c, open) {
  const p = s.preferences || {};
  const keys = prefKeys(s);
  const openKey = firstOpen(keys.map((k) => `pref-${k}`), open);
  const rows = keys.length ? `<div class="pref-rows">${keys.map((k) => prefRowHtml(k, p[k], openKey, s)).join("")}</div>` : "";
  return `<p class="sub">${esc(t("All optional. Your method places the other sessions. The plan follows these where your method's rules allow; otherwise the nearest day that fits, and the preview says so. A fixed moment goes first."))}</p>
    ${unusedHtml(c)}
    <div data-pref-conflicts aria-live="polite">${conflictsHtml(s)}</div>
    ${rows}`;
}

// The warning for day choices that contradict the rest days (#290 F19); empty when none do.
function conflictsHtml(s) {
  const found = prefConflicts(s.preferences, { sports: planSports(s), rest: restDays(s) });
  if (!found.length) return "";
  const lines = found.map((c) => `<li>${esc(t(CONFLICTS[c.kind], {
    sport: label(c.sport),
    days: c.days.map((d) => lower(shortWeekday(Number(d)))).join(", "),
  }))}</li>`).join("");
  return `<div class="notice warning" data-pref-conflict-list><p>${esc(t("These day choices contradict each other. The plan still builds and says which wishes it could not keep."))}</p><ul>${lines}</ul></div>`;
}

function collectPreferences(form, before) {
  const out = { ...(before || {}) };
  for (const group of form.querySelectorAll('[data-chips^="pref-"]')) {
    const key = group.dataset.chips.slice(5);
    const values = chipValues(form, group.dataset.chips);
    if (values.length) out[key] = values.map(Number);
    else delete out[key];
  }
  // The choices no longer used (#335, #339) and the "longest session" of before #290 F19 (the
  // server moved it to the long-session days): a save leaves them out.
  for (const key of [...UNUSED_PREF_KEYS, "longest"]) delete out[key];
  return Object.keys(out).length || before ? out : undefined;
}

// The builder in sections (#270): each a closed row with a one-line summary, the first open.
const SECTIONS = [
  ["goal", N("Goal and sport")], ["method", N("Method")], ["hours", N("Hours and training days")],
  ["fixed", N("Fixed moments")], ["prefs", N("Preferences")], ["races", N("Races")],
];
// The training days (#339): the days not chosen are rest days. Without a choice: every day.
const ALL_DAYS = [0, 1, 2, 3, 4, 5, 6];
const trainingDays = (s) => (Array.isArray(s.training_days) && s.training_days.length ? s.training_days.map(Number) : ALL_DAYS);
const restDays = (s) => ALL_DAYS.filter((d) => !trainingDays(s).includes(d));
const FIRST_OPEN = new Set(["section-goal"]);
// The plan settings beyond the plan form's choices (#417, #433): one form with them. These
// keys are what the plan form sends with its answers; the race, sport, method, hours and days
// are the form's own choices.
const DETAIL_KEYS = ["tests", "recent", "rhythm", "taper_weeks", "preferences", "fixed", "block_sports", "sport_methods"];
const SECTION_KEYS = SECTIONS.map(([key]) => `section-${key}`);

const numberText = (x) => (Number.isFinite(Number(x)) ? Number(x).toLocaleString(locale()) : "–");

function prefsSummary(s) {
  const p = s.preferences || {};
  const keys = prefKeys(s).filter((k) => p[k]?.length);
  const parts = keys.map((k) => `${t(PREF_DAYS[k][0])}: ${prefChoice(k, p[k])}`);
  if (!parts.length) return t("No preferences");
  return parts.length > 3 ? `${parts.slice(0, 3).join(" · ")} ${t("+{n} more", { n: parts.length - 3 })}` : parts.join(" · ");
}

// The one-line summaries of the closed sections.
function sectionSummaries(s, data) {
  const c = data.choices;
  const goal = s.goal?.none ? t("No race") : s.goal?.new ? s.goal.new.name || t("A new race…") : data.races.find((r) => r.id === s.goal?.race)?.title || "–";
  const train = trainingDays(s);
  const rhythm = { none: t("no fixed rhythm"), block: t("blocks") }[s.rhythm] || s.rhythm;
  const ticks = [s.tests && t("Test weeks"), s.strength && t("Strength training"), s.mobility?.on && t("Mobility"), s.core?.on && t("Core & stability")].filter(Boolean).map(lower);
  const fixed = (s.fixed || []).length;
  const races = (data.season_races || []).length;
  return {
    goal: `${goal} · ${label(s.sport)}, ${lower(label(s.distance))}`,
    method: [s.method ? methodName(c, s.method) : t("No method"), ...ticks].join(" · "),
    hours: [t("{min}–{max} h a week", { min: numberText(s.hours_min), max: numberText(s.hours_max) }), rhythm,
      train.length === 7 ? t("every day") : t("training days: {days}", { days: train.map((d) => lower(shortWeekday(d))).join(", ") })].join(" · "),
    fixed: fixed ? t("{n} fixed moments", { n: fixed }) : t("None"),
    prefs: prefsSummary(s),
    races: races ? t("{n} races", { n: races }) : t("No other races"),
  };
}

// The sections are one accordion (#334): opening one closes the others. Nested groups (the
// fixed moments, the preference rows) have names of their own, so they stay independent.
function sectionHtml(key, title, summary, body, open, hidden = false) {
  return `<details class="collapsible builder-section" name="builder-sections" data-section="${key}" data-open-key="section-${key}"${open.has(`section-${key}`) ? " open" : ""}${hidden ? " hidden" : ""}>
    <summary><span class="builder-section-title">${esc(t(title))}</span> <span class="sub" data-section-summary="${key}">${esc(summary)}</span></summary>
    <div class="builder-section-body">${body}</div></details>`;
}

// "Build on your recent training" (#251).
function recentHtml(s) {
  return `<label class="check"><input type="checkbox" name="recent"${s.recent !== false ? " checked" : ""}> <span>${esc(t("Build on your recent training"))}<br><span class="sub">${esc(t("The new plan starts from the hours you trained the last weeks and goes on with your rhythm and phase, instead of starting from zero."))}</span></span></label>`;
}

// The rhythm and the taper, as the method allows them.
function rhythmTaperHtml(s, c) {
  const info = methodInfo(c, s.method);
  const rhythms = info.rhythms?.length ? info.rhythms : c.rhythms;
  const taper = info.taper_weeks || {};
  return `<div><label>${esc(t("Rhythm"))} <select class="btn" name="rhythm"${described(c, rhythmKey(s.rhythm), "help-rhythm")}>${options(rhythms, s.rhythm)}</select></label>${helpLine(c, rhythmKey(s.rhythm), "help-rhythm")}</div>
      <div><label>${esc(t("Taper (weeks)"))} <input class="btn" type="number" min="${taper.min ?? 1}" max="${taper.max ?? 4}" step="1" name="taper_weeks" value="${esc(s.taper_weeks)}"${described(c, "taper_weeks", "help-taper")}></label>${helpLine(c, "taper_weeks", "help-taper")}</div>`;
}

function formHtml(data) {
  const s = data.settings;
  const c = data.choices;
  const open = data.open || FIRST_OPEN;
  // One section open at most, also when a redraw finds more (#334).
  const section = firstOpen(SECTION_KEYS, open);
  const sport = c.sports[s.sport] || c.sports.triathlon;
  const goalValue = s.goal?.none ? "none" : s.goal?.new ? "new" : s.goal?.race || "";
  // What the main race allows (#339): its sport, and the type of a trail race.
  const mainRace = choiceContext(s, data).race;
  const sportIds = allowedSportsOf(mainRace, s, c);
  const typeIds = allowedTypesOf(mainRace, s, c, sport.types);
  const methodIds = offeredMethods(s, c);
  const races = data.races.map((r) => `<option value="${esc(r.id)}"${r.id === goalValue ? " selected" : ""}>${esc(`${r.title} · ${r.date}${r.priority ? ` (${r.priority})` : ""}`)}</option>`).join("");
  const isNew = goalValue === "new";
  const custom = s.custom || {};
  const ownKm = { run: "run_km", ride: "bike_km", swim: "swim_km" };
  const customFields = s.distance === "custom"
    ? (s.sport === "triathlon"
      ? [["swim_km", t("Swim (km)")], ["bike_km", t("Bike (km)")], ["run_km", t("Run (km)")]]
      : [[ownKm[s.sport] || "run_km", t("Distance (km)")]])
        .map(([k, l]) => `<label>${esc(l)} <input class="btn" type="number" min="0.1" step="0.1" name="${k}" value="${esc(custom[k] ?? "")}"></label>`).join("")
    : "";
  const body = {
    goal: `<div class="settings-grid">
      <label>${esc(t("Main race"))} <select class="btn" name="goal">${races}<option value="new"${isNew ? " selected" : ""}>${esc(t("A new race…"))}</option><option value="none"${goalValue === "none" ? " selected" : ""}>${esc(t("No race (stay fit)"))}</option></select></label>
      ${isNew ? `<label>${esc(t("Name"))} <input class="btn" name="new_name" value="${esc(s.goal.new.name || "")}"></label>
        <label>${esc(t("Date"))} <input class="btn" type="date" name="new_date" value="${esc(s.goal.new.date || "")}"></label>
        <label>${esc(t("Priority"))} <select class="btn" name="new_priority">${c.priorities.map((p) => `<option${p === s.goal.new.priority ? " selected" : ""}>${p}</option>`).join("")}</select></label>` : ""}
      <label>${esc(t("Sport"))} <select class="btn" name="sport">${options(sportIds, s.sport)}</select></label>
      <label>${esc(t("Distance"))} <select class="btn" name="distance">${options(sport.distances, s.distance)}</select></label>
      <label>${esc(t("Type"))} <select class="btn" name="type">${options(typeIds, s.type)}</select></label>
      ${customFields}
    </div>
    ${sportIds.length < Object.keys(c.sports).length ? `<p class="sub">${esc(t("Your main race sets the sport."))}</p>` : ""}
    ${nameHint(s, c) ? `<p class="sub" data-name-hint>${esc(t("The name of your main race suggests {sport}; the plan's sport stays your choice.", { sport: lower(label(nameHint(s, c))) }))}</p>` : ""}`,
    method: `<div class="settings-grid">
      <div class="method-field"><label>${esc(t("Method"))} <select class="btn" name="method"${methodIds.length ? "" : " disabled"}>${methodOptions(s, c)}</select></label>${noMethodHtml(s, methodIds)}${methodCardHtml(s, c)}${missingMethodsHtml(s, c)}</div>
      ${addonCheck(s, c, "tests", "tests", t("Test weeks (FTP, CSS, run test)"))}
      ${addonCheck(s, c, "strength", "strength", t("Strength training"))}
      ${lightTick("mobility", s, c)}
      ${lightTick("core", s, c)}
      ${recentHtml(s)}
    </div>`,
    hours: `<div class="settings-grid">
      <label>${esc(t("Hours per week, at least"))} <input class="btn" type="number" min="1" max="40" step="0.5" name="hours_min" value="${esc(s.hours_min)}"></label>
      <label>${esc(t("Hours per week, at most"))} <input class="btn" type="number" min="1" max="40" step="0.5" name="hours_max" value="${esc(s.hours_max)}"></label>
      ${rhythmTaperHtml(s, c)}
    </div>
    ${chipsHtml("training_days", trainingDays(s), { legend: t("On which days do you train?"), none: null, min: c.min_training_days || 2, hint: t("The days you do not pick are rest days. Your method places the sessions, two on one day only when it allows that and no other day has room. You can change this at any time, also while the plan runs.") })}`,
    fixed: fixedSectionHtml(s, c, data.openFixed ?? null),
    prefs: prefsHtml(s, c, open),
    races: `${seasonRacesHtml(data) || `<p class="sub">${esc(t("No other races in your season."))}</p>`}${blockSportsHtml(s, c)}`,
  };
  const summary = sectionSummaries(s, data);
  return `<form class="card settings-section builder-form" data-builder data-dirty-key="plan-builder" novalidate>
    <h2 class="visually-hidden">${esc(t("Plan builder settings"))}</h2>
    ${SECTIONS.map(([key, title]) => sectionHtml(key, title, summary[key], body[key], new Set(section ? [section] : []))).join("")}
    <div class="builder-actions">
      <p class="actions"><button class="btn primary" type="button" data-builder-save>${esc(t("Save…"))}</button>
        <span class="sub">${esc(t("You first see what it changes in your plan."))}</span></p>
      <p class="sub" role="status" aria-live="polite" data-builder-status></p>
    </div>
  </form>
  <section class="card" aria-labelledby="builder-draft-title">
    <h2 id="builder-draft-title">${esc(t("Draft plan"))}</h2>
    <p class="sub">${esc(t("A first plan from these settings, to look at. Nothing changes in your plan; your AI coach fine-tunes it."))}</p>
    <button class="btn primary" type="button" data-builder-draft>${esc(t("Make a draft"))}</button>
    <p class="sub" role="status" data-draft-status></p>
    <div data-draft></div>
  </section>`;
}

// The fixed moments as filled in under `root` (#249).
function fixedOf(root) {
  return [...root.querySelectorAll("[data-fixed]")].map((row) => {
    const field = (name) => row.querySelector(`[name="${name}"]`);
    const moment = {
      day: Number(field("fixed_day").value),
      kind: field("fixed_kind").value,
      name: field("fixed_name").value.trim() || t("Fixed moment"),
      minutes: Math.round(Number(field("fixed_minutes").value) || 60),
      time: field("fixed_time").value,
      load: field("fixed_load").value,
      frequency: field("fixed_frequency").value,
      counts_toward_hours: field("fixed_counts").checked,
      in_race_week: field("fixed_race_week").checked,
    };
    if (moment.frequency === "biweekly") moment.start = field("fixed_start")?.value || "";
    return moment;
  });
}

// Race blocks (#254): per sport whether to train it, and its sport method.
function blocksOf(root, current) {
  const blockSports = current?.choices?.block_sports || [];
  if (!blockSports.length) return {};
  const field = (name) => root.querySelector(`[name="${name}"]`);
  const out = { block_sports: { ...(current?.settings?.block_sports || {}) } };
  const methods = { ...(current?.settings?.sport_methods || {}) };
  for (const b of blockSports) {
    out.block_sports[b.sport] = Boolean(field(`block_on_${b.sport}`)?.checked);
    const method = field(`block_method_${b.sport}`)?.value;
    if (method) methods[b.sport] = method;
  }
  if (Object.keys(methods).length) out.sport_methods = methods;
  return out;
}

function collect(form, sports, current) {
  const f = (name) => form.elements[name];
  const goal = f("goal").value === "new"
    ? { new: { name: f("new_name")?.value || "", date: f("new_date")?.value || "", priority: f("new_priority")?.value || "A" } }
    : f("goal").value === "none" ? { none: true } : { race: f("goal").value };
  const sport = f("sport").value;
  const distances = sports[sport].distances;
  const types = sports[sport].types;
  const out = {
    goal,
    sport,
    distance: distances.includes(f("distance").value) ? f("distance").value : sports[sport].default || distances[0],
    type: types.includes(f("type").value) ? f("type").value : types[0],
    method: f("method").disabled ? "" : f("method").value,
    hours_min: Number(f("hours_min").value),
    hours_max: Number(f("hours_max").value),
    rhythm: f("rhythm").value,
    taper_weeks: Number(f("taper_weeks").value),
    strength: f("strength").checked && !f("strength").disabled,
    tests: f("tests").checked && !f("tests").disabled,
    recent: f("recent").checked,
    mobility: collectLight("mobility", form),
    core: collectLight("core", form),
    // No longer used (#339): this save removes what was stored.
    doubles: null,
    strength_place: null,
  };
  out.training_days = chipDays(form, "training_days");
  const preferences = collectPreferences(form, current?.settings?.preferences);
  if (preferences) out.preferences = preferences;
  out.fixed = fixedOf(form);
  Object.assign(out, blocksOf(form, current));
  const custom = {};
  for (const key of ["swim_km", "bike_km", "run_km"]) if (f(key)?.value) custom[key] = Number(f(key).value);
  if (Object.keys(custom).length) out.custom = custom;
  return out;
}

const PHASES = { base: N("Base"), build: N("Build"), peak: N("Peak"), taper: N("Taper"), race: N("Race week") };
const KINDS = { load: N("load week"), recovery: N("recovery week"), taper: N("taper"), race: N("race") };
const SPORT_NAMES = { swim: N("Swim"), ride: N("Bike"), run: N("Run"), strength: N("Strength") };
const FIXED_NOTE = { easy: N("fixed, easy"), moderate: N("fixed, moderate"), hard: N("fixed, hard") };

// Where a session landed and why (#268): its time of day next to a fixed moment, the day it
// moved from, a lighter version, a fixed day or the placement of mobility, core or strength.
const PLACE_NOTE = {
  after_easy: N("after an easy session"), rest_day: N("on a rest day"), before_run: N("before a run"),
  with_strength: N("after a strength session"), hard_day: N("on a hard day"),
};
// Monday 0 … Sunday 6, as the preferences store them.
const dayIndex = (iso) => (new Date(`${iso}T12:00:00Z`).getUTCDay() + 6) % 7;

function placeNote(x) {
  const out = [];
  if (x.time && !x.fixed) out.push(t(FIXED_TIMES[x.time] || x.time).toLowerCase());
  if (x.moved_from) out.push(t("moved from {day}", { day: weekday(x.moved_from) }));
  if (x.eased_for && x.eased_for !== "race") out.push(t("lighter version"));
  if (x.pref) out.push((x.pref.days || []).includes(dayIndex(x.date)) ? t("your day") : t("not on your day"));
  if (x.fixed_day) out.push(t("fixed day"));
  else if (x.placement && ["mobility", "core", "strength"].includes(x.sport)) {
    const all = Array.isArray(x.placement) ? x.placement : [x.placement];
    const here = all.length === 1 ? all[0] : null;
    if (here) out.push(t(PLACE_NOTE[here] || here));
  }
  return out.map((n) => ` · ${n}`).join("");
}

function draftHtml(d) {
  const rows = d.weeks.map((w) => {
    const total = w.sessions.reduce((sum, x) => sum + x.minutes, 0);
    const split = Object.entries(w.sports).map(([sport, h]) => `${t(SPORT_NAMES[sport] || sport)} ${hoursMinutes(h * 3600)}`).join(" · ");
    const sessions = w.sessions.map((x) => `<li><span class="sub">${esc(weekday(x.date))}</span> ${esc(x.name)} <span class="sub">${esc(hoursMinutes(x.minutes * 60))}${x.fixed ? ` · ${esc(t(FIXED_NOTE[x.load] || "fixed"))}` : x.moved_for_fixed ? ` · ${esc(t("moved for a fixed moment"))}` : x.moved ? ` · ${esc(t("moved from a rest day"))}` : ""}${esc(placeNote(x))}</span></li>`).join("");
    const checks = (w.checks || []).length ? `<p class="sub" data-draft-checks>${esc(t("Not complete: {n} points, named in the notes.", { n: w.checks.length }))}</p>` : "";
    const now = w.current
      ? ` <span class="sub">· ${esc(t("now: {phase}, {hours}", { phase: w.current.phase || "–", hours: w.current.hours ? hoursMinutes(w.current.hours * 3600) : "–" }))}</span>`
      : "";
    return `<li><details class="collapsible" name="draft-weeks"><summary><b>${esc(shortDate(w.start))}</b> · ${esc(t(PHASES[w.phase] || w.phase))}, ${esc(t(KINDS[w.kind] || w.kind))} · ${esc(hoursMinutes(total * 60))}${now}</summary>
      <p class="sub">${esc(split)}</p>${checks}<ul class="plain">${sessions}</ul></details></li>`;
  }).join("");
  const start = startPointText(d.start_point);
  const blocks = (d.blocks || []).length
    ? `<h3>${esc(t("Race blocks in another sport"))}</h3><ul class="plain" data-draft-blocks>${d.blocks.map((b) => `<li>${esc(blockText(b))}</li>`).join("")}</ul>`
    : "";
  return `<p>${esc(t("{n} weeks from {start} to the race on {race}.", { n: d.weeks.length, start: shortDate(d.start), race: shortDate(d.race_date) }))}</p>
    ${start ? `<p class="sub" data-draft-start>${esc(t("Starting point"))}: ${esc(start)}</p>` : ""}${blocks}<ul class="plain">${rows}</ul>`;
}

function draftsCardHtml(drafts) {
  const mine = drafts.filter((d) => d.kind === "settings");
  if (!mine.length) return "";
  return `<section class="card" aria-labelledby="builder-drafts-title" data-builder-drafts>
    <h2 id="builder-drafts-title" tabindex="-1">${esc(t("Drafts"))}</h2>${draftsHtml(mine, { heading: false })}</section>`;
}

const UNSAVED = "plan-builder";

// The saved settings the kept input was typed over (#340): key order does not count.
function fingerprint(value) {
  const sorted = (v) => (Array.isArray(v) ? v.map(sorted) : v && typeof v === "object"
    ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, sorted(v[k])])) : v);
  return JSON.stringify(sorted(value ?? null));
}

// Input kept before #339 had rest days: they become the other days, and the form asks.
function keptInput(kept) {
  const s = kept?.settings;
  if (!s || !Array.isArray(s.rest_days) || Array.isArray(s.training_days)) return kept;
  const rest = s.rest_days.map(Number);
  const { rest_days: _, ...settings } = s;
  return { ...kept, settings: { ...settings, training_days: ALL_DAYS.filter((d) => !rest.includes(d)) }, converted: true };
}

// What the choices are checked against (#339): the main race, what each race sport allows,
// the sports and the methods.
function choiceContext(s, data) {
  const c = data.choices;
  return {
    race: s.goal?.race ? data.races.find((r) => r.id === s.goal.race) || null : null,
    raceSports: c.race_sports || {},
    raceTypes: c.race_types || {},
    sports: c.sports,
    methods: c.method_info || {},
    fallback: c.methods || [],
  };
}

// The sport a new main race's name suggests when it is not the plan's (#339): a hint, never
// a refusal. Null when the name suggests nothing or fits.
function nameHint(s, c) {
  if (!s.goal?.new) return null;
  const sport = sportFromName(s.goal.new.name, c.race_sport_words?.hints);
  if (!sport) return null;
  return ((c.race_sports || {})[sport] || [sport]).includes(s.sport) ? null : sport;
}

// The one line that says why a choice changed with an earlier one (#339).
function changeLine(x, s, c) {
  if (x.key === "sport" && x.by === "name") return t("Sport is now {sport}: the name of your main race says so.", { sport: lower(label(x.to)) });
  if (x.key === "sport") return t("Sport is now {sport}: it follows your main race.", { sport: lower(label(x.to)) });
  if (x.key === "type") return t("Type is now {type}: it follows your main race.", { type: lower(label(x.to)) });
  if (!x.to) return s.goal?.none
    ? t("{method} needs a race; choose a method that works without one.", { method: methodName(c, x.from) })
    : t("{method} does not fit this sport and distance; choose another method.", { method: methodName(c, x.from) });
  return t("Method is now {method}: {old} does not fit your choice.", { method: methodName(c, x.to), old: methodName(c, x.from) });
}

// The race priorities picked in the form so far (#254).
function picksOf(form) {
  return Object.fromEntries([...form.querySelectorAll('[name="season_race"]')].map((x) => [x.dataset.race, x.value]));
}

function withPicks(races, picks = {}) {
  return (races || []).map((r) => (r.id in picks ? { ...r, picked: picks[r.id] } : r));
}

// The builder's whole form, with its own Save and preview: a shared read-only plan shows it.
export async function mountBuilder(host, stale) {
  let [{ data }, drafts] = await Promise.all([get("plan/builder"), loadDrafts()]);
  if (stale() || !host.isConnected) return;
  let editing = null; // the draft whose settings are in the form (Bewerken)
  let current = data;
  const say = (text) => {
    const line = host.querySelector("[data-builder-status]");
    if (line) line.textContent = text;
  };
  // `openFixed` on `shown` picks the fixed moment shown open; else the one open now stays open.
  // The sections and preference rows open now stay open when the form is drawn again.
  const draw = ({ openFixed, ...shown }) => {
    const was = host.querySelector("details[data-fixed][open]")?.dataset.fixed;
    const open = openFixed !== undefined ? openFixed : was === undefined ? null : Number(was);
    const sections = host.querySelector("[data-builder]")
      ? new Set([...host.querySelectorAll("details[data-open-key][open]")].map((d) => d.dataset.openKey))
      : FIRST_OPEN;
    current = shown;
    host.innerHTML = draftsCardHtml(drafts) + formHtml({ ...shown, openFixed: open, open: sections });
    const form = host.querySelector("[data-builder]");
    form.addEventListener("change", (event) => {
      const settings = collect(form, shown.choices.sports, shown);
      const name = event.target?.name;
      // A fixed moment's kind brings its defaults; every other week asks for its start.
      const row = event.target?.closest?.("[data-fixed]");
      const before = row ? (shown.settings.fixed || [])[Number(row.dataset.fixed)] : null;
      const moment = row ? settings.fixed[Number(row.dataset.fixed)] : null;
      const kindChanged = Boolean(moment && name === "fixed_kind" && before?.kind !== moment.kind);
      if (kindChanged) Object.assign(moment, kindDefaults(moment.kind, shown.choices));
      // A new method brings its defaults and its own options (#253).
      if (name === "method" && settings.method !== shown.settings.method) Object.assign(settings, withMethodDefaults(settings, shown.choices));
      // A later choice that no longer fits an earlier one changes with it, said in one line
      // (#339): the main race decides the sport, the sport the method.
      const fitted = fitChoices(settings, choiceContext(settings, shown));
      Object.assign(settings, fitted.settings);
      // A new main race whose name says triathlon in whole words preselects it, once (#339);
      // any other name only suggests a sport (the line in the goal section).
      const words = shown.choices.race_sport_words || {};
      if (name === "new_name" && settings.goal.new && settings.sport !== "triathlon" && shown.choices.sports.triathlon
        && triathlonByName(settings.goal.new.name, words.triathlon) && !triathlonByName(shown.settings.goal?.new?.name, words.triathlon)) {
        fitted.changes.unshift({ key: "sport", from: settings.sport, to: "triathlon", by: "name" });
        const spec = shown.choices.sports.triathlon;
        Object.assign(settings, { sport: "triathlon", distance: (spec.distances || []).includes(settings.distance) ? settings.distance : spec.default || spec.distances?.[0] });
        Object.assign(settings, fitChoices(settings, choiceContext(settings, shown)).settings);
      }
      if (fitted.changes.some((x) => x.key === "method") && settings.method) Object.assign(settings, withMethodDefaults(settings, shown.choices));
      const fitLine = fitted.changes.map((x) => changeLine(x, settings, shown.choices)).join(" ");
      const redraw = fitted.changes.length || settings.goal.race !== shown.settings.goal?.race || settings.sport !== shown.settings.sport || settings.distance !== shown.settings.distance || Boolean(settings.goal.new) !== Boolean(shown.settings.goal?.new) || nameHint(settings, shown.choices) !== nameHint(shown.settings, shown.choices)
        || Boolean(settings.goal.none) !== Boolean(shown.settings.goal?.none) || settings.type !== shown.settings.type
        || settings.method !== shown.settings.method || settings.rhythm !== shown.settings.rhythm
        || settings.mobility.on !== Boolean(shown.settings.mobility?.on)
        || settings.core.on !== Boolean(shown.settings.core?.on)
        || settings.strength !== Boolean(shown.settings.strength)
        || settings.tests !== Boolean(shown.settings.tests)
        || kindChanged || Boolean(moment && name === "fixed_frequency" && (before?.frequency === "biweekly") !== (moment.frequency === "biweekly"));
      if (redraw) {
        // Keep the race priorities picked so far (#254).
        draw({ ...shown, settings, season_races: withPicks(shown.season_races, picksOf(form)) });
        // Keep the place you were: the redrawn form has the same field (WCAG 2.4.3).
        if (name) (row ? host.querySelector(`[data-fixed="${row.dataset.fixed}"] [name="${name}"]`) : host.querySelector(`[name="${name}"]`))?.focus();
      } else {
        current = { ...shown, settings };
        summarise(event.target);
      }
      say([fitLine, t("Not saved yet. Choose Save to see what it changes in your plan.")].filter(Boolean).join(" "));
      remember();
    });
  };
  // Keep the form's input in this tab, for after a reload (#266).
  const remember = () => {
    const form = host.querySelector("[data-builder]");
    if (!form) return;
    try {
      keepUnsaved(UNSAVED, { settings: collect(form, current.choices.sports, current), picks: picksOf(form), editing, base: fingerprint(data.settings) });
    } catch {
      return; // a form between two draws
    }
    host.querySelector(`[data-unsaved-restore="${UNSAVED}"]`)?.remove(); // you started anew
  };
  // A closed moment's, preference's and section's summary follows what you change.
  const summarise = (target) => {
    const form = host.querySelector("[data-builder]");
    if (!form) return;
    let settings;
    try {
      settings = collect(form, current.choices.sports, current);
    } catch {
      return; // a form between two draws
    }
    const row = target?.closest?.("[data-fixed]");
    const moment = row ? settings.fixed[Number(row.dataset.fixed)] : null;
    const line = row?.querySelector("[data-fixed-summary]");
    if (moment && line) line.textContent = fixedSummary(moment);
    const lines = sectionSummaries(settings, current);
    for (const el of form.querySelectorAll("[data-section-summary]")) el.textContent = lines[el.dataset.sectionSummary] ?? "";
    for (const el of form.querySelectorAll("[data-pref-summary]")) el.textContent = prefChoice(el.dataset.prefSummary, settings.preferences?.[el.dataset.prefSummary]);
    const warn = form.querySelector("[data-pref-conflicts]");
    const html = conflictsHtml(settings);
    if (warn && warn.innerHTML !== html) warn.innerHTML = html;
  };
  // One section, one fixed moment and one preference row open at a time, also where
  // <details name> is not supported (accordion.js); a section you open scrolls into view.
  oneOpenPerGroup(host);
  scrollOnOpen(host, "details.builder-section");
  // The first field you can see: in the open section (#340 may have opened another one).
  const firstField = () => host.querySelector("[data-builder] details.builder-section[open] :is(select, input):not([disabled])")
    || host.querySelector("[data-builder] select, [data-builder] input");
  const reload = async () => {
    [{ data }, drafts] = await Promise.all([get("plan/builder"), loadDrafts()]);
    editing = null;
  };
  draw(data);
  // Stored settings that no longer fit each other (#339; a race changed its sport, say):
  // the form shows them fitted, unsaved, with the reason.
  const fit = fitChoices(data.settings, choiceContext(data.settings, data));
  if (fit.changes.length && !storedUnsaved(UNSAVED)) {
    draw({ ...data, settings: { ...data.settings, ...fit.settings } });
    markDirty(UNSAVED);
    say([...fit.changes.map((x) => changeLine(x, fit.settings, data.choices)), t("Not saved yet. Choose Save to see what it changes in your plan.")].join(" "));
  }
  // Input from before a reload: offer it back, unless it is what the form shows already.
  const kept = keptInput(storedUnsaved(UNSAVED));
  const fresh = host.querySelector("[data-builder]");
  if (kept?.settings && JSON.stringify({ s: kept.settings, p: kept.picks || {} }) !== JSON.stringify({ s: collect(fresh, data.choices.sports, data), p: picksOf(fresh) })) {
    const restore = (focus = true) => {
      editing = kept.editing ?? null;
      draw({ ...data, settings: { ...data.settings, ...kept.settings }, season_races: withPicks(data.season_races, kept.picks) });
      markDirty(UNSAVED);
      say(t("Your unsaved changes are back. Choose Save to see what they change in your plan."));
      if (focus) firstField()?.focus();
    };
    // Back from another app after the browser threw the tab away (#340): the input simply
    // stays, as if nothing happened, when the saved settings are still the ones it was
    // typed over. Otherwise (a reload by hand, the page opened again, settings changed
    // meanwhile, input kept before #339) it asks first (#266).
    if (returning() && !kept.converted && kept.base === fingerprint(data.settings)) restore(false);
    else offerRestore(host, UNSAVED, { onRestore: restore, onDiscard: () => firstField()?.focus() });
  } else if (kept) dropUnsaved(UNSAVED);
  host.addEventListener("input", (event) => {
    if (!event.target.closest?.("[data-builder]")) return;
    summarise(event.target);
    remember();
  });
  bindDrafts(host, {
    drafts: () => drafts.filter((d) => d.kind === "settings"),
    onEdit: (draft) => {
      editing = draft.id;
      draw({ ...data, settings: { ...data.settings, ...draft.edit.settings } });
      markDirty(UNSAVED);
      remember();
      say(t("The draft is in the form. Choose Save to see what it changes."));
      firstField()?.focus();
    },
    after: async (text, focusOn) => {
      await reload();
      if (stale() || !host.isConnected) return;
      dropUnsaved(UNSAVED);
      draw(data);
      say(text);
      (focusOn?.isConnected ? focusOn : host.querySelector("[data-builder-save]"))?.focus();
    },
  });
  host.addEventListener("click", async (event) => {
    // A weekday chip (#270): on or off; "No preference" clears the others (chips.js). It
    // fires "change": the same path as any other field (unsaved input, summaries, kept).
    if (toggleChip(event, say)) return;
    const add = event.target.closest("[data-fixed-add]");
    const remove = event.target.closest("[data-fixed-remove]");
    if (add || remove) {
      const form = host.querySelector("[data-builder]");
      const settings = collect(form, current.choices.sports, current);
      if (add) settings.fixed.push({ day: 1, kind: "run", name: t("Group training"), minutes: 60, time: "evening", frequency: "weekly", in_race_week: false, ...kindDefaults("run", current.choices) });
      else settings.fixed.splice(Number(remove.dataset.fixedRemove), 1);
      // A new moment opens with focus in its first field; after a remove all are closed.
      draw({ ...current, settings, openFixed: add ? settings.fixed.length - 1 : null });
      markDirty(UNSAVED);
      remember();
      host.querySelector(add ? "[data-fixed]:last-of-type [name=fixed_kind]" : "[data-fixed-add]")?.focus();
      say(t("Not saved yet. Choose Save to see what it changes in your plan."));
      return;
    }
    const saveButton = event.target.closest("[data-builder-save]");
    if (saveButton) {
      const form = host.querySelector("[data-builder]");
      const settings = collect(form, current.choices.sports, current);
      if (settings.goal.new && (!settings.goal.new.name || !settings.goal.new.date)) {
        say(t("Give the new race a name and a date first."));
        return;
      }
      // The choices must fit each other (#339); the server refuses them too.
      if (!settings.method) {
        say(settings.goal.none
          ? t("No training method for this sport works without a race; choose a race or another sport.")
          : t("Choose a training method that fits your sport first."));
        return;
      }
      if (settings.training_days.length < (current.choices.min_training_days || 2)) {
        say(t("Choose at least {n} training days.", { n: current.choices.min_training_days || 2 }));
        return;
      }
      say(t("Working out what it changes…"));
      try {
        const edits = [{ subject: "settings", settings }, ...raceEdits(form, current)];
        const result = await previewChange({ edits, opener: saveButton, draftId: editing });
        if (stale() || !host.isConnected) return;
        if (result.action === "cancel") {
          // The form still holds your input, so it stays kept for after a reload.
          say(t("Not saved yet. Choose Save to see what it changes in your plan."));
          return;
        }
        await reload();
        dropUnsaved(UNSAVED); // carried out or saved as a draft
        draw(data);
        say(outcomeText(result));
        host.querySelector("[data-builder-save]")?.focus();
      } catch (error) {
        say(t("Not saved: {error}", { error: changeProblem(error) }));
      }
      return;
    }
    if (!event.target.closest("[data-builder-draft]")) return;
    const status = host.querySelector("[data-draft-status]");
    status.textContent = t("Making the draft…");
    try {
      const { data: d } = await get("plan/builder/draft");
      if (stale() || !host.isConnected) return;
      host.querySelector("[data-draft]").innerHTML = draftHtml(d);
      status.textContent = "";
    } catch (error) {
      status.textContent = t(error.message);
    }
  });
}

// --- the plan settings in the one plan form (#417, #433) -------------------------------------

// The settings beyond the plan form's choices, as more groups of that one form, right after
// Method: the same accordion (one open at a time, a one-line summary on each), prefilled
// with what is saved. Nothing is saved here: the form sends them with its one button.
const DETAILS = [
  ["tests", N("Tests and starting point")],
  ["rhythm", N("Rhythm and taper")],
  ["fixed", N("Fixed moments")],
  ["prefs", N("Preferences")],
  ["races", N("Other races")],
];

function detailSummaries(s, data) {
  const all = sectionSummaries(s, data);
  const rhythm = { none: t("no fixed rhythm"), block: t("blocks") }[s.rhythm] || s.rhythm;
  return {
    tests: [s.tests ? t("Test weeks") : t("No test weeks"), s.recent !== false ? t("builds on your recent training") : t("starts from zero")].join(" · "),
    rhythm: [rhythm, t("taper {n} weeks", { n: numberText(s.taper_weeks) })].join(" · "),
    fixed: all.fixed,
    prefs: all.prefs,
    races: all.races,
  };
}

function detailBodies(s, data, openFixed) {
  const c = data.choices;
  return {
    tests: `<div class="settings-grid">${addonCheck(s, c, "tests", "tests", t("Test weeks (FTP, CSS, run test)"))}${recentHtml(s)}</div>`,
    rhythm: `<div class="settings-grid">${rhythmTaperHtml(s, c)}</div>`,
    fixed: fixedSectionHtml(s, c, openFixed),
    prefs: prefsHtml(s, c, null),
    races: `${seasonRacesHtml(data) || `<p class="sub">${esc(t("No other races in your season."))}</p>`}${blockSportsHtml(s, c)}`,
  };
}

// The settings as filled in: the builder keys the plan form sends (`settings`) and the race
// priorities changed (`races`, by race id; the goal race becomes the A race).
function detailsOf(root, data, goal) {
  const s = data.settings;
  const field = (name) => root.querySelector(`[name="${name}"]`);
  const settings = {
    tests: Boolean(field("tests")?.checked) && !field("tests")?.disabled,
    recent: Boolean(field("recent")?.checked),
    rhythm: field("rhythm")?.value || s.rhythm,
    taper_weeks: Number(field("taper_weeks")?.value || s.taper_weeks),
    fixed: fixedOf(root),
    ...blocksOf(root, data),
  };
  const preferences = collectPreferences(root, s.preferences);
  if (preferences) settings.preferences = preferences;
  const races = {};
  const stored = new Map((data.season_races || []).map((r) => [r.id, r]));
  for (const select of root.querySelectorAll('[name="season_race"]')) {
    const race = stored.get(select.dataset.race);
    if (race && race.id !== goal && (race.priority || "") !== select.value) races[race.id] = select.value;
  }
  if (goal && stored.has(goal) && stored.get(goal).priority !== "A") races[goal] = "A";
  return { settings: Object.fromEntries(DETAIL_KEYS.filter((k) => k in settings).map((k) => [k, settings[k]])), races };
}

// The settings groups in the plan form under `root`, after its last group (`after`), named
// `name` so they share its accordion. Returns `read(goal)`: what to send, and `sport(sport)`:
// the plan's sport as the form's choices say it, for the day preferences that apply. Null
// when the settings could not load (the form still works without them).
export async function mountDetails(root, after, name) {
  let data;
  try {
    ({ data } = await get("plan/builder"));
  } catch {
    return null;
  }
  if (!root.isConnected) return null;
  let s = { ...data.settings, fixed: data.settings.fixed || [] };
  const holder = document.createElement("div");
  holder.className = "fn-details";
  holder.dataset.planDetails = "";
  const bodies = detailBodies(s, data, null);
  const lines = detailSummaries(s, data);
  holder.innerHTML = DETAILS.map(([key, title]) => `<details class="collapsible fn-group" name="${esc(name)}" data-plan-detail="${key}" data-open-key="fn-${key}">
    <summary><span>${esc(t(title))}</span> <span class="sub" data-summary data-detail-summary="${key}">${esc(lines[key])}</span></summary>
    <div class="fn-group-body" data-detail-body="${key}">${bodies[key]}</div></details>`).join("");
  after.after(holder);
  const now = () => ({ ...s, ...detailsOf(holder, { ...data, settings: s }, null).settings });
  const summarise = (target) => {
    const shown = now();
    // A closed moment's own summary follows what you change in it.
    const row = target?.closest?.("[data-fixed]");
    const line = row?.querySelector("[data-fixed-summary]");
    if (line && shown.fixed[Number(row.dataset.fixed)]) line.textContent = fixedSummary(shown.fixed[Number(row.dataset.fixed)]);
    const fresh = detailSummaries(shown, { ...data, settings: shown });
    for (const el of holder.querySelectorAll("[data-detail-summary]")) el.textContent = fresh[el.dataset.detailSummary] ?? "";
    for (const el of holder.querySelectorAll("[data-pref-summary]")) el.textContent = prefChoice(el.dataset.prefSummary, shown.preferences?.[el.dataset.prefSummary]);
    const warn = holder.querySelector("[data-pref-conflicts]");
    const html = conflictsHtml(shown);
    if (warn && warn.innerHTML !== html) warn.innerHTML = html;
  };
  // Only the fixed moments are drawn again (a moment added or removed, a kind with its
  // defaults, every other week with its start); the rest of the form stays as it is.
  const redrawFixed = (fixed, open) => {
    s = { ...now(), fixed };
    holder.querySelector('[data-detail-body="fixed"]').innerHTML = fixedSectionHtml(s, data.choices, open);
    summarise();
  };
  holder.addEventListener("input", (event) => summarise(event.target));
  holder.addEventListener("change", (event) => {
    const row = event.target?.closest?.("[data-fixed]");
    const name = event.target?.name;
    if (row && (name === "fixed_kind" || name === "fixed_frequency")) {
      const i = Number(row.dataset.fixed);
      const fixed = fixedOf(holder);
      if (name === "fixed_kind") Object.assign(fixed[i], kindDefaults(fixed[i].kind, data.choices));
      redrawFixed(fixed, i);
      holder.querySelector(`[data-fixed="${i}"] [name="${name}"]`)?.focus();
      return;
    }
    summarise(event.target);
  });
  holder.addEventListener("click", (event) => {
    if (toggleChip(event)) return;
    const add = event.target.closest?.("[data-fixed-add]");
    const remove = event.target.closest?.("[data-fixed-remove]");
    if (!add && !remove) return;
    const fixed = fixedOf(holder);
    if (add) fixed.push({ day: 1, kind: "run", name: t("Group training"), minutes: 60, time: "evening", frequency: "weekly", in_race_week: false, ...kindDefaults("run", data.choices) });
    else fixed.splice(Number(remove.dataset.fixedRemove), 1);
    // A new moment opens with focus in its first field; after a remove all are closed.
    redrawFixed(fixed, add ? fixed.length - 1 : null);
    holder.querySelector(add ? "[data-fixed]:last-of-type [name=fixed_kind]" : "[data-fixed-add]")?.focus();
  });
  // What this part of the form holds, for after a reload (#340): the settings it sends, the
  // method they were filled in for and the race priorities picked.
  const state = () => ({ settings: { ...detailsOf(holder, { ...data, settings: s }, null).settings, method: s.method }, picks: picksOf(holder) });
  let picked = {};
  const drawBody = (key) => {
    const body = holder.querySelector(`[data-detail-body="${key}"]`);
    // A field you are in is never drawn again under you.
    if (!body || body.contains(document.activeElement)) return;
    body.innerHTML = detailBodies(s, { ...data, season_races: withPicks(data.season_races, picked) }, null)[key];
  };
  return {
    read: (goal) => detailsOf(holder, { ...data, settings: s }, goal),
    // What the saved settings were when this was typed over them: kept input only comes
    // back silently over the same ones.
    base: fingerprint([data.settings, (data.season_races || []).map((r) => [r.id, r.priority])]),
    state,
    restore: (kept) => {
      if (!kept?.settings) return;
      s = { ...s, ...kept.settings };
      picked = kept.picks || {};
      for (const [key] of DETAILS) drawBody(key);
      summarise();
    },
    sport: (sport) => {
      if (!sport || sport === s.sport) return;
      s = { ...now(), sport };
      holder.querySelector('[data-detail-body="prefs"]').innerHTML = prefsHtml(s, data.choices, null);
      summarise();
    },
    // The training days the form's choices say: the days left out are rest days, which the
    // day preferences are checked against.
    days: (days) => {
      const next = (days || []).map(Number).sort((a, b) => a - b);
      if (JSON.stringify(next) === JSON.stringify(s.training_days)) return;
      s = { ...now(), training_days: next };
      summarise();
    },
    // Choosing a method fills in its defaults (#253): the tick for test weeks, the rhythm
    // and the taper follow it.
    method: (method) => {
      if (!method || method === s.method) return;
      s = withMethodDefaults({ ...now(), method }, data.choices);
      drawBody("tests");
      drawBody("rhythm");
      summarise();
    },
  };
}
