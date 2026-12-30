// Quick log on the Today page: how you feel (one tap per question, saved at once), a note
// (for the day or one activity, optionally with pain), a niggle, and pain today for
// complaints that are still open. On Today the note and the niggle are one say-it box
// (today_say.js). It writes to the diary; the
// Diary page has the full history and editing.
import { get, post } from "./api.js";
import { complaintTitle, esc, number } from "./format.js";
import { talkButtonHtml } from "./daily_chat.js";
import { N, t } from "./i18n.js";
import { mountSay } from "./today_say.js";

const QUESTIONS = [
  ["sleep_quality", N("Sleep"), N("poor"), N("good")],
  ["soreness", N("Muscle soreness"), N("fresh"), N("heavy")],
  ["mood", N("Mood"), N("sad"), N("cheerful")],
  ["stress", N("Stress"), N("calm"), N("stressed")],
  ["motivation", N("Motivation"), N("low"), N("high")],
];
const DASHBOARD_QUESTIONS = [
  ["sleep_quality", N("Sleep"), N("poor"), N("good")],
  ["soreness", N("Muscle soreness"), N("fresh"), N("heavy")],
  ["mood", N("Mood"), N("sad"), N("cheerful")],
  ["stress", N("Stress"), N("calm"), N("stressed")],
  ["motivation", N("Motivation"), N("low"), N("high")],
];

/** Whether today's check-in on the start page is filled in: every question answered. */
export function checkinComplete(checkin) {
  return Boolean(checkin) && DASHBOARD_QUESTIONS.every(([field]) => checkin[field] != null);
}

/** The closed check-in tile's line once it is filled in: "Checked in · Sleep 4 · Mood 3 · …". */
export function checkinLine(checkin) {
  const answers = DASHBOARD_QUESTIONS.filter(([field]) => checkin?.[field] != null).map(([field, name]) => `${t(name)} ${checkin[field]}`);
  return [t("Checked in"), ...answers].join(" · ");
}

// A face with each number, from bad to good. For soreness and stress a high number is the bad
// side, so their faces run the other way.
const FACES = ["😫", "🙁", "😐", "🙂", "😄"];
const HIGH_IS_BAD = new Set(["soreness", "stress"]);
export const faceOf = (field, n) => FACES[HIGH_IS_BAD.has(field) ? 5 - n : n - 1];

function qlScaleHtml(field, checkin, label, low, high) {
  const dot = (n) =>
    `<button type="button" class="ql-dot${checkin[field] === n ? " on" : ""}" data-field="${field}" data-value="${n}" aria-pressed="${checkin[field] === n}"><span class="ql-face" aria-hidden="true">${faceOf(field, n)}</span>${n}</button>`;
  const end = (n, text) => `<span class="ql-scale-end">${dot(n)}<span class="ql-end-label" aria-hidden="true">${esc(text)}</span></span>`;
  return `<span class="ql-scale" role="group" aria-label="${esc(label)}, 1 = ${esc(low)}, 5 = ${esc(high)}">${end(1, low)}${dot(2)}${dot(3)}${dot(4)}${end(5, high)}</span>`;
}

function markDot(el, field, chosen) {
  for (const dot of el.querySelectorAll(`.ql-dot[data-field="${field}"]`)) {
    dot.classList.toggle("on", dot === chosen);
    dot.setAttribute("aria-pressed", String(dot === chosen));
  }
}

const PART_NAMES = (part) => t(part.replaceAll("_", " "));

export async function mountQuickLog(el, meta, stale, options = {}) {
  const share = meta.data.share;
  if (share && !(share.pages.includes("diary") && share.can_write)) {
    el.remove(); // a shared view that may not write to the diary
    return;
  }
  const variant = options.variant || "page";
  const reply = await get("diary", { period: "last_7d" });
  if (stale()) return;
  el._meta = meta;
  // Today keeps its complaint tiles in step with what the say-it box logged (#911).
  el._onInjuries = options.onInjuries;
  // Asked once: every question has an answer now.
  el._onCheckedIn = options.onCheckedIn;
  draw(el, reply.data, meta.data.today, stale, "", variant);
}

