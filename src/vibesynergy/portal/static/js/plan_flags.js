// The plan's flags whose own sentence is shown, in the plan's language, wherever a revision is
// read: the season view's list and the coach page's line (the server's plan_texts.shown and
// the kinds its entry names).
const SAID = new Set(["setting", "mobility", "core", "recent", "kb_rule_missing", "preferences", "preference", "minima", "recent_floor", "race_rhythm", "coach_gone", "template_outlook", "template_unfit", "template_hours", "template_lighter_own", "template_threshold", "template_off", "template_aim", "after_plan", "goes_on", "coach_strength"]);

/** Whether this flag's text is shown. The line about the goal only for a custom distance: it
 * then says which standard distance the plan was built as. */
export function flagIsSaid(flag) {
  if (!flag?.text) return false;
  return SAID.has(flag.kind) || (flag.kind === "goal_build" && Object.keys(flag.custom_km || {}).length > 0);
}
