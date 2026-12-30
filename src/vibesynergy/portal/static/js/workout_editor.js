// Training → Workouts, editing an own workout (#443, phase 2). A form for its name, what it is
// for, its sport and its steps and repeat blocks, with a preview of the structure that updates
// when a field is left (never while typing, and a focused field is never drawn again). Typed
// fields have an explicit Save; what is typed is kept for when you come back. A field the
// sport's profile does not have is greyed with its reason and stays usable: the profile
// informs, it never blocks. Parts (steps and repeat blocks) of other workouts can be added.
// An empty `found.id` is a new workout: its first save makes it. A save is applied at once, logged in the knowledge base with an
// Undo (the page shows it); the values (cadence, zones) are the method's, typed here only by you.
import { draftKey } from "./session_state.js";
import { get, post } from "./api.js";
import { esc, fromInput, inputQuestion, inputText, inputUnit } from "./format.js";
import { language, N, t } from "./i18n.js";
import { STEP_KIND, field, offReason, sportLabel } from "./workout_labels.js";

const TARGETS = [
  ["", N("Nothing set"), null],
  ["none", N("No target"), null],
  ["pct_ftp", N("% of FTP"), "power"],
  ["pct_lthr", N("% of threshold heart rate"), "heart_rate"],
  ["hr_zone", N("Heart rate zone"), "heart_rate"],
  ["pct_pace", N("% of threshold pace"), "pace"],
  ["pace_zone", N("Pace zone"), "pace"],
];
const targetField = (type) => TARGETS.find(([id]) => id === type)?.[2] || null;
const AMOUNTS = [
  ["time", N("Time"), "time"],
  ["distance", N("Distance"), "distance"],
];

const DRAFT_KEY = "vs-workout-draft:";
let counter = 0;

const newStep = (kind = "work") => ({ id: ++counter, kind, lap: false, amount: "time", min: "5", sec: "0", dist: "", ttype: "", tlow: "", thigh: "", cl: "", ch: "", cue: "" });
const newRepeat = () => ({ id: ++counter, repeat: true, times: "3", steps: [newStep("work"), newStep("recovery")] });

const distKind = (sport) => (sport === "swim" ? "swimLeg" : "distance");

function stateOf(step, sport) {
  if (step.kind === "repeat") return { id: ++counter, repeat: true, times: String(step.times), steps: step.steps.map((s) => stateOf(s, sport)) };
  const seconds = step.duration_s || 0;
  const type = step.target?.type || "";
  return {
    id: ++counter,
    kind: step.kind,
    lap: Boolean(step.until_lap),
    amount: Number.isFinite(step.distance_m) ? "distance" : "time",
    min: String(Math.floor(seconds / 60)),
    sec: String(seconds % 60),
    dist: Number.isFinite(step.distance_m) ? inputText(distKind(sport), step.distance_m) : "",
    ttype: type,
    tlow: type && type !== "none" ? String(step.target.low) : "",
    thigh: type && type !== "none" ? String(step.target.high) : "",
    cl: step.cadence ? String(step.cadence[0]) : "",
    ch: step.cadence ? String(step.cadence[1]) : "",
    cue: step.cue || "",
  };
}

// The steps as the server takes them; throws a text when a field cannot be read.
function toApi(list, sport) {
  const whole = (value) => {
    const text = String(value ?? "").trim();
    if (text === "") return null;
    const n = Number(text);
    if (!Number.isInteger(n)) throw new Error(t("Use whole numbers in the amounts."));
    return n;
  };
  return list.map((s) => {
    if (s.repeat) return { kind: "repeat", times: whole(s.times) ?? 0, steps: toApi(s.steps, sport) };
    const step = { kind: s.kind };
    if (s.lap) step.until_lap = true;
    if (s.amount === "distance") {
      const metres = fromInput(distKind(sport), s.dist);
      if (!Number.isFinite(metres) || metres <= 0) throw new Error(inputQuestion(distKind(sport), s.dist) || t("Give each step its distance or its time."));
      step.distance_m = Math.round(metres);
    } else {
      const seconds = (whole(s.min) ?? 0) * 60 + (whole(s.sec) ?? 0);
      if (seconds <= 0) throw new Error(t("Give each step its distance or its time."));
      step.duration_s = seconds;
    }
    if (s.ttype === "none") step.target = { type: "none" };
    else if (s.ttype) {
      const low = whole(s.tlow);
      if (low === null) throw new Error(t("Give each target its numbers."));
      step.target = { type: s.ttype, low, high: whole(s.thigh) ?? low };
    }
    if (String(s.cl).trim() !== "") {
      const low = whole(s.cl);
      step.cadence = [low, whole(s.ch) ?? low];
    }
    if (s.cue.trim()) step.cue = s.cue.trim();
    return step;
  });
}

