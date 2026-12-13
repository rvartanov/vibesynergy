// Today's say-it box (#463): say what happened in your own words, or tap "I'm ill" or
// "Something hurts". The AI coach reads the words into a draft card (a note with tags, a
// complaint or an illness) that you check and save with one tap. The plain fields are there
// at once and the AI never holds them up: when it is slow, fails, or no AI coach is set up,
// the words stay and the fields are yours. Fields the AI filled carry a quiet mark with an
// accessible name. A pain score is never filled in: it stays empty until you choose it.
import { post } from "./api.js";
import { dropForm, keepForms } from "./dirty_forms.js";
import { esc, number } from "./format.js";
import { N, t } from "./i18n.js";
import { ILLNESSES, bindSayBox, sayBoxHtml } from "./say_box.js";

const KEEP = "today-say";
const AI_WAIT_MS = 20000; // after this the plain fields are all there is; a late answer is dropped
const SPARKLE =
  '<svg class="ds-i" xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z"/><path d="M20 3v4M22 5h-4M4 17v2M5 18H3"/></svg>';
const KINDS = [["note", N("Note")], ["pain", N("Something hurts")], ["illness", N("I'm ill")]];

const aiMark = () => `<span class="ai-mark" role="img" aria-label="${esc(t("Filled in by your AI coach"))}">${SPARKLE}</span>`;
const partName = (part) => t(part.replaceAll("_", " "));
const tagName = (tag) => t(tag.replaceAll("_", " "));
const wait = (ms) => new Promise((resolve) => setTimeout(() => resolve(null), ms));

function selectHtml(name, label, values, show = (v) => v) {
  return `<label>${esc(label)} <select class="btn" name="${name}"><option value="">–</option>${values
    .map((v) => `<option value="${esc(v)}">${esc(show(v))}</option>`)
    .join("")}</select></label>`;
}

