// Training → Workouts (#443, phase 1): the workout library. The workouts your plan and the item
// sheet pick from, per sport: name, what it is for and how long, with a quiet mark on your
// own. A workout opens as its steps and repeat blocks; behind it are "Use on a date" (the item
// sheet with this workout attached) and "Copy" (a shipped workout becomes one of your own, a
// private knowledge-base article, logged with Undo). The values (cadence, zones, minutes) are
// the workout method's, never typed here. "New workout" opens an empty editor, and "Ask the AI
// coach" sends a few preset wishes and your own words to the chat (the "workout" function),
// where the answer can be replied to; the sport profile of the method says which fields a
// step of a sport can have, and one that does not fit is greyed with its reason.
import { summarySpan } from "../accordion.js";
import { afterChat } from "../after_chat.js";
import { get, post } from "../api.js";
import { calIcon } from "../calendar_icons.js";
import { openItemSheet } from "../calendar_item.js";
import { draftKey } from "../session_state.js";
import { itemSportOf, templateFits } from "../calendar_sport.js";
import { distance, esc, hoursMinutes, clock, inputText, inputUnit, isNum, number } from "../format.js";
import { N, language, t } from "../i18n.js";
import { SPORTS, STEP_KIND, field, offReason, sportLabel } from "../workout_labels.js";
import { iconSvg } from "../ds_icons.js";
import { bindExerciseInfo } from "../exercise_info.js";
import { mountEditor } from "../workout_editor.js";

// What the library last said (a copy, an undo), shown once with its Undo after a redraw.
let flash = null;
let opened = null; // the workout to open after a redraw

const range = (low, high) => (low === high ? number(low) : `${number(low)}–${number(high)}`);

function length(seconds) {
  if (!isNum(seconds) || seconds <= 0) return "";
  return hoursMinutes(seconds);
}

function stepTime(seconds) {
  return seconds % 60 === 0 ? hoursMinutes(seconds) : clock(seconds);
}

function stepDistance(metres, sport) {
  return sport === "swim" ? `${inputText("swimLeg", metres)} ${inputUnit("swimLeg")}` : distance(metres);
}

function targetText(target) {
  const { type, low, high } = target;
  if (type === "pct_ftp") return t("{range}% of FTP", { range: range(low, high) });
  if (type === "pct_lthr") return t("{range}% of threshold heart rate", { range: range(low, high) });
  if (type === "pct_pace") return t("{range}% of threshold pace", { range: range(low, high) });
  if (type === "hr_zone") return t("heart rate zone {range}", { range: range(low, high) });
  if (type === "pace_zone") return t("pace zone {range}", { range: range(low, high) });
  return t("No target");
}

// One part of a step; a part whose field the sport's profile does not have is greyed, and
// its reason is read out as well.
function part(text, name, step, sport, cls = "") {
  if (!text) return "";
  const off = (step.off || []).includes(name);
  const reason = off ? offReason(name, sport) : "";
  return `<span class="wk-part${cls ? ` ${cls}` : ""}${off ? " is-off" : ""}"${off ? ` title="${esc(reason)}"` : ""}>${esc(text)}${off ? `<span class="visually-hidden"> (${esc(reason)})</span>` : ""}</span>`;
}

function stepHtml(step, sport) {
  const amount = step.until_lap
    ? part(t("Until lap"), "lap", step, sport)
    : isNum(step.distance_m)
      ? part(stepDistance(step.distance_m, sport), "distance", step, sport)
      : part(stepTime(step.duration_s || 0), "time", step, sport);
  const targetField = (step.fields || []).find((f) => ["pace", "heart_rate", "power"].includes(f));
  const target = step.target?.type && step.target.type !== "none" ? targetText(step.target) : "";
  const cadence = step.cadence ? t("{range} rpm", { range: range(step.cadence[0], step.cadence[1]) }) : "";
  const kind = part(t(STEP_KIND[step.kind] || N("Work")), "rest", { ...step, off: step.kind === "rest" ? step.off : [] }, sport, "wk-kind");
  return `<li class="wk-step" data-step="${esc(step.kind)}">${kind}${amount}${targetField ? part(target, targetField, step, sport) : ""}${part(cadence, "cadence", step, sport)}${step.cue ? `<span class="wk-cue">${esc(step.cue)}</span>` : ""}</li>`;
}