function usedFields(s) {
  if (s.repeat) return s.steps.flatMap(usedFields);
  const used = [s.amount === "distance" ? "distance" : "time"];
  if (s.lap) used.push("lap");
  const target = targetField(s.ttype);
  if (target) used.push(target);
  if (String(s.cl).trim() !== "") used.push("cadence");
  if (s.kind === "rest") used.push("rest");
  return used;
}

const option = (value, label, chosen) => `<option value="${esc(value)}"${value === chosen ? " selected" : ""}>${esc(label)}</option>`;

function numberInput(name, label, value, { max = 999, unit = "" } = {}) {
  return `<label class="wk-num">${esc(label)}${unit ? ` <span class="sub">(${esc(unit)})</span>` : ""}<input type="text" inputmode="numeric" pattern="[0-9]*" data-f="${name}" value="${esc(value)}" maxlength="${String(max).length + 1}" autocomplete="off"></label>`;
}

function stepRowHtml(s, sport, { position, first, last }) {
  const unit = inputUnit(distKind(sport));
  const amount = s.amount === "distance"
    ? `<label class="wk-num">${esc(t("Distance"))} <span class="sub">(${esc(unit)})</span><input type="text" inputmode="decimal" data-f="dist" value="${esc(s.dist)}" autocomplete="off"></label>`
    : `${numberInput("min", t("Minutes"), s.min, { max: 999 })}${numberInput("sec", t("Seconds"), s.sec, { max: 59 })}`;
  return `<li class="wk-edit-step" data-step="${s.id}"><fieldset>
    <legend>${esc(t("Step {n}", { n: position }))}</legend>
    <div class="wk-edit-row">
      <label>${esc(t("Type"))}<select data-f="kind">${Object.entries(STEP_KIND).map(([id, label]) => option(id, t(label), s.kind)).join("")}</select></label>
      <label>${esc(t("Ends on"))}<select data-f="amount">${AMOUNTS.map(([id, label, name]) => `<option value="${id}" data-field="${name}" data-label="${esc(t(label))}"${id === s.amount ? " selected" : ""}>${esc(t(label))}</option>`).join("")}</select></label>
      ${amount}
      <label class="wk-check" data-group="lap"><input type="checkbox" data-f="lap"${s.lap ? " checked" : ""}> ${esc(t("Until I press lap"))}</label>
    </div>
    <div class="wk-edit-row">
      <label>${esc(t("Target"))}<select data-f="ttype">${TARGETS.map(([id, label, name]) => `<option value="${id}" data-field="${name || ""}" data-label="${esc(t(label))}"${id === s.ttype ? " selected" : ""}>${esc(t(label))}</option>`).join("")}</select></label>
      ${s.ttype && s.ttype !== "none" ? `${numberInput("tlow", t("From"), s.tlow, { max: 999 })}${numberInput("thigh", t("To"), s.thigh, { max: 999 })}` : ""}
    </div>
    <div class="wk-edit-row" data-group="cadence">
      ${numberInput("cl", t("Cadence from"), s.cl, { max: 300, unit: t("rpm") })}${numberInput("ch", t("To"), s.ch, { max: 300 })}
    </div>
    <div class="wk-edit-row"><label class="wk-wide">${esc(t("Note for the athlete"))}<input type="text" data-f="cue" maxlength="120" value="${esc(s.cue)}" autocomplete="off"></label></div>
    <p class="sub wk-reason" data-reason hidden></p>
    <div class="wk-edit-tools" role="group" aria-label="${esc(t("Move or remove step {n}", { n: position }))}">
      <button class="btn small" type="button" data-move="-1" aria-label="${esc(t("Move step {n} up", { n: position }))}"${first ? " disabled" : ""}>↑</button>
      <button class="btn small" type="button" data-move="1" aria-label="${esc(t("Move step {n} down", { n: position }))}"${last ? " disabled" : ""}>↓</button>
      <button class="btn small danger" type="button" data-remove aria-label="${esc(t("Remove step {n}", { n: position }))}">✕</button>
    </div></fieldset></li>`;
}

