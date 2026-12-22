// Settings → AI coach (#463): one page for the coach's settings, defaults out of sight.
// Full AI mode (#844, full_ai.js) on top, a sentence box ("Set up my coach"), then four closed rows with a one-line summary
// each: Your AI coach (profile, style, detail, language), Tasks, Limits and provider, Advanced
// (the cache and the coach prompts).
//
// The sentence goes to the AI coach as one model call (counted as a coach run) and comes back
// as a diff: old to new per line, with the change in cost for tasks. One tap applies it; each
// changed line then carries the mark "Filled in by your AI coach" and its own Undo, and every
// change is logged on the server. The provider, keys, monthly limit, contact window and safety
// are never part of it: they stay manual, with their own Save. Without an AI coach (none set
// up, the limit reached, a failed call) every field is a plain control and the box is greyed
// with its reason and a link to Limits and provider.
import { summarySpan } from "./accordion.js";
import { aiMark } from "./ai_mark.js";
import { ApiError, get, post } from "./api.js";
import { profileCard, HUMOUR, STRICTNESS } from "./coach_profile.js";
import { coachRunnerRedraw, coachRunnerSettings, limitsSummary, taskName, tasksSummary } from "./coach_runner_settings.js";
import { esc, number } from "./format.js";
import { fullAiCard } from "./full_ai.js";
import { N, t } from "./i18n.js";

const ROWS = [
  ["coach", N("Your AI coach")],
  ["tasks", N("Tasks")],
  ["limits", N("Limits and provider")],
  ["advanced", N("Advanced")],
];
const DETAIL = [["concise", N("Concise")], ["standard", N("Standard")], ["detailed", N("Detailed")]];
const LANGUAGE = [["auto", N("Follow the question")], ["en", "English"], ["nl", "Nederlands"]];
const FIELD_NAMES = { profile: N("Profile"), humour: N("Humour"), strictness: N("Strictness"), detail: N("Explanation detail"), language: N("Advice language") };
const CHOICES = { humour: HUMOUR, strictness: STRICTNESS, detail: DETAIL, language: LANGUAGE };
const WHY = {
  off: N("No AI coach is set up yet, so there is nothing to ask."),
  budget: N("Your AI coach reached its monthly limit, so it cannot read this now."),
};
const AI_WAIT_MS = 30000; // after this the plain controls are all there is; a late answer is dropped
const wait = (ms) => new Promise((resolve) => setTimeout(() => resolve(null), ms));
const label = (choices, value) => {
  const found = choices.find(([key]) => key === value);
  return found ? t(found[1]) : String(value ?? "");
};

function selectHtml(name, id, choices, value) {
  return `<select class="btn" name="${name}" id="${id}">${choices.map(([key, text]) => `<option value="${esc(key)}"${key === value ? " selected" : ""}>${esc(t(text))}</option>`).join("")}</select>`;
}

function rowHtml([id, title], open) {
  return `<details class="card collapsible coach-row" name="coach-settings" data-row="${id}" data-refresh-key="coach-settings-${id}"${open === id ? " open" : ""}>
    <summary><span>${esc(t(title))}</span> ${summarySpan("")}</summary>
    <div class="coach-row-body" data-body="${id}"><p class="sub" role="status" aria-busy="true">${esc(t("Loading…"))}</p></div>
  </details>`;
}

function setupHtml(aiState) {
  const off = aiState !== "ok";
  const why = WHY[aiState] || WHY.off;
  return `<section class="card coach-setup" aria-labelledby="setup-title" data-setup>
    <h2 id="setup-title">${esc(t("Set up my coach"))}</h2>
    <form data-setup-form novalidate>
      <label for="setup-text">${esc(t("Say how you want your AI coach, for example: short and friendly advice in English, and no month report."))}</label>
      <textarea class="btn wide" id="setup-text" name="text" rows="2" maxlength="1000"${off ? ` disabled aria-describedby="setup-why"` : ""}></textarea>
      <p class="actions"><button class="btn primary" type="submit"${off ? " disabled" : ""}>${esc(t("Suggest changes"))}</button></p>
      ${off ? `<p class="sub" id="setup-why">${esc(t(why))} <a href="#/coach/settings?open=limits" data-open-row="limits">${esc(t("Open Limits and provider"))}</a></p>` : ""}
      <p class="sub" role="status" aria-live="polite" data-setup-status></p>
    </form>
    <div data-setup-diff></div>
  </section>`;
}