function stepsHtml(steps, sport) {
  return steps
    .map((step) => (step.kind === "repeat"
      ? `<li class="wk-repeat"><span class="wk-times">${iconSvg("repeat", { size: 14 })}${esc(t("{n} times", { n: step.times }))}</span><ol class="wk-steps">${stepsHtml(step.steps, sport)}</ol></li>`
      : stepHtml(step, sport)))
    .join("");
}

// An exercise opens in place to its explanation and pictures from the exercise library, as
// in a plan workout (exercise_info.js, #300); the warm-up and cool-down stay plain lines.
function exerciseHtml(item, group) {
  const amount = item.reps ? t("{sets} × {reps} reps", { sets: item.sets, reps: item.reps }) : item.seconds ? t("{sets} × {time}", { sets: item.sets, time: stepTime(item.seconds) }) : "";
  const rest = item.rest_s ? t("rest {time}", { time: stepTime(item.rest_s) }) : "";
  const dose = [amount, rest].filter(Boolean).join(" · ");
  const plain = item.kind === "warmup" || item.kind === "cooldown" || item.kind === "rest";
  const label = item.label || (plain ? t(STEP_KIND[item.kind]) : "");
  if (plain) {
    return `<li class="exercise-card is-plain"><p class="exercise-title"><span class="exercise-name">${esc(label)}</span></p>${dose ? `<p class="exercise-dose">${esc(dose)}</p>` : ""}</li>`;
  }
  const data = `data-exercise-code="${esc(item.code || "")}" data-exercise-label="${esc(label)}"`;
  return `<li class="exercise-card"><details class="collapsible exercise-info" name="${esc(group)}" ${data}><summary><span class="exercise-title"><span class="exercise-name">${esc(label)}</span> <span class="exercise-marks" data-exercise-marks></span></span>${dose ? `<span class="exercise-dose">${esc(dose)}</span>` : ""}</summary><div class="exercise-explain" data-exercise-body></div></details></li>`;
}

function profileHtml(found) {
  if (!found.profile) return "";
  const names = found.profile.map(field).join(", ");
  return `<details class="wk-profile"><summary>${esc(t("What a step can have in {sport}", { sport: sportLabel(found.sport).toLowerCase() }))}</summary><p class="sub">${esc(names)}</p></details>`;
}

const WISHES = [["shorter", N("Shorter")], ["easier", N("Easier")], ["other_sport", N("Another sport")]];
const NEW_SPORT = "run";

// Free text plus a few presets for the AI coach. `id` is the workout to start from, "" for none.
function askHtml(id, label) {
  const wishes = id
    ? `<fieldset class="wk-wishes"><legend>${esc(t("What should change?"))}</legend>${WISHES.map(([value, name]) => `<label class="item-pick"><input type="radio" name="wish" value="${value}"><span>${esc(t(name))}</span></label>`).join("")}</fieldset>`
    : "";
  const uid = `wk-ask-${id || "new"}`;
  return `<details class="wk-ask" name="wk-ask" data-ask="${esc(id)}"><summary>${esc(label)}</summary><form class="wk-ask-form">
    ${wishes}<div class="field"><label for="${esc(uid)}">${esc(id ? t("Anything to add?") : t("Describe the workout you want."))}</label><textarea id="${esc(uid)}" name="request" rows="3" maxlength="1000"></textarea></div>
    <p class="sub" role="status" data-ask-said hidden></p>
    <p class="wk-actions"><button class="btn primary" type="submit">${esc(t("Ask"))}</button></p></form></details>`;
}

// What you typed in an ask form is kept for when you come back, until it is sent.
const askKey = (id) => draftKey(`vs-workout-ask:${id}`);

function keepAsk(form) {
  const words = form.elements.request.value;
  const wish = form.querySelector("[name=wish]:checked")?.value || "";
  try {
    const key = askKey(form.closest("[data-ask]").dataset.ask);
    if (words || wish) sessionStorage.setItem(key, JSON.stringify({ words, wish }));
    else sessionStorage.removeItem(key);
  } catch {
    // storage full or blocked: the form still works
  }
}

