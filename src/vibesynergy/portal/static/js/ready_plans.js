// Plan → Build a plan: a shipped plan without the AI coach (#430). Choose a start or race
// date and your training days; a plan that does not fit is greyed with its reason. The
// preview shows the weeks; "Put in calendar" applies it as one plan revision with undo.
import { fillForm } from "./dirty_forms.js";
import { get, post } from "./api.js";
import { addDays, esc, hoursMinutes, isoToday, mondayOf, number, shortDay, userDate, weekdayName } from "./format.js";
import { language, N, t } from "./i18n.js";

const DAYS = [0, 1, 2, 3, 4, 5, 6];
const errorText = (error) => t("Not saved: {error}", { error: error?.message || "" });
const KINDS = { recovery: N("Recovery week"), taper: N("Taper"), race: N("Race week") };

function reasonText(reason) {
  if (!reason) return "";
  const vars = { need: reason.need, have: reason.have };
  if (reason.key === "no_race") return t("Choose a start date: this plan does not build toward a race.");
  if (reason.key === "apart") return t("Needs {need} training days with a rest day in between.", vars);
  return reason.key === "weeks"
    ? t("Needs {need} weeks; there are {have} until the race.", vars)
    : t("Needs {need} training days; you chose {have}.", vars);
}

function weekHtml(week, open) {
  const label = [t("Week {n}", { n: week.n }), userDate(week.monday), hoursMinutes(week.seconds), KINDS[week.kind] ? t(KINDS[week.kind]) : ""];
  const note = (n) => (n.kind === "limit" ? t("Limit in force: {name}", { name: n.name }) : `${shortDay(n.date)}: ${n.name}`);
  return `<details class="ready-week" name="ready-week"${open ? " open" : ""}><summary>${esc(label.filter(Boolean).join(" · "))}</summary>
    <ul class="plain">${week.sessions.map((s) => `<li>${esc(shortDay(s.date))}: ${esc(s.name)} <span class="sub">${esc(hoursMinutes(s.seconds))}</span></li>`).join("")}</ul>
    ${week.notes.length ? `<p class="sub">${esc(t("Also this week"))}: ${week.notes.map((n) => esc(note(n))).join("; ")}</p>` : ""}</details>`;
}

function planHtml(plan, picked) {
  const hours = t("{a} to {b} h a week", { a: number(plan.hours_min, 1), b: number(plan.hours_max, 1) });
  const facts = [t("{n} weeks", { n: plan.weeks }), t("{n} sessions a week", { n: plan.sessions_per_week }), hours].join(" · ");
  return `<li class="ready-plan"><label class="check"><input type="radio" name="ready-plan" value="${esc(plan.id)}"${plan.reason ? " disabled" : ""}${picked ? " checked" : ""} aria-describedby="ready-facts-${esc(plan.id)}">
      <span><b>${esc(plan.name)}</b></span></label>
    <p class="sub" id="ready-facts-${esc(plan.id)}">${esc(facts)}${plan.reason ? `<br>${esc(reasonText(plan.reason))}` : ""}</p>
    <details name="ready-about"><summary>${esc(t("About this plan"))}<span class="visually-hidden">: ${esc(plan.name)}</span></summary>
      <p>${esc(plan.summary)}</p><p class="sub">${esc(t("Sources"))}: ${plan.sources.map(esc).join("; ")}</p></details></li>`;
}

/** `only`: show just the plan with this id, already chosen (the one plan form, #1189). `days` and
 * `long`: the training days and the day of the long session the athlete chose there. */
