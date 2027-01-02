// The one form to make a plan (#1189), while plan templates are switched on: the goal and the
// training method, the wizard about where you start (plan_wizard.js), and then the choice to
// make the plan directly or with the AI coach. Both get the same answers. "Directly" shows the
// preview (plan_preview.js) and puts the plan in the calendar as one change with undo.
// A goal or method without a template is grey, with the reason. Without a race there are blocks
// of some weeks with a test at the end (#1226): goals like a race, each with its sports as
// `kinds` and a last day as its `date`. The ready-made plans (ride base, walking and running) are
// goals here too and go their own way (ready_plans.js).
// On a plan that is under way, answers about the start have no effect: the form says so and
// asks whether to start again. Nothing is stored before the button at the end, except a
// threshold you save yourself.
import { ApiError, get, newReads, post } from "./api.js";
import { dropUnsaved, keepUnsaved, markDirty, offerRestore, storedUnsaved } from "./dirty_forms.js";
import { esc, isNum, longDate, number, sportName, userDate } from "./format.js";
import { N, t } from "./i18n.js";
import { mountWizard, SPORTS } from "./plan_wizard.js";
import { mountSeasonChart } from "./season_chart_load.js";
import { returning } from "./view_memory.js";

const KEPT = "plan-start"; // not that of the form with every choice, below it on the same page
const READY = "ready:"; // before the id of a plan without a race, among the goals
const LIMITS = "#/injuries";
const THRESHOLD_SPORT = { run: "run", ride: "bike", swim: "swim" };

const REASONS = {
  goal: N("There is no plan template for this distance yet."),
  road_type: N("There is no plan template for this type of course yet."),
  method: N("These methods have no plan template for this goal yet."),
  too_close: N("This race is too close: there is no full week left before it."),
  too_far: N("This race is more than two years away."),
  no_fit: N("These methods are made to work toward something. To stay fit you need less structure."),
  no_base: N("These methods have no base without a race: their weeks follow from the race."),
};
const reasonText = (code) => (code ? t(REASONS[code] || REASONS.goal) : "");

// One line per method with a template: what sets it apart from the others.
const METHODS = {
  friel: N("In periods: first a broad base, then work that looks more and more like your race."),
  pyramidal: N("Mostly easy, some work around your threshold, and little above it."),
  polarised: N("Easy or really hard, almost nothing in between. Fits best with five or more training days."),
  coggan: N("By power or heart rate, with much of the work just below your threshold."),
  stayfit: N("Mostly easy, one harder workout a week, and strength training. Also fine with little time."),
  css: N("By your threshold pace in the water (CSS), with much of the work around it."),
  8020: N("80% of your time easy, the rest at your threshold or above it."),
};

// What kind of race a ride is: the kilometres do not say it, so the athlete does.
const KINDS = {
  time_trial: [N("Time trial"), N("Alone against the clock, in one even effort.")],
  road_race: [N("Road race"), N("In a bunch, with hard moments that others choose.")],
  gran_fondo: [N("Gran fondo"), N("A long day in the saddle, in a pace you can keep up.")],
};

// What a plan without a race is for.
const BLOCKS = {
  fit: [N("Stay fit"), N("Keep your fitness in one sport, with one harder workout a week.")],
  base: [N("Keep or build a base"), N("Many easy kilometres and a little hard work, as a start for a race later.")],
};
const allGoals = (data) => [...data.goals, ...(data.blocks || [])];
const goalText = (goal) => (goal.block ? t("{name}, until {date}", { name: goal.name, date: longDate(goal.date) }) : t("{name} on {date}", { name: goal.name, date: longDate(goal.date) }));

/** The chosen race; for a ride with the distance and the methods of the kind that is chosen. */
function raceOf(data, picked) {
  const goal = allGoals(data).find((g) => g.id === picked.goal);
  if (!goal?.kinds?.length) return goal || null;
  const { id: kind, ...own } = goal.kinds.find((k) => k.id === picked.kind) || goal.kinds.find((k) => k.id === goal.kind);
  return { ...goal, ...own, kind };
}
const methodOf = (data, picked) => raceOf(data, picked)?.methods.find((m) => m.id === picked.method) || null;

