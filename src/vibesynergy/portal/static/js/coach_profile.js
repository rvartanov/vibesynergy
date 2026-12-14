// Settings → AI coach → Your AI coach: the AI coach's profile (#468). A card with the chosen profile, Change (the
// ready-made profiles; choosing saves at once) and Customise (the text with an explicit Save,
// humour and strictness that save at once, and Reset to the ready-made text).
import { get, post, put } from "./api.js";
import { esc } from "./format.js";
import { N, t } from "./i18n.js";

export const HUMOUR = [["profile", N("As the profile says")], ["none", N("None")], ["little", N("A little")], ["often", N("Often")]];
export const STRICTNESS = [["profile", N("As the profile says")], ["gentle", N("Gentle")], ["balanced", N("Balanced")], ["strict", N("Strict")]];

const select = (name, id, choices, value) =>
  `<select class="btn" name="${name}" id="${id}">${choices.map(([key, label]) => `<option value="${esc(key)}"${key === value ? " selected" : ""}>${esc(t(label))}</option>`).join("")}</select>`;

function cardHtml(state) {
  const chosen = state.profiles.find((p) => p.slug === state.chosen);
  const current = chosen
    ? `<p><strong>${esc(chosen.name)}</strong>${chosen.custom ? ` <span class="sub">${esc(t("Your own version"))}</span>` : ""}</p>
       <p class="sub">${esc(chosen.line)}</p>`
    : `<p class="sub">${esc(t("No profile chosen. Pick one that fits how you like to be coached."))}</p>`;
  return `<h3 id="coach-profile-title" class="settings-subhead">${esc(t("Profile"))}</h3>
    <div data-profile-current>${current}</div>
    <div class="memory-actions">
      <button class="btn" type="button" data-profile-change aria-expanded="false" aria-controls="coach-profile-change">${esc(t("Change"))}</button>
      <button class="btn" type="button" data-profile-customise aria-expanded="false" aria-controls="coach-profile-customise"${chosen ? "" : ` disabled aria-describedby="coach-profile-customise-why"`}>${esc(t("Customise"))}</button>
    </div>
    ${chosen ? "" : `<p class="sub" id="coach-profile-customise-why">${esc(t("Choose a profile first to customise it."))}</p>`}
    <fieldset class="settings-fieldset" id="coach-profile-change" hidden>
      <legend class="sub">${esc(t("Choose a profile"))}</legend>
      ${state.profiles.map((p) => `<label class="check"><input type="radio" name="profile" value="${esc(p.slug)}"${p.slug === state.chosen ? " checked" : ""}> <span><strong>${esc(p.name)}</strong> <span class="sub">${esc(p.line)}</span></span></label>`).join("")}
      <label class="check"><input type="radio" name="profile" value=""${state.chosen ? "" : " checked"}> <span>${esc(t("No profile"))}</span></label>
    </fieldset>
    <div id="coach-profile-customise" hidden>
      ${chosen ? `<div class="settings-field settings-wide"><label for="coach-profile-text">${esc(t("Profile text"))}</label>
        <textarea class="btn" id="coach-profile-text" name="text" rows="10" maxlength="6000">${esc(chosen.custom_text ?? chosen.text)}</textarea></div>
        <div class="settings-grid">
          <div class="settings-field"><label for="coach-humour">${esc(t("Humour"))}</label>${select("humour", "coach-humour", HUMOUR, state.humour)}</div>
          <div class="settings-field"><label for="coach-strictness">${esc(t("Strictness"))}</label>${select("strictness", "coach-strictness", STRICTNESS, state.strictness)}</div>
        </div>
        <div class="memory-actions">
          <button class="btn" type="button" data-profile-save>${esc(t("Save"))}</button>
          <button class="btn" type="button" data-profile-reset${chosen.custom ? "" : ` disabled aria-describedby="coach-profile-reset-why"`}>${esc(t("Reset to ready-made"))}</button>
        </div>
        ${chosen.custom ? "" : `<p class="sub" id="coach-profile-reset-why">${esc(t("This is already the ready-made text."))}</p>`}` : ""}
    </div>
    <p class="sub" data-status role="status" aria-live="polite"></p>`;
}

// `onPolicy(version, payload)` tells the page the policy has a new version (its own autosave needs it).
export async function profileCard(root, stale, onPolicy) {
  const lang = document.documentElement.lang === "en" ? "en" : "nl";
  let state = (await get("coach/profiles", { lang })).data;
  if (stale() || !root.isConnected) return;
  const open = { change: false, customise: false };
  const draw = (focus) => {
    root.innerHTML = cardHtml(state);
    root.setAttribute("aria-labelledby", "coach-profile-title"); // only once the title exists
    for (const [key, id] of [["change", "coach-profile-change"], ["customise", "coach-profile-customise"]]) {
      root.querySelector(`#${id}`).hidden = !open[key];
      root.querySelector(`[data-profile-${key}]`).setAttribute("aria-expanded", String(open[key]));
    }
    if (focus) root.querySelector(focus)?.focus();
  };
  const status = (text, error = false) => {
    const el = root.querySelector("[data-status]");
    el.textContent = text;
    el.classList.toggle("error-text", error);
  };
  const reload = async () => {
    state = (await get("coach/profiles", { lang })).data;
    const policy = (await get("coach")).data.policy;
    onPolicy?.(policy.version, policy.active?.payload || {});
  };
  const run = async (work, focus) => {
    try {
      await work();
      await reload();
      draw(focus);
      status(t("Saved."));
    } catch {
      status(t("Couldn't save. Check your connection and try again."), true);
    }
  };
  draw();
  root.addEventListener("click", (event) => {
    const toggle = event.target.closest("[data-profile-change], [data-profile-customise]");
    if (toggle) {
      const key = toggle.hasAttribute("data-profile-change") ? "change" : "customise";
      open[key] = !open[key];
      draw();
      return;
    }
    const chosen = state.chosen;
    if (event.target.closest("[data-profile-save]")) {
      const text = root.querySelector('[name="text"]').value;
      run(() => put("coach/profile/custom", { profile: chosen, text }), "[data-profile-customise]");
    } else if (event.target.closest("[data-profile-reset]")) {
      run(() => put("coach/profile/custom", { profile: chosen, reset: true }), "[data-profile-customise]");
    }
  });
  root.addEventListener("change", (event) => {
    const input = event.target;
    if (input.name === "profile") run(() => post("coach/policy", { profile: input.value }), "[data-profile-change]");
    else if (input.name === "humour" || input.name === "strictness") run(() => post("coach/policy", { [input.name]: input.value }));
  });
}