// The say-it box lives on in its own node across redraws, so words and an open card stay.
function saySlot(el, diary, today, refresh) {
  const slot = el.querySelector("[data-say-slot]");
  if (!slot) return;
  if (!el._say) {
    el._say = document.createElement("div");
    el._say.className = "say-it";
    mountSay(el._say, {
      choices: diary.choices,
      today,
      ai: Boolean(el._meta?.data?.coach_chat),
      calendar: !el._meta?.data?.share,
      pattern: { html: patternFieldsHtml, values: patternValues },
      onSaved: (message, undo) => el._refresh(message, undo),
    });
  }
  el._refresh = refresh;
  slot.replaceWith(el._say);
}

// A redraw takes the say-it box off the page for a moment, and with it the focus of someone
// who is typing there: call before the redraw, and the result after it.
function keepSayFocus(el) {
  const active = document.activeElement;
  if (!el._say?.contains(active)) return () => {};
  const { selectionStart: start, selectionEnd: end } = active;
  return () => {
    if (!active.isConnected || document.activeElement === active) return;
    active.focus({ preventScroll: true });
    if (typeof start === "number") active.setSelectionRange(start, end);
  };
}

// A redraw replaces the button that has the focus: call before the redraw, and the result
// after it. The focus goes to the same answer again; where that is folded away or was another
// button, to the button that opens the answers, else to the first answer button. Never from a
// field to a button: the next key you type would press it.
function keepFocus(el) {
  const active = document.activeElement;
  if (!el.contains(active)) return () => {};
  if (el._say?.contains(active)) return keepSayFocus(el);
  const { field, value, pain, open } = active.dataset;
  if (!pain && active.matches("input, select, textarea")) return () => {};
  const same = field
    ? `.ql-dot[data-field="${field}"][data-value="${value}"]`
    : pain ? `[data-pain="${CSS.escape(pain)}"]` : open && `[data-open="${CSS.escape(open)}"]`;
  return () => {
    const next = (same && el.querySelector(same)) || el.querySelector("[data-edit-checkin]") || el.querySelector(".ql-dot");
    next?.focus({ preventScroll: true });
  };
}

// Words not sent yet, or an open card, in the say-it box: the page waits until they are done.
function sayingSomething(el) {
  const box = el._say;
  if (!box) return false;
  return Boolean(box.querySelector("textarea[name=text]")?.value.trim()) || box.querySelectorAll("form").length > 1;
}

// A note or niggle that is open, or was folded away with words in it: a redraw would lose it.
function fillingIn(el) {
  return [...el.querySelectorAll("[data-form]")].some(
    (form) => !form.hidden || [...form.querySelectorAll("textarea, input:not([type=checkbox])")].some((field) => field.value.trim()),
  );
}

// Saved: the form is empty and folded away, and its button has the focus that was in it.
function closeForm(el, form) {
  form.reset();
  setPain(form, false);
  const active = document.activeElement;
  if (form.contains(active) && !active.matches("textarea")) el.querySelector(`[data-open="${form.dataset.form}"]`)?.focus({ preventScroll: true });
  form.hidden = true;
}

// What was saved, on a card that is not drawn again now.
function sayAbove(el, message) {
  let line = el.querySelector("[data-said]");
  if (!line) {
    line = document.createElement("div");
    line.className = "sub ok-text";
    line.dataset.said = "";
    el.querySelector(".ql-questions").before(line);
  }
  line.textContent = message;
}

function bindFlashUndo(el, undo, refresh) {
  el.querySelector("[data-flash-undo]")?.addEventListener("click", async () => {
    try {
      await undo.run();
      refresh(undo.done);
    } catch (error) {
      el.querySelector("[role=status]").textContent = t("Not saved: {error}", { error: error.message });
    }
  });
}

function flashHtml(flash, undo) {
  if (!flash) return "";
  return `<div class="sub ok-text" role="status">${esc(flash)}${undo ? ` <button type="button" class="btn small" data-flash-undo>${esc(undo.label)}</button>` : ""}</div>`;
}