export async function mountReadyPlans(host, { today = isoToday(), changed, only = null, days = null, long = 5 } = {}) {
  const nextMonday = addDays(mondayOf(today), 7);
  // With a race ahead the plan is built around it; without one, or when it cannot be read, from
  // next Monday.
  const ahead = await get("plan/ready", {}).then(({ data }) => data.race, () => null);
  if (host.firstChild) return;
  const dates = { start: nextMonday, race: ahead?.date || nextMonday };
  const trains = days?.length ? days : [1, 3, 5, 6];
  const longDay = trains.includes(long) ? long : trains.includes(5) ? 5 : trains.at(-1);
  const around = ahead && !only ? "race" : "start"; // one chosen as a goal has no race
  const chosenMode = (mode) => (mode === around ? " selected" : "");
  host.innerHTML = `<form data-dirty-key="ready-plans" class="ready-form" data-ready-form novalidate>
      <div class="ready-fields">
        <div class="field"><label for="ready-mode">${esc(t("Plan around"))}</label>
          <select class="btn" id="ready-mode" name="mode"><option value="start"${chosenMode("start")}>${esc(t("Start date"))}</option><option value="race"${chosenMode("race")}>${esc(ahead ? `${t("Race date")}: ${ahead.name}` : t("Race date"))}</option></select></div>
        <div class="field"><label for="ready-date">${esc(t("Date"))}</label><input class="btn" type="date" id="ready-date" name="date" min="${esc(today)}" value="${esc(dates[around])}"></div>
        <div class="field"><label for="ready-long">${esc(t("Long session day"))}</label>
          <select class="btn" id="ready-long" name="long_day">${DAYS.map((d) => `<option value="${d}"${d === longDay ? " selected" : ""}>${esc(weekdayName(d, { long: true }))}</option>`).join("")}</select></div>
      </div>
      <fieldset class="settings-fieldset"><legend>${esc(t("Training days"))}</legend><div class="ready-days">${DAYS.map((d) => `<label class="check"><input type="checkbox" name="days" value="${d}"${trains.includes(d) ? " checked" : ""}> <span aria-hidden="true">${esc(weekdayName(d))}</span><span class="visually-hidden">${esc(weekdayName(d, { long: true }))}</span></label>`).join("")}</div></fieldset>
      <fieldset class="settings-fieldset"><legend>${esc(t("Which plan?"))}</legend><ul class="plain" data-ready-list></ul></fieldset>
      <p class="actions"><button class="btn primary" type="submit">${esc(t("Show preview"))}</button></p>
    </form>
    <p class="sub" role="status" data-ready-status></p>
    <div data-ready-preview></div>`;
  const form = host.querySelector("form");
  const list = host.querySelector("[data-ready-list]");
  const preview = host.querySelector("[data-ready-preview]");
  const say = (line) => { host.querySelector("[data-ready-status]").textContent = line; };
  const choice = () => {
    const data = new FormData(form);
    const mode = data.get("mode");
    return {
      plan: data.get("ready-plan"),
      start: mode === "start" ? data.get("date") || null : null,
      race: mode === "race" ? data.get("date") || null : null,
      days: data.getAll("days").map(Number),
      long_day: Number(data.get("long_day")),
      lang: language() === "nl" ? "nl" : "en",
    };
  };
  let asked = 0;
  const refresh = async () => {
    const now = ++asked;
    const picked = choice();
    preview.innerHTML = "";
    say("");
    try {
      const { data } = await get("plan/ready", { days: picked.days.join(",") || " ", long_day: picked.long_day, start: picked.start, race: picked.race, lang: picked.lang });
      if (now !== asked) return;
      const chosen = only || choice().plan; // may have been picked while this was on its way
      list.innerHTML = data.plans.filter((plan) => !only || plan.id === only).map((plan) => planHtml(plan, plan.id === chosen && !plan.reason)).join("");
    } catch (error) {
      if (now === asked) say(errorText(error));
    }
  };
  form.addEventListener("change", (event) => {
    if (event.target.name === "mode") form.elements.date.value = dates[event.target.value];
    if (event.target.name === "ready-plan") { preview.innerHTML = ""; say(""); } else refresh();
  });
  // Back after logging in again: the list for what was filled in, then the plan picked in it.
  form.addEventListener("vibesynergy-restored", async ({ detail }) => {
    await refresh();
    fillForm(form, detail.filter(([name]) => name === "ready-plan"));
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const picked = choice();
    if (!picked.plan) return say(t("Choose a plan."));
    if (!picked.days.includes(picked.long_day)) return say(t("Choose your long session day among your training days."));
    say(t("Working out what it changes…"));
    try {
      const { data } = await post("plan/ready/preview", picked);
      say("");
      preview.innerHTML = `<h3 tabindex="-1">${esc(t("Preview"))}</h3>
        ${data.replaces ? `<p class="notice">${esc(t("This replaces {n} planned sessions from {date} on. You can undo it.", { n: data.replaces, date: userDate(data.start) }))}</p>` : ""}
        ${data.lead ? `<p>${esc(t("Your race is further away than this plan is long. The first {n} weeks keep you at the plan's starting level; from {date} you build toward your race.", { n: data.lead, date: userDate(data.weeks[data.lead].monday) }))}</p>` : ""}
        ${data.weeks.map((week, i) => weekHtml(week, i === 0)).join("")}
        <p class="actions"><button class="btn primary" type="button" data-ready-apply>${esc(t("Put in calendar"))}</button></p>`;
      preview.querySelector("h3").focus();
      preview.querySelector("[data-ready-apply]").addEventListener("click", (click) => apply(click.currentTarget, picked));
    } catch (error) {
      say(errorText(error));
    }
  });
  async function apply(button, picked) {
    button.disabled = true;
    try {
      const { data } = await post("plan/ready/apply", picked);
      preview.innerHTML = `<p class="actions"><a class="btn primary" href="#/schedule?view=week&date=${esc(data.start)}">${esc(t("Open the calendar"))}</a>
        <button class="btn" type="button" data-ready-remove>${esc(t("Remove this plan"))}</button></p>`;
      say(t("The plan is in your calendar."));
      preview.querySelector("a").focus();
      preview.querySelector("[data-ready-remove]").addEventListener("click", async (event) => {
        event.currentTarget.disabled = true;
        try {
          await post(`plan/revisions/${data.revision}/revert`, {});
          preview.innerHTML = "";
          say(t("The plan is removed; what was there before is back."));
          form.querySelector("button[type=submit]").focus();
          changed?.();
        } catch (error) {
          say(errorText(error));
        }
      });
      changed?.();
    } catch (error) {
      button.disabled = false;
      say(errorText(error));
    }
  }
  return refresh();
}
