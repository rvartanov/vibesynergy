// Planning & progress → Build a plan: what a new plan is built for and how. The goal
// is one of your races or a new one; the sport is running, triathlon, cycling or swimming,
// every distance or a custom one, and its type. The training methods come from the knowledge
// base (#253): only those that fit the sport and distance are offered; the chosen one has a
// closed card right under the choice that says how VibeSynergy applies it (#252). Choosing
// one fills in its defaults, and an option it excludes is greyed out with the reason. The builder's choices have a one-line explanation
// from the knowledge base too. Filled in from the current plan. "Build on your recent training"
// (#251, on by default) starts the plan from where you are instead of from zero. Mobility (#126) and core &
// stability (#250) are choices next to strength: on or off, how often, how long and when;
// what you leave as it is follows your training method. Fixed moments (#249) are every kind of session that is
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
// The form is seven sections (#270), each a closed row with a one-line summary and the first
// open: Doel en sport, Methode, Uren en ritme, Kracht mobiliteit en core, Vaste momenten,
// Voorkeuren, Wedstrijden. Weekday choices are toggle chips (aria-pressed) with "Geen
// voorkeur"; options show only when they apply; Save stays at the bottom of the screen.
// Voorkeuren holds the day and time preferences: soft, named in the preview when not met.
// What you fill in is also kept in this tab (#266, dirty_forms.js): after a reload the
// builder offers it back, until you carry it out or save it as a draft. While the form has
// unsaved input the page never refreshes by itself.
import { firstOpen, oneOpenPerGroup } from "./accordion.js";
import { get } from "./api.js";
import { dropUnsaved, keepUnsaved, markDirty, offerRestore, storedUnsaved } from "./dirty_forms.js";
import { esc, hoursMinutes, shortDate, weekday } from "./format.js";
import { N, locale, t } from "./i18n.js";
import { prefConflicts } from "./plan_prefs_check.js";
import { bindDrafts, blockText, changeProblem, draftsHtml, loadDrafts, outcomeText, previewChange, startPointText } from "./plan_preview.js";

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
const DAYS = [N("Monday"), N("Tuesday"), N("Wednesday"), N("Thursday"), N("Friday"), N("Saturday"), N("Sunday")];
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

function shortWeekday(day) {
  // 1 January 2024 was a Monday; day 0 is Monday.
  const name = new Date(Date.UTC(2024, 0, 1 + day)).toLocaleDateString(locale(), { weekday: "short", timeZone: "UTC" }).replace(/\.$/, "");
  return name.charAt(0).toUpperCase() + name.slice(1);
}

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

// Weekday choices as compact toggle chips (#270): Ma … Zo and "No preference" (the default,
// pressed while no day is). Every chip is a button with aria-pressed; the group is a fieldset
// with its legend. `values` gives other choices than weekdays ([value, short, full]).
function chipsHtml(key, chosen, { legend, none = N("No preference"), hint = "", values = null, hideLegend = false, max = 0 } = {}) {
  const picked = new Set((chosen || []).map(String));
  const items = values || DAYS.map((d, i) => [String(i), shortWeekday(i), t(d)]);
  const hintId = hint ? `chips-${key}-hint` : "";
  const chips = items.map(([v, short, full]) => `<button type="button" class="day-chip" data-chip-value="${esc(v)}" aria-pressed="${picked.has(v)}">${short === full ? esc(short) : `<span aria-hidden="true">${esc(short)}</span><span class="visually-hidden">${esc(full)}</span>`}</button>`).join("");
  return `<fieldset class="day-chips" data-chips="${esc(key)}"${max ? ` data-chips-max="${max}"` : ""}${hintId ? ` aria-describedby="${hintId}"` : ""}><legend${hideLegend ? ' class="visually-hidden"' : ""}>${esc(legend)}</legend>${hint ? `<p class="sub field-help" id="${hintId}">${esc(hint)}</p>` : ""}
    <div class="chip-row">${chips}<button type="button" class="day-chip day-chip-none" data-chip-none aria-pressed="${!picked.size}">${esc(t(none))}</button></div></fieldset>`;
}

function chipValues(form, key) {
  return [...form.querySelectorAll(`[data-chips="${key}"] [data-chip-value][aria-pressed="true"]`)].map((b) => b.dataset.chipValue);
}

const hasChips = (form, key) => Boolean(form.querySelector(`[data-chips="${key}"]`));
const chipDays = (form, key) => chipValues(form, key).map(Number);