/** The goal and method to begin with: what the settings say, else the first that has a template. */
export function firstPick(data) {
  const open = allGoals(data).filter((g) => !g.reason);
  // Without a race the athlete says what it is for: nothing is chosen in their place.
  const goal = open.find((g) => g.id === data.goal) || open.find((g) => !g.block);
  if (!goal) return { goal: null, method: null };
  return { goal: goal.id, method: pickMethod(data, goal) };
}

/** The method a goal begins with: `own`, the one the athlete chose here; for the goal of his plan
 * the one he has; else the one the knowledge base recommends first for it. */
export function pickMethod(data, goal, own = null) {
  const fits = goal?.methods.filter((m) => !m.reason) || [];
  const wished = [own, goal?.id === data.goal ? data.method : null, goal?.method];
  return (wished.map((id) => fits.find((m) => m.id === id)).find(Boolean) || fits[0])?.id || null;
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
  const goal = raceOf(data, picked);
  const kind = goal?.kind;
  if (kind && !goal.block) settings.distance = kind;
  for (const key of ["hours_max", "strength"]) if ((outcome[key] ?? null) !== null) settings[key] = outcome[key];
  const details = {
    ...(Object.keys(settings).length ? { settings } : {}),
    ...(outcome.long_days ? { long_days: outcome.long_days } : {}),
    ...(cleared.length ? { cleared } : {}),
  };
  return {
    goal: goal?.block ? `${picked.goal}:${kind}` : picked.goal,
    method: picked.method,
    ...(goal?.block ? {} : { period: "race" }),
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

function blockHtml(goal, picked) {
  const [name, about] = BLOCKS[goal.block];
  const id = `plan-goal-${goal.block}`;
  return `<li><label class="check"><input type="radio" name="plan-goal" value="${esc(goal.id)}"${goal.id === picked.goal ? " checked" : ""} aria-describedby="${id}"> <b>${esc(t(name))}</b></label>
    <p class="sub" id="${id}">${esc(t(about))} ${esc(t("A block of {n} weeks with a test at the end.", { n: goal.weeks }))}</p></li>`;
}

/** What can come after a plan without a race: its next block, or a race that is in the calendar. */
export function offerHtml(offer, today) {
  if (!offer) return "";
  const vars = { name: offer.name, date: longDate(offer.date), first: longDate(offer.first) };
  const ends = offer.until >= today ? t("Your block ends on {date}.", { date: longDate(offer.until) }) : t("Your block ended on {date}.", { date: longDate(offer.until) });
  return `<section class="wizard-ask" aria-labelledby="plan-offer" data-offer><h3 id="plan-offer">${esc(offer.race ? t("Go on toward {name}", vars) : t("Your next block"))}</h3>
    <p>${esc(offer.race ? t("{name} on {date} is in your calendar. You can go on toward it from where you are now, from {first}.", vars) : `${ends} ${t("The next one can begin on {first}.", vars)}`)}</p>
    ${offer.short_for ? `<p>${esc(t("{name} on {date} is in your calendar too, but with the time and the hours you have you do not get there safely yet.", { name: offer.short_for.name, date: longDate(offer.short_for.date) }))}</p>` : ""}
    ${offer.ends ? `<p class="sub">${esc(offer.why)}</p>` : ""}
    <p><button class="btn primary" type="button" data-take-offer>${esc(offer.race ? t("Make my plan for this race") : t("Make my next block"))}</button></p></section>`;
}

function readyHtml(plan, picked) {
  const value = `${READY}${plan.id}`;
  return `<li><label class="check"><input type="radio" name="plan-goal" value="${esc(value)}" data-ready-goal${value === picked.goal ? " checked" : ""} aria-describedby="plan-goal-${esc(plan.id)}"> <b>${esc(plan.name)}</b></label>
    <p class="sub" id="plan-goal-${esc(plan.id)}">${esc(plan.summary)}${plan.base ? `<br>${esc(t("\"Keep or build a base\" makes this kind of plan too, fitted to you."))}` : ""}</p></li>`;
}

/** What kind of race the chosen ride is, or the sport of a plan without a race; "" for every
 * other race. */
export function kindsHtml(data, picked) {
  const goal = raceOf(data, picked);
  if (!goal?.kind) return "";
  if (goal.block) {
    const sport = (k) => `<li><label class="check"><input type="radio" name="plan-kind" value="${esc(k.id)}"${k.id === goal.kind ? " checked" : ""}> <b>${esc(t(SPORTS[k.sport]))}</b></label></li>`;
    return `<fieldset class="wizard-ask"><legend>${esc(t("Which sport?"))}</legend><ul class="plain">${goal.kinds.map(sport).join("")}</ul></fieldset>`;
  }
  const row = ({ id }) => `<li><label class="check"><input type="radio" name="plan-kind" value="${esc(id)}" aria-describedby="plan-kind-${esc(id)}"${id === goal.kind ? " checked" : ""}> <b>${esc(t(KINDS[id][0]))}</b></label><p class="sub" id="plan-kind-${esc(id)}">${esc(t(KINDS[id][1]))}</p></li>`;
  return `<fieldset class="wizard-ask" aria-describedby="plan-kind-about"><legend>${esc(t("What kind of race is it?"))}</legend>
    <p class="sub" id="plan-kind-about">${esc(t("Each kind asks other training, and the distance alone does not say which one it is."))}</p>
    <ul class="plain">${goal.kinds.filter((k) => KINDS[k.id]).map(row).join("")}</ul></fieldset>`;
}

/** The training methods for the chosen race: those with a template, and the others, grey, in one
 * closed row with their reason. */
export function methodsHtml(data, picked) {
  const goal = raceOf(data, picked);
  if (!goal) return "";
  const row = (m) => {
    const about = m.reason ? "" : METHODS[m.id];
    const describes = m.reason || (about ? m.id : "");
    return `<li><label class="check"><input type="radio" name="plan-method" value="${esc(m.id)}"${m.reason ? " disabled" : ""}${describes ? ` aria-describedby="plan-method-${esc(describes)}"` : ""}${m.id === picked.method ? " checked" : ""}> ${m.reason ? `<span class="sub">${esc(m.name)}</span>` : `<b>${esc(m.name)}</b>`}</label>${about ? `<p class="sub" id="plan-method-${esc(m.id)}">${esc(t(about))}</p>` : ""}</li>`;
  };
  const list = (methods) => (methods.length ? `<ul class="plain">${methods.map(row).join("")}</ul>` : "");
  const others = goal.methods.filter((m) => m.reason);
  const reasons = [...new Set(others.map((m) => m.reason))];
  const closed = others.length ? `<details name="plan-methods"><summary>${esc(t("Other methods ({n})", { n: others.length }))}</summary>
    ${reasons.map((reason) => `<p class="sub" id="plan-method-${esc(reason)}">${esc(reasonText(reason))}</p>${list(others.filter((m) => m.reason === reason))}`).join("")}</details>` : "";
  return `<fieldset class="wizard-ask"><legend>${esc(t("Training method"))}</legend>${list(goal.methods.filter((m) => !m.reason))}
    ${closed}</fieldset>
    ${goal.lacks ? `<p class="notice">${esc(t("Your calendar or your settings hold something this plan cannot: {what}. Before your plan is made you choose what happens with it.", { what: goal.lacks }))}</p>` : ""}`;
}

export function goalsHtml(data, picked) {
  const races = data.goals.length
    ? `<ul class="plain">${data.goals.map((g) => goalHtml(g, picked)).join("")}</ul>`
    : `<p>${esc(t("No races yet. Add one; your plan then builds up to it."))}</p>`;
  return `<form class="wizard" data-dirty-key="${KEPT}" data-keep-own data-stage="goal" novalidate>
    <h2 tabindex="-1">${esc(t("What do you train for?"))}</h2>
    ${offerHtml(data.offer, data.today)}
    <fieldset class="wizard-ask"><legend>${esc(t("A race"))}</legend>${races}
      <p><button class="btn" type="button" data-race-new>${esc(t("+ Race"))}</button></p></fieldset>
    ${data.ready.length || data.blocks?.length ? `<fieldset class="wizard-ask"><legend>${esc(t("Without a race"))}</legend><ul class="plain">${(data.blocks || []).map((b) => blockHtml(b, picked)).join("")}${data.ready.map((p) => readyHtml(p, picked)).join("")}</ul></fieldset>` : ""}
    <div data-kinds>${kindsHtml(data, picked)}</div>
    <div data-methods>${methodsHtml(data, picked)}</div>
    <p class="error" role="alert" data-error></p>
    <p class="actions" data-next><button class="btn primary" type="submit">${esc(t("Next"))}</button></p></form>
    <div data-ready-plan></div>`;
}

/** What more of the athlete's week gives (`more` of the preview). */
function moreText({ days, hours, from }) {
  const vars = { days, hours: isNum(hours) ? hoursText(hours) : "", date: from ? longDate(from) : "" };
  if (days && hours) return from ? t("With {days} training days and at most {hours} hours a week there is enough time from {date}.", vars) : t("With {days} training days and at most {hours} hours a week you do get there.", vars);
  if (days) return from ? t("With {days} training days a week there is enough time from {date}.", vars) : t("With {days} training days a week you do get there.", vars);
  return from ? t("With at most {hours} hours a week there is enough time from {date}.", vars) : t("With at most {hours} hours a week you do get there.", vars);
}
// A way that gives a plan, which a holiday of the athlete still makes tight.
const tightText = (tight) => (tight ? ` ${t("The plan is then tight because of your holiday.")}` : "");
const hoursText = (hours) => number(hours, hours % 1 ? 1 : 0);

/** This goal has a fuller week than the athlete's most hours (`stays` of the preview): how many
 * it needs, and the answer to change. */
function hoursHtml(data, picked, { more, max }, goOn) {
  const goal = raceOf(data, picked);
  const way = (title, text, name, button) => `<section class="wizard-ask"><h3>${esc(title)}</h3><p>${esc(text)}</p><p><button class="btn" type="button" data-${name}>${esc(button)}</button></p></section>`;
  const need = hoursText(more.hours);
  return `<div class="wizard" data-stage="blocked">
    <h2 tabindex="-1">${esc(t("This goal asks more hours a week"))}</h2>
    <p>${esc(goalText(goal))}. ${esc(t("In the fullest week you need up to {need} hours, with everything you chose. You gave at most {max}.", { need, max: hoursText(max) }))}</p>
    <p>${esc(methodOf(data, picked).under_way ? t("So nothing is made: your plan stays as it is. You choose what happens.") : t("So nothing is made yet. You choose what happens."))}</p>
    ${way(t("More hours"), t("Only the fullest weeks take that long. You see the plan before it is in your calendar.") + tightText(more.tight), "hours", t("Show my plan with at most {n} hours a week", { n: need }))}
    ${goOn || goal.block ? "" : way(t("Keep my hours"), t("Your plan is then worked out the way it was before. It does not follow your answers about where you start, so check whether the first weeks suit you."), "former", t("Work my plan out the former way"))}
    <p class="error" role="alert" data-error></p>
    <p class="sub" role="status" data-status></p>
    <p class="actions"><button class="btn" type="button" data-to-make>${esc(t("Previous"))}</button></p></div>`;
}

// What there is too little of for the goal (`short` of the preview): the heading and its sentence.
const SHORT_OF = {
  time: [N("There is not enough time for this goal"), N("In this time you do not safely reach what this goal asks:")],
  days: [N("You have too few training days for this goal"), N("With your training days you do not safely reach what this goal asks:")],
  hours: [N("You have too few hours a week for this goal"), N("With your hours you do not safely reach what this goal asks:")],
  mix: [N("This plan does not reach your goal yet"), N("You do not safely reach what this goal asks:")],
};

/** The goal is out of reach (`stays` of the preview), so nothing is made: why, what
 * does work and, as the athlete's own choice, a plan that stays short of the goal. */
export function shortHtml(data, picked, stays) {
  const goal = raceOf(data, picked);
  const { lacks, from, from_tight: fromTight, more, shorter, too_far: tooFar, first_steps: steps } = stays.no_time;
  const [heading, intro] = SHORT_OF[stays.no_time.short] || SHORT_OF.mix;
  const way = (title, text, button) => `<section class="wizard-ask"><h3>${esc(title)}</h3><p>${esc(text)}</p>${button}</section>`;
  const act = (name, text, primary = false) => `<p><button class="btn${primary ? " primary" : ""}" type="button" data-${name}>${esc(text)}</button></p>`;
  const date = longDate(goal.date);
  return `<div class="wizard" data-stage="short">
    <h2 tabindex="-1">${esc(t(heading))}</h2>
    <p>${esc(goalText(goal))}. ${esc(t(intro))}</p>
    <ul>${lacks.map((one) => `<li>${esc(one)}</li>`).join("")}</ul>
    <p>${esc(methodOf(data, picked).under_way ? t("So nothing is made: your plan stays as it is. You choose what happens.") : t("So nothing is made yet. You choose what happens."))}</p>
    ${steps ? way(t("First learn to run"), t("Can you not run {n} minutes without stopping yet? Then begin with walking and running. Your answers are kept for later.", { n: steps.minutes }), data.ready.some((p) => p.id === steps.plan) ? act("first-steps", t("Go to \"{plan}\"", { plan: steps.name })) : "") : ""}
    ${from ? way(t("A later race"), t("From {date} there is enough time for this distance.", { date: longDate(from) }) + tightText(fromTight), act("later", t("Change the date of my race"))) : ""}
    ${more ? way(more.hours && !more.days ? t("More hours a week") : t("More training days a week"), [from || !more.from ? "" : t("A later race alone is not enough."), moreText(more)].filter(Boolean).join(" ") + tightText(more.tight), act("more-time", more.hours && !more.days ? t("Change my hours") : t("Change my training days"))) : ""}
    ${tooFar ? `<p>${esc(t("A later race is not enough either: from where you start now this distance is still too far a year later. Train for a shorter race first."))}</p>` : ""}
    ${shorter && KINDS[shorter.kind] ? way(t("Another kind of race"), t("On {date} you can do this: {distance}. Choose it only when your race is of that kind.", { date, distance: t(KINDS[shorter.kind][0]) }), act("other-kind", t("Show my plan for this kind of race"))) : shorter ? way(t("A shorter distance"), `${t("On {date} you can do this: {distance}.", { date, distance: shorter.name })}`, shorter.race ? act("shorter", t("Change the distance of my race")) : "") : ""}
    ${way(t("The same race, with a plan that falls short"), t("You get as far as is safe, and that is less than your goal asks. The race will be harder for you. This counts for this plan only, and the plan keeps saying it."), act("anyway", t("Make a plan anyway, short of the goal")))}
    <p class="error" role="alert" data-error></p>
    <p class="sub" role="status" data-status></p>
    <p class="actions"><button class="btn" type="button" data-to-make>${esc(t("Previous"))}</button></p></div>`;
}

/** Something keeps the plan from being made from the answers (`stays` of the preview): what, and
 * the athlete's choice: without it, or worked out as before. `goOn`: the plan under way goes on. */
export function blockedHtml(data, picked, stays, { goOn = false } = {}) {
  const goal = raceOf(data, picked);
  const { what, leave_out: leave, calendar, settings, more } = stays.blocked;
  if (more?.hours) return hoursHtml(data, picked, stays.blocked, goOn);
  const way = (title, text, name, button) => `<section class="wizard-ask"><h3>${esc(title)}</h3><p>${esc(text)}</p><p><button class="btn" type="button" data-${name}>${esc(button)}</button></p></section>`;
  const without = [
    calendar ? t("It stays in your calendar, but your plan does not count on it: you choose yourself what you skip around it.") : "",
    settings ? t("Your setting stays as it is, but this plan does not use it.") : "",
  ].filter(Boolean).join(" ");
  return `<div class="wizard" data-stage="blocked">
    <h2 tabindex="-1">${esc(t("Your plan cannot take everything into account"))}</h2>
    <p>${esc(goalText(goal))}. ${esc(t("A plan from your answers cannot take this into account:"))}</p>
    <ul>${what.map((one) => `<li>${esc(one)}</li>`).join("")}</ul>
    <p>${esc(methodOf(data, picked).under_way ? t("So nothing is made: your plan stays as it is. You choose what happens.") : t("So nothing is made yet. You choose what happens."))}</p>
    ${leave ? way(t("Leave it out of this plan"), without, "leave", t("Make my plan without it")) : ""}
    ${goOn || goal.block ? "" : way(t("Take it into account"), t("Your plan is then worked out the way it was before. It does not follow your answers about where you start, so check whether the first weeks suit you."), "former", t("Work my plan out the former way"))}
    <p class="error" role="alert" data-error></p>
    <p class="sub" role="status" data-status></p>
    <p class="actions"><button class="btn" type="button" data-to-make>${esc(t("Previous"))}</button></p></div>`;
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
  return `<form class="wizard" data-dirty-key="${KEPT}" data-keep-own data-stage="make" novalidate>
    <h2 tabindex="-1">${esc(t("Make your plan"))}</h2>
    <p>${esc(goalText(goal))} · ${esc(methodOf(data, picked).name)}</p>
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

/** Show the form in `host`. `changed()`: the plan changed, the page can read it again. `next`:
 * begin with what comes after the plan there is, when there is such an offer. */
export async function mountPlanForm(host, { changed = () => {}, next = false } = {}) {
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
    if (place.isConnected) await mountReadyPlans(place, { today: data.today, only: id, days: outcome?.training_days ?? start?.training_days?.value, long: outcome?.long_days?.run?.[0] ?? start?.sports?.run?.long_days?.value?.[0], changed: () => { newReads(); changed(); } });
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

  // `chosen`: settings from the screens after this one: the goal the athlete takes a plan short
  // of, what he leaves out, or no template.
  async function make(button, chosen = {}) {
    const running = methodOf(data, picked).under_way;
    if (running && !["again", "on"].includes(state.run)) {
      line("error", t("Choose first: start again, or go on with your plan."));
      return host.querySelector("[name=run]").focus();
    }
    const goOn = Boolean(running) && state.run === "on";
    const answers = planAnswers(data, picked, outcome, { goOn, request: state.how === "coach" && !data.coach ? state.request : "" });
    const coach = state.how === "coach" && !data.coach;
    if (coach && (goOn || chosen.short_of_goal)) return toCoach(button, answers, chosen);
    line("status", coach ? t("Checking whether there is enough time…") : t("Working out what it changes…"));
    const { data: found } = await post("chat/functions/plan/settings", { answers });
    const { choose, fetchPreview, outcomeText } = await import("./plan_preview.js");
    const editsWith = (more) => {
      const settings = { ...found.settings, ...more };
      if (settings.builder === null) delete settings.starting_point; // the former way does not read it
      return [{ subject: "settings", settings }];
    };
    const edits = editsWith(chosen);
    let shown = await fetchPreview({ edits });
    // The coach can plan around anything; whether there is time is asked without it.
    const leave = coach && shown.stays?.blocked?.leave_out;
    if (leave) shown = await fetchPreview({ edits: editsWith({ ...chosen, leave_out: leave }) });
    line("status", "");
    if (shown.stays?.no_time) return drawShort(shown.stays, chosen);
    if (coach) return toCoach(button, answers);
    if (shown.stays?.blocked) return drawBlocked(shown.stays, chosen, goOn);
    const steps = shown.template?.first_steps?.plan;
    const result = await choose({ ...shown, plain: true, first_steps: data.ready.some((p) => p.id === steps) }, { edits, opener: button, allowDraft: false });
    if (result.action === "first-steps") return firstSteps(steps);
    if (result.action === "cancel") return;
    done();
    newReads();
    changed();
    const revision = result.reply?.revision;
    if (!revision) return line("status", outcomeText(result));
    return finished(revision, goOn);
  }

  // The request to the AI coach, with what the athlete chose when there is not enough time.
  async function toCoach(button, answers, chosen = {}) {
    const { askChat } = await import("./chat.js");
    const details = { ...answers.details, settings: { ...answers.details?.settings, ...chosen } };
    const went = await askChat(button, { text: answers.request || t("Make my plan with these choices."), form: { function: "plan", answers: chosen.short_of_goal ? { ...answers, details } : answers } });
    if (went !== false) done();
  }

  // What stands in the way of the plan. After a reload the form is back on the step before it.
  function drawBlocked(stays, chosen, goOn) {
    host.innerHTML = blockedHtml(data, picked, stays, { goOn });
    host.querySelector("h2").focus();
    const on = (name, act) => host.querySelector(`[data-${name}]`)?.addEventListener("click", (event) => act(event.currentTarget));
    on("to-make", () => { if (!busy) show("make"); });
    on("leave", (button) => work(button, () => make(button, { ...chosen, leave_out: stays.blocked.leave_out })));
    on("hours", (button) => work(button, () => {
      giveHours(stays.blocked.more.hours);
      return make(button, chosen);
    }));
    on("former", (button) => work(button, () => make(button, { builder: null })));
  }

  // The most hours a week as the athlete's own answer, also in the questions.
  function giveHours(hours) {
    const { days: _, ...typed } = wizard?.typed || {}; // what stood on that screen
    wizard = { ...wizard, given: { ...wizard?.given, hours }, typed };
    outcome = { ...outcome, hours_max: hours };
    touched = true;
    keep();
  }

  // Not enough time for the goal. After a reload the form is back on the step before this one.
  function drawShort(stays, chosen) {
    host.innerHTML = shortHtml(data, picked, stays);
    host.querySelector("h2").focus();
    const on = (name, act) => host.querySelector(`[data-${name}]`)?.addEventListener("click", (event) => act(event.currentTarget));
    on("to-make", () => { if (!busy) show("make"); });
    on("first-steps", () => { if (!busy) firstSteps(stays.no_time.first_steps.plan); });
    on("more-time", () => {
      if (busy) return;
      wizard = { ...wizard, at: "days", asking: false };
      show("wizard");
    });
    on("later", (button) => changeRace(button, { date: stays.no_time.from }));
    on("shorter", (button) => changeRace(button, stays.no_time.shorter.race));
    on("other-kind", () => {
      if (busy) return;
      picked = { ...picked, kind: stays.no_time.shorter.kind };
      picked.method = pickMethod(data, raceOf(data, picked), picked.method);
      touched = true;
      show("make");
      const button = host.querySelector("[data-make]");
      work(button, () => make(button));
    });
    on("anyway", (button) => work(button, () => make(button, { ...chosen, short_of_goal: stays.short_of_goal })));
  }

  // The race in its own sheet, with the proposal filled in; once the athlete saved it, the plan
  // for the race as it is then, with the same answers.
  async function changeRace(opener, fill) {
    const { openItemSheet } = await import("./calendar_item.js");
    await openItemSheet({
      id: picked.goal,
      fill,
      opener,
      quiet: true,
      done: async () => {
        newReads();
        await load(() => {
          if (methodOf(data, picked)?.reason !== null) {
            picked = firstPick(data);
            return show("goal");
          }
          show("make");
          const button = host.querySelector("[data-make]");
          return work(button, () => make(button));
        });
      },
    });
  }

  // The plan of walking and running, below the goals; the answers stay for when you come back.
  async function firstSteps(plan) {
    picked = { ...picked, goal: `${READY}${plan}` };
    touched = true;
    state = { ...state, stage: "goal" };
    host.innerHTML = goalsHtml(data, picked);
    keep();
    await ready();
    const place = host.querySelector("[data-ready-plan]");
    place.tabIndex = -1;
    place.focus({ preventScroll: true });
    place.scrollIntoView({ block: "start" });
  }

  // The end: the plan is in the calendar, and one button takes it back.
  async function finished(revision, goOn) {
    const { SEASON_CHART } = await import("./plan_preview.js");
    const goal = raceOf(data, picked);
    host.innerHTML = `<div class="wizard" data-stage="done"><h2 tabindex="-1">${esc(goOn ? t("Your plan is changed") : t("Your plan is in your calendar"))}</h2>
      <p>${esc(goOn ? t("You go on with the same plan. The changes are in your calendar.") : t("It begins on {date}.", { date: longDate(data.start) }))}${goal.block ? ` ${esc(t("The block ends on {date}. Nothing follows by itself: near the end you get one proposal for what comes next.", { date: longDate(goal.date) }))}` : ""}</p>${SEASON_CHART}
      <p class="error" role="alert" data-error></p>
      <p class="actions"><a class="btn primary" href="#/schedule?view=week&date=${esc(data.start)}">${esc(t("Open the calendar"))}</a>
        <button class="btn" type="button" data-undo>${esc(t("Undo"))}</button></p></div>`;
    host.querySelector("h2").focus();
    // The season as it is now, read after the page: its own failure stays in its place.
    const place = host.querySelector("[data-season-chart]");
    place.removeAttribute("data-season-chart"); // the chart brings that itself
    place.hidden = false;
    mountSeasonChart(place, { calendar: true, plain: true });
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
      picked = { ...picked, goal: target.value, kind: null };
      picked.method = pickMethod(data, raceOf(data, picked), picked.own);
      host.querySelector("[data-kinds]").innerHTML = kindsHtml(data, picked);
      host.querySelector("[data-methods]").innerHTML = methodsHtml(data, picked);
      host.querySelector("[data-next]").hidden = false;
      host.querySelector("[data-ready-plan]").replaceChildren();
      if (picked.goal.startsWith(READY)) ready();
    }
    if (target.name === "plan-kind") {
      picked = { ...picked, kind: target.value };
      picked.method = pickMethod(data, raceOf(data, picked), picked.own);
      host.querySelector("[data-methods]").innerHTML = methodsHtml(data, picked);
    }
    if (target.name === "plan-method") picked = { ...picked, method: target.value, own: target.value };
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
  // The answers of the plan there is, for what comes after it; where you are is asked again.
  function takeOffer() {
    const { goal, kind, method } = data.offer;
    picked = { goal, kind, method };
    wizard = null;
    outcome = null;
    start = null;
    state = { ...state, run: "" };
    touched = true;
    return show("wizard");
  }

  host.addEventListener("click", (event) => {
    const take = event.target.closest("[data-take-offer]");
    if (take) return void work(take, takeOffer);
    if (event.target.closest('[data-stage="make"] [data-back]') && !busy) return void show("wizard");
    const add = event.target.closest('[data-stage="goal"] [data-race-new]');
    if (!add) return;
    import("./calendar_item.js").then(({ openItemSheet }) => openItemSheet({
      race: true,
      opener: add,
      quiet: true,
      done: async () => {
        newReads();
        const before = new Set(data.goals.map((g) => g.id));
        await load(() => {
          const added = data.goals.find((g) => !before.has(g.id) && !g.reason);
          if (added) picked = { goal: added.id, method: pickMethod(data, added) };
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
    if (!kept) return next && data.offer ? takeOffer() : undefined;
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
