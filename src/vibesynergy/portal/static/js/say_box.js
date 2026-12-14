// The say-it box (#461, #463): one text box for the AI coach with two chips, "I'm ill" (a
// choice saves at once) and "Something hurts". Health → Complaints sends the words to the
// AI coach's chat; Today turns them into a draft to save with one tap (today_say.js). Both use
// this markup and these bindings, so the two places stay one component.
import { esc } from "./format.js";
import { N, t } from "./i18n.js";

// The quick "I'm ill" choices: the stored title is the English word, shown translated.
export const ILLNESSES = [["cold", N("Cold")], ["fever", N("Fever")], ["stomach", N("Stomach")], ["other", N("Other illness")]];

/**
 * The box: a text field, the submit button and the two chips (`chips: false`: no chips, as in
 * Quick add, where the sentence itself says it). `id` is the prefix of the ids
 * and `attr` the data attribute that names the form (`data-complaint-ask`, `data-say-box`).
 * `status` is the polite live region for messages; it exists before any text is put in it.
 */
export function sayBoxHtml({ id, attr, today, label, placeholder, submit, keyName = id, card = true, rows = 2, chips = true }) {
  const ill = !chips
    ? ""
    : `
        <button class="btn" type="button" data-ill-open aria-expanded="false" aria-controls="${id}-ill">${esc(t("I'm ill"))}</button>
        <button class="btn" type="button" data-hurts>${esc(t("Something hurts"))}</button>`;
  const choices = !chips
    ? ""
    : `
      <div id="${id}-ill" class="complaint-ill" data-ill hidden>
        <p class="actions" role="group" aria-label="${esc(t("What kind of ill?"))}">${ILLNESSES.map(([k, name]) => `<button class="btn" type="button" data-ill-choice="${k}">${esc(t(name))}</button>`).join("")}</p>
        <label>${esc(t("Since"))} <input class="btn" type="date" name="since" value="${esc(today)}" max="${esc(today)}"></label>
      </div>`;
  return `<form class="${card ? "card " : ""}complaint-ask" ${attr} data-keep data-dirty-key="${esc(keyName)}" aria-label="${esc(label)}">
      <label class="visually-hidden" for="${id}-text">${esc(label)}</label>
      <textarea class="btn wide" id="${id}-text" name="text" rows="${rows}" maxlength="4000" placeholder="${esc(placeholder)}"></textarea>
      <p class="actions"><button class="btn primary" type="submit">${esc(submit)}</button>${ill}</p>${choices}
      <p class="sub" role="status" aria-live="polite" data-say-status></p>
    </form>`;
}

/**
 * Wire the box. `onSubmit(text)` gets the trimmed words (an empty box is answered here),
 * `onIll({ key, title, since })` a tap on one of the illnesses (it may throw: the message
 * shows) and `onHurts(text)` the "Something hurts" chip (default: focus the text field).
 * Returns the parts a page needs.
 */
export function bindSayBox(form, { onSubmit, onIll, onHurts }) {
  const status = form.querySelector("[data-say-status]");
  const ill = form.querySelector("[data-ill]") || document.createElement("div");
  const opener = form.querySelector("[data-ill-open]") || document.createElement("button");
  const field = form.querySelector("[name=text]");
  const say = (text, error = false) => {
    status.classList.toggle("error-text", error);
    status.textContent = text;
  };
  opener.addEventListener("click", () => {
    ill.hidden = !ill.hidden;
    opener.setAttribute("aria-expanded", String(!ill.hidden));
    if (!ill.hidden) ill.querySelector("[data-ill-choice]").focus();
  });
  form.querySelector("[data-hurts]")?.addEventListener("click", () => (onHurts ? onHurts(field.value.trim()) : field.focus()));
  for (const button of ill.querySelectorAll("[data-ill-choice]")) {
    button.addEventListener("click", async () => {
      const choice = ILLNESSES.find(([k]) => k === button.dataset.illChoice);
      say(t("Saving…"));
      try {
        const since = form.querySelector("[name=since]").value;
        await onIll({ key: choice[0], title: choice[1], since });
        ill.hidden = true;
        opener.setAttribute("aria-expanded", "false");
      } catch (error) {
        say(t("Not saved: {error}", { error: error.message }), true);
      }
    });
  }
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = field.value.trim();
    if (!text) {
      say(t("Write a few words first."), true);
      field.focus();
      return;
    }
    say("");
    await onSubmit(text);
  });
  return { field, say, ill, opener };
}