// Mobility (#126) and core & stability (#250): where the sessions go, each choice with what
// it means; the rest of each section is the same.
const LIGHT = {
  mobility: {
    title: N("Mobility"),
    intro: N("Short sessions for hips, ankles, back and shoulders. They count as light training: never on a hard day and never in place of another session."),
    missing: N("Your training method has no mobility sessions yet. Until your AI coach adds them, the plan has none."),
    toggle: N("Mobility sessions"),
    placements: {
      after_easy: [N("After an easy session"), N("On a day with an easy session, straight after it, while you are warm.")],
      rest_day: [N("On a rest day"), N("On a day without training: a short, calm session that keeps you moving.")],
      before_run: [N("Before a run"), N("On a day with a run that is not hard, before it, to loosen hips and ankles.")],
    },
  },
  core: {
    title: N("Core & stability"),
    intro: N("Sessions for a stable trunk and hips: planks, anti-rotation and hip work on a mat. They count as light to moderate training: never on a hard day and never in place of another session."),
    missing: N("Your training method has no core and stability sessions yet. Until your AI coach adds them, the plan has none."),
    toggle: N("Core and stability sessions"),
    placements: {
      after_easy: [N("After an easy session"), N("On a day with an easy session, straight after it, while you are warm.")],
      rest_day: [N("On a rest day"), N("On a day without training: a short session on the mat.")],
      with_strength: [N("After a strength session"), N("On a day with strength training, straight after it.")],
    },
  },
};

function lightHtml(key, s, c) {
  const text = LIGHT[key];
  const defaults = c[key]?.defaults || null;
  const m = s[key] || {};
  const addon = addonOf(s, c, key);
  const excluded = addon?.mode === "excludes";
  const on = Boolean(m.on) && !excluded;
  const value = (name) => m[name] ?? defaults?.[name] ?? "";
  const places = placeChecks(`${key}_placement`, c[key]?.placements || Object.keys(text.placements), text.placements, value("placement"));
  // Its options only while it is on (#270: show options only when they apply).
  const options = on
    ? `<div class="settings-grid">
      <label>${esc(t("Sessions per week"))} <input class="btn" type="number" min="1" max="7" step="1" name="${key}_per_week" value="${esc(value("per_week"))}"></label>
      <label>${esc(t("Minutes per session"))} <input class="btn" type="number" min="5" max="90" step="5" name="${key}_minutes" value="${esc(value("minutes"))}"></label>
    </div>
    <fieldset class="settings-field"><legend>${esc(t("When"))}</legend>
      <p class="sub">${esc(t("Tick one or more: each week the plan picks the best day from what you allow."))}</p>${places}</fieldset>
    ${chipsHtml(`${key}_days`, m.days, { legend: t("On fixed days"), none: N("No fixed day") })}`
    : "";
  return `<h3>${esc(t(text.title))}</h3>
    <p class="sub">${esc(t(text.intro))}</p>
    ${defaults ? "" : `<p class="sub">${esc(t(text.missing))}</p>`}
    ${helpLine(c, key, `help-${key}`)}
    <div class="settings-grid">
      <label class="check${excluded ? " is-disabled" : ""}"><input type="checkbox" name="${key}_on"${on ? " checked" : ""}${excluded ? " disabled" : ""}> <span>${esc(t(text.toggle))}${excluded ? `<br><span class="sub">${esc(t("Does not fit {method}: {reason}", { method: methodName(c, s.method), reason: addon.reason || "" }))}</span>` : addon?.mode === "includes" ? `<br><span class="sub">${esc(t("Part of the method"))}</span>` : ""}</span></label>
    </div>
    ${options}`;
}

// Placement (#268): one or more placements combined. Shared by mobility, core and strength;
// each list keeps the order of the choices.
function placeChecks(name, keys, texts, chosen) {
  const picked = new Set(Array.isArray(chosen) ? chosen : chosen ? [chosen] : []);
  return keys.map((p) => `<label class="check"><input type="checkbox" name="${name}" value="${esc(p)}"${picked.has(p) ? " checked" : ""}> <span>${esc(t(texts[p]?.[0] || p))}<br><span class="sub">${esc(t(texts[p]?.[1] || ""))}</span></span></label>`).join("");
}

function checkedPlaces(form, name) {
  const found = [...form.querySelectorAll(`[name="${name}"]:checked`)].map((box) => box.value);
  return found.length > 1 ? found : found[0];
}

