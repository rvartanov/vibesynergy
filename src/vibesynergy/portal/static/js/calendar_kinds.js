// The kinds of a calendar item and their names. On its own, so a page or component that only
// shows a kind (calendar_icons.js, the season chart) does not load the item sheet with it.
import { N, t } from "./i18n.js";

/** The kinds of a calendar item in the order the picker shows them, and their names. The
 * stored kind of a note stays ``other``. */
export const ITEM_KINDS = ["workout", "coaching_session", "group_training", "camp", "tocht", "unavailable", "other"];
export const KIND_LABELS = {
  race: N("Race"),
  workout: N("Workout"),
  coaching_session: N("Coaching a session"),
  group_training: N("Group training"),
  camp: N("Training camp"),
  tocht: N("Challenge"),
  unavailable: N("Not available"),
  other: N("Note"),
};
/** A kind's name as shown. Kind names have their own keys ("kind: Workout"): "Workout" alone
 * is the workout row below the kind, which reads differently in Dutch. */
export function kindLabel(kind) {
  const name = KIND_LABELS[kind] || KIND_LABELS.other;
  const translated = t(`kind: ${name}`);
  return translated === `kind: ${name}` ? t(name) : translated;
}
