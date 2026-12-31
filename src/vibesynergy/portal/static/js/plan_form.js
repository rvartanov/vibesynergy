// The one form to make a plan (#1189), while plan templates are switched on: the goal and the
// training method, the wizard about where you start (plan_wizard.js), and then the choice to
// make the plan directly or with the AI coach. Both get the same answers. "Directly" shows the
// preview (plan_preview.js) and puts the plan in the calendar as one change with undo.
// A goal or method without a template is grey, with the reason. The plans without a race (ride
// base, walking and running) are goals here too and go their own way (ready_plans.js).
// On a plan that is under way, answers about the start have no effect: the form says so and
// asks whether to start again. Nothing is stored before the button at the end, except a
// threshold you save yourself.
import { ApiError, get, newReads, post } from "./api.js";
import { dropUnsaved, keepUnsaved, markDirty, offerRestore, storedUnsaved } from "./dirty_forms.js";
import { esc, longDate, sportName, userDate } from "./format.js";
import { N, t } from "./i18n.js";
import { mountWizard } from "./plan_wizard.js";
import { mountSeasonChart } from "./season_chart_load.js";
import { returning } from "./view_memory.js";

const KEPT = "plan-form";
const READY = "ready:"; // before the id of a plan without a race, among the goals
const LIMITS = "#/injuries";
const THRESHOLD_SPORT = { run: "run", ride: "bike", swim: "swim" };

const REASONS = {
  goal: N("There is no plan template for this distance yet."),
  road_type: N("There is no plan template for this type of course yet."),
  method: N("These methods have no plan template for this goal yet."),
  too_close: N("This race is too close: there is no full week left before it."),
  too_far: N("This race is more than two years away."),
};
const reasonText = (code) => (code ? t(REASONS[code] || REASONS.goal) : "");

const raceOf = (data, picked) => data.goals.find((g) => g.id === picked.goal) || null;
const methodOf = (data, picked) => raceOf(data, picked)?.methods.find((m) => m.id === picked.method) || null;

/** The goal and method to begin with: what the settings say, else the first that has a template. */
export function firstPick(data) {
  const open = data.goals.filter((g) => !g.reason);
  const goal = open.find((g) => g.id === data.goal) || open[0];
  if (!goal) return { goal: null, method: null };
  const fits = goal.methods.filter((m) => !m.reason);
  return { goal: goal.id, method: (fits.find((m) => m.id === data.method) || fits[0]).id };
}

/** The answers of the form as the plan function takes them, the same for both ways. `goOn`: the
 * plan under way goes on, so what says where you start stays out. Only what changed goes along:
 * the server puts it over what is stored by then, also when another window changed that. */
export function planAnswers(data, picked, outcome, { goOn = false, request = "" } = {}) {
  const settings = {};
  const cleared = ["training_days", "hours_max", "strength"].filter((key) => outcome[key] === null);
  if (!goOn) {
    settings.builder = "template";
    // From this Monday on; a plan that began before it starts again.
    settings.starting_point = { ...outcome.starting_point, again: data.start };
  }
  for (const key of ["hours_max", "strength"]) if ((outcome[key] ?? null) !== null) settings[key] = outcome[key];
  const details = {
    ...(Object.keys(settings).length ? { settings } : {}),
    ...(outcome.long_days ? { long_days: outcome.long_days } : {}),
    ...(cleared.length ? { cleared } : {}),
  };
  return {
    goal: picked.goal,
    method: picked.method,
    period: "race",
    ...(outcome.training_days ? { days: outcome.training_days.map(String) } : {}),
    ...(request.trim() ? { request: request.trim() } : {}),
    ...(Object.keys(details).length ? { details } : {}),
  };
}

function goalHtml(goal, picked) {
  const facts = [userDate(goal.date), goal.sport ? sportName(goal.sport) : ""].filter(Boolean).join(" · ");
  const id = `plan-goal-${goal.id}`;
  return `<li><label class="check"><input type="radio" name="plan-goal" value="${esc(goal.id)}"${goal.reason ? " disabled" : ""}${goal.id === picked.goal ? " checked" : ""} aria-describedby="${esc(id)}"> <b>${esc(goal.name)}</b></label>
    <p class="sub" id="${esc(id)}">${esc(facts)}${goal.reason ? `<br>${esc(reasonText(goal.reason))}` : ""}</p></li>`;
}