// The steps and blocks are numbered in the order of the page, so every label is unique.
function listHtml(list, sport, count = { steps: 0, blocks: 0 }) {
  return list
    .map((s, i) => {
      if (s.repeat) {
        count.blocks += 1;
        const n = count.blocks;
        return `<li class="wk-edit-repeat" data-step="${s.id}"><fieldset>
          <legend>${esc(t("Repeat block {n}", { n }))}</legend>
          <div class="wk-edit-row">${numberInput("times", t("Times"), s.times, { max: 99 })}</div>
          <ol class="wk-steps wk-edit-steps">${listHtml(s.steps, sport, count)}</ol>
          <div class="wk-edit-tools" role="group" aria-label="${esc(t("Repeat block {n}", { n }))}">
            <button class="btn small" type="button" data-add-in>${esc(t("Add a step to the block"))}</button>
            <button class="btn small" type="button" data-move="-1" aria-label="${esc(t("Move repeat block {n} up", { n }))}"${i === 0 ? " disabled" : ""}>↑</button>
            <button class="btn small" type="button" data-move="1" aria-label="${esc(t("Move repeat block {n} down", { n }))}"${i === list.length - 1 ? " disabled" : ""}>↓</button>
            <button class="btn small danger" type="button" data-remove aria-label="${esc(t("Remove repeat block {n}", { n }))}">✕</button>
          </div></fieldset></li>`;
      }
      count.steps += 1;
      return stepRowHtml(s, sport, { position: count.steps, first: i === 0, last: i === list.length - 1 });
    })
    .join("");
}

function readList(ol) {
  return [...ol.children].map((li) => {
    const id = Number(li.dataset.step);
    if (li.classList.contains("wk-edit-repeat")) {
      return { id, repeat: true, times: li.querySelector(':scope > fieldset > .wk-edit-row [data-f="times"]').value, steps: readList(li.querySelector(":scope > fieldset > ol")) };
    }
    const get = (name) => li.querySelector(`[data-f="${name}"]`);
    return {
      id,
      kind: get("kind").value,
      lap: get("lap").checked,
      amount: get("amount").value,
      min: get("min")?.value ?? "",
      sec: get("sec")?.value ?? "",
      dist: get("dist")?.value ?? "",
      ttype: get("ttype").value,
      tlow: get("tlow")?.value ?? "",
      thigh: get("thigh")?.value ?? "",
      cl: get("cl").value,
      ch: get("ch").value,
      cue: get("cue").value,
    };
  });
}

const find = (list, id) => {
  for (const [i, s] of list.entries()) {
    if (s.id === id) return [list, i];
    if (s.repeat) {
      const hit = find(s.steps, id);
      if (hit) return hit;
    }
  }
  return null;
};

/**
 * Open the editor in `body` for the own workout `found` (from /api/workouts/one). `profiles` maps
 * a sport to its fields; `stepsHtml(tree, sport)` draws the preview; `onSaved(done)` and
 * `onCancel()` hand the page back. `sources` are the workouts whose parts can be added. Returns nothing; the form is its own state.
 */