function cardHtml(choices, pattern) {
  return `<form class="card say-card" data-say-card aria-labelledby="say-card-title">
      <h3 id="say-card-title" tabindex="-1">${esc(t("Check and save"))}</h3>
      <p class="actions" role="group" aria-label="${esc(t("What is this?"))}">${KINDS.map(
        ([kind, name]) => `<button class="btn" type="button" data-say-kind="${kind}" aria-pressed="false">${esc(t(name))}</button>`,
      ).join("")}</p>
      <div data-say-part="note">
        <p class="sub" data-say-tags-empty>${esc(t("No tags."))}</p>
        <p class="actions" role="group" aria-label="${esc(t("Tags"))}" data-say-tags></p>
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
 */
export function mountSay(host, { choices, today, ai, pattern, onSaved }) {
  host.innerHTML = `${sayBoxHtml({
    id: "say",
    attr: "data-say-box",
    today,
    label: t("Say what happened"),
    placeholder: t("e.g. Left calf stiff after the run, or: late flight, slept badly"),
    submit: t("Add"),
    keyName: "say-box",
    card: false,
    rows: 3,
  })}<div data-say-card-host></div>`;
  const form = host.querySelector("[data-say-box]");
  const cardHost = host.querySelector("[data-say-card-host]");
  let card = null; // { form, token, kind, manual, touched, filled }
  let counter = 0;

  const box = bindSayBox(form, {
    onIll: async ({ title, since }) => {
      await post("diary/injury", { kind: "illness", title, ...(since ? { date: since } : {}) });
      box.say("");
      onSaved(t("Logged: {title}.", { title: t(title) }), null);
    },
    onSubmit: (text) => openCard(text, null),
    onHurts: (text) => openCard(text, "pain"),
  });
  keepForms(host, KEEP);

  function close(focus) {
    card = null;
    cardHost.innerHTML = "";
    if (focus) box.field.focus();
  }

  function setKind(kind, manual) {
    card.kind = kind;
    if (manual) card.manual = true;
    for (const button of card.form.querySelectorAll("[data-say-kind]")) {
      button.setAttribute("aria-pressed", String(button.dataset.sayKind === kind));
    }
    for (const part of card.form.querySelectorAll("[data-say-part]")) part.hidden = part.dataset.sayPart !== kind;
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

  // Fill what the AI proposed, only where the athlete has not touched the field.
  function apply(draft) {
    if (!card.manual && draft.kind !== card.kind) setKind(draft.kind, false);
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
    return filled;
  }

  async function ask(text, hint, mine) {
    box.say(t("The AI coach is reading it…"));
    let reply = null;
    try {
      reply = await Promise.race([post("diary/draft", { text, ...(hint ? { hint } : {}) }), wait(AI_WAIT_MS)]);
    } catch {
      reply = null;
    }
    if (!card || card.token !== mine) return; // saved, cancelled or asked again meanwhile
    const draft = reply?.data?.draft;
    if (!draft) {
      box.say(
        reply?.data?.state === "budget"
          ? t("The AI coach reached its monthly limit. Fill it in yourself.")
          : t("The AI coach could not read it. Fill it in yourself."),
      );
      return;
    }
    const filled = apply(draft);
    box.say(filled ? t("The AI coach filled in {n}. Check it, then save.", { n: number(filled) }) : t("Nothing to fill in. Check it, then save."));
  }

  function openCard(text, hint) {
    counter += 1;
    cardHost.innerHTML = cardHtml(choices, pattern);
    card = { form: cardHost.querySelector("form"), token: counter, kind: "note", manual: Boolean(hint), touched: new Set() };
    setKind(hint || "note", Boolean(hint));
    const { form: cf } = card;
    cf.addEventListener("change", (event) => {
      if (event.target.name) card.touched.add(event.target.name);
    });
    for (const button of cf.querySelectorAll("[data-say-kind]")) button.addEventListener("click", () => setKind(button.dataset.sayKind, true));
    cf.querySelector("[data-say-cancel]").addEventListener("click", () => {
      box.say("");
      close(true);
    });
    cf.addEventListener("submit", (event) => {
      event.preventDefault();
      save();
    });
    cf.querySelector("#say-card-title").focus();
    if (ai && text) ask(text, hint, card.token);
    else box.say(ai ? "" : t("No AI coach is set up, so nothing is filled in. You can still save it."));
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
        const saved = await post("diary/note", { text, tags });
        const id = saved.data?.id;
        done(
          t("Note saved."),
          tags.length && id
            ? { label: t("Undo tags"), done: t("Tags removed."), run: () => post("diary/note", { id, tags: [] }) }
            : null,
        );
      } else if (card.kind === "pain") {
        if (!value("body_part")) return error(t("Choose where it hurts."), "[name=body_part]");
        if (value("pain") === "") return error(t("Choose how much it hurts (0–10)."), "[name=pain]");
        await post("diary/injury", {
          body_part: value("body_part"),
          side: value("side") || "none",
          kind: "niggle",
          pain: Number(value("pain")),
          timing: value("timing") || null,
          affects_movement: cf.querySelector("[name=affects_movement]").checked,
          source_text: text || null,
          ...pattern.values(cf),
        });
        done(t("Logged: pain {n}/10.", { n: number(Number(value("pain"))) }), null);
      } else {
        const choice = ILLNESSES.find(([k]) => k === value("illness"));
        if (!choice) return error(t("Choose what kind of ill."), "[name=illness]");
        await post("diary/injury", { kind: "illness", title: choice[1], ...(value("since") ? { date: value("since") } : {}), source_text: text || null });
        done(t("Logged: {title}.", { title: t(choice[1]) }), null);
      }
    } catch (failure) {
      error(t("Not saved: {error}", { error: failure.message }));
    }
  }

  function done(message, undo) {
    box.field.value = "";
    dropForm(KEEP, "say-box");
    box.say("");
    close(false);
    onSaved(message, undo);
  }
}
