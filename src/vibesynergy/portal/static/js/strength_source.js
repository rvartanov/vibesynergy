// Where a strength weight comes from (#448, #457): the sources the load method names, in plain
// words, and as a short name for the quiet chip of Starting weights. One place for the session
// view (workout_text.js) and the Starting weights card (strength_baseline.js), so a change of
// wording is made once.
import { number } from "./format.js";
import { N, t } from "./i18n.js";

const SOURCES = {
  recent: N("From your last session with this exercise."),
  older: N("From an older session with this exercise, taken down for the time since."),
  related: N("An estimate from a related exercise, on the low side."),
  baseline: N("From a working weight you gave."),
  test: N("From your initial test."),
  max: N("From your max."),
  estimate: N("An estimate from your AI coach, on the low side."),
  basic: N("No history yet: the basics."),
};

// The short name of the source: the accessible name of its icon in a list.
const CHIPS = {
  recent: N("Last session"),
  older: N("Older session"),
  related: N("Estimate"),
  estimate: N("Estimate"),
  baseline: N("Your entry"),
  test: N("Test"),
  max: N("From your max"),
  basic: N("No history yet"),
};

export const SOURCE_IDS = Object.keys(SOURCES);

/** The source in plain words, or "" for a source this version does not know. */
export function sourceText(source) {
  return SOURCES[source] ? t(SOURCES[source]) : "";
}

/** The source as a short name (Last session, Estimate, Your entry, ...), or "". */
export function chipText(source) {
  return CHIPS[source] ? t(CHIPS[source]) : "";
}

/** A weight in kg, or "bodyweight" for none: 60 kg, 62,5 kg. */
export function loadText(kg) {
  if (kg === null || kg === undefined) return t("bodyweight");
  return `${number(kg, Number.isInteger(kg) ? 0 : 1)} kg`;
}