export function mountEditor(body, found, { profiles, stepsHtml, sources = [], onSaved, onCancel }) {
  const key = draftKey(`${DRAFT_KEY}${found.id}`);
  let draft = null;
  try {
    draft = JSON.parse(sessionStorage.getItem(key) || "null");
  } catch {
    draft = null;
  }
  if (draft && draft.version !== found.version) draft = null;
  const hasSteps = found.steps.length > 0 || found.exercises.length === 0;
  const fresh = (steps) => steps.map((s) => ({ ...s, id: ++counter, ...(s.steps ? { steps: fresh(s.steps) } : {}) }));
  let list = draft ? fresh(draft.list) : found.steps.map((s) => stateOf(s, found.sport));
  const sports = [...new Set([...Object.keys(profiles), found.sport])];
  const uid = `wke-${++counter}`;
  body.innerHTML = `<form data-dirty-key="workout-editor" class="wk-edit" novalidate aria-label="${esc(t("Edit workout"))}">
    <div class="field"><label for="${uid}-name">${esc(t("Name"))}</label><input id="${uid}-name" name="name" maxlength="200" autocomplete="off" required value="${esc(draft?.name ?? found.name)}"></div>
    <div class="field"><label for="${uid}-purpose">${esc(t("What it is for"))}</label><input id="${uid}-purpose" name="purpose" maxlength="300" autocomplete="off" value="${esc(draft?.purpose ?? found.purpose)}"></div>
    <div class="field"><label for="${uid}-sport">${esc(t("Sport"))}</label><select id="${uid}-sport" name="sport">${sports.map((s) => option(s, sportLabel(s), draft?.sport ?? found.sport)).join("")}</select></div>
    ${draft ? `<p class="sub" role="status">${esc(t("Restored what you had typed here."))}</p>` : ""}
    ${hasSteps ? `<h3 id="${uid}-steps">${esc(t("Steps"))}</h3>
    <ol class="wk-steps wk-edit-steps" data-steps aria-labelledby="${uid}-steps"></ol>
    <p class="wk-actions"><button class="btn" type="button" data-add>${esc(t("Add a step"))}</button> <button class="btn" type="button" data-add-repeat>${esc(t("Add a repeat block"))}</button></p>
    ${sources.length ? `<details class="wk-from" name="wk-from" data-from><summary>${esc(t("Add from another workout"))}</summary>
      <div class="field"><label for="${uid}-from">${esc(t("Workout"))}</label><select id="${uid}-from" data-from-workout>${option("", t("Choose a workout"), "")}${sources.map((w) => option(w.id, `${w.name} · ${sportLabel(w.sport)}`, "")).join("")}</select></div>
      <div data-from-parts aria-live="polite"></div></details>` : ""}
    <p class="sub wk-off-note" data-off role="status" hidden></p>
    <section aria-labelledby="${uid}-preview"><h3 id="${uid}-preview">${esc(t("Preview"))}</h3><div data-preview aria-live="polite"></div></section>`
      : `<p class="sub">${esc(t("The exercises of this workout are edited in its article."))} <a href="#/kb/article/${encodeURIComponent(found.slug)}">${esc(t("Read the article"))}</a></p>`}
    <p class="notice warning" role="alert" data-error hidden></p>
    <p class="wk-actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button> <button class="btn" type="button" data-cancel>${esc(t("Cancel"))}</button></p>
  </form>`;
  const form = body.querySelector("form");
  const ol = form.querySelector("[data-steps]");
  const sportNow = () => form.elements.sport.value;
  const errorBox = form.querySelector("[data-error]");
  const say = (text) => {
    errorBox.textContent = text;
    errorBox.hidden = !text;
  };

  const snapshot = () => (ol ? readList(ol) : []);
  const persist = () => {
    try {
      sessionStorage.setItem(key, JSON.stringify({ version: found.version, name: form.elements.name.value, purpose: form.elements.purpose.value, sport: sportNow(), list: ol ? snapshot() : list }));
    } catch {
      // storage full or blocked: the form still works, it just forgets on a reload
    }
  };

  // Grey what the sport's profile does not have; it stays usable, with its reason beside it.
  function applyProfile() {
    if (!ol) return;
    const sport = sportNow();
    const allowed = profiles[sport] || null;
    const off = (name) => Boolean(allowed && name && !allowed.includes(name));
    const note = [];
    for (const optionEl of ol.querySelectorAll("option[data-field]")) {
      const name = optionEl.dataset.field;
      optionEl.textContent = off(name) ? `${optionEl.dataset.label} · ${t("not used in {sport}", { sport: sportLabel(sport).toLowerCase() })}` : optionEl.dataset.label;
    }
    for (const li of ol.querySelectorAll("li[data-step]:not(.wk-edit-repeat)")) {
      const used = [];
      const get = (name) => li.querySelector(`[data-f="${name}"]`);
      const dist = get("amount").value === "distance";
      used.push(dist ? "distance" : "time");
      const lap = get("lap").checked;
      if (lap) used.push("lap");
      const target = targetField(get("ttype").value);
      if (target) used.push(target);
      if (get("cl").value.trim() !== "") used.push("cadence");
      if (get("kind").value === "rest") used.push("rest");
      const lapGroup = li.querySelector('[data-group="lap"]');
      lapGroup.classList.toggle("is-off", off("lap"));
      li.querySelector('[data-group="cadence"]').classList.toggle("is-off", off("cadence"));
      const missing = [...new Set(used.filter(off))];
      const reason = li.querySelector("[data-reason]");
      reason.hidden = !missing.length;
      reason.id = reason.id || `${uid}-r${li.dataset.step}`;
      reason.textContent = missing.map((name) => offReason(name, sport)).join(". ");
      li.querySelector("fieldset").setAttribute("aria-describedby", missing.length ? reason.id : "");
      if (!missing.length) li.querySelector("fieldset").removeAttribute("aria-describedby");
      note.push(...missing);
      const unused = ["lap", "cadence"].filter(off);
      get("lap").setAttribute("aria-describedby", unused.includes("lap") ? reason.id : "");
      if (!unused.includes("lap")) get("lap").removeAttribute("aria-describedby");
    }
    const box = form.querySelector("[data-off]");
    const fields = [...new Set(note)].map(field).join(", ");
    box.hidden = !fields;
    box.textContent = fields ? t("Greyed, not used in {sport}: {fields}.", { fields, sport: sportLabel(sport).toLowerCase() }) : "";
  }

  let timer = 0;
  let asked = 0;
  async function refreshPreview() {
    if (!ol) return;
    const box = form.querySelector("[data-preview]");
    const mine = ++asked;
    let steps;
    try {
      steps = toApi(snapshot(), sportNow());
    } catch (error) {
      box.innerHTML = `<p class="sub">${esc(error.message)}</p>`;
      return;
    }
    if (!steps.length) {
      box.innerHTML = `<p class="sub">${esc(t("Add a step to see the workout."))}</p>`;
      return;
    }
    try {
      const { data } = await post("workouts/preview", { id: found.id, sport: sportNow(), steps });
      if (mine !== asked) return;
      box.innerHTML = `<ol class="wk-steps" aria-label="${esc(t("Steps"))}">${stepsHtml(data.steps, sportNow())}</ol>`;
    } catch {
      if (mine === asked) box.innerHTML = `<p class="sub">${esc(t("Check the amounts to see the workout."))}</p>`;
    }
  }
  const later = () => {
    clearTimeout(timer);
    timer = setTimeout(refreshPreview, 150);
  };

  function draw(focus = null) {
    if (!ol) return;
    ol.innerHTML = listHtml(list, sportNow());
    applyProfile();
    later();
    if (focus) ol.querySelector(focus)?.focus();
  }
  draw();

  // Another workout's steps and repeat blocks, each with a tick, added at the end.
  const from = form.querySelector("[data-from]");
  let parts = [];
  let chosen = 0;
  async function showParts(select) {
    const box = from.querySelector("[data-from-parts]");
    const mine = ++chosen;
    parts = [];
    box.innerHTML = "";
    if (!select.value) return;
    box.innerHTML = `<p class="sub">${esc(t("Loading…"))}</p>`;
    try {
      const { data } = await get("workouts/one", { id: select.value, lang: language() });
      if (mine !== chosen) return;
      parts = data.steps;
      box.innerHTML = parts.length
        ? `<fieldset class="wk-parts"><legend>${esc(t("Parts to add"))}</legend>${parts.map((part, i) => `<div class="wk-part-pick"><label class="wk-check"><input type="checkbox" data-part="${i}" aria-describedby="${uid}-part${i}"> ${esc(t("Part {n}", { n: i + 1 }))}</label><ol class="wk-steps" id="${uid}-part${i}">${stepsHtml([part], data.sport)}</ol></div>`).join("")}</fieldset>
          <p class="wk-actions"><button class="btn" type="button" data-add-parts>${esc(t("Add the ticked parts"))}</button></p>`
        : `<p class="sub">${esc(t("This workout has no steps to add."))}</p>`;
    } catch {
      if (mine === chosen) box.innerHTML = `<p class="sub">${esc(t("Couldn't load this workout. Try again."))}</p>`;
    }
  }
  from?.querySelector("[data-from-workout]").addEventListener("change", (event) => showParts(event.target));

  form.addEventListener("input", (event) => {
    if (event.target.closest("[data-from]")) return; // picking is not typing: nothing to keep
    say("");
    persist();
  });
  form.addEventListener("change", () => {
    applyProfile();
    later();
    persist();
  });
  // A choice that shows or hides fields (how a step ends, its target) draws the rows again.
  ol?.addEventListener("change", (event) => {
    const el = event.target;
    if (!["amount", "ttype"].includes(el.dataset.f)) return;
    const focusId = el.closest("[data-step]").dataset.step;
    list = snapshot();
    draw(`[data-step="${focusId}"] [data-f="${el.dataset.f}"]`);
    persist();
  });
  form.addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    if (!button || button.type === "submit") return;
    if (button.matches("[data-cancel]")) {
      try {
        sessionStorage.removeItem(key);
      } catch {
        // nothing kept
      }
      onCancel();
      return;
    }
    if (!ol) return;
    list = snapshot();
    const item = button.closest("[data-step]");
    const id = item ? Number(item.dataset.step) : null;
    let focus = null;
    if (button.matches("[data-add-parts]")) {
      const picked = [...from.querySelectorAll("[data-part]:checked")].map((box) => stateOf(parts[Number(box.dataset.part)], sportNow()));
      if (!picked.length) {
        say(t("Tick at least one part."));
        return;
      }
      say("");
      list.push(...picked);
      focus = `[data-step="${picked[0].id}"] select, [data-step="${picked[0].id}"] input`;
      from.open = false;
      from.querySelector("[data-from-workout]").value = "";
      from.querySelector("[data-from-parts]").innerHTML = "";
    } else if (button.matches("[data-add]")) {
      const step = newStep();
      list.push(step);
      focus = `[data-step="${step.id}"] [data-f="kind"]`;
    } else if (button.matches("[data-add-repeat]")) {
      const block = newRepeat();
      list.push(block);
      focus = `[data-step="${block.id}"] [data-f="times"]`;
    } else if (button.matches("[data-add-in]")) {
      const [where, i] = find(list, id);
      const step = newStep();
      where[i].steps.push(step);
      focus = `[data-step="${step.id}"] [data-f="kind"]`;
    } else if (button.matches("[data-remove]")) {
      const [where, i] = find(list, id);
      where.splice(i, 1);
      focus = "[data-add]";
    } else if (button.matches("[data-move]")) {
      const [where, i] = find(list, id);
      const to = i + Number(button.dataset.move);
      if (to >= 0 && to < where.length) [where[i], where[to]] = [where[to], where[i]];
      focus = `[data-step="${id}"] [data-move="${button.dataset.move}"]`;
    }
    draw(focus);
    if (focus && ol.querySelector(focus)?.disabled) ol.querySelector(`[data-step="${id}"] [data-move]:not(:disabled)`)?.focus();
    persist();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const submit = form.querySelector("[type=submit]");
    let steps = null;
    try {
      if (ol) {
        steps = toApi(snapshot(), sportNow());
        if (!steps.length) throw new Error(t("Add at least one step."));
      }
    } catch (error) {
      say(error.message);
      return;
    }
    submit.disabled = true;
    try {
      const { data } = await post("workouts/save", { id: found.id, lang: language(), name: form.elements.name.value, purpose: form.elements.purpose.value, sport: sportNow(), steps, version: found.version });
      try {
        sessionStorage.removeItem(key);
      } catch {
        // nothing kept
      }
      onSaved(data);
    } catch (error) {
      submit.disabled = false;
      say(error?.english === "stale" ? t("This workout changed since you opened it. Close it and open it again; what you typed stays here.") : t("Couldn't save. Check the name and the amounts, then try again."));
    }
  });
}