function draw(el, diary, today, stale, flash = "", variant = "page", undo = null) {
  const dashboard = variant === "dashboard";
  const only = variant === "checkin"; // quick add's morning check-in: the questions alone
  const questions = dashboard ? DASHBOARD_QUESTIONS : QUESTIONS;
  const checkin = diary.checkins.find((c) => c.date === today) || {};
  const open = diary.injuries.filter((i) => i.status !== "resolved");
  const choices = diary.choices;
  const answered = questions.every(([field]) => checkin[field] != null);
  // keep: an answer changed while editing the check-in; stay open for the next one (#39).
  const refresh = async (message, keep = false, undoNow = null, said = false) => {
    const press = el._press;
    const reply = await get("diary", { period: "last_7d" });
    if (stale()) return;
    if (fillingIn(el)) {
      sayAbove(el, message);
      return;
    }
    // An answer given while this loaded is newer than what came back: its own reply draws.
    if (press === el._press) {
      if (dashboard && !keep) delete el.dataset.editing;
      const refocus = keepFocus(el);
      draw(el, reply.data, today, stale, message, variant, undoNow);
      refocus();
      const now = reply.data.checkins.find((c) => c.date === today) || {};
      if (questions.every(([field]) => now[field] != null) && !sayingSomething(el)) el._onCheckedIn?.();
    }
    if (said) el._onInjuries?.(reply.data.injuries);
  };
  if (dashboard && answered && el.dataset.editing !== "1") {
    el.innerHTML = `${flashHtml(flash, undo)}<p class="checkin-done">${esc(t("Checked in"))} <span aria-hidden="true">✓</span> · <button type="button" class="btn" data-edit-checkin>${t("Edit check-in")}</button> ${talkButtonHtml("checkin")}</p>
      <div data-say-slot></div>`;
    el.querySelector("[data-edit-checkin]").addEventListener("click", () => {
      el.dataset.editing = "1";
      const refocus = keepFocus(el);
      draw(el, diary, today, stale, "", variant);
      refocus();
    });
    bindFlashUndo(el, undo, refresh);
    saySlot(el, diary, today, (message, undoNow) => refresh(message, false, undoNow, true));
    return;
  }
  el.innerHTML = `
    ${dashboard || only ? "" : `<div class="page-head"><h2>${t("Quick log")}</h2><a class="sub" href="#/diary">${t("Diary")}</a></div>`}
    ${dashboard ? flashHtml(flash, undo) : flash ? `<div class="sub ok-text" data-said>${esc(flash)}</div>` : ""}
    <div class="ql-questions">${questions.map(
      ([field, name, lowText, highText]) => {
        const [label, low, high] = [t(name), t(lowText), t(highText)];
        return `<div class="ql-q"><span class="ql-label" title="1 = ${esc(low)} … 5 = ${esc(high)}">${esc(label)}</span>
        ${qlScaleHtml(field, checkin, label, low, high)}</div>`;
      },
    ).join("")}</div>
    ${dashboard || only ? '<div class="sub" data-status role="status"></div>' : ""}
    ${only && answered ? `<p class="ql-talk">${talkButtonHtml("checkin")}</p>` : ""}
    ${!dashboard && !only && open.length ? `<div class="ql-complaints">${open
      .map((i) => {
        const trend = i.pain_log.map((e) => e.pain).join(" → ");
        const todayPain = i.pain_log.find((e) => e.date === today)?.pain;
        return `<div class="ql-complaint"><span><b>${esc(complaintTitle(i))}</b> <span class="muted">${esc(trend || t("no pain logged"))}</span></span>
          <label class="sub">${t("Pain today")} <select class="btn" data-pain="${esc(i.id)}"><option value="">–</option>${Array.from({ length: 11 }, (_, n) => `<option${todayPain === n ? " selected" : ""}>${n}</option>`).join("")}</select></label></div>`;
      })
      .join("")}</div>` : ""}
    ${dashboard && answered ? `<div class="ql-actions"><button class="btn primary" type="button" data-checkin-done>${t("Done editing")}</button></div>` : ""}
    ${dashboard ? "<div data-say-slot></div>" : ""}
    ${only || dashboard ? "" : `<div class="ql-actions">
      <button class="btn" type="button" data-open="note">+ ${t("Note")}</button>
      <button class="btn" type="button" data-open="niggle">+ ${t("Pain or niggle")}</button>
    </div>
    ${noteFormHtml(choices, { activities: diary.events.filter((event) => event.local_date === today), key: variant })}`}
    ${only || dashboard ? "" : `<form data-dirty-key="quicklog-niggle" class="ql-form" data-form="niggle" hidden>
      <div class="settings-grid">
        <label>${t("Where")} <select class="btn" name="body_part" required><option value="">${t("Choose…")}</option>${choices.body_parts.map((p) => `<option value="${esc(p)}">${esc(PART_NAMES(p))}</option>`).join("")}</select></label>
        <label>${t("Side")} <select class="btn" name="side">${choices.sides.map((s) => `<option value="${esc(s)}"${s === "left" ? " selected" : ""}>${esc(t(s))}</option>`).join("")}</select></label>
        <label>${t("Pain (0–10)")} <select class="btn" name="pain">${Array.from({ length: 11 }, (_, n) => `<option${n === 2 ? " selected" : ""}>${n}</option>`).join("")}</select></label>
        <label>${t("When it hurts")} <select class="btn" name="timing"><option value="">–</option>${choices.timings.map((w) => `<option value="${esc(w)}">${esc(t(w))}</option>`).join("")}</select></label>
      </div>
      <label class="check"><input type="checkbox" name="affects_movement"> ${t("It changes how I move")}</label>
      ${patternFieldsHtml(choices)}
      <input class="btn wide" name="note" maxlength="2000" placeholder="${esc(t("Optional: what happened, what makes it worse"))}">
      <div class="settings-save"><button class="btn primary" type="submit">${t("Log niggle")}</button><span class="sub" data-status></span></div>
    </form>`}
    ${dashboard || only ? "" : `<p class="sub">${esc(t(diary.note || ""))}</p>`}`;
  const fail = (target, error) => {
    const status = target.querySelector?.("[data-status]") || el.querySelector("[data-status]");
    if (status) {
      status.textContent = error.message;
      status.classList.add("error-text");
    }
  };

  if (dashboard) {
    bindFlashUndo(el, undo, refresh);
    saySlot(el, diary, today, (message, undoNow) => refresh(message, false, undoNow, true));
  }
  el.querySelector("[data-checkin-done]")?.addEventListener("click", () => {
    delete el.dataset.editing;
    const refocus = keepFocus(el);
    draw(el, diary, today, stale, "", variant);
    refocus();
  });
  el.querySelectorAll(".ql-dot").forEach((button) =>
    button.addEventListener("click", async () => {
      // The answer shows at once; the server's reply only confirms it.
      const { field } = button.dataset;
      const before = el.querySelector(`.ql-dot[data-field="${field}"].on`);
      const press = (el._press = (el._press || 0) + 1);
      markDot(el, field, button);
      try {
        // The day these questions are of: past midnight the form still shows that day.
        await post("diary/checkin", { date: today, [field]: Number(button.dataset.value) });
        // A later press is on its way: its own reply draws, so this one does not undo it.
        if (press === el._press) refresh(t("Saved."), el.dataset.editing === "1");
      } catch (error) {
        if (press === el._press) markDot(el, field, before);
        fail(el, error);
      }
    }),
  );
  el.querySelectorAll("[data-pain]").forEach((select) =>
    select.addEventListener("change", async () => {
      if (select.value === "") return;
      try {
        await post("diary/injury", { injury_id: select.dataset.pain, pain: Number(select.value) });
        refresh(t("Pain logged."));
      } catch (error) {
        fail(el, error);
      }
    }),
  );
  el.querySelectorAll("[data-open]").forEach((button) =>
    button.addEventListener("click", () => {
      // "note-pain": the note form with pain ticked, so the pain lands in the pain log too.
      const pain = button.dataset.open === "note-pain";
      const form = el.querySelector(`[data-form="${pain ? "note" : button.dataset.open}"]`);
      form.hidden = pain ? false : !form.hidden;
      if (pain) setPain(form, true);
      form.querySelector("textarea, input, select")?.focus();
    }),
  );
  const noteForm = el.querySelector('[data-form="note"]');
  bindNoteForm(noteForm, {
    onSaved: (message, _saved, { typedOn }) => {
      if (!typedOn) closeForm(el, noteForm);
      refresh(message);
    },
  });
  el.querySelector('[data-form="niggle"]')?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const field = (name) => form.querySelector(`[name=${name}]`);
    try {
      await post("diary/injury", {
        body_part: field("body_part").value,
        side: field("side").value,
        kind: "niggle",
        pain: Number(field("pain").value),
        timing: field("timing").value || null,
        affects_movement: field("affects_movement").checked,
        note: field("note").value || null,
        ...patternValues(form),
      });
      const message = t("Logged: pain {n}/10.", { n: number(Number(field("pain").value)) });
      closeForm(el, form);
      refresh(message);
    } catch (error) {
      fail(form, error);
    }
  });
}