/**
 * Draw the page into `el`. `open` names the row to open (`coach`, `tasks`, `limits`,
 * `advanced`); a redirect from an old address sets it.
 */
export async function coachSettingsPage(el, stale, { open = "" } = {}) {
  const [runner, missing, profiles, coach] = await Promise.all([
    get("coach-runner"),
    get("coach/tasks").then(({ data }) => Object.fromEntries((data.tasks || []).filter((x) => (x.missing || []).length).map((x) => [x.id, x.missing]))).catch(() => ({})),
    get("coach/profiles", { lang: document.documentElement.lang === "en" ? "en" : "nl" }),
    get("coach"),
  ]);
  if (stale() || !el.isConnected) return;
  const state = {
    runner: { ...runner.data, missing },
    policy: { ...coach.data.catalogue.policy_defaults, ...(coach.data.policy.active?.payload || {}) },
    profiles: profiles.data.profiles,
  };
  const first = ROWS.some(([id]) => id === open) ? open : "";
  el.innerHTML = `<section class="card full-ai" aria-labelledby="full-ai-title" data-full-ai></section>${setupHtml(state.runner.ai_state)}<div class="coach-rows">${ROWS.map((row) => rowHtml(row, first)).join("")}</div>`;
  const body = (id) => el.querySelector(`[data-body="${id}"]`);
  const summary = (id, text) => {
    const span = el.querySelector(`details[data-row="${id}"] > summary [data-summary]`);
    if (span) span.textContent = text;
  };
  const profileName = () => state.profiles.find((p) => p.slug === state.policy.profile)?.name || t("No profile");
  const updateSummaries = () => {
    summary("coach", [profileName(), label(DETAIL, state.policy.detail), label(LANGUAGE, state.policy.language)].join(" · "));
    summary("tasks", tasksSummary(state.runner));
    summary("limits", limitsSummary(state.runner));
    summary("advanced", t("Coach prompts, cache and cost"));
  };
  updateSummaries();

  const fullAi = el.querySelector("[data-full-ai]");
  const redrawFullAi = fullAiCard(fullAi, state.runner);

  // The parts of the runner share one answer; a part that saved tells the others.
  const advanced = body("advanced");
  advanced.innerHTML = `<div data-body="advanced-runner"></div><section aria-labelledby="coach-prompts-title"><h3 id="coach-prompts-title" class="settings-subhead">${esc(t("Coach prompts"))}</h3>
      <p class="sub">${esc(t("What your AI coach does and how it works. Change a text here and your AI coach uses it from the next run."))}</p><div data-prompts></div></section>`;
  const runnerParts = { tasks: body("tasks"), limits: body("limits"), advanced: advanced.querySelector('[data-body="advanced-runner"]') };
  el.addEventListener("runner-data", (event) => {
    state.runner = event.detail.data;
    updateSummaries();
    if (event.detail.part !== "full-ai" && !fullAi.contains(document.activeElement)) redrawFullAi(state.runner);
    for (const [part, host] of Object.entries(runnerParts)) {
      // A part you are working in is not drawn again under you.
      if (part !== event.detail.part && !host.contains(document.activeElement)) coachRunnerRedraw(host, stale, part, state.runner);
    }
  });
  const failed = (host, error) => {
    console.error("Coach settings part failed to load", error);
    if (!stale() && host.isConnected) {
      const text = error instanceof ApiError && error.message ? error.message : t("This part could not load right now.");
      host.innerHTML = `<div class="notice error" role="alert"><p>${esc(text)}</p></div>`;
    }
  };
  for (const [part, host] of Object.entries(runnerParts)) {
    coachRunnerSettings(host, stale, part, { data: state.runner, missing }).catch((error) => failed(host, error));
  }
  import("./coach_knowledge.js")
    .then((module) => module.fillPrompts(advanced.querySelector("[data-prompts]"), { stale }))
    .catch((error) => failed(advanced.querySelector("[data-prompts]"), error));

  const marked = new Set(); // lines the AI coach changed, marked in Your AI coach
  const drawCoach = () => yourCoach(body("coach"), stale, state, marked, () => {
    updateSummaries();
  });
  drawCoach();

  // The way to Limits and provider from the greyed box (the same page: open the row).
  el.addEventListener("click", (event) => {
    const link = event.target.closest("[data-open-row]");
    if (!link) return;
    event.preventDefault();
    const row = el.querySelector(`details[data-row="${link.dataset.openRow}"]`);
    row.open = true;
    row.scrollIntoView({ block: "start" });
    row.querySelector("summary").focus();
  });
  setupBox(el, stale, state, { marked, drawCoach, updateSummaries });
}

