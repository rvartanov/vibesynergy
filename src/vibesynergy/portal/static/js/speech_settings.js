// Settings → AI coach → Speech (#1047): talk to the AI coach and have its answer read aloud.
// Every choice is one tap or a list, so it saves at once, on this device only. The key of the paid
// service is the exception: it is typed, has its own Save button and goes to the server.
import { get, post } from "./api.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";
import { canListen, canRead, deviceListens, deviceReads, PACES, readAloud, readingId, saveSpeech, speechSettings, SPOKEN, stopReading, voicesFor } from "./speech.js";

const options = (choices, value) => choices.map(([id, text, off]) => `<option value="${esc(id)}"${id === value ? " selected" : ""}${off ? " disabled" : ""}>${esc(text)}</option>`).join("");

const field = (name, text, choices, value, { off = false, why = "" } = {}) => `<div class="settings-field"><label for="speech-${name}">${esc(text)}</label>
  <select class="btn" id="speech-${name}" name="${name}"${off ? " disabled" : ""}${why ? ` aria-describedby="speech-${name}-why"` : ""}>${options(choices, value)}</select>
  ${why ? `<p class="sub" id="speech-${name}-why">${esc(why)}</p>` : ""}</div>`;

export function speechSummary() {
  const now = speechSettings();
  if (!now.on) return t("Off");
  return now.read === "nobody" ? t("Talk, answers as text") : t("Talk and read aloud");
}

function keyHtml({ name, ready, own_key: own, coach_key: shared }) {
  const state = own ? t("Key saved") : shared ? t("Uses the key of your AI coach") : t("Not set");
  return `<details class="settings-field" name="speech-key" data-speech-key${ready ? "" : " open"}><summary><strong>${esc(t("Key for {name}", { name }))}</strong> <span class="sub">${esc(state)}</span></summary>
    <p class="sub">${esc(t("{name} bills listening and reading to your own account there, by use. A subscription to its chat app does not cover it. A key you save here is for speech only.", { name }))}</p>
    <label for="speech-key">${esc(t("API key"))}</label>
    <input class="btn" id="speech-key" type="password" autocomplete="off" spellcheck="false" placeholder="${esc(own ? t("Saved. Type a new one to replace it.") : t("Not set"))}">
    <div class="settings-save"><button class="btn" type="button" data-speech-key-save>${esc(t("Save key"))}</button>${own ? `<button class="btn" type="button" data-speech-key-clear>${esc(t("Remove key"))}</button>` : ""}</div>
  </details>`;
}

/** The models of the service for one kind of work; the recommended one stands first. */
function modelField(name, kind, text, { models = {}, recommended = {} }, value, { none = "", off = false, why = "" } = {}) {
  const others = (models[kind] || []).filter((id) => id !== recommended[kind]);
  if (value && value !== "off" && value !== recommended[kind] && !others.includes(value)) others.push(value);
  const first = recommended[kind] ? t("Recommended ({model})", { model: recommended[kind] }) : t("Recommended");
  return field(name, text, [["", first], ...others.map((id) => [id, id]), ...(none ? [["off", none]] : [])], value === recommended[kind] ? "" : value, { off, why });
}