// The diary note: free text for the day, optionally about one activity, with tags. Ticking
// "pain" shows where it hurts and how much; saving then also logs it in the injury log, so
// the pain history and its warnings keep working.
function painFieldsHtml(choices, key) {
  const id = (name) => `note-${key}-${name}`;
  return `<fieldset class="ql-pain" data-pain-fields hidden>
      <legend>${t("Where it hurts")}</legend>
      <div class="settings-grid">
        <label>${t("Where")} <select class="btn" id="${id("part")}" name="body_part"><option value="">${t("Choose…")}</option>${choices.body_parts.map((p) => `<option value="${esc(p)}">${esc(PART_NAMES(p))}</option>`).join("")}</select></label>
        <label>${t("Side")} <select class="btn" id="${id("side")}" name="side">${choices.sides.map((s) => `<option value="${esc(s)}"${s === "left" ? " selected" : ""}>${esc(t(s))}</option>`).join("")}</select></label>
        <label>${t("Pain (0–10)")} <select class="btn" id="${id("pain")}" name="pain">${Array.from({ length: 11 }, (_, n) => `<option${n === 2 ? " selected" : ""}>${n}</option>`).join("")}</select></label>
        <label>${t("When it hurts")} <select class="btn" id="${id("timing")}" name="timing"><option value="">–</option>${choices.timings.map((w) => `<option value="${esc(w)}">${esc(t(w))}</option>`).join("")}</select></label>
      </div>
      <label class="check"><input type="checkbox" name="affects_movement"> ${t("It changes how I move")}</label>
      ${patternFieldsHtml(choices)}
    </fieldset>`;
}