// Strength days (#268): fixed weekdays and/or placements combined; nothing ticked follows the
// method's strength days.
const STRENGTH_PLACES = {
  after_easy: [N("After an easy session"), N("On a day with an easy session, straight after it.")],
  rest_day: [N("On a day without other training"), N("A day of its own, so the strength session gets your full attention.")],
  hard_day: [N("On a hard day"), N("On the day of a key session, so your easy days stay easy.")],
};

function strengthPlaceHtml(s, c) {
  if (!s.strength) return "";  // only while strength is on (#270)
  const place = s.strength_place || {};
  const keys = c.strength_place?.placements || Object.keys(STRENGTH_PLACES);
  return `<fieldset class="settings-field" data-strength-place><legend>${esc(t("Strength days"))}</legend>
      <p class="sub">${esc(t("Nothing ticked: the days of your training method."))}</p>
      ${placeChecks("strength_placement", keys, STRENGTH_PLACES, place.placement)}
      ${chipsHtml("strength_days", place.days, { legend: t("On fixed days"), none: N("No fixed day") })}
    </fieldset>`;
}

// While strength is off its days are not shown: what you chose stays as it was.
function collectStrengthPlace(form, before) {
  if (!form.querySelector("[data-strength-place]")) return before;
  const out = {};
  const placement = checkedPlaces(form, "strength_placement");
  const days = chipDays(form, "strength_days");
  if (placement) out.placement = placement;
  if (days.length) out.days = days;
  return Object.keys(out).length || before ? out : undefined;
}

