// The phase of a plan week in words. The plan builder stores its phases as codes ("base");
// a phase an athlete or a coach named ("Base 1") stays as it was written.
import { N, t } from "./i18n.js";

export const PHASES = { base: N("Base"), build: N("Build"), peak: N("Peak"), taper: N("Taper"), race: N("Race week"), recovery: N("Recovery") };

/** The words of a line that are there, each once: a race week is of the phase "Race week" too. */
export const once = (words) => [...new Set(words.filter(Boolean))];

export function phaseText(phase) {
  return Object.hasOwn(PHASES, phase || "") ? t(PHASES[phase]) : phase || "";
}
