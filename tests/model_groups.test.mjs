import assert from "node:assert/strict";
import test from "node:test";

import { advicePlan, modelRoles, ownTasks, roleChoice, rolePlan } from "../src/vibesynergy/portal/static/js/model_groups.js";

const LEVELS = { kind: "levels", values: ["low", "medium", "high"] };
const spec = (model, reasoning = "", provider = "a") => ({ provider, model, reasoning });

function data(tasks, group_models = {}) {
  return {
    groups: [
      { id: "chat", roles: { main: ["chat", "reply", "summary"], helper: ["plan"] } },
      { id: "back", roles: { main: ["insight", "kb"], code: ["late"] } },
    ],
    group_models,
    tasks,
    catalog: { a: {
      models: [{ id: "small", reasoning: LEVELS }, { id: "mid", reasoning: LEVELS }, { id: "big", reasoning: LEVELS }, { id: "plain", reasoning: { kind: "none", values: [] } }],
      suggested: { light: "small", heavy: "big" },
    } },
    reasoning_levels: ["off", "low", "medium", "high", "xhigh", "max"],
    reasoning_defaults: { chat: "medium", reply: "off", summary: "low", plan: "high", insight: "low", kb: "high" },
    recommended: {
      chat: { kind: "light", reasoning: "low" }, reply: { kind: "light", reasoning: "off" }, summary: { kind: "light", reasoning: "low" },
      plan: { kind: "heavy", reasoning: "high" }, insight: { kind: "medium", reasoning: "low" }, kb: { kind: "medium", reasoning: "high" },
    },
  };
}
const role = (d, key) => modelRoles(d).find((r) => r.key === key);

test("a role per group that has a model, without the code tasks", () => {
  assert.deepEqual(modelRoles(data({})).map((r) => r.key), ["chat.main", "chat.helper", "back.main"]);
});

test("without a saved choice a group shows what most of its tasks run on", () => {
  const d = data({ chat: spec("big"), reply: spec("small"), summary: spec("small", "low") });
  assert.deepEqual(roleChoice(d, role(d, "chat.main")), spec("small"));
  assert.deepEqual(ownTasks(d, role(d, "chat.main")), ["chat"]);
  const tie = data({ insight: spec("mid"), kb: spec("big") });
  assert.equal(roleChoice(tie, role(tie, "back.main")).model, "mid");
  assert.equal(roleChoice(data({}), role(d, "chat.main")), null);
});

test("the first task can differ from the group's saved choice", () => {
  const d = data({ insight: spec("mid"), kb: spec("big", "high") }, { "back.main": spec("big") });
  assert.equal(roleChoice(d, role(d, "back.main")).model, "big");
  assert.deepEqual(ownTasks(d, role(d, "back.main")), ["insight"]);
});

test("a saved choice no task runs on any more is not shown", () => {
  const d = data({ insight: spec("mid"), kb: spec("mid") }, { "back.main": spec("big") });
  assert.equal(roleChoice(d, role(d, "back.main")).model, "mid");
});

test("a level of its own makes a task differ", () => {
  const d = data({ chat: spec("small", "high"), reply: spec("small", "low"), summary: spec("small", "low") });
  assert.deepEqual(ownTasks(d, role(d, "chat.main")), ["chat"]);
});

test("a new group model goes to the tasks that follow it, with the level advised per task", () => {
  const d = data({ insight: spec("mid", "low"), kb: spec("mid", "high") });
  assert.deepEqual(rolePlan(d, role(d, "back.main"), spec("big")), {
    tasks: { insight: spec("big", "low"), kb: spec("big", "high") },
    group_models: { "back.main": spec("big") },
  });
  const own = data({ chat: spec("big"), reply: spec("small", "low"), summary: spec("small", "low") });
  assert.deepEqual(Object.keys(rolePlan(own, role(own, "chat.main"), spec("mid")).tasks), ["reply", "summary"]);
  assert.equal(Object.keys(rolePlan(own, role(own, "chat.main"), spec("mid"), { all: true }).tasks).length, 3);
});

test("a chosen level goes to every task, and none to a model that takes none", () => {
  const d = data({});
  assert.equal(rolePlan(d, role(d, "back.main"), spec("mid", "medium")).tasks.kb.reasoning, "medium");
  assert.equal(rolePlan(d, role(d, "back.main"), spec("plain", "medium")).tasks.kb.reasoning, "");
});

test("the recommendation, with the groups a provider has no model for", () => {
  const d = data({ chat: spec("big") });
  const { plan, missing } = advicePlan(d, modelRoles(d), "a");
  assert.equal(plan.tasks.chat.model, "small");
  assert.equal(plan.tasks.plan.model, "big");
  assert.deepEqual(missing.map((r) => r.key), ["back.main"]);
  assert.equal(advicePlan(d, modelRoles(d), "b").missing.length, 3);
});