// The setting: on or off, plus each value you set yourself; a value left at the method's
// default is not stored, so it keeps following the method.
function collectLight(key, form, before, defaults) {
  const out = { on: form.elements[`${key}_on`].checked };
  // Off: its options are not shown, and what you chose stays as it was.
  if (!form.elements[`${key}_per_week`]) return { ...before, ...out };
  for (const name of ["per_week", "minutes"]) {
    const raw = form.elements[`${key}_${name}`].value;
    const n = Math.round(Number(raw));
    if (raw !== "" && Number.isFinite(n) && (name in before || n !== defaults?.[name])) out[name] = n;
  }
  const place = checkedPlaces(form, `${key}_placement`);
  if (place && ("placement" in before || JSON.stringify(place) !== JSON.stringify(defaults?.placement))) out.placement = place;
  const days = chipDays(form, `${key}_days`);
  if (days.length || "days" in before) out.days = days;
  return out;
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

function fits(info, sport, distance) {
  if (!(info.sports || []).includes(sport)) return false;
  const allowed = (info.distances || {})[sport];
  return !allowed || allowed.includes(distance);
}

// The methods on offer for this sport and distance, plus the chosen one.
function offeredMethods(s, c) {
  const all = Object.values(c.method_info || {});
  const ids = all.length
    ? all.filter((m) => m.season && !(m.missing || []).length && fits(m, s.sport, s.distance)).map((m) => m.id)
    : [...(c.methods || [])];
  if (s.method && !ids.includes(s.method)) ids.push(s.method);
  return ids;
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
  for (const key of ["doubles", "strength", "tests"]) if (typeof d[key] === "boolean") out[key] = d[key];
  for (const key of ["mobility", "core"]) if (typeof d[key] === "boolean") out[key] = { ...(out[key] || {}), on: d[key] };
  for (const key of ["doubles", "strength", "tests"]) if (info.addons?.[key]?.mode === "excludes") out[key] = false;
  for (const key of ["mobility", "core"]) if (info.addons?.[key]?.mode === "excludes") out[key] = { ...(out[key] || {}), on: false };
  return out;
}

function options(values, current) {
  return values.map((v) => `<option value="${esc(v)}"${String(v) === String(current) ? " selected" : ""}>${esc(label(v))}</option>`).join("");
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

// Day and time preferences (#270) -----------------------------------------------------------
// All optional and soft: the plan follows them when the method's spacing and hard-day rules
// allow, otherwise the nearest day that fits, named in the preview. A fixed moment wins.
// Every day preference is several weekdays or none; each is a closed row with its choice
// ("Long run: Sat or Sun"), opened to change it.
const PREF_DAYS = {
  swim_days: [N("Swim days"), N("Also the days the pool is open.")],
  run_days: [N("Run days"), ""],
  ride_days: [N("Ride days"), N("Indoors and outdoors.")],
  long_run_days: [N("Long run"), ""],
  long_ride_days: [N("Long ride"), ""],
  brick_days: [N("Brick"), N("The long ride with the run straight after it.")],
  key_run_days: [N("Key sessions running"), N("For example intervals on Tuesday or Thursday.")],
  key_ride_days: [N("Key sessions cycling"), ""],
  key_swim_days: [N("Key sessions swimming"), ""],
  test_days: [N("Test day"), N("When a test week comes.")],
  open_water_days: [N("Open water"), N("In the open-water season.")],
  easy_days: [N("Days that stay easy"), N("For example the day before a busy work day.")],
};
const PREF_TIMES = {
  key_time: N("Key sessions"), long_time: N("Long sessions"), easy_time: N("Easy sessions"),
  swim_time: N("Swimming"), run_time: N("Running"), ride_time: N("Cycling"), strength_time: N("Strength"),
};
const TIME_CHOICES = ["morning", "afternoon", "evening"];
// Day choices that contradict each other (#290 F19): warned before you build.
const CONFLICTS = {
  key_easy: N("{sport}: a key-session day is also a day that stays easy ({days}). The easy day wins."),
  key_rest: N("{sport}: a key-session day is a rest day ({days}). The rest day wins."),
  long_rest: N("{sport}: a long-session day is a rest day ({days}). The rest day wins."),
  key_outside: N("{sport}: a key-session day is not one of the sport's days ({days})."),
  long_outside: N("{sport}: a long-session day is not one of the sport's days ({days})."),
  only_long: N("{sport}: all of the sport's days are long-session days ({days}); its other sessions need another day."),
};

// The plan's own sports: a triathlon has all three.
const planSports = (s) => (s.sport === "triathlon" ? ["swim", "ride", "run"] : [s.sport].filter((x) => ["swim", "ride", "run"].includes(x)));

// The preferences that apply to these settings (#270: show options only when they apply).
function prefGroups(s) {
  const sports = planSports(s);
  const days = [
    [N("Per sport"), sports.map((x) => `${x}_days`)],
    [N("Per session"), [
      sports.includes("run") && "long_run_days", sports.includes("ride") && "long_ride_days",
      s.sport === "triathlon" && "brick_days", ...sports.map((x) => `key_${x}_days`),
      s.tests && "test_days", sports.includes("swim") && "open_water_days",
    ].filter(Boolean)],
    [N("Week shape"), ["easy_days"]],
  ];
  const times = s.doubles || sports.length > 1 || s.strength
    ? ["key_time", "long_time", "easy_time", ...sports.map((x) => `${x}_time`), ...(s.strength ? ["strength_time"] : [])]
    : [];
  return { days, times };
}

const lower = (x) => String(x).toLocaleLowerCase(locale());
const orList = (items) => items.join(` ${t("or")} `);

function prefChoice(key, value) {
  if (!value?.length) return t("no preference");
  if (key.endsWith("_time")) return orList(value.map((v) => lower(t(FIXED_TIMES[v] || v))));
  return orList(value.map((d) => lower(shortWeekday(Number(d)))));
}

// Preference rows are an accordion (#247): one named group, one row open at a time.
function prefRowHtml(key, value, openKey) {
  const days = key.endsWith("_days");
  const [title, hint] = days ? PREF_DAYS[key] : [PREF_TIMES[key], ""];
  const values = days ? null : TIME_CHOICES.map((v) => [v, t(FIXED_TIMES[v]), t(FIXED_TIMES[v])]);
  return `<details class="collapsible pref-row" name="builder-prefs" data-pref-row="${key}" data-open-key="pref-${key}"${openKey === `pref-${key}` ? " open" : ""}>
    <summary>${esc(t(title))} <span class="sub" data-pref-summary="${key}">${esc(prefChoice(key, value))}</span></summary>
    ${chipsHtml(`pref-${key}`, value, { legend: t(title), hint: hint ? t(hint) : "", values, hideLegend: true })}</details>`;
}

function prefsHtml(s, open) {
  const p = s.preferences || {};
  const { days, times } = prefGroups(s);
  const openKey = firstOpen([...days.flatMap(([, keys]) => keys), ...times].map((k) => `pref-${k}`), open);
  const groups = days.map(([title, keys]) => (keys.length
    ? `<h3>${esc(t(title))}</h3><div class="pref-rows">${keys.map((k) => prefRowHtml(k, p[k], openKey)).join("")}</div>`
    : "")).join("");
  const most = [1, 2, 3, 4].map((n) => `<option value="${n}"${Number(p.max_per_day) === n ? " selected" : ""}>${n}</option>`).join("");
  // At most a day counts the plan's own sessions (#290 F29): an easy or "sometimes" fixed
  // moment takes no place; a moderate or hard one does.
  const shape = `<div class="settings-grid">
      <div><label>${esc(t("At most sessions a day"))} <select class="btn" name="pref_max_per_day" aria-describedby="pref-most-hint"><option value="">${esc(t("No preference"))}</option>${most}</select></label>
        <p class="sub field-help" id="pref-most-hint">${esc(t("Counts the plan's own sessions. A fixed moment that is easy or happens sometimes takes no place; a moderate or hard one does."))}</p></div>
    </div>`;
  const timeRows = times.length
    ? `<h3>${esc(t("Time of day"))}</h3><p class="sub">${esc(t("On a day with two sessions."))}</p><div class="pref-rows">${times.map((k) => prefRowHtml(k, p[k], openKey)).join("")}</div>`
    : "";
  return `<p class="sub">${esc(t("All optional. The plan follows them where your method's rules allow; otherwise the nearest day that fits, and the preview says so. A fixed moment goes first."))}</p>
    <div data-pref-conflicts aria-live="polite">${conflictsHtml(s)}</div>
    ${groups}${shape}${timeRows}`;
}

// The warning for day choices that contradict each other (#290 F19); empty when none do.
function conflictsHtml(s) {
  const found = prefConflicts(s.preferences, { sports: planSports(s), rest: s.rest_days || [] });
  if (!found.length) return "";
  const lines = found.map((c) => `<li>${esc(t(CONFLICTS[c.kind], {
    sport: t(PREF_TIMES[`${c.sport}_time`]),
    days: c.days.map((d) => lower(shortWeekday(Number(d)))).join(", "),
  }))}</li>`).join("");
  return `<div class="notice warning" data-pref-conflict-list><p>${esc(t("These day choices contradict each other. The plan still builds and says which wishes it could not keep."))}</p><ul>${lines}</ul></div>`;
}

function collectPreferences(form, before) {
  const out = { ...(before || {}) };
  for (const group of form.querySelectorAll('[data-chips^="pref-"]')) {
    const key = group.dataset.chips.slice(5);
    const values = chipValues(form, group.dataset.chips);
    if (values.length) out[key] = key.endsWith("_days") ? values.map(Number) : values;
    else delete out[key];
  }
  const most = form.elements.pref_max_per_day;
  if (most) {
    if (most.value) out.max_per_day = Number(most.value);
    else delete out.max_per_day;
  }
  // The general "hard days" and "longest session" of before #290 F19: the server moved
  // them to the per-sport days, so a form from before never sends them back.
  delete out.hard_days;
  delete out.longest;
  return Object.keys(out).length || before ? out : undefined;
}

// The builder in sections (#270): each a closed row with a one-line summary, the first open.
const SECTIONS = [
  ["goal", N("Goal and sport")], ["method", N("Method")], ["hours", N("Hours and rhythm")],
  ["extras", N("Strength, mobility and core")], ["fixed", N("Fixed moments")],
  ["prefs", N("Preferences")], ["races", N("Races")],
];
const FIRST_OPEN = new Set(["section-goal"]);

const numberText = (x) => (Number.isFinite(Number(x)) ? Number(x).toLocaleString(locale()) : "–");

function prefsSummary(s) {
  const p = s.preferences || {};
  const keys = [...Object.keys(PREF_DAYS), ...Object.keys(PREF_TIMES)].filter((k) => p[k]?.length);
  const parts = keys.map((k) => `${t(PREF_DAYS[k]?.[0] || PREF_TIMES[k])}: ${prefChoice(k, p[k])}`);
  if (p.max_per_day) parts.push(t("at most {n} a day", { n: p.max_per_day }));
  if (!parts.length) return t("No preferences");
  return parts.length > 3 ? `${parts.slice(0, 3).join(" · ")} ${t("+{n} more", { n: parts.length - 3 })}` : parts.join(" · ");
}

// The one-line summaries of the closed sections.
function sectionSummaries(s, data) {
  const c = data.choices;
  const goal = s.goal?.new ? s.goal.new.name || t("A new race…") : data.races.find((r) => r.id === s.goal?.race)?.title || "–";
  const rest = s.rest_days || [];
  const rhythm = { none: t("no fixed rhythm"), block: t("blocks") }[s.rhythm] || s.rhythm;
  const extras = [s.strength && t("Strength training"), s.mobility?.on && t("Mobility"), s.core?.on && t("Core & stability")].filter(Boolean);
  const fixed = (s.fixed || []).length;
  const races = (data.season_races || []).length;
  return {
    goal: `${goal} · ${label(s.sport)}, ${lower(label(s.distance))}`,
    method: [methodName(c, s.method), s.tests ? lower(t("Test weeks")) : ""].filter(Boolean).join(" · "),
    hours: [t("{min}–{max} h a week", { min: numberText(s.hours_min), max: numberText(s.hours_max) }), rhythm,
      rest.length ? t("rest days: {days}", { days: rest.map((d) => lower(shortWeekday(d))).join(", ") }) : t("no rest days")].join(" · "),
    extras: extras.length ? extras.join(" · ") : t("None"),
    fixed: fixed ? t("{n} fixed moments", { n: fixed }) : t("None"),
    prefs: prefsSummary(s),
    races: races ? t("{n} races", { n: races }) : t("No other races"),
  };
}

function sectionHtml(key, title, summary, body, open) {
  return `<details class="collapsible builder-section" data-section="${key}" data-open-key="section-${key}"${open.has(`section-${key}`) ? " open" : ""}>
    <summary><span class="builder-section-title">${esc(t(title))}</span> <span class="sub" data-section-summary="${key}">${esc(summary)}</span></summary>
    <div class="builder-section-body">${body}</div></details>`;
}

function formHtml(data) {
  const s = data.settings;
  const c = data.choices;
  const open = data.open || FIRST_OPEN;
  const sport = c.sports[s.sport] || c.sports.triathlon;
  const goalValue = s.goal?.new ? "new" : s.goal?.race || "";
  const races = data.races.map((r) => `<option value="${esc(r.id)}"${r.id === goalValue ? " selected" : ""}>${esc(`${r.title} · ${r.date}${r.priority ? ` (${r.priority})` : ""}`)}</option>`).join("");
  const isNew = goalValue === "new";
  const custom = s.custom || {};
  const info = methodInfo(c, s.method);
  const rhythms = info.rhythms?.length ? info.rhythms : c.rhythms;
  const taper = info.taper_weeks || {};
  const ownKm = { run: "run_km", ride: "bike_km", swim: "swim_km" };
  const customFields = s.distance === "custom"
    ? (s.sport === "triathlon"
      ? [["swim_km", t("Swim (km)")], ["bike_km", t("Bike (km)")], ["run_km", t("Run (km)")]]
      : [[ownKm[s.sport] || "run_km", t("Distance (km)")]])
        .map(([k, l]) => `<label>${esc(l)} <input class="btn" type="number" min="0.1" step="0.1" name="${k}" value="${esc(custom[k] ?? "")}"></label>`).join("")
    : "";
  const body = {
    goal: `<div class="settings-grid">
      <label>${esc(t("Race"))} <select class="btn" name="goal">${races}<option value="new"${isNew ? " selected" : ""}>${esc(t("A new race…"))}</option></select></label>
      ${isNew ? `<label>${esc(t("Name"))} <input class="btn" name="new_name" value="${esc(s.goal.new.name || "")}"></label>
        <label>${esc(t("Date"))} <input class="btn" type="date" name="new_date" value="${esc(s.goal.new.date || "")}"></label>
        <label>${esc(t("Priority"))} <select class="btn" name="new_priority">${c.priorities.map((p) => `<option${p === s.goal.new.priority ? " selected" : ""}>${p}</option>`).join("")}</select></label>` : ""}
      <label>${esc(t("Sport"))} <select class="btn" name="sport">${options(Object.keys(c.sports), s.sport)}</select></label>
      <label>${esc(t("Distance"))} <select class="btn" name="distance">${options(sport.distances, s.distance)}</select></label>
      <label>${esc(t("Type"))} <select class="btn" name="type">${options(sport.types, s.type)}</select></label>
      ${customFields}
    </div>`,
    method: `<div class="settings-grid">
      <div class="method-field"><label>${esc(t("Method"))} <select class="btn" name="method">${methodOptions(s, c)}</select></label>${methodCardHtml(s, c)}${missingMethodsHtml(s, c)}</div>
      ${addonCheck(s, c, "tests", "tests", t("Test weeks (FTP, CSS, run test)"))}
      <label class="check"><input type="checkbox" name="recent"${s.recent !== false ? " checked" : ""}> <span>${esc(t("Build on your recent training"))}<br><span class="sub">${esc(t("The new plan starts from the hours you trained the last weeks and goes on with your rhythm and phase, instead of starting from zero."))}</span></span></label>
    </div>`,
    hours: `<div class="settings-grid">
      <label>${esc(t("Hours per week, at least"))} <input class="btn" type="number" min="1" max="40" step="0.5" name="hours_min" value="${esc(s.hours_min)}"></label>
      <label>${esc(t("Hours per week, at most"))} <input class="btn" type="number" min="1" max="40" step="0.5" name="hours_max" value="${esc(s.hours_max)}"></label>
      <div><label>${esc(t("Rhythm"))} <select class="btn" name="rhythm"${described(c, rhythmKey(s.rhythm), "help-rhythm")}>${options(rhythms, s.rhythm)}</select></label>${helpLine(c, rhythmKey(s.rhythm), "help-rhythm")}</div>
      <div><label>${esc(t("Taper (weeks)"))} <input class="btn" type="number" min="${taper.min ?? 1}" max="${taper.max ?? 4}" step="1" name="taper_weeks" value="${esc(s.taper_weeks)}"${described(c, "taper_weeks", "help-taper")}></label>${helpLine(c, "taper_weeks", "help-taper")}</div>
      ${addonCheck(s, c, "doubles", "doubles", t("Two sessions on one day are fine"))}
    </div>
    ${chipsHtml("rest_days", s.rest_days, { legend: t("Rest days"), none: N("No rest day"), hint: t("Days you never train. You can change this at any time, also while the plan runs."), max: 5 })}`,
    extras: `<div class="settings-grid">${addonCheck(s, c, "strength", "strength", t("Strength training"))}</div>
    ${strengthPlaceHtml(s, c)}
    ${lightHtml("mobility", s, c)}
    ${lightHtml("core", s, c)}`,
    fixed: fixedSectionHtml(s, c, data.openFixed ?? null),
    prefs: prefsHtml(s, open),
    races: `${seasonRacesHtml(data) || `<p class="sub">${esc(t("No other races in your season."))}</p>`}${blockSportsHtml(s, c)}`,
  };
  const summary = sectionSummaries(s, data);
  return `<form class="card settings-section builder-form" data-builder data-dirty-key="plan-builder" novalidate>
    <h2 class="visually-hidden">${esc(t("Plan builder settings"))}</h2>
    ${SECTIONS.map(([key, title]) => sectionHtml(key, title, summary[key], body[key], open)).join("")}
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

function collect(form, sports, current) {
  const f = (name) => form.elements[name];
  const goal = f("goal").value === "new"
    ? { new: { name: f("new_name")?.value || "", date: f("new_date")?.value || "", priority: f("new_priority")?.value || "A" } }
    : { race: f("goal").value };
  const sport = f("sport").value;
  const distances = sports[sport].distances;
  const types = sports[sport].types;
  const out = {
    goal,
    sport,
    distance: distances.includes(f("distance").value) ? f("distance").value : sports[sport].default || distances[0],
    type: types.includes(f("type").value) ? f("type").value : types[0],
    method: f("method").value,
    hours_min: Number(f("hours_min").value),
    hours_max: Number(f("hours_max").value),
    rhythm: f("rhythm").value,
    taper_weeks: Number(f("taper_weeks").value),
    doubles: f("doubles").checked && !f("doubles").disabled,
    strength: f("strength").checked && !f("strength").disabled,
    tests: f("tests").checked && !f("tests").disabled,
    recent: f("recent").checked,
    mobility: collectLight("mobility", form, current?.settings?.mobility || {}, current?.choices?.mobility?.defaults),
    core: collectLight("core", form, current?.settings?.core || {}, current?.choices?.core?.defaults),
  };
  const strengthPlace = collectStrengthPlace(form, current?.settings?.strength_place);
  if (strengthPlace) out.strength_place = strengthPlace;
  out.rest_days = chipDays(form, "rest_days");
  const preferences = collectPreferences(form, current?.settings?.preferences);
  if (preferences) out.preferences = preferences;
  out.fixed = [...form.querySelectorAll("[data-fixed]")].map((row) => {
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
  // Race blocks (#254): per sport whether to train it, and its sport method.
  const blockSports = current?.choices?.block_sports || [];
  if (blockSports.length) {
    out.block_sports = { ...(current?.settings?.block_sports || {}) };
    const methods = { ...(current?.settings?.sport_methods || {}) };
    for (const b of blockSports) {
      out.block_sports[b.sport] = Boolean(f(`block_on_${b.sport}`)?.checked);
      const method = f(`block_method_${b.sport}`)?.value;
      if (method) methods[b.sport] = method;
    }
    if (Object.keys(methods).length) out.sport_methods = methods;
  }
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
    return `<li><details class="collapsible"><summary><b>${esc(shortDate(w.start))}</b> · ${esc(t(PHASES[w.phase] || w.phase))}, ${esc(t(KINDS[w.kind] || w.kind))} · ${esc(hoursMinutes(total * 60))}${now}</summary>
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

// The race priorities picked in the form so far (#254).
function picksOf(form) {
  return Object.fromEntries([...form.querySelectorAll('[name="season_race"]')].map((x) => [x.dataset.race, x.value]));
}

function withPicks(races, picks = {}) {
  return (races || []).map((r) => (r.id in picks ? { ...r, picked: picks[r.id] } : r));
}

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
      const redraw = settings.goal.race !== shown.settings.goal?.race || settings.sport !== shown.settings.sport || settings.distance !== shown.settings.distance || Boolean(settings.goal.new) !== Boolean(shown.settings.goal?.new)
        || settings.method !== shown.settings.method || settings.rhythm !== shown.settings.rhythm
        || settings.mobility.on !== Boolean(shown.settings.mobility?.on)
        || settings.core.on !== Boolean(shown.settings.core?.on)
        || settings.strength !== Boolean(shown.settings.strength)
        || settings.tests !== Boolean(shown.settings.tests) || settings.doubles !== Boolean(shown.settings.doubles)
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
      say(t("Not saved yet. Choose Save to see what it changes in your plan."));
      remember();
    });
  };
  // Keep the form's input in this tab, for after a reload (#266).
  const remember = () => {
    const form = host.querySelector("[data-builder]");
    if (!form) return;
    try {
      keepUnsaved(UNSAVED, { settings: collect(form, current.choices.sports, current), picks: picksOf(form), editing });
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
  // One fixed moment and one preference row open at a time, also where <details name> is
  // not supported (accordion.js).
  oneOpenPerGroup(host);
  const firstField = () => host.querySelector("[data-builder] select, [data-builder] input");
  const reload = async () => {
    [{ data }, drafts] = await Promise.all([get("plan/builder"), loadDrafts()]);
    editing = null;
  };
  draw(data);
  // Input from before a reload: offer it back, unless it is what the form shows already.
  const kept = storedUnsaved(UNSAVED);
  const fresh = host.querySelector("[data-builder]");
  if (kept?.settings && JSON.stringify({ s: kept.settings, p: kept.picks || {} }) !== JSON.stringify({ s: collect(fresh, data.choices.sports, data), p: picksOf(fresh) })) {
    offerRestore(host, UNSAVED, {
      onRestore: () => {
        editing = kept.editing ?? null;
        draw({ ...data, settings: { ...data.settings, ...kept.settings }, season_races: withPicks(data.season_races, kept.picks) });
        markDirty(UNSAVED);
        say(t("Your unsaved changes are back. Choose Save to see what they change in your plan."));
        firstField()?.focus();
      },
      onDiscard: () => firstField()?.focus(),
    });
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
    // A weekday chip (#270): on or off; "No preference" clears the others.
    const chip = event.target.closest("[data-chips] button");
    if (chip) {
      const group = chip.closest("[data-chips]");
      const pressed = chip.getAttribute("aria-pressed") === "true";
      const max = Number(group.dataset.chipsMax || 0);
      if (chip.hasAttribute("data-chip-none")) {
        for (const other of group.querySelectorAll("[data-chip-value]")) other.setAttribute("aria-pressed", "false");
      } else if (!pressed && max && group.querySelectorAll('[data-chip-value][aria-pressed="true"]').length >= max) {
        say(t("At most {n} days.", { n: max }));
        return;
      } else {
        chip.setAttribute("aria-pressed", String(!pressed));
      }
      const any = group.querySelector('[data-chip-value][aria-pressed="true"]');
      group.querySelector("[data-chip-none]")?.setAttribute("aria-pressed", String(!any));
      // The same path as any other field: unsaved input, summaries, kept for a reload.
      chip.dispatchEvent(new Event("change", { bubbles: true }));
      return;
    }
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
