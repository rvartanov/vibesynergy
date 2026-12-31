// The say-it box (#463) on Today and in Quick add: say what happened or what you plan in your
// own words, or tap "I'm ill" or "Something hurts". The AI coach reads the words into a draft
// card (a note with tags, a complaint, an illness, or a calendar item: a training to plan, an
// activity you did, a race or event, a calendar note) that you check and save with one tap.
// The plain fields are there at once and the AI never holds them up: when it is slow, fails,
// or no AI coach is set up, the words stay and the fields are yours. Fields the AI filled
// carry a quiet mark with an accessible name. A pain score is never filled in: it stays empty
// until you choose it. Both places use this one card, so they never differ in ability.
import { aiMark } from "./ai_mark.js";
import { post } from "./api.js";
import { dropForm, fillForm, inPlace, keepForm, keepForms, snapshotOf } from "./dirty_forms.js";
import { MINUTES, clockOfMinutes, esc, fromInput, inputQuestion, inputText, isNum, number, parseClock, distanceUnit, typedNumber } from "./format.js";
import { N, t } from "./i18n.js";
import { ILLNESSES, bindSayBox, sayBoxHtml } from "./say_box.js";

const AI_WAIT_MS = 20000; // after this the plain fields are all there is; a late answer is dropped
const KINDS = [
  ["note", N("Note")],
  ["pain", N("Something hurts")],
  ["illness", N("I'm ill")],
  ["session", N("Training or activity")],
  ["race", N("Race or event")],
  ["calendar_note", N("Calendar note")],
];
// The calendar kinds a draft can name, as the card's kinds: a workout is a planned session,
// an activity a done one.
const CARD_KIND = { workout: "session", activity: "session" };
const CALENDAR_KINDS = ["session", "race", "calendar_note"];
const TENSES = [["planned", N("Planned")], ["done", N("Done")]];
const CLOCK = /^(\d{2}):(\d{2})$/;

const partName = (part) => t(part.replaceAll("_", " "));
const tagName = (tag) => t(tag.replaceAll("_", " "));
const wait = (ms) => new Promise((resolve) => setTimeout(() => resolve(null), ms));

function selectHtml(name, label, values, show = (v) => v) {
  return `<label>${esc(label)} <select class="btn" name="${name}"><option value="">–</option>${values
    .map((v) => `<option value="${esc(v)}">${esc(show(v))}</option>`)
    .join("")}</select></label>`;
}

function sportOptions(sports) {
  return `<option value="">–</option>${sports.map(([key, name]) => `<option value="${esc(key)}">${esc(name)}</option>`).join("")}`;
}

function calendarHtml(sports) {
  return `<div data-say-part="session race calendar_note" hidden>
        <p class="actions" role="group" aria-label="${esc(t("Done or planned?"))}" data-say-for="session">${TENSES.map(
          ([tense, name]) => `<button class="btn" type="button" data-say-tense="${tense}" aria-pressed="false">${esc(t(name))}</button>`,
        ).join("")}<span data-say-tense-mark></span></p>
        <div class="settings-grid">
          <label>${esc(t("Title"))} <input class="btn" name="title" maxlength="200" autocomplete="off"></label>
          <label>${esc(t("Date"))} <input class="btn" type="date" name="day"></label>
          <label>${esc(t("Time (optional)"))} <input class="btn" name="time" inputmode="numeric" autocomplete="off" maxlength="8" placeholder="${esc(clockOfMinutes(19 * 60))}"></label>
          <label data-say-for="session race">${esc(t("Sport"))} <select class="btn" name="sport">${sportOptions(sports)}</select></label>
          <label data-say-for="session">${esc(t("Minutes"))} <input class="btn" name="minutes" inputmode="numeric" autocomplete="off" maxlength="4"></label>
          <label data-say-for="done race">${esc(t("Distance (optional)"))} (${esc(distanceUnit())}) <input class="btn" name="distance" inputmode="decimal" autocomplete="off" maxlength="7"></label>
        </div>
      </div>`;
}

// `more`: { tags, date } for the note part: every tag to add with a tap, and a date for the note
// (the Diary page, where the plain path has to do what its old form did).
function noteExtraHtml(choices, id, more) {
  const tags = more.tags
    ? `<details class="say-more" name="${id}-tags"><summary>${esc(t("Add a tag"))}</summary>
        <p class="actions" role="group" aria-label="${esc(t("Tags"))}" data-say-tag-choices>${(choices.tags || [])
          .map((tag) => `<button class="btn" type="button" data-tag-choice="${esc(tag)}">${esc(tagName(tag))}</button>`)
          .join("")}</p></details>`
    : "";
  const date = more.date ? `<label>${esc(t("Date"))} <input class="btn" type="date" name="note_date" id="${id}-note-date"></label>` : "";
  return `${tags}${date}`;
}