function restoreAsks(host) {
  for (const box of host.querySelectorAll("[data-ask]")) {
    let kept = null;
    try {
      kept = JSON.parse(sessionStorage.getItem(askKey(box.dataset.ask)) || "null");
    } catch {
      kept = null;
    }
    if (!kept) continue;
    box.querySelector("[name=request]").value = kept.words || "";
    const wish = [...box.querySelectorAll("[name=wish]")].find((input) => input.value === kept.wish);
    if (wish) wish.checked = true;
    box.open = true;
  }
}

async function sendAsk(form) {
  const box = form.closest("[data-ask]");
  const words = form.elements.request.value.trim();
  const wish = form.querySelector("[name=wish]:checked")?.value || "";
  const said = form.querySelector("[data-ask-said]");
  const say = (text) => {
    said.textContent = text;
    said.hidden = !text;
  };
  if (!words && !wish) {
    say(box.dataset.ask ? t("Choose a wish or say it in your own words.") : t("Describe the workout you want."));
    return;
  }
  say("");
  const answers = {};
  if (box.dataset.ask) answers.workout_id = box.dataset.ask;
  if (wish) answers.change = wish;
  if (words) answers.request = words;
  const { askChat } = await import("../chat.js");
  const text = words || t("Adjust this workout: {wish}.", { wish: t(WISHES.find(([value]) => value === wish)[1]).toLowerCase() });
  if (!(await askChat(form.querySelector("[type=submit]"), { text, form: { function: "workout", answers } }))) return;
  form.reset();
  keepAsk(form);
}

function detailHtml(found, { owner, coach }) {
  const sport = found.sport;
  const off = (found.off || []).map(field).join(", ");
  const structure = found.steps.length
    ? `<ol class="wk-steps" aria-label="${esc(t("Steps"))}">${stepsHtml(found.steps, sport)}</ol>`
    : "";
  const exercises = found.exercises.length
    ? `<ol class="workout-exercises" aria-label="${esc(t("Exercises"))}">${found.exercises.map((item) => exerciseHtml(item, `wk-exercises-${found.id}`)).join("")}</ol>`
    : "";
  return `${found.purpose ? `<p class="kb-body">${esc(found.purpose)}</p>` : ""}
    ${found.intro ? `<p class="sub">${esc(found.intro)}</p>` : ""}
    ${structure}${exercises}
    ${off ? `<p class="sub wk-off-note">${esc(t("Greyed, not used in {sport}: {fields}.", { fields: off, sport: sportLabel(sport).toLowerCase() }))}</p>` : ""}
    ${profileHtml(found)}
    ${owner ? `<p class="wk-actions"><button class="btn primary" type="button" data-use="${esc(found.id)}">${esc(t("Use on a date"))}</button> <button class="btn" type="button" data-copy="${esc(found.id)}">${esc(t("Copy"))}</button>${found.own ? ` <button class="btn" type="button" data-edit="${esc(found.id)}">${esc(t("Edit"))}</button>` : ""}</p>` : ""}
    ${coach ? askHtml(found.id, t("Ask the AI coach")) : ""}
    ${found.own && found.slug ? `<p class="sub"><a href="#/kb/article/${encodeURIComponent(found.slug)}">${esc(t("Read the article"))}</a></p>` : ""}`;
}

function rowHtml(item, open) {
  const own = item.own ? calIcon("own", t("Your own workout"), { cls: "wk-own" }) : "";
  const summary = [length(item.seconds), item.purpose].filter(Boolean).join(" · ");
  return `<details class="collapsible kb-row wk-row" name="workouts" data-workout="${esc(item.id)}"${open ? " open" : ""}>
    <summary><span class="kb-row-title">${esc(item.name)}</span>${own}${summary ? ` ${summarySpan(summary)}` : ""}</summary>
    <div class="kb-row-body" data-body></div>
  </details>`;
}

function groupHtml(sport, items, open) {
  const [, icon] = SPORTS[sport] || [null, "activity"];
  return `<section class="card wk-group" aria-labelledby="wk-${esc(sport)}"><h2 id="wk-${esc(sport)}">${iconSvg(icon, { size: 18 })} ${esc(sportLabel(sport))}</h2>${items.map((item) => rowHtml(item, item.id === open)).join("")}</section>`;
}

