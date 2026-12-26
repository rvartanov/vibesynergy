// The models per group of tasks (Coach → Settings → Tasks): pure rules over what the server
// sends (`groups`, `group_models`, `tasks`). A run reads its own task's choice, so a group is
// only a way to choose: a task follows its group while it runs on the same model and level.
import { reasoningSpec, resolveLevel } from "./model_picker.js";

const LEVELS = ["off", "low", "medium", "high", "xhigh", "max"];
export const chosen = (spec) => Boolean(spec?.provider && spec?.model);

/** Every group's role that has a model of its own: [{key, group, role, tasks}]. */
export function modelRoles(data) {
  return (data.groups || []).flatMap(({ id, roles }) => ["main", "helper"]
    .filter((role) => roles[role]?.length)
    .map((role) => ({ key: `${id}.${role}`, group: id, role, tasks: roles[role] })));
}

function fit(data, spec, level) {
  const takes = reasoningSpec(data.catalog, data.reasoning_hints, spec.provider, spec.model);
  return resolveLevel(takes, level, data.reasoning_levels || LEVELS) || "";
}

/** What `task` saves to run on a group's choice: "" as level is the level advised for the task. */
export function taskSpec(data, task, choice) {
  const level = choice.reasoning || data.recommended?.[task]?.reasoning || "";
  return { provider: choice.provider, model: choice.model, reasoning: fit(data, choice, level) };
}

/** The level a task's saved choice runs on, its default included ("": the model takes none). */
export function levelOf(data, task, spec) {
  return fit(data, spec, spec.reasoning || data.reasoning_defaults?.[task] || "high");
}

/** Whether two choices of a task run on the same model and level. */
export function sameRun(data, task, a, b) {
  return a.provider === b.provider && a.model === b.model && levelOf(data, task, a) === levelOf(data, task, b);
}

/** Whether a task runs on this choice of its group. A task without a model waits for it. */
export function follows(data, task, choice) {
  const spec = data.tasks?.[task];
  if (!chosen(spec) || !chosen(choice)) return true;
  if (sameRun(data, task, spec, taskSpec(data, task, choice))) return true;
  // No level chosen, neither here nor for the group: the task's own default.
  return !choice.reasoning && !spec.reasoning && spec.provider === choice.provider && spec.model === choice.model;
}

/** A role's choice: the one saved for it while a task still runs on it, else what most of its
 * tasks run on (the first task wins a tie); null while none of them has a model. */
export function roleChoice(data, role) {
  const mine = role.tasks.filter((task) => chosen(data.tasks?.[task]));
  const saved = data.group_models?.[role.key];
  if (chosen(saved) && (!mine.length || mine.some((task) => follows(data, task, saved)))) return saved;
  let best = null;
  let most = 0;
  for (const task of mine) {
    const { provider, model } = data.tasks[task];
    const advised = { provider, model, reasoning: "" };
    const choice = follows(data, task, advised) ? advised : { provider, model, reasoning: levelOf(data, task, data.tasks[task]) };
    const n = mine.filter((other) => follows(data, other, choice)).length;
    if (n > most) [best, most] = [choice, n];
  }
  return best;
}

/** The tasks of a role with a model of their own. */
export function ownTasks(data, role) {
  const choice = roleChoice(data, role);
  return role.tasks.filter((task) => !follows(data, task, choice));
}

/** What to save when a role gets `choice`: its tasks (only those that follow it now, unless
 * `all`) and the choice itself. */
export function rolePlan(data, role, choice, { all = false } = {}) {
  const now = roleChoice(data, role);
  const tasks = role.tasks.filter((task) => all || follows(data, task, now));
  return {
    tasks: Object.fromEntries(tasks.map((task) => [task, taskSpec(data, task, choice)])),
    group_models: { [role.key]: { provider: choice.provider, model: choice.model, reasoning: choice.reasoning || "" } },
  };
}

/** The recommendation for `roles` from one provider's list: the plan, and the roles for which
 * that list has no model of the advised kind (these stay as they are). */
export function advicePlan(data, roles, provider) {
  const plan = { tasks: {}, group_models: {} };
  const missing = [];
  for (const role of roles) {
    const kind = data.recommended?.[role.tasks[0]]?.kind;
    const model = data.catalog?.[provider]?.suggested?.[kind];
    if (!model) {
      missing.push(role);
      continue;
    }
    const part = rolePlan(data, role, { provider, model, reasoning: "" }, { all: true });
    Object.assign(plan.tasks, part.tasks);
    Object.assign(plan.group_models, part.group_models);
  }
  return { plan, missing };
}