function html(service) {
  const now = speechSettings();
  const { name } = service;
  const paid = now.read === "service";
  const voices = paid ? service.voices.map((v) => [v, v[0].toUpperCase() + v.slice(1)]) : [["", t("The device's own choice")], ...voicesFor().map((v) => [v.voiceURI, v.name])];
  const bare = !paid && voices.length === 1;
  const aloud = now.on && canRead();
  const theService = ["service", service.ready ? t("{name} (paid)", { name }) : t("{name} (paid): add a key below", { name }), !service.ready];
  const listens = now.listen === "service"
    ? t("Your recording goes to {name}, which turns it into text. VibeSynergy does not keep it.", { name })
    : deviceListens()
      ? t("Your browser turns your words into text. Its maker, such as Apple or Google, may get the sound for that. VibeSynergy does not get or keep it.")
      : t("This browser cannot listen. Use the microphone on your keyboard in the message field.");
  const reads = paid
    ? t("The text of the answer goes to {name}. You hear a computer voice, not a person.", { name })
    : deviceReads() ? "" : t("This browser cannot read aloud.");
  return `<p class="sub">${esc(t("Talk to your AI coach and hear its answer. This is for this device only."))}</p>
    <label class="check"><input type="checkbox" name="on"${now.on ? " checked" : ""}> <span>${esc(t("Use speech in the chat"))}</span></label>
    <div class="settings-grid">
      ${field("listen", t("Who listens"), [["device", t("This device")], theService], now.listen, {
        off: !now.on || (!canListen() && !service.ready),
        why: listens,
      })}
      ${now.listen === "service" ? modelField("listenModel", "listen", t("Model that writes down your words"), service, now.listenModel, { off: !now.on })
        + modelField("captionModel", "captions", t("Model that shows your words while you talk"), service, now.captionModel, { off: !now.on, none: t("None: only after the recording") }) : ""}
      ${field("read", t("Who reads aloud"), [["device", t("This device"), !deviceReads()], theService, ["nobody", t("Nobody, text only")]], now.read === "device" && !deviceReads() ? "nobody" : now.read, {
        off: !now.on || (!deviceReads() && !paid && !service.ready),
        why: reads,
      })}
      ${paid ? modelField("readModel", "read", t("Model that reads aloud"), service, now.readModel, { off: !now.on }) : ""}
      ${field("language", t("Language you speak"), SPOKEN.map(([id, text]) => [id, t(text)]), now.language, { off: !now.on })}
      ${field(paid ? "serviceVoice" : "voice", t("Voice"), voices, paid ? now.serviceVoice : now.voice, {
        off: !aloud || bare,
        why: aloud && bare ? t("This device shows no voices for this language.") : "",
      })}
      ${field("pace", t("Pace"), PACES.map(([id, text]) => [id, t(text)]), now.pace, { off: !aloud })}
    </div>
    <label class="check"><input type="checkbox" name="auto"${now.auto ? " checked" : ""}${aloud ? "" : " disabled"}> <span>${esc(t("Read the answer by itself when I asked by voice"))}</span></label>
    <p class="actions"><button class="btn" type="button" data-speech-try${aloud ? "" : " disabled"}>${esc(t("Hear an example"))}</button></p>
    ${keyHtml(service)}
    <p class="sub" role="status" aria-live="polite" data-speech-status></p>`;
}

export function speechCard(host, changed = () => {}) {
  let service = { name: t("Speech service"), ready: false, own_key: false, coach_key: false, voices: [] };
  const draw = () => {
    const name = host.contains(document.activeElement) ? document.activeElement.name : "";
    const typed = host.querySelector("#speech-key")?.value;
    const open = host.querySelector("[data-speech-key]")?.open;
    host.innerHTML = html(service);
    if (typed) host.querySelector("#speech-key").value = typed;
    if (open !== undefined) host.querySelector("[data-speech-key]").open = open;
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
  // The models come from the provider's own list, so they need the key.
  const loadModels = () => service.ready && get("speech/models").then(({ data }) => {
    service = { ...service, ...data };
    if (host.isConnected) draw();
  }, () => {});
  const key = async (path, body, done) => {
    try {
      const { data } = await post(path, body);
      service = data;
      loadModels();
      host.querySelector("#speech-key").value = "";
      draw();
      say(done);
    } catch (error) {
      say(t(error.message));
    }
  };
  host.addEventListener("click", (event) => {
    if (event.target.closest("[data-speech-key-clear]")) return key("speech/key/clear", {}, t("Key removed."));
    if (event.target.closest("[data-speech-key-save]")) {
      const input = host.querySelector("#speech-key");
      if (input.value.trim()) return key("speech/key", { value: input.value }, t("Saved."));
      say(t("Paste the key first."));
      return input.focus();
    }
    if (!event.target.closest("[data-speech-try]")) return;
    if (readingId() === "example") return stopReading();
    readAloud(t("Good that you are here. Today is a quiet day, with an easy ride of one hour."), "example", (problem) => say(problem || t("This device could not read it aloud.")));
  });
  // A browser may give its voices only later.
  if (deviceReads()) {
    const voices = () => {
      if (!host.isConnected) return speechSynthesis.removeEventListener?.("voiceschanged", voices);
      if (document.activeElement?.name !== "voice") draw();
    };
    speechSynthesis.addEventListener?.("voiceschanged", voices);
  }
  draw();
  // Without an answer the paid service stays greyed; the device itself works.
  get("speech").then(({ data }) => {
    service = data;
    if (host.isConnected) draw();
    return loadModels();
  }, () => {});
}