// Your AI coach: profile (with humour and strictness), detail and language. A choice saves at once.
function yourCoach(host, stale, state, marked, changed) {
  const p = state.policy;
  const mark = (key) => (marked.has(key) ? ` ${aiMark()}` : "");
  host.innerHTML = `<div data-coach-fields>
    <section data-coach-profile></section>
    <div class="settings-grid">
      <div class="settings-field"><label for="coach-detail">${esc(t(FIELD_NAMES.detail))}${mark("detail")}</label>${selectHtml("detail", "coach-detail", DETAIL, p.detail)}</div>
      <div class="settings-field"><label for="coach-language">${esc(t(FIELD_NAMES.language))}${mark("language")}</label>${selectHtml("language", "coach-language", LANGUAGE, p.language)}</div>
    </div>
    <p class="sub" data-status role="status" aria-live="polite"></p></div>`;
  const fields = host.querySelector("[data-coach-fields]");
  const status = fields.querySelector("[data-status]");
  profileCard(fields.querySelector("[data-coach-profile]"), stale, (_version, payload) => {
    Object.assign(state.policy, payload);
    changed();
  }).then(() => {
    if (marked.has("profile")) fields.querySelector("[data-profile-current] strong")?.insertAdjacentHTML("afterend", ` ${aiMark()}`);
  }).catch(() => {});
  fields.addEventListener("change", async (event) => {
    const name = event.target.name;
    if (name !== "detail" && name !== "language") return;
    status.textContent = t("Saving…");
    try {
      await post("coach/policy", { [name]: event.target.value });
      state.policy[name] = event.target.value;
      marked.delete(name);
      event.target.closest(".settings-field").querySelector(".ai-mark")?.remove();
      status.textContent = t("Saved.");
      changed();
    } catch {
      status.textContent = t("Couldn't save. Check your connection and try again.");
    }
  });
}