function readyHtml(plan, picked) {
  const value = `${READY}${plan.id}`;
  return `<li><label class="check"><input type="radio" name="plan-goal" value="${esc(value)}" data-ready-goal${value === picked.goal ? " checked" : ""} aria-describedby="plan-goal-${esc(plan.id)}"> <b>${esc(plan.name)}</b></label>
    <p class="sub" id="plan-goal-${esc(plan.id)}">${esc(plan.summary)}</p></li>`;
}

/** The training methods for the chosen race: those with a template, and the others, grey, in one
 * closed row with their reason. */
export function methodsHtml(data, picked) {
  const goal = raceOf(data, picked);
  if (!goal) return "";
  const row = (m) => `<li><label class="check"><input type="radio" name="plan-method" value="${esc(m.id)}"${m.reason ? ` disabled aria-describedby="plan-method-${esc(m.reason)}"` : ""}${m.id === picked.method ? " checked" : ""}> ${m.reason ? `<span class="sub">${esc(m.name)}</span>` : `<b>${esc(m.name)}</b>`}</label></li>`;
  const list = (methods) => (methods.length ? `<ul class="plain">${methods.map(row).join("")}</ul>` : "");
  const others = goal.methods.filter((m) => m.reason);
  const reasons = [...new Set(others.map((m) => m.reason))];
  const closed = others.length ? `<details name="plan-methods"><summary>${esc(t("Other methods ({n})", { n: others.length }))}</summary>
    ${reasons.map((reason) => `<p class="sub" id="plan-method-${esc(reason)}">${esc(reasonText(reason))}</p>${list(others.filter((m) => m.reason === reason))}`).join("")}</details>` : "";
  return `<fieldset class="wizard-ask"><legend>${esc(t("Training method"))}</legend>${list(goal.methods.filter((m) => !m.reason))}
    ${closed}</fieldset>
    ${goal.lacks ? `<p class="notice">${esc(t("Your settings hold something a plan template cannot: {what}. Your plan is then worked out without it, and does not follow your answers about where you start.", { what: goal.lacks }))}</p>` : ""}`;
}

export function goalsHtml(data, picked) {
  const races = data.goals.length
    ? `<ul class="plain">${data.goals.map((g) => goalHtml(g, picked)).join("")}</ul>`
    : `<p>${esc(t("No races yet. Add one; your plan then builds up to it."))}</p>`;
  return `<form class="wizard" data-dirty-key="${KEPT}" data-stage="goal" novalidate>
    <h2 tabindex="-1">${esc(t("What do you train for?"))}</h2>
    <fieldset class="wizard-ask"><legend>${esc(t("A race"))}</legend>${races}
      <p><button class="btn" type="button" data-race-new>${esc(t("+ Race"))}</button></p></fieldset>
    ${data.ready.length ? `<fieldset class="wizard-ask"><legend>${esc(t("Without a race"))}</legend><ul class="plain">${data.ready.map((p) => readyHtml(p, picked)).join("")}</ul></fieldset>` : ""}
    <div data-methods>${methodsHtml(data, picked)}</div>
    <p class="error" role="alert" data-error></p>
    <p class="actions" data-next><button class="btn primary" type="submit">${esc(t("Next"))}</button></p></form>
    <div data-ready-plan></div>`;
}

const COACHLESS = {
  off: N("No AI coach is on, so your plan is made directly."),
  budget: N("The AI coach reached its monthly limit, so your plan is made directly."),
};