// The pattern of the pain (#328), all optional: what is left at "–" stays unknown, never 0.
// Short pain that comes and goes with one movement can then be told apart from constant pain.
const PATTERN_SCORES = [
  ["pain_rest", N("At rest")],
  ["pain_movement", N("During specific movements")],
  ["pain_exercise", N("During exercise")],
  ["pain_after", N("After exercise")],
];

function scoreSelect(name) {
  return `<select class="btn" name="${name}"><option value="">–</option>${Array.from({ length: 11 }, (_, n) => `<option>${n}</option>`).join("")}</select>`;
}

function choiceSelect(name, values) {
  return `<select class="btn" name="${name}"><option value="">–</option>${(values || []).map((v) => `<option value="${esc(v)}">${esc(t(v))}</option>`).join("")}</select>`;
}

export function patternFieldsHtml(choices) {
  return `<details class="ql-pattern" data-pattern>
      <summary>${t("More about the pain (optional)")}</summary>
      <p class="sub">${t("Fill in only what you know; what you leave open stays unknown.")}</p>
      <div class="settings-grid">
        ${PATTERN_SCORES.map(([name, label]) => `<label>${t(label)} (0–10) ${scoreSelect(name)}</label>`).join("")}
        <label>${t("Sport during exercise")} <input class="btn" name="pain_exercise_sport" maxlength="40"></label>
        <label>${t("At night")} <select class="btn" name="pain_night"><option value="">–</option><option value="yes">${t("yes")}</option><option value="no">${t("no")}</option></select></label>
        <label>${t("How often")} ${choiceSelect("frequency", choices.frequencies)}</label>
        <label>${t("How long each time")} ${choiceSelect("duration", choices.durations)}</label>
        <label>${t("Course")} ${choiceSelect("course", choices.courses)}</label>
      </div>
      <fieldset class="share-pages"><legend class="sub">${t("What it feels like")}</legend>${(choices.characters || [])
        .map((c) => `<label class="check"><input type="checkbox" name="character" value="${esc(c)}"> ${esc(t(c))}</label>`)
        .join("")}</fieldset>
      <input class="btn wide" name="provoking" maxlength="400" placeholder="${esc(t("Movements that bring it on, separated by commas"))}">
    </details>`;
}