// The sentence box and its diff.
function setupBox(el, stale, state, { marked, drawCoach, updateSummaries }) {
  const form = el.querySelector("[data-setup-form]");
  const status = form.querySelector("[data-setup-status]");
  const diff = el.querySelector("[data-setup-diff]");
  let asked = 0;
  const say = (text, error = false) => {
    status.classList.toggle("error-text", error);
    status.textContent = text;
  };
  const lineName = (key) => (key.startsWith("task:") ? taskName(key.slice(5)) : t(FIELD_NAMES[key]));
  const valueName = (key, value) => {
    if (key === "profile") return state.profiles.find((p) => p.slug === value)?.name || t("No profile");
    if (key.startsWith("task:")) return value ? t("On") : t("Off");
    return label(CHOICES[key] || [], value);
  };
  const costLine = (proposal) => {
    if (!proposal.changes.some((c) => c.key.startsWith("task:"))) return "";
    const amount = Math.abs(proposal.cost_change_usd);
    if (!proposal.cost_known && !amount) return t("What this costs is not known yet: a task you switch on has not run.");
    const text = proposal.cost_change_usd < 0
      ? t("About ${amount} less per month, from the last 30 days.", { amount: number(amount, 2) })
      : amount ? t("About ${amount} more per month, from the last 30 days.", { amount: number(amount, 2) }) : t("No change in cost.");
    return proposal.cost_known ? text : `${text} ${t("A task you switch on has not run yet, so its cost is not counted.")}`;
  };
  const proposalHtml = (proposal) => `<h3 id="setup-diff-title" tabindex="-1">${esc(t("Suggested changes"))}</h3>
    <ul class="setup-lines">${proposal.changes.map((c) => `<li><strong>${esc(lineName(c.key))}</strong>: ${esc(valueName(c.key, c.from))} → ${esc(valueName(c.key, c.to))}</li>`).join("")}</ul>
    ${costLine(proposal) ? `<p class="sub">${esc(costLine(proposal))}</p>` : ""}
    <p class="actions"><button class="btn primary" type="button" data-setup-apply>${esc(t("Apply"))}</button>
      <button class="btn" type="button" data-setup-cancel>${esc(t("Not now"))}</button></p>`;
  // After applying: each line with its mark and its own Undo.
  const appliedHtml = (lines) => `<h3 id="setup-diff-title" tabindex="-1">${esc(t("Changed by your AI coach"))}</h3>
    <ul class="setup-lines">${lines.map((l) => `<li data-line="${esc(l.key)}"><span data-line-text><strong>${esc(lineName(l.key))}</strong>: ${esc(valueName(l.key, l.from))} → ${esc(valueName(l.key, l.to))} ${aiMark()}</span>
      <button class="btn" type="button" data-setup-undo="${esc(l.key)}" data-from="${esc(JSON.stringify(l.from))}" aria-label="${esc(t("Undo: {line}", { line: lineName(l.key) }))}">${esc(t("Undo"))}</button></li>`).join("")}</ul>
    <p class="sub" role="status" aria-live="polite" data-diff-status></p>`;

  const refreshOthers = async () => {
    // The rows read from the server again: policy for Your AI coach, the runner for Tasks.
    const [{ data: coach }, { data: profiles }, { data: runner }] = await Promise.all([get("coach"), get("coach/profiles", { lang: document.documentElement.lang === "en" ? "en" : "nl" }), get("coach-runner")]);
    state.policy = { ...coach.catalogue.policy_defaults, ...(coach.policy.active?.payload || {}) };
    state.profiles = profiles.profiles;
    state.runner = { ...runner, missing: state.runner.missing };
    drawCoach();
    updateSummaries();
    const tasks = el.querySelector('[data-body="tasks"]');
    if (!tasks.contains(document.activeElement)) coachRunnerRedraw(tasks, stale, "tasks", state.runner);
  };

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const field = form.querySelector("[name=text]");
    const text = field.value.trim();
    if (!text) {
      say(t("Write a few words first."), true);
      field.focus();
      return;
    }
    asked += 1;
    const mine = asked;
    diff.innerHTML = "";
    say(t("Your AI coach is reading it…"));
    let reply = null;
    try {
      reply = await Promise.race([post("coach/setup", { text }), wait(AI_WAIT_MS)]);
    } catch {
      reply = null;
    }
    if (mine !== asked || !form.isConnected) return; // asked again meanwhile
    const proposal = reply?.data;
    if (!proposal || proposal.state !== "ok") {
      say(proposal?.state === "budget"
        ? t("Your AI coach reached its monthly limit. Use the controls below.")
        : t("Your AI coach could not read that. Use the controls below."), true);
      return;
    }
    if (!proposal.changes.length) {
      say(t("Nothing to change from that. Use the controls below, or say it another way."));
      return;
    }
    say("");
    diff.innerHTML = proposalHtml(proposal);
    diff.querySelector("#setup-diff-title").focus();
    diff.querySelector("[data-setup-cancel]").addEventListener("click", () => {
      diff.innerHTML = "";
      field.focus();
    });
    diff.querySelector("[data-setup-apply]").addEventListener("click", async (click) => {
      click.currentTarget.disabled = true;
      try {
        const { data } = await post("coach/setup/apply", { lines: proposal.changes.map((c) => ({ key: c.key, to: c.to })) });
        for (const line of data.applied) marked.add(line.key);
        diff.innerHTML = appliedHtml(data.applied);
        diff.querySelector("#setup-diff-title").focus();
        field.value = "";
        await refreshOthers();
      } catch (error) {
        click.currentTarget.disabled = false;
        say(t(error instanceof ApiError && error.message ? error.message : "Couldn't save. Check your connection and try again."), true);
      }
    });
  });

  diff.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-setup-undo]");
    if (!button) return;
    const key = button.dataset.setupUndo;
    const li = button.closest("li");
    const info = diff.querySelector("[data-diff-status]");
    button.disabled = true;
    try {
      // The server gave the old value back with the change; it is kept on the button.
      await post("coach/setup/apply", { lines: [{ key, to: JSON.parse(button.dataset.from) }], undo: true });
      marked.delete(key);
      li.querySelector("[data-line-text]").innerHTML = `${esc(lineName(key))}: ${esc(t("Undone."))}`;
      button.remove();
      info.textContent = t("Undone: {line}.", { line: lineName(key) });
      await refreshOthers();
    } catch {
      button.disabled = false;
      info.textContent = t("Couldn't undo. Check your connection and try again.");
    }
  });
}
