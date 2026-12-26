// Settings → AI coach → Speech (#1047): talk to the AI coach and have its answer read aloud.
// Every choice is one tap or a list, so it saves at once, on this device only.
import { esc } from "./format.js";
import { t } from "./i18n.js";
import { canListen, canRead, PACES, readAloud, readingId, saveSpeech, speechSettings, SPOKEN, stopReading, voicesFor } from "./speech.js";

const options = (choices, value) => choices.map(([id, text]) => `<option value="${esc(id)}"${id === value ? " selected" : ""}>${esc(text)}</option>`).join("");

const field = (name, text, choices, value, { off = false, why = "" } = {}) => `<div class="settings-field"><label for="speech-${name}">${esc(text)}</label>
  <select class="btn" id="speech-${name}" name="${name}"${off ? " disabled" : ""}${why ? ` aria-describedby="speech-${name}-why"` : ""}>${options(choices, value)}</select>
  ${why ? `<p class="sub" id="speech-${name}-why">${esc(why)}</p>` : ""}</div>`;

export function speechSummary() {
  const now = speechSettings();
  if (!now.on) return t("Off");
  return now.read === "device" ? t("Talk and read aloud") : t("Talk, answers as text");
}

function html() {
  const now = speechSettings();
  const read = canRead();
  const voices = voicesFor();
  const aloud = now.on && read && now.read === "device";
  return `<p class="sub">${esc(t("Talk to your AI coach and hear its answer. This is for this device only."))}</p>
    <label class="check"><input type="checkbox" name="on"${now.on ? " checked" : ""}> <span>${esc(t("Use speech in the chat"))}</span></label>
    <div class="settings-grid">
      ${field("listen", t("Who listens"), [["device", t("This device")]], "device", {
        off: !now.on || !canListen(),
        why: canListen()
          ? t("Your browser turns your words into text. Its maker, such as Apple or Google, may get the sound for that. VibeSynergy does not get or keep it.")
          : t("This browser cannot listen. Use the microphone on your keyboard in the message field."),
      })}
      ${field("read", t("Who reads aloud"), [["device", t("This device")], ["nobody", t("Nobody, text only")]], read ? now.read : "nobody", {
        off: !now.on || !read,
        why: read ? "" : t("This browser cannot read aloud."),
      })}
      ${field("language", t("Language you speak"), SPOKEN.map(([id, text]) => [id, t(text)]), now.language, { off: !now.on })}
      ${field("voice", t("Voice"), [["", t("The device's own choice")], ...voices.map((v) => [v.voiceURI, v.name])], now.voice, {
        off: !aloud || !voices.length,
        why: aloud && !voices.length ? t("This device shows no voices for this language.") : "",
      })}
      ${field("pace", t("Pace"), PACES.map(([id, text]) => [id, t(text)]), now.pace, { off: !aloud })}
    </div>
    <label class="check"><input type="checkbox" name="auto"${now.auto ? " checked" : ""}${aloud ? "" : " disabled"}> <span>${esc(t("Read the answer by itself when I asked by voice"))}</span></label>
    <p class="actions"><button class="btn" type="button" data-speech-try${aloud ? "" : " disabled"}>${esc(t("Hear an example"))}</button></p>
    <p class="sub" role="status" aria-live="polite" data-speech-status></p>`;
}

export function speechCard(host, changed = () => {}) {
  const draw = () => {
    const name = host.contains(document.activeElement) ? document.activeElement.name : "";
    host.innerHTML = html();
    if (name) host.querySelector(`[name="${name}"]`)?.focus();
  };
  const say = (text) => {
    host.querySelector("[data-speech-status]").textContent = text;
  };
  host.addEventListener("change", ({ target }) => {
    if (!target.name) return;
    stopReading();
    // A voice belongs to a language: with another one the device chooses again.
    saveSpeech({ [target.name]: target.type === "checkbox" ? target.checked : target.value, ...(target.name === "language" ? { voice: "" } : {}) });
    draw();
    say(t("Saved on this device."));
    changed();
  });
  host.addEventListener("click", (event) => {
    if (!event.target.closest("[data-speech-try]")) return;
    if (readingId() === "example") return stopReading();
    readAloud(t("Good that you are here. Today is a quiet day, with an easy ride of one hour."), "example", () => say(t("This device could not read it aloud.")));
  });
  // A browser may give its voices only later.
  if (canRead()) {
    const voices = () => {
      if (!host.isConnected) return speechSynthesis.removeEventListener?.("voiceschanged", voices);
      if (document.activeElement?.name !== "voice") draw();
    };
    speechSynthesis.addEventListener?.("voiceschanged", voices);
  }
  draw();
}