/** The pattern fields that were filled in, for diary/injury; unknown ones are left out. */
export function patternValues(form) {
  const box = form.querySelector("[data-pattern]");
  if (!box) return {};
  const out = {};
  const value = (name) => box.querySelector(`[name=${name}]`)?.value ?? "";
  for (const [name] of PATTERN_SCORES) {
    if (value(name) !== "") out[name] = Number(value(name));
  }
  if (value("pain_exercise_sport").trim()) out.pain_exercise_sport = value("pain_exercise_sport").trim();
  if (value("pain_night") !== "") out.pain_night = value("pain_night") === "yes";
  for (const name of ["frequency", "duration", "course"]) {
    if (value(name) !== "") out[name] = value(name);
  }
  const character = [...box.querySelectorAll("[name=character]:checked")].map((c) => c.value);
  if (character.length) out.character = character;
  const provoking = value("provoking").split(",").map((w) => w.trim()).filter(Boolean);
  if (provoking.length) out.provoking = provoking;
  return out;
}

function activityName(event) {
  return event.name || t("Activity");
}

// activities: today's activities to choose from; activityId: a fixed activity (activity page).
export function noteFormHtml(choices, { activities = [], activityId = null, key = "page", hidden = true } = {}) {
  const id = (name) => `note-${key}-${name}`;
  const about = !activityId && activities.length
    ? `<label for="${id("about")}">${t("About")}</label>
      <select class="btn" id="${id("about")}" name="activity_id"><option value="">${t("The whole day")}</option>${activities
        .map((event) => `<option value="${esc(event.sources?.[0] ?? event.group_id)}">${esc(activityName(event))}</option>`)
        .join("")}</select>`
    : "";
  return `<form data-dirty-key="quicklog-note${activityId ? `-${esc(activityId)}` : ""}" class="ql-form" data-form="note"${hidden ? " hidden" : ""}${activityId ? ` data-activity-id="${esc(activityId)}"` : ""}>
      <label for="${id("text")}">${t("Note")}</label>
      <textarea class="btn wide" id="${id("text")}" name="text" rows="3" maxlength="2000" required placeholder="${esc(t("e.g. Late dinner, slept badly; legs heavy on the run"))}"></textarea>
      ${about}
      <fieldset class="share-pages"><legend class="sub">${t("Tags")}</legend>${choices.tags
        .map((tag) => `<label class="check"><input type="checkbox" name="tag" value="${esc(tag)}"> ${esc(t(tag.replaceAll("_", " ")))}</label>`)
        .join("")}</fieldset>
      ${painFieldsHtml(choices, key)}
      <div class="settings-save"><button class="btn primary" type="submit">${t("Save note")}</button><span class="sub" data-status role="status" aria-live="polite"></span></div>
    </form>`;
}

function setPain(form, on) {
  const box = form.querySelector('[name=tag][value="pain"]');
  if (box) box.checked = on;
  const fields = form.querySelector("[data-pain-fields]");
  if (fields) fields.hidden = !on;
}

export function bindNoteForm(form, { onSaved } = {}) {
  if (!form) return;
  const painBox = form.querySelector('[name=tag][value="pain"]');
  painBox?.addEventListener("change", () => setPain(form, painBox.checked));
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const field = (name) => form.querySelector(`[name=${name}]`);
    const status = form.querySelector("[data-status]");
    status.classList.remove("error-text");
    const text = field("text").value;
    const tags = [...form.querySelectorAll("[name=tag]:checked")].map((c) => c.value);
    const pain = tags.includes("pain");
    if (pain && !field("body_part").value) {
      status.textContent = t("Choose where it hurts.");
      status.classList.add("error-text");
      field("body_part").focus();
      return;
    }
    const activity = form.dataset.activityId || field("activity_id")?.value || null;
    try {
      const saved = await post("diary/note", { text, tags, activity_id: activity });
      if (pain) {
        await post("diary/injury", {
          body_part: field("body_part").value,
          side: field("side").value,
          kind: "pain",
          pain: Number(field("pain").value),
          timing: field("timing").value || null,
          affects_movement: field("affects_movement").checked,
          note: text,
          ...patternValues(form),
        });
      }
      const message = pain
        ? t("Note saved; pain {n}/10 is in your pain log.", { n: number(Number(field("pain").value)) })
        : t("Note saved.");
      // What was typed on while it was saved is not in the note yet.
      onSaved?.(message, saved.data, { typedOn: field("text").value !== text });
    } catch (error) {
      status.textContent = error.message;
      status.classList.add("error-text");
    }
  });
}
