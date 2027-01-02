// The plan builder's choices follow from each other (#339): the main race decides the sport
// (and a trail race the type), the sport and distance decide the methods, and without a
// main race only a method that works without one (the KB method's `no_race`, #287). The
// same rules as plan_builder.choice_problems on the server, which refuses an inconsistent
// set. Pure: no page access, so node tests it (tests/plan_choices.test.mjs).

/** The builder sports the main race allows: all of `sports` when the race says nothing. */
export function allowedSports(raceSport, raceSports = {}, sports = []) {
  const found = raceSports[String(raceSport || "").toLowerCase()];
  return found?.length ? sports.filter((s) => found.includes(s)) : [...sports];
}

/** The types of `sport` the main race allows (a trail race: trail). */
export function allowedTypes(raceSport, raceTypes = {}, types = []) {
  const wanted = raceTypes[String(raceSport || "").toLowerCase()];
  return wanted && types.includes(wanted) ? [wanted] : [...types];
}

/** The sport a new race's name suggests, with the server's words (`[[sport, pattern]]`, the
 * race list's); null when it suggests none of the list ("other": swimrun, aquathlon). Only a
 * hint (#339): a name never restricts the choices. */
export function sportFromName(name, words = []) {
  const found = words.find(([, pattern]) => new RegExp(pattern, "i").test(name || ""));
  return found && found[0] !== "other" ? found[0] : null;
}

/** Whether a new race's name says triathlon in whole words (the server's pattern): the one
 * name that may preselect the sport. */
export function triathlonByName(name, pattern = "") {
  return Boolean(pattern) && new RegExp(pattern, "i").test(name || "");
}

/** Whether a method (its builder info) fits the sport and distance. */
export function fits(info, sport, distance) {
  if (!(info?.sports || []).includes(sport)) return false;
  const allowed = (info.distances || {})[sport];
  return !allowed || allowed.includes(distance);
}

const LEG_FIELDS = { swim: "swim_km", ride: "bike_km", run: "run_km" };

/** The distance the methods are judged by: a custom one as the band its kilometres fall in
 * (`bands`: the builder's `custom_bands`), as the server reads it; else unchanged. */
export function judgedDistance(s, bands) {
  if (s.distance !== "custom") return s.distance;
  const table = bands?.[s.sport];
  const km = s.custom?.[LEG_FIELDS[table?.by]];
  return (km && table.bands.find((b) => km <= b.upto_km)?.distance) || s.distance;
}

// Running distances with a name that are stored as a custom distance, in km
// (`plan_builder.NAMED_KM`).
const NAMED_KM = { "15k": 15, "10mi": 16.09344 };

/** The distances to choose from: the builder's, with the named ones between 10 km and half. */
export function distancesOf(sport, distances) {
  if (sport !== "run" || !distances.includes("custom")) return distances;
  return distances.flatMap((d) => (d === "half" ? [...Object.keys(NAMED_KM), d] : [d]));
}

/** The distance as the athlete knows it: a custom one of 15 km or 10 miles has that name. */
export function shownDistance(s) {
  const km = s.sport === "run" && s.distance === "custom" ? Number(s.custom?.run_km) : 0;
  return Object.keys(NAMED_KM).find((d) => Math.abs(NAMED_KM[d] - km) < 0.05) || s.distance;
}

/** The kilometres that go with the distance picked in the form: a named one just picked brings
 * its own, "Custom" picked after a named one starts empty, else what the fields hold (`typed`). */
export function customOf(picked, before, typed) {
  const was = before && shownDistance(before);
  if (NAMED_KM[picked] && picked !== was) return { run_km: NAMED_KM[picked] };
  return picked === "custom" && NAMED_KM[was] ? {} : typed;
}

/** Whether a distance of the form is stored as a custom one. */
export const storedAsCustom = (sport, picked) => sport === "run" && Boolean(NAMED_KM[picked]);

/** The settings after another main race was chosen: the kilometres of a custom distance were
 * the other race's, so their fields start empty. */
export function forAnotherRace(before, after) {
  const same = after.goal?.none || (after.goal?.race || null) === (before.goal?.race || null);
  return same || after.distance !== "custom" ? after : { ...after, custom: {} };
}

/** Whether a change of the settings changes the methods on offer or the name of the distance:
 * another distance, or a custom one whose kilometres now fall in another band. */
export function methodsMayChange(before, after, bands) {
  return shownDistance(after) !== shownDistance(before) || judgedDistance(after, bands) !== judgedDistance(before, bands);
}

/** The ids of the methods on offer for these settings: complete season methods that fit,
 * and without a main race only those with `no_race`. `methods` is the builder's
 * `method_info` (by id) or, without it, a plain list of ids. */
export function offeredMethods(s, methods, fallback = [], bands = {}) {
  const all = Object.values(methods || {});
  if (!all.length) return s.goal?.none ? [] : [...fallback];
  return all
    .filter((m) => m.season && !(m.missing || []).length && fits(m, s.sport, judgedDistance(s, bands)))
    .filter((m) => !s.goal?.none || m.no_race)
    .map((m) => m.id);
}

/**
 * Settings that fit each other, from the earlier choice on: a sport the race does not allow,
 * a type the race does not allow, a method that is not on offer, each replaced by the first
 * that fits (or the method cleared when none does). Returns `{ settings, changes }`, each
 * change `{ key, from, to }` for the one line that says why.
 */
export function fitChoices(s, { race = null, raceSports = {}, raceTypes = {}, sports = {}, methods = {}, fallback = [], bands = {} } = {}) {
  const out = { ...s };
  const changes = [];
  const raceSport = s.goal?.none ? null : race?.sport;
  const sportIds = Object.keys(sports);
  const okSports = allowedSports(raceSport, raceSports, sportIds);
  if (okSports.length && !okSports.includes(out.sport)) {
    changes.push({ key: "sport", from: out.sport, to: okSports[0] });
    out.sport = okSports[0];
    const spec = sports[out.sport] || {};
    if (!(spec.distances || []).includes(out.distance)) out.distance = spec.default || (spec.distances || [])[0];
  }
  const types = allowedTypes(raceSport, raceTypes, sports[out.sport]?.types || []);
  if (types.length && !types.includes(out.type)) {
    changes.push({ key: "type", from: out.type, to: types[0] });
    out.type = types[0];
  }
  const offered = offeredMethods(out, methods, fallback, bands);
  if (out.method && !offered.includes(out.method)) {
    changes.push({ key: "method", from: out.method, to: offered[0] || "" });
    out.method = offered[0] || "";
  }
  return { settings: out, changes };
}

/** Whether the settings fit each other (Save refuses them otherwise). */
export function choicesFit(s, ctx) {
  const { changes, settings } = fitChoices(s, ctx);
  return !changes.length && Boolean(settings.method);
}