function cardHtml(choices, pattern, sports, id, calendar, more, kinds) {
  return `<form data-dirty-key="${id}-card" class="card say-card" data-say-card data-keep-own aria-labelledby="${id}-card-title">
      <h3 id="${id}-card-title" tabindex="-1">${esc(t("Check and save"))}</h3>
      <p class="actions" role="group" aria-label="${esc(t("What is this?"))}">${KINDS.filter(([kind]) => (kinds ? kinds.includes(kind) : calendar || !CALENDAR_KINDS.includes(kind))).map(
        ([kind, name]) => `<button class="btn" type="button" data-say-kind="${kind}" aria-pressed="false">${esc(t(name))}</button>`,
      ).join("")}</p>
      <div data-say-part="note">
        <p class="sub" data-say-tags-empty>${esc(t("No tags."))}</p>
        <p class="actions" role="group" aria-label="${esc(t("Tags"))}" data-say-tags></p>
        ${noteExtraHtml(choices, id, more)}
      </div>
      <div data-say-part="pain" hidden>
        <div class="settings-grid">
          ${selectHtml("body_part", t("Where"), choices.body_parts, partName)}
          ${selectHtml("side", t("Side"), choices.sides, t)}
          <label>${esc(t("Pain (0–10)"))} <select class="btn" name="pain"><option value="">–</option>${Array.from({ length: 11 }, (_, n) => `<option>${n}</option>`).join("")}</select></label>
          ${selectHtml("timing", t("When it hurts"), choices.timings, t)}
        </div>
        <label class="check"><input type="checkbox" name="affects_movement"> ${esc(t("It changes how I move"))}</label>
        ${pattern.html(choices)}
      </div>
      ${calendar ? calendarHtml(sports) : ""}
      <div data-say-part="illness" hidden>
        <div class="settings-grid">
          <label>${esc(t("What kind of ill?"))} <select class="btn" name="illness"><option value="">–</option>${ILLNESSES.map(([k, name]) => `<option value="${k}">${esc(t(name))}</option>`).join("")}</select></label>
          <label>${esc(t("Since"))} <input class="btn" type="date" name="since"></label>
        </div>
      </div>
      <p class="actions"><button class="btn primary" type="submit">${esc(t("Save"))}</button>
        <button class="btn" type="button" data-say-cancel>${esc(t("Cancel"))}</button></p>
      <p class="sub error-text" role="alert" data-say-error></p>
    </form>`;
}

/**
 * Build the box in `host` (kept by the caller across redraws). `ai`: an AI coach is set up.
 * `onSaved(message, undo)` runs after a save (`undo`: { label, done, run } or null).
 * `pattern`: { html(choices), values(form) } for the optional pain pattern fields.
 * Options for another place than Today: `id` (prefix of the element ids), `day` (the day the
 * screen is on: the draft's day when the words name none), `chips: false` (no "I'm ill" and
 * "Something hurts" chips), `label`, `placeholder`, `submit`, and `settingsHref`: when the AI
 * is off or over its budget the line is greyed with that reason and a link there, and
 * `calendar: false` (a shared view) leaves the calendar kinds out of the card, and `more`:
 * `{ tags: true, date: true }` adds, to the note, every tag to pick and a date (the Diary page).
 * Health → Complaints: `onAsk(text, opener)` sends the words to the AI coach's chat instead of
 * opening the card (true: sent, so the field is cleared), `kinds` limits what the card can save,
 * `attr` names the form and `boxed` draws it as a card. `onSaved` gets the saved row's id last.
 */