/** The last choice: how the plan is made, and on a plan under way whether it starts again. */
export function makeHtml(data, picked, state) {
  const goal = raceOf(data, picked);
  const running = methodOf(data, picked)?.under_way;
  const radio = (name, value, text, about) => `<label class="check"><input type="radio" name="${name}" value="${value}"${(state[name] || "") === value ? " checked" : ""}> <span><b>${esc(text)}</b>${about ? `<br><span class="sub">${esc(about)}</span>` : ""}</span></label>`;
  return `<form class="wizard" data-dirty-key="${KEPT}" data-stage="make" novalidate>
    <h2 tabindex="-1">${esc(t("Make your plan"))}</h2>
    <p>${esc(t("{name} on {date}", { name: goal.name, date: longDate(goal.date) }))} · ${esc(methodOf(data, picked).name)}</p>
    ${running ? `<fieldset class="wizard-ask"><legend>${esc(t("You are following a plan for this goal already"))}</legend>
      <p>${esc(running.since > data.today ? t("It begins on {date}.", { date: longDate(running.since) }) : t("It began on {date}.", { date: longDate(running.since) }))} ${esc(t("New answers about where you start change nothing in it, unless you start again."))}</p>
      ${radio("run", "again", t("Start again on {date}", { date: longDate(data.start) }), t("The weeks to come are made anew from your answers. You see them first."))}
      ${radio("run", "on", t("Go on with my plan"), t("Only your days, your time and strength training count; your answers about where you start are not kept."))}</fieldset>` : ""}
    ${data.coach ? `<p>${esc(t(COACHLESS[data.coach] || COACHLESS.off))}</p>` : `<fieldset class="wizard-ask"><legend>${esc(t("How do you want to make it?"))}</legend>
      ${radio("how", "direct", t("Make it directly"), t("Without AI. You see the plan first, then you put it in your calendar."))}
      ${radio("how", "coach", t("With the AI coach"), t("Your AI coach gets your answers and makes a plan with you in the chat."))}</fieldset>
    <div class="field" data-ask${state.how === "coach" ? "" : " hidden"}><label for="plan-form-request">${esc(t("Anything your AI coach should know?"))}</label><textarea class="btn" id="plan-form-request" rows="3" maxlength="2000">${esc(state.request || "")}</textarea></div>`}
    <p class="error" role="alert" data-error></p>
    <p class="sub" role="status" data-status></p>
    <p class="actions"><button class="btn" type="button" data-back>${esc(t("Previous"))}</button>
      <button class="btn primary" type="submit" data-make>${esc(state.how === "coach" && !data.coach ? t("Go to the AI coach") : t("Show my plan"))}</button></p></form>`;
}

const problemText = (error) => (error instanceof ApiError && error.message ? t(error.message) : t("That did not work. Try again."));

