// Quick log on the Today page: how you feel (one tap per question, saved at once), a note
// (for the day or one activity, optionally with pain), a niggle, and pain today for
// complaints that are still open. It writes to the diary; the
// Diary page has the full history and editing.
import { get, post } from "./api.js";
import { complaintTitle, esc, number } from "./format.js";
import { N, t } from "./i18n.js";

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

function qlScaleHtml(field, checkin, label, low, high) {
  const dot = (n) =>
    `<button type="button" class="ql-dot${checkin[field] === n ? " on" : ""}" data-field="${field}" data-value="${n}" aria-pressed="${checkin[field] === n}">${n}</button>`;
  const end = (n, text) => `<span class="ql-scale-end">${dot(n)}<span class="ql-end-label" aria-hidden="true">${esc(text)}</span></span>`;
  return `<span class="ql-scale" role="group" aria-label="${esc(label)}, 1 = ${esc(low)}, 5 = ${esc(high)}">${end(1, low)}${dot(2)}${dot(3)}${dot(4)}${end(5, high)}</span>`;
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
  draw(el, reply.data, meta.data.today, stale, "", variant);
}

function draw(el, diary, today, stale, flash = "", variant = "page") {
  const dashboard = variant === "dashboard";
  const questions = dashboard ? DASHBOARD_QUESTIONS : QUESTIONS;
  const checkin = diary.checkins.find((c) => c.date === today) || {};
  const open = diary.injuries.filter((i) => i.status !== "resolved");
  const choices = diary.choices;
  const answered = questions.every(([field]) => checkin[field] != null);
  el.openForm = (name) => {
    el.dataset.editing = "1";
    el.dataset.openForm = name;
    draw(el, diary, today, stale, flash, variant);
  };
  if (dashboard && answered && el.dataset.editing !== "1") {
    el.innerHTML = `${flash ? `<div class="sub ok-text" role="status">${esc(flash)}</div>` : ""}<p class="checkin-done">${esc(t("Checked in"))} <span aria-hidden="true">✓</span> · <button type="button" class="btn" data-edit-checkin>${t("Edit check-in")}</button></p>
      <div class="ql-actions"><button class="btn" type="button" data-compact-open="note">+ ${t("Note")}</button><button class="btn" type="button" data-compact-open="niggle">+ ${t("Pain or niggle")}</button></div>`;
    el.querySelector("[data-edit-checkin]").addEventListener("click", () => {
      el.dataset.editing = "1";
      draw(el, diary, today, stale, "", variant);
    });
    for (const button of el.querySelectorAll("[data-compact-open]")) {
      button.addEventListener("click", () => el.openForm(button.dataset.compactOpen));
    }
    return;
  }
  const openForm = el.dataset.openForm || "";
  delete el.dataset.openForm;
  el.innerHTML = `
    ${dashboard ? "" : `<div class="page-head"><h2>${t("Quick log")}</h2><a class="sub" href="#/diary">${t("Diary")}</a></div>`}
    ${flash ? `<div class="sub ok-text">${esc(flash)}</div>` : ""}
    <div class="ql-questions">${questions.map(
      ([field, name, lowText, highText]) => {
        const [label, low, high] = [t(name), t(lowText), t(highText)];
        return `<div class="ql-q"><span class="ql-label" title="1 = ${esc(low)} … 5 = ${esc(high)}">${esc(label)}</span>
        ${qlScaleHtml(field, checkin, label, low, high)}</div>`;
      },
    ).join("")}</div>
    ${!dashboard && open.length ? `<div class="ql-complaints">${open
      .map((i) => {
        const trend = i.pain_log.map((e) => e.pain).join(" → ");
        const todayPain = i.pain_log.find((e) => e.date === today)?.pain;
        return `<div class="ql-complaint"><span><b>${esc(complaintTitle(i))}</b> <span class="muted">${esc(trend || t("no pain logged"))}</span></span>
          <label class="sub">${t("Pain today")} <select class="btn" data-pain="${esc(i.id)}"><option value="">–</option>${Array.from({ length: 11 }, (_, n) => `<option${todayPain === n ? " selected" : ""}>${n}</option>`).join("")}</select></label></div>`;
      })
      .join("")}</div>` : ""}
    <div class="ql-actions">
      ${dashboard && answered ? `<button class="btn primary" type="button" data-checkin-done>${t("Done editing")}</button>` : ""}
      <button class="btn" type="button" data-open="note">+ ${t("Note")}</button>
      <button class="btn" type="button" data-open="niggle">+ ${t("Pain or niggle")}</button>
    </div>
    ${noteFormHtml(choices, { activities: diary.events.filter((event) => event.local_date === today), key: variant })}
    <form class="ql-form" data-form="niggle" hidden>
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
    </form>
    ${dashboard ? "" : `<p class="sub">${esc(t(diary.note || ""))}</p>`}`;
  if (openForm) {
    const form = el.querySelector(`[data-form="${openForm === "note-pain" ? "note" : openForm}"]`);
    if (form) {
      form.hidden = false;
      if (openForm === "note-pain") setPain(form, true);
      form.querySelector("textarea, input, select")?.focus();
    }
  }

  // keep: an answer changed while editing the check-in; stay open for the next one (#39).
  const refresh = async (message, keep = false) => {
    const reply = await get("diary", { period: "last_7d" });
    if (!stale()) {
      if (dashboard && !keep) delete el.dataset.editing;
      draw(el, reply.data, today, stale, message, variant);
    }
  };
  const fail = (target, error) => {
    const status = target.querySelector?.("[data-status]") || el.querySelector("[data-status]");
    if (status) {
      status.textContent = error.message;
      status.classList.add("error-text");
    }
  };

  el.querySelector("[data-checkin-done]")?.addEventListener("click", () => {
    delete el.dataset.editing;
    draw(el, diary, today, stale, "", variant);
  });
  el.querySelectorAll(".ql-dot").forEach((button) =>
    button.addEventListener("click", async () => {
      try {
        await post("diary/checkin", { [button.dataset.field]: Number(button.dataset.value) });
        refresh(t("Saved."), el.dataset.editing === "1");
      } catch (error) {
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
  bindNoteForm(el.querySelector('[data-form="note"]'), {
    onSaved: (message) => refresh(message),
  });
  el.querySelector('[data-form="niggle"]').addEventListener("submit", async (event) => {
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
      refresh(t("Logged: pain {n}/10.", { n: number(Number(field("pain").value)) }));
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

function choiceSelect(name, values, labels = {}) {
  return `<select class="btn" name="${name}"><option value="">–</option>${(values || []).map((v) => `<option value="${esc(v)}">${esc(t(labels[v] || v))}</option>`).join("")}</select>`;
}

// What the night pain is like (#328): only positional night pain may still be scoped.
const NIGHT_KINDS = {
  positional: N("only when lying on it, eases when I move"),
  wakes: N("wakes me, whatever position"),
  constant: N("constant at night"),
};

// group: the one-open accordion group (#334) when the form has more such sections.
export function patternFieldsHtml(choices, group = "") {
  return `<details class="ql-pattern" data-pattern${group ? ` name="${esc(group)}"` : ""}>
      <summary>${t("More about the pain (optional)")}</summary>
      <p class="sub">${t("Fill in only what you know; what you leave open stays unknown.")}</p>
      <div class="settings-grid">
        ${PATTERN_SCORES.map(([name, label]) => `<label>${t(label)} (0–10) ${scoreSelect(name)}</label>`).join("")}
        <label>${t("Sport during exercise")} <input class="btn" name="pain_exercise_sport" maxlength="40"></label>
        <label>${t("At night")} <select class="btn" name="pain_night"><option value="">–</option><option value="yes">${t("yes")}</option><option value="no">${t("no")}</option></select></label>
        <label>${t("Night pain")} ${choiceSelect("pain_night_kind", choices.night_kinds, NIGHT_KINDS)}</label>
        <label>${t("How often")} ${choiceSelect("frequency", choices.frequencies)}</label>
        <label>${t("How long each time")} ${choiceSelect("duration", choices.durations)}</label>
        <label>${t("Course")} ${choiceSelect("course", choices.courses)}</label>
      </div>
      <fieldset class="share-pages"><legend class="sub">${t("What it feels like")}</legend>${(choices.characters || [])
        .map((c) => `<label class="check"><input type="checkbox" name="character" value="${esc(c)}"> ${esc(t(c))}</label>`)
        .join("")}</fieldset>
      <input class="btn wide" name="provoking" maxlength="400" aria-label="${esc(t("Movements that bring it on"))}" placeholder="${esc(t("Movements that bring it on, separated by commas"))}">
      <input class="btn wide" name="functional" maxlength="400" aria-label="${esc(t("What it limits in daily life"))}" placeholder="${esc(t("What it limits in daily life, e.g. stairs, lifting the arm"))}">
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
  for (const name of ["frequency", "duration", "course", "pain_night_kind"]) {
    if (value(name) !== "") out[name] = value(name);
  }
  // A kind of night pain is night pain; "no" with a kind is left to the server to refuse.
  if (out.pain_night_kind && out.pain_night === undefined) out.pain_night = true;
  const character = [...box.querySelectorAll("[name=character]:checked")].map((c) => c.value);
  if (character.length) out.character = character;
  for (const name of ["provoking", "functional"]) {
    const words = value(name).split(",").map((w) => w.trim()).filter(Boolean);
    if (words.length) out[name] = words;
  }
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
  return `<form class="ql-form" data-form="note"${hidden ? " hidden" : ""}${activityId ? ` data-activity-id="${esc(activityId)}"` : ""}>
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
      onSaved?.(message, saved.data);
    } catch (error) {
      status.textContent = error.message;
      status.classList.add("error-text");
    }
  });
}