export function mountSay(host, { choices, today, ai, pattern, onSaved, id = "say", day = today, chips = true, label, placeholder, submit, settingsHref = "", calendar = true, more = {}, onAsk = null, kinds = null, attr = "data-say-box", boxed = false }) {
  const keep = id === "say" ? "today-say" : `${id}-say`;
  const keyName = `${id}-box`;
  host.innerHTML = `${sayBoxHtml({
    id,
    attr,
    today,
    label: label || t("Say what happened"),
    placeholder: placeholder || t("e.g. Left calf stiff after the run, or: late flight, slept badly"),
    submit: submit || t("Add"),
    keyName,
    card: boxed,
    rows: 3,
    chips,
  })}<p class="sub" data-say-off hidden></p><div data-say-card-host></div>`;
  const form = host.querySelector(`[${attr}]`);
  const cardHost = host.querySelector("[data-say-card-host]");
  let card = null; // { form, token, kind, planned, manual, tenseTouched, touched, filled }
  let counter = 0;
  const sportsLoaded = import("./calendar_sport.js").then(({ SPORT_LABELS, sportName }) =>
    Object.keys(SPORT_LABELS)
      .filter((key) => key !== "multisport")
      .map((key) => [key, sportName(key)]),
  );

  const box = bindSayBox(form, {
    onIll: async ({ title, since }) => {
      const saved = await post("diary/injury", { kind: "illness", title, ...(since ? { date: since } : {}) });
      box.say("");
      onSaved(t("Logged: {title}.", { title: t(title) }), null, saved.data?.id);
    },
    onSubmit: async (text) => {
      if (!onAsk) return openCard(text, null);
      // Without an AI coach, or when the send fails, the words stay in the field.
      if (await onAsk(text, form.querySelector("[type=submit]"))) {
        box.field.value = "";
        dropForm(keep, keyName);
      }
    },
    onHurts: (text) => openCard(text, "pain"),
  });
  keepForms(host, keep, { parts: { [cardKey()]: restoreCard } });

  // The line greys out with its reason and a link to where the AI coach is set up. The words
  // stay, and so does the card with its plain fields.
  function greyOut(why) {
    if (!settingsHref) return;
    box.field.disabled = true;
    form.querySelector("[type=submit]").disabled = true;
    const note = host.querySelector("[data-say-off]");
    const reason = why === "budget" ? t("The AI coach reached its monthly limit.") : t("No AI coach is set up.");
    note.innerHTML = `${esc(reason)} <a href="${esc(settingsHref)}">${esc(t("Set up the AI coach in Settings"))}</a>`;
    note.hidden = false;
    form.setAttribute("aria-describedby", `${id}-off`);
    note.id = `${id}-off`;
  }
  if (!ai) greyOut("off");

  // The open card is kept in this tab beside the words, so Restore opens it again as it was:
  // the choices, the fields and what the AI coach filled in. Gone once saved or cancelled.
  function cardKey() {
    return inPlace(host, `${id}-card`);
  }

  let restoring = false; // a card that is half filled in does not replace what was kept
  function keepCard() {
    if (!card || restoring) return;
    const { form: cf, kind, planned, manual, tenseTouched, touched } = card;
    keepForm(keep, cardKey(), {
      kind,
      planned,
      manual,
      tenseTouched,
      touched: [...touched],
      tags: [...cf.querySelectorAll("[data-tag]")].map((b) => [b.dataset.tag, b.getAttribute("aria-pressed") === "true", Boolean(b.querySelector(".ai-mark"))]),
      marks: [...cf.querySelectorAll("label .ai-mark")].map((m) => m.closest("label").querySelector("[name]").name),
      tenseMark: Boolean(cf.querySelector("[data-say-tense-mark] .ai-mark")),
      values: snapshotOf(cf),
    });
  }

  async function restoreCard(kept) {
    restoring = true;
    try {
      drawCard(await sportsLoaded, kept);
      fillCard(kept);
    } catch {
      // What was kept stays, and is offered again the next time this page opens.
      card = null;
      cardHost.innerHTML = "";
      box.say(t("This part could not load right now."));
      return;
    } finally {
      restoring = false;
    }
    keepCard();
  }

  // A page may leave out kinds, the calendar fields, the tags to pick or the date: what this
  // card does not have is passed over.
  function fillCard(kept) {
    const { form: cf } = card;
    card.tenseTouched = kept.tenseTouched;
    card.touched = new Set(kept.touched);
    fillForm(cf, kept.values);
    for (const [tag, on, byAi] of kept.tags) {
      addTag(tag, byAi);
      cf.querySelector(`[data-tag="${CSS.escape(tag)}"]`).setAttribute("aria-pressed", String(on));
    }
    for (const name of kept.marks) mark(name);
    setTense(kept.planned, kept.tenseMark);
    // What was filled in is seen, also in a closed row.
    for (const row of cf.querySelectorAll("details")) {
      row.open = [...row.querySelectorAll("[name]")].some((el) => (el.type === "checkbox" ? el.checked : el.value));
    }
  }

  function close(focus) {
    card = null;
    dropForm(keep, cardKey());
    cardHost.innerHTML = "";
    if (focus && !box.field.disabled) box.field.focus();
  }

  const tokens = () => [card.kind, ...(card.kind === "session" ? [card.planned ? "planned" : "done"] : [])];
  function showParts() {
    const now = tokens();
    for (const part of card.form.querySelectorAll("[data-say-part], [data-say-for]")) {
      const names = (part.dataset.sayPart ?? part.dataset.sayFor).split(" ");
      part.hidden = !names.some((name) => now.includes(name));
    }
    for (const button of card.form.querySelectorAll("[data-say-tense]")) {
      button.setAttribute("aria-pressed", String((button.dataset.sayTense === "planned") === card.planned));
    }
  }

  function setKind(kind, manual) {
    card.kind = kind;
    if (manual) card.manual = true;
    for (const button of card.form.querySelectorAll("[data-say-kind]")) {
      button.setAttribute("aria-pressed", String(button.dataset.sayKind === kind));
    }
    showParts();
  }

  // Planned or done. `ai`: the AI's reading, which keeps its mark; the user's own choice drops it.
  function setTense(planned, byAi) {
    card.planned = planned;
    const slot = card.form.querySelector("[data-say-tense-mark]");
    if (slot) slot.innerHTML = byAi ? aiMark() : ""; // a card without the calendar kinds has none
    showParts();
  }

  // A day before today is done, a later day planned; only today is left to the words.
  function tenseOfDay() {
    const value = card.form.querySelector('[name="day"]').value;
    if (!value || value === today || card.tenseTouched) return;
    setTense(value > today, false);
  }

  function addTag(tag, filled) {
    const list = card.form.querySelector("[data-say-tags]");
    if (list.querySelector(`[data-tag="${CSS.escape(tag)}"]`)) return;
    list.insertAdjacentHTML(
      "beforeend",
      `<button class="btn" type="button" data-tag="${esc(tag)}" aria-pressed="true">${esc(tagName(tag))}${filled ? ` ${aiMark()}` : ""}</button>`,
    );
    const button = list.lastElementChild;
    button.addEventListener("click", () => button.setAttribute("aria-pressed", String(button.getAttribute("aria-pressed") !== "true")));
    card.form.querySelector("[data-say-tags-empty]").hidden = true;
  }

  function mark(name) {
    const label = card.form.querySelector(`[name="${name}"]`)?.closest("label");
    if (label && !label.querySelector(".ai-mark")) label.insertAdjacentHTML("beforeend", ` ${aiMark()}`);
  }

  // What the calendar kinds need from a draft, as the field texts of the card.
  function calendarTexts(draft) {
    const texts = { title: draft.title, day: draft.day, sport: draft.sport };
    if (CLOCK.test(draft.time || "")) texts.time = clockOfMinutes(Number(draft.time.slice(0, 2)) * 60 + Number(draft.time.slice(3)));
    if (draft.minutes) texts.minutes = String(draft.minutes);
    if (draft.distance_km) texts.distance = inputText("distance", draft.distance_km * 1000);
    return texts;
  }

  // Fill what the AI proposed, only where the athlete has not touched the field.
  function apply(draft) {
    const kind = CARD_KIND[draft.kind] || draft.kind;
    if (!calendar && CALENDAR_KINDS.includes(kind)) return 0; // not for a shared view
    if (!card.manual && kind !== card.kind) setKind(kind, false);
    let filled = 0;
    for (const tag of draft.tags || []) {
      addTag(tag, true);
      filled += 1;
    }
    for (const name of ["body_part", "side", "timing", "illness", "since"]) {
      const value = draft[name];
      const field = card.form.querySelector(`[name="${name}"]`);
      if (!value || !field || card.touched.has(name) || field.value) continue;
      field.value = value;
      if (name !== "since") mark(name);
      filled += 1;
    }
    if (draft.affects_movement && !card.touched.has("affects_movement")) {
      card.form.querySelector("[name=affects_movement]").checked = true;
      mark("affects_movement");
      filled += 1;
    }
    if (kind === "session" && !card.tenseTouched) {
      setTense(draft.kind === "workout", true);
      filled += 1;
    }
    for (const [name, value] of Object.entries(calendarTexts(draft))) {
      const field = card.form.querySelector(`[name="${name}"]`);
      // The day the screen is on is only a default: the words win over it.
      if (!value || !field || card.touched.has(name) || (field.value && name !== "day")) continue;
      field.value = value;
      mark(name);
      filled += 1;
    }
    return filled;
  }

  async function ask(text, hint, mine) {
    box.say(t("The AI coach is reading it…"));
    let reply = null;
    try {
      reply = await Promise.race([post("diary/draft", { text, day, ...(hint ? { hint } : {}) }), wait(AI_WAIT_MS)]);
    } catch {
      reply = null;
    }
    if (!card || card.token !== mine) return; // saved, cancelled or asked again meanwhile
    const draft = reply?.data?.draft;
    if (!draft) {
      const state = reply?.data?.state;
      if (state === "budget" || state === "off") greyOut(state);
      box.say(
        state === "budget"
          ? t("The AI coach reached its monthly limit. Fill it in yourself.")
          : t("The AI coach could not read it. Fill it in yourself."),
      );
      return;
    }
    const filled = apply(draft);
    keepCard();
    box.say(filled ? t("The AI coach filled in {n}. Check it, then save.", { n: number(filled) }) : t("Nothing to fill in. Check it, then save."));
  }

  // The card on the screen, not filled in yet.
  function drawCard(sports, { kind, planned, manual }) {
    counter += 1;
    cardHost.innerHTML = cardHtml(choices, pattern, sports, id, calendar, more, kinds);
    card = { form: cardHost.querySelector("form"), token: counter, kind, planned, manual, tenseTouched: false, touched: new Set() };
    const { form: cf } = card;
    const dayField = cf.querySelector('[name="day"]');
    if (dayField) dayField.value = day;
    const noteDate = cf.querySelector('[name="note_date"]');
    if (noteDate) noteDate.value = day;
    for (const button of cf.querySelectorAll("[data-tag-choice]")) button.addEventListener("click", () => addTag(button.dataset.tagChoice, false));
    setKind(kind, manual);
    cf.addEventListener("change", (event) => {
      if (!event.target.name) return;
      card.touched.add(event.target.name);
      if (event.target.name === "day") tenseOfDay();
    });
    for (const button of cf.querySelectorAll("[data-say-kind]")) button.addEventListener("click", () => setKind(button.dataset.sayKind, true));
    for (const button of cf.querySelectorAll("[data-say-tense]")) {
      button.addEventListener("click", () => {
        card.tenseTouched = true;
        setTense(button.dataset.sayTense === "planned", false);
      });
    }
    cf.querySelector("[data-say-cancel]").addEventListener("click", () => {
      box.say("");
      close(true);
    });
    cf.addEventListener("submit", (event) => {
      event.preventDefault();
      save();
    });
    // After the card's own listeners: they set what is kept.
    for (const type of ["input", "change", "click"]) cf.addEventListener(type, keepCard);
    cf.querySelector(`#${id}-card-title`).focus();
  }

  async function openCard(text, hint) {
    drawCard(await sportsLoaded, { kind: hint || "note", planned: !(day < today), manual: Boolean(hint) });
    keepCard();
    if (ai && text) ask(text, hint, card.token);
    else box.say(ai ? "" : t("No AI coach is set up, so nothing is filled in. You can still save it."));
  }

  // The calendar card's fields in the shapes the calendar's endpoints take, or a problem.
  function calendarValues(cf, { need }) {
    const value = (name) => cf.querySelector(`[name="${name}"]`).value.trim();
    const date = value("day");
    if (!date) return { problem: t("Choose a date."), field: "[name=day]" };
    const typed = value("time");
    const minutesOfDay = typed ? parseClock(typed) : null;
    if (typed && minutesOfDay === null) return { problem: t("Give the time like 07:30."), field: "[name=time]" };
    const time = minutesOfDay === null ? "" : `${String(Math.floor(minutesOfDay / 60)).padStart(2, "0")}:${String(minutesOfDay % 60).padStart(2, "0")}`;
    const out = { date, time, name: value("title"), sport: value("sport") };
    if (need.includes("title") && !out.name) return { problem: t("Give it a title."), field: "[name=title]" };
    if (need.includes("sport") && !out.sport) return { problem: t("Choose a sport."), field: "[name=sport]" };
    const minutes = typedNumber(value("minutes"), MINUTES);
    if (value("minutes") && (!isNum(minutes) || minutes <= 0)) return { problem: t("Fill in how many minutes."), field: "[name=minutes]" };
    if (need.includes("minutes") && !isNum(minutes)) return { problem: t("Fill in how many minutes."), field: "[name=minutes]" };
    out.minutes = isNum(minutes) ? Math.round(minutes) : null;
    const typedDistance = value("distance");
    const metres = fromInput("distance", typedDistance);
    if (typedDistance && (!isNum(metres) || metres < 0)) return { problem: inputQuestion("distance", typedDistance) || t("Give the distance as a number."), field: "[name=distance]" };
    out.km = isNum(metres) ? Math.round(metres) / 1000 : null;
    return out;
  }

  async function saveCalendar(cf, text) {
    const planned = card.kind === "session" && card.planned;
    const done = card.kind === "session" && !card.planned;
    const need = done ? ["sport", "minutes"] : card.kind === "race" ? ["title", "sport"] : ["title"];
    const got = calendarValues(cf, { need });
    if (got.problem) return { problem: got.problem, field: got.field };
    if (done) {
      const reply = await post("manual/activity", {
        date: got.date,
        time: got.time || null,
        sport: got.sport,
        name: got.name,
        minutes: got.minutes,
        distance_km: got.km,
      });
      const entry = reply.data.id;
      return { message: t("Saved: the activity is in your calendar."), undo: { label: t("Undo"), done: t("Removed again."), run: () => post("manual/undo", { id: entry }) } };
    }
    const body = { kind: planned ? "workout" : card.kind === "race" ? "race" : "other", name: got.name, date: got.date, start_time: got.time, notes: text.slice(0, 2000) };
    if (card.kind !== "calendar_note") body.sport = got.sport || null;
    if (planned && got.minutes) body.duration_min = got.minutes;
    if (card.kind === "race" && got.km) body.distance_km = got.km;
    const reply = await post("races", body);
    const audit = reply.data.audit_id;
    return {
      message: t("Saved: {name}.", { name: reply.data.race?.name || got.name }),
      undo: audit ? { label: t("Undo"), done: t("Removed again."), run: () => post("races/revert", { audit_id: audit }) } : null,
    };
  }

  async function save() {
    const cf = card.form;
    const error = (message, field) => {
      cf.querySelector("[data-say-error]").textContent = message;
      cf.querySelector(field || "button")?.focus();
    };
    cf.querySelector("[data-say-error]").textContent = "";
    const text = box.field.value.trim();
    const value = (name) => cf.querySelector(`[name="${name}"]`).value;
    try {
      if (card.kind === "note") {
        if (!text) return error(t("Write a few words first."), "button");
        const tags = [...cf.querySelectorAll("[data-tag][aria-pressed=true]")].map((b) => b.dataset.tag);
        const date = cf.querySelector('[name="note_date"]')?.value;
        const saved = await post("diary/note", { text, tags, ...(date && date !== today ? { date } : {}) });
        const noteId = saved.data?.id;
        done(
          t("Note saved."),
          tags.length && noteId
            ? { label: t("Undo tags"), done: t("Tags removed."), run: () => post("diary/note", { id: noteId, tags: [] }) }
            : null,
        );
      } else if (card.kind === "pain") {
        if (!value("body_part")) return error(t("Choose where it hurts."), "[name=body_part]");
        if (value("pain") === "") return error(t("Choose how much it hurts (0–10)."), "[name=pain]");
        const saved = await post("diary/injury", {
          body_part: value("body_part"),
          side: value("side") || "none",
          kind: "niggle",
          pain: Number(value("pain")),
          timing: value("timing") || null,
          affects_movement: cf.querySelector("[name=affects_movement]").checked,
          source_text: text || null,
          ...pattern.values(cf),
        });
        done(t("Logged: pain {n}/10.", { n: number(Number(value("pain"))) }), null, saved.data?.id);
      } else if (card.kind === "illness") {
        const choice = ILLNESSES.find(([k]) => k === value("illness"));
        if (!choice) return error(t("Choose what kind of ill."), "[name=illness]");
        const saved = await post("diary/injury", { kind: "illness", title: choice[1], ...(value("since") ? { date: value("since") } : {}), source_text: text || null });
        done(t("Logged: {title}.", { title: t(choice[1]) }), null, saved.data?.id);
      } else {
        const saved = await saveCalendar(cf, text);
        if (saved.problem) return error(saved.problem, saved.field);
        done(saved.message, saved.undo);
      }
    } catch (failure) {
      error(t("Not saved: {error}", { error: failure.message }));
    }
  }

  function done(message, undo, savedId) {
    box.field.value = "";
    dropForm(keep, keyName);
    box.say("");
    close(false);
    onSaved(message, undo, savedId);
  }
}