/** Show the form in `host`. `changed()`: the plan changed, the page can read it again. */
export async function mountPlanForm(host, { changed = () => {} } = {}) {
  let data;
  let picked = { goal: null, method: null };
  let state = { stage: "goal", how: "direct", run: "", request: "" };
  let wizard = null; // what the wizard keeps of itself
  let outcome = null; // its answers, once it is through
  let start = null; // the answers it begins with
  let touched = false;
  let busy = false;
  const line = (name, text) => { const el = host.querySelector(`[data-${name}]`); if (el) el.textContent = text; };

  const keep = () => {
    if (!touched) return;
    keepUnsaved(KEPT, { picked, state, wizard, outcome });
    markDirty(KEPT);
    host.querySelector("[data-unsaved-restore]")?.remove();
  };
  const done = () => { touched = false; dropUnsaved(KEPT); };

  // `then`: what follows once it is there, also after "Try again".
  async function load(then) {
    try {
      data = (await get("plan/form")).data;
    } catch (error) {
      host.innerHTML = `<p role="alert">${esc(problemText(error))}</p><p class="actions"><button class="btn" type="button" data-again>${esc(t("Try again"))}</button></p>`;
      host.querySelector("[data-again]").addEventListener("click", () => load(then));
      return;
    }
    await then();
  }

  const show = (stage, focus = true) => {
    state = { ...state, stage };
    if (stage === "goal") drawGoal();
    if (stage === "wizard") return drawWizard(focus);
    if (stage === "make") host.innerHTML = makeHtml(data, picked, state);
    if (focus) host.querySelector("h2")?.focus();
    keep();
  };

  function drawGoal() {
    host.innerHTML = goalsHtml(data, picked);
    if (picked.goal?.startsWith(READY)) ready();
  }

  // A plan without a race: its own short form, below the goals.
  async function ready() {
    const id = picked.goal.slice(READY.length);
    host.querySelector("[data-next]").hidden = true;
    const box = host.querySelector("[data-ready-plan]");
    const place = document.createElement("div");
    box.replaceChildren(place);
    const { mountReadyPlans } = await import("./ready_plans.js");
    if (place.isConnected) await mountReadyPlans(place, { today: data.today, only: id, changed: () => { newReads(); changed(); } });
  }

  async function drawWizard(focus) {
    const sport = raceOf(data, picked).sport;
    if (start?.sport !== sport) {
      if (start) { wizard = null; outcome = null; } // other questions: another sport
      try {
        start = (await get("plan/start-answers", { sport })).data;
      } catch (error) {
        state.stage = "goal";
        return line("error", problemText(error));
      }
    }
    host.innerHTML = `<div data-stage="wizard"><h2>${esc(t("Where are you now?"))}</h2><div data-wizard></div>
      <p class="actions"><button class="btn" type="button" data-to-goal>${esc(t("Another goal or method"))}</button></p></div>`;
    mountWizard(host.querySelector("[data-wizard]"), {
      start,
      kept: wizard,
      focus,
      onChange: (now) => { wizard = now; keep(); },
      save: async (found) => { outcome = found; touched = true; show("make"); },
      saveThreshold: async ({ sport: of, ...value }) => {
        await post("thresholds/set", { sport: THRESHOLD_SPORT[of], ...value });
        newReads();
      },
      fromResult: async ({ sport: of, ...result }) => (of === "run"
        ? (await get("plan/threshold-from-result", result)).data.pace_s_per_km
        : (await get("plan/threshold-from-test", { sport: of, ...result })).data.value),
      errorText: problemText,
      limitsHref: LIMITS,
    });
    host.querySelector("[data-to-goal]").addEventListener("click", () => show("goal"));
  }

  async function make(button) {
    const running = methodOf(data, picked).under_way;
    if (running && !["again", "on"].includes(state.run)) {
      line("error", t("Choose first: start again, or go on with your plan."));
      return host.querySelector("[name=run]").focus();
    }
    const goOn = Boolean(running) && state.run === "on";
    const answers = planAnswers(data, picked, outcome, { goOn, request: state.how === "coach" && !data.coach ? state.request : "" });
    if (state.how === "coach" && !data.coach) {
      const { askChat } = await import("./chat.js");
      const went = await askChat(button, { text: answers.request || t("Make my plan with these choices."), form: { function: "plan", answers } });
      if (went !== false) done();
      return;
    }
    line("status", t("Working out what it changes…"));
    const { data: found } = await post("chat/functions/plan/settings", { answers });
    const { outcomeText, previewChange } = await import("./plan_preview.js");
    const result = await previewChange({ edits: [{ subject: "settings", settings: found.settings }], opener: button, allowDraft: false });
    if (result.action === "cancel") return line("status", "");
    done();
    newReads();
    changed();
    const revision = result.reply?.revision;
    if (!revision) return line("status", outcomeText(result));
    return finished(revision, goOn);
  }

  // The end: the plan is in the calendar, and one button takes it back.
  async function finished(revision, goOn) {
    const { SEASON_CHART } = await import("./plan_preview.js");
    host.innerHTML = `<div class="wizard" data-stage="done"><h2 tabindex="-1">${esc(goOn ? t("Your plan is changed") : t("Your plan is in your calendar"))}</h2>
      <p>${esc(goOn ? t("You go on with the same plan. The changes are in your calendar.") : t("It begins on {date}.", { date: longDate(data.start) }))}</p>${SEASON_CHART}
      <p class="error" role="alert" data-error></p>
      <p class="actions"><a class="btn primary" href="#/schedule?view=week&date=${esc(data.start)}">${esc(t("Open the calendar"))}</a>
        <button class="btn" type="button" data-undo>${esc(t("Undo"))}</button></p></div>`;
    host.querySelector("h2").focus();
    // The season as it is now, read after the page: its own failure stays in its place.
    const place = host.querySelector("[data-season-chart]");
    place.removeAttribute("data-season-chart"); // the chart brings that itself
    place.hidden = false;
    mountSeasonChart(place, { calendar: true });
    host.querySelector("[data-undo]").addEventListener("click", (event) => work(event.currentTarget, async () => {
      await post(`plan/revisions/${revision}/revert`, {});
      newReads();
      changed();
      start = null; // the settings are as they were
      await load(() => {
        show("make");
        line("status", t("Undone. Your calendar is as it was."));
      });
    }));
  }

  async function work(button, job) {
    if (busy) return;
    busy = true;
    button.setAttribute("aria-disabled", "true");
    line("error", "");
    try {
      await job();
    } catch (error) {
      line("status", "");
      const { changeProblem } = await import("./plan_preview.js");
      line("error", error instanceof ApiError ? changeProblem(error) : problemText(error));
    } finally {
      busy = false;
      button.removeAttribute("aria-disabled");
    }
  }

  host.addEventListener("change", ({ target }) => {
    touched = true;
    if (target.name === "plan-goal") {
      const goal = data.goals.find((g) => g.id === target.value);
      const fits = goal?.methods.filter((m) => !m.reason) || [];
      picked = { goal: target.value, method: (fits.find((m) => m.id === picked.method) || fits[0])?.id || null };
      host.querySelector("[data-methods]").innerHTML = methodsHtml(data, picked);
      host.querySelector("[data-next]").hidden = false;
      host.querySelector("[data-ready-plan]").replaceChildren();
      if (picked.goal.startsWith(READY)) ready();
    }
    if (target.name === "plan-method") picked.method = target.value;
    if (["how", "run"].includes(target.name)) state[target.name] = target.value;
    if (target.name === "how") {
      host.querySelector("[data-ask]").hidden = target.value !== "coach";
      host.querySelector("[data-make]").textContent = target.value === "coach" ? t("Go to the AI coach") : t("Show my plan");
    }
    keep();
  });
  host.addEventListener("input", ({ target }) => {
    if (target.id !== "plan-form-request") return;
    state.request = target.value;
    touched = true;
    keep();
  });
  host.addEventListener("submit", (event) => {
    const form = event.target.closest("form[data-stage]");
    if (!form) return;
    event.preventDefault();
    if (form.dataset.stage === "make") return void work(form.querySelector("[data-make]"), () => make(form.querySelector("[data-make]")));
    if (!methodOf(data, picked)) return line("error", t("Choose what you train for."));
    touched = true;
    work(form.querySelector("[type=submit]"), () => show("wizard"));
  });
  host.addEventListener("click", (event) => {
    if (event.target.closest('[data-stage="make"] [data-back]') && !busy) return void show("wizard");
    const add = event.target.closest('[data-stage="goal"] [data-race-new]');
    if (!add) return;
    import("./calendar_item.js").then(({ openItemSheet }) => openItemSheet({
      race: true,
      opener: add,
      done: async () => {
        newReads();
        const before = new Set(data.goals.map((g) => g.id));
        await load(() => {
          const added = data.goals.find((g) => !before.has(g.id) && !g.reason);
          if (added) picked = { goal: added.id, method: (added.methods.find((m) => !m.reason)).id };
          show("goal", false);
          host.querySelector("[data-race-new]")?.focus();
        });
      },
    }));
  });

  await load(begin);

  async function begin() {
    picked = firstPick(data);
    show("goal", false);
    const kept = storedUnsaved(KEPT);
    if (!kept) return;
    const restore = async (focus) => {
      const known = kept.picked?.goal?.startsWith(READY) || methodOf(data, kept.picked || {})?.reason === null;
      if (!known) return dropUnsaved(KEPT); // that race is gone
      picked = kept.picked;
      ({ state, wizard, outcome } = { ...kept, state: { ...state, ...kept.state } });
      touched = true;
      const stage = state.stage === "make" && !outcome ? "wizard" : state.stage;
      if (stage !== "goal") start = await get("plan/start-answers", { sport: raceOf(data, picked).sport }).then((reply) => reply.data, () => null);
      await show(stage === "goal" || start ? stage : "goal", focus);
    };
    // Back from another app after the browser threw the page away: as you left it; else it asks.
    if (returning()) await restore(false);
    else offerRestore(host, KEPT, { onRestore: () => restore(true), onDiscard: () => host.querySelector("h2")?.focus() });
  }
}
