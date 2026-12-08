// Where a strength weight comes from (#448): the six sources the load method names, in plain
// words. One place for the session view (workout_text.js) and the working-weight form
// (strength_baseline.js), so a change of wording is made once.
import { number } from "./format.js";
import { N, t } from "./i18n.js";

const SOURCES = {
  recent: N("From your last session with this exercise."),
  older: N("From an older session with this exercise, taken down for the time since."),
  related: N("An estimate from a related exercise, on the low side."),
  baseline: N("From a working weight you gave."),
  test: N("From your initial test."),
  basic: N("No history yet: the basics."),
};

export const SOURCE_IDS = Object.keys(SOURCES);

/** The source in plain words, or "" for a source this version does not know. */
export function sourceText(source) {
  return SOURCES[source] ? t(SOURCES[source]) : "";
}

/** A weight in kg, or "bodyweight" for none: 60 kg, 62,5 kg. */
export function loadText(kg) {
  if (kg === null || kg === undefined) return t("bodyweight");
  return `${number(kg, Number.isInteger(kg) ? 0 : 1)} kg`;
}
