// The names the workout pages share (#443): sports, the kinds of step and the fields a sport's
// profile lists. Only keys here; the texts are in the i18n catalogs.
import { N, t } from "./i18n.js";

export const SPORTS = {
  run: [N("Running"), "sport-shoe"],
  ride: [N("Cycling"), "bike"],
  swim: [N("Swimming"), "waves"],
  strength: [N("Strength"), "dumbbell"],
  core: [N("Core"), "dumbbell"],
  mobility: [N("Mobility"), "person-standing"],
  pilates: [N("Pilates"), "person-standing"],
  yoga: [N("Yoga"), "person-standing"],
};
export const sportLabel = (sport) => t(SPORTS[sport]?.[0] || N("Other sport"));

export const STEP_KIND = {
  warmup: N("Warm-up"),
  work: N("Work"),
  recovery: N("Recovery"),
  rest: N("Rest"),
  cooldown: N("Cool-down"),
};

export const FIELD = {
  time: N("time"),
  distance: N("distance"),
  reps: N("reps"),
  lap: N("until lap"),
  pace: N("pace"),
  heart_rate: N("heart rate"),
  power: N("power"),
  cadence: N("cadence"),
  stroke: N("stroke"),
  rest: N("rest"),
  exercise: N("exercise"),
  weight: N("weight"),
};
export const field = (name) => t(FIELD[name] || name);

/** "Power is not used in running": the reason a field of a step is greyed. */
export function offReason(name, sport) {
  const text = field(name);
  return t("{field} is not used in {sport}", { field: text.charAt(0).toUpperCase() + text.slice(1), sport: sportLabel(sport).toLowerCase() });
}