function flashHtml() {
  if (!flash) return `<div class="notice" role="status" tabindex="-1" data-flash hidden></div>`;
  const { text, change } = flash;
  flash = null;
  return `<div class="notice" role="status" tabindex="-1" data-flash>${esc(text)}${change ? ` <button class="btn small" type="button" data-undo="${esc(change)}">${esc(t("Undo"))}</button>` : ""}</div>`;
}

const read = async () => (await get("workouts", { lang: language() })).data;

export async function render(view, ctx) {
  document.title = `${t("Workouts")} · ${t("Training")} · VibeSynergy`;
  const data = await read();
  if (!ctx.stale()) draw(view, ctx, data);
}

function draw(view, ctx, data) {
  const { stale, query } = ctx;
  const owner = !ctx.meta?.data?.share;
  const coach = owner && Boolean(ctx.meta?.data?.coach_chat);
  const wanted = query?.get?.("sport") || "";
  const all = data.workouts.filter((item) => !wanted || templateFits(item.sport, wanted));
  const order = [...Object.keys(SPORTS), ...new Set(all.map((w) => w.sport).filter((s) => !SPORTS[s]))];
  const groups = order
    .map((sport) => [sport, all.filter((w) => w.sport === sport)])
    .filter(([, items]) => items.length)
    .map(([sport, items]) => groupHtml(sport, items, opened))
    .join("");
  view.innerHTML = `<div class="wk-page"><div class="page-head"><div><h1>${esc(t("Workouts"))}</h1>
      <p class="sub">${esc(t("The sessions your plan and calendar pick from. Open one to see its steps."))}</p>
      ${wanted ? `<p class="sub"><a href="#/workouts">${esc(t("Show all sports"))}</a></p>` : ""}</div></div>
    ${flashHtml()}
    ${owner ? `<p class="wk-actions"><button class="btn primary" type="button" data-new>${esc(t("New workout"))}</button></p>
    ${coach ? askHtml("", t("Ask the AI coach for a workout")) : ""}
    <section class="card" data-new-box hidden></section>` : ""}
    ${groups || `<p class="empty">${esc(t("Nothing here yet."))}</p>`}
    <p class="sub">${esc(t("The method behind them and the exercises are in the Knowledge base."))} <a href="#/kb/workouts">${esc(t("Open the Workouts articles"))}</a></p></div>`;
  const root = view.querySelector(".wk-page");
  bindExerciseInfo(document); // an opened workout's exercises get their explanation and pictures
  const flashBox = root.querySelector("[data-flash]");
  if (!flashBox.hidden) flashBox.focus();
  const again = () => render(view, ctx);
  // The workouts whose parts the editor can add: those made of steps.
  const sources = (self) => data.workouts.filter((w) => w.id !== self && !["strength", "mobility", "core"].includes(w.sport));
  const saved = async (done) => {
    flash = done.change_id
      ? { text: t("Saved “{name}”.", { name: done.workout.name }), change: done.change_id }
      : { text: t("Nothing changed.") };
    opened = done.workout.id;
    await again();
    opened = null;
  };
  const env = { owner, coach, profiles: data.profiles, sources, saved, again };
  const newBox = root.querySelector("[data-new-box]");
  const openNew = () => {
    newBox.hidden = false;
    const sport = SPORTS[wanted] ? wanted : NEW_SPORT;
    mountEditor(newBox, { id: "", version: 0, name: "", purpose: "", sport, steps: [], exercises: [] }, {
      profiles: data.profiles,
      stepsHtml,
      sources: sources(""),
      onCancel: () => {
        newBox.hidden = true;
        newBox.innerHTML = "";
        root.querySelector("[data-new]").focus();
      },
      onSaved: saved,
    });
    newBox.querySelector("input[name=name]")?.focus();
  };
  // Back with something typed in a new workout: it is still there.
  let typed = null;
  try {
    typed = sessionStorage.getItem(draftKey("vs-workout-draft:"));
  } catch {
    typed = null; // storage blocked: nothing was kept
  }
  if (newBox && typed) openNew();
  root.addEventListener("submit", (event) => {
    if (!event.target.matches(".wk-ask-form")) return;
    event.preventDefault();
    sendAsk(event.target);
  });
  if (coach) {
    // The coach saves in the chat: draw the library again. This drawing's own watch ends with it.
    afterChat({
      gone: () => stale() || !root.isConnected,
      // The list does not tell the steps: the open workout is read along.
      read: async () => {
        const row = root.querySelector("details[data-workout][data-loaded][open]");
        const [fresh, one] = await Promise.all([read(), row && readOne(row).catch(() => null)]);
        return { fresh, row, one };
      },
      parts: () => [root],
      draw: ({ fresh, row, one }) => {
        // Not over an open editor: what is typed there stays on screen.
        if (root.querySelector("form.wk-edit")) return;
        const held = root.contains(document.activeElement) ? document.activeElement.id : "";
        const refocus = () => held && document.activeElement === document.body && document.getElementById(held)?.focus({ preventScroll: true });
        if (JSON.stringify(fresh) === JSON.stringify(data)) {
          for (const other of root.querySelectorAll("[data-loaded]")) if (other !== row) delete other.dataset.loaded;
          if (one) showDetail(row, one, env);
          refocus();
          return;
        }
        opened = root.querySelector("details[data-workout][open]")?.dataset.workout || null;
        draw(view, ctx, fresh);
        opened = null;
        refocus();
      },
    });
  }
  root.addEventListener("input", (event) => {
    const form = event.target.closest(".wk-ask-form");
    if (form) keepAsk(form);
  });
  restoreAsks(root);
  const profileOf = new Map(all.map((w) => [w.id, w]));
  root.addEventListener("toggle", (event) => {
    const row = event.target.closest?.("details[data-workout]");
    if (row && row.open && !row.dataset.loaded) loadDetail(row, env);
  }, true);
  for (const row of root.querySelectorAll("details[open][data-workout]")) loadDetail(row, env);
  root.querySelector("[data-undo]")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      await post(`changes/kb_change/${button.dataset.undo}/revert`);
      flash = { text: t("Undone.") };
      opened = null;
    } catch {
      flash = { text: t("Couldn't undo. It changed again since.") };
    }
    await again();
  });
  root.addEventListener("click", async (event) => {
    const use = event.target.closest("[data-use]");
    const copy = event.target.closest("[data-copy]");
    const edit = event.target.closest("[data-edit]");
    if (event.target.closest("[data-new]")) {
      openNew();
    } else if (edit) {
      const row = edit.closest("details[data-workout]");
      await loadDetail(row, env, { editing: true });
    } else if (use) {
      const item = profileOf.get(use.dataset.use);
      await openItemSheet({ kind: "workout", useWorkout: { id: use.dataset.use, sport: itemSportOf(item?.sport) }, opener: use });
    } else if (copy) {
      copy.disabled = true;
      try {
        const { data: done } = await post("workouts/copy", { id: copy.dataset.copy, lang: language() });
        flash = { text: t("Copied as “{name}”. It is yours now.", { name: done.workout.name }), change: done.change_id };
        opened = done.workout.id;
      } catch {
        copy.disabled = false;
        flash = { text: t("Couldn't copy. Check your connection and try again.") };
      }
      await again();
      opened = null;
    }
  });
}

const readOne = async (row) => (await get("workouts/one", { id: row.dataset.workout, lang: language() })).data;
const shown = new WeakMap(); // the place of an open workout -> what is drawn in it

function showDetail(row, data, env) {
  const body = row.querySelector("[data-body]");
  const html = detailHtml(data, env);
  if (shown.get(body) === html) return; // the same: what you opened in it stays
  shown.set(body, html);
  body.innerHTML = html;
  restoreAsks(body);
}

async function loadDetail(row, env, { editing = false } = {}) {
  row.dataset.loaded = "1";
  const body = row.querySelector("[data-body]");
  shown.delete(body);
  body.textContent = t("Loading…");
  try {
    const data = await readOne(row);
    if (!editing) {
      showDetail(row, data, env);
      return;
    }
    mountEditor(body, data, {
      profiles: env.profiles,
      stepsHtml,
      sources: env.sources(data.id),
      onCancel: () => loadDetail(row, env),
      onSaved: env.saved,
    });
    body.querySelector("input[name=name]")?.focus();
  } catch {
    delete row.dataset.loaded;
    body.textContent = t("Couldn't load this workout. Try again.");
  }
}
