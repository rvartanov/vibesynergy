// Speech in steps (#1047): you talk, the words come in the message field, the answer is read
// aloud. This device's own browser does both, free, unless you choose the paid service for one of
// them (speech_service.js). The choices stay on this device: another one has other voices and
// rights.
import { language, N } from "./i18n.js";
import { parseRich } from "./rich_text.js";
import { allowPlaying, canRecord, record, speak } from "./speech_service.js";

const KEY = "vibesynergy-speech";
export const PACES = [["0.85", N("Slow")], ["1", N("Normal")], ["1.2", N("Fast")]];
export const SPOKEN = [["auto", N("As the app")], ["en", "English"], ["nl", "Nederlands"]];
const DEFAULTS = { on: false, mode: "steps", listen: "device", read: "device", auto: true, language: "auto", pace: "1", voice: "", serviceVoice: "marin", listenModel: "", captionModel: "", readModel: "", liveModel: "", background: "5" };
// How many minutes a live conversation goes on when nobody sees the page; "" is until it is ended.
export const BACKGROUND = ["1", "5", "15", ""];
const TAGS = { nl: "nl-NL", en: "en-GB" };
const CHUNK = 200; // some browsers stop in a long text: it is read in pieces of whole sentences
const SERVICE_CHUNK = 500; // the first sound comes sooner than with the whole answer
const START_MS = 5000; // no sign of life after this: listening does not work here

/** What is stored, made whole: an unknown value is the default. */
export function cleanSpeech(value) {
  const v = value && typeof value === "object" ? value : {};
  // "" is the recommended model, also when that changes later.
  const model = (key) => (typeof v[key] === "string" && /^[\w.-]{1,64}$/.test(v[key]) ? v[key] : "");
  const one = (key, choices) => (choices.includes(v[key]) ? v[key] : DEFAULTS[key]);
  return {
    on: v.on === true,
    mode: one("mode", ["steps", "live"]),
    listen: one("listen", ["device", "service"]),
    read: one("read", ["device", "service", "nobody"]),
    auto: v.auto !== false,
    language: one("language", SPOKEN.map(([id]) => id)),
    pace: one("pace", PACES.map(([id]) => id)),
    voice: typeof v.voice === "string" ? v.voice : "",
    serviceVoice: typeof v.serviceVoice === "string" ? v.serviceVoice : DEFAULTS.serviceVoice,
    listenModel: model("listenModel"),
    captionModel: model("captionModel"),
    readModel: model("readModel"),
    liveModel: model("liveModel"),
    background: one("background", BACKGROUND),
  };
}

let unstored = null; // a private window keeps nothing: the choice holds until the page closes
export function speechSettings() {
  try {
    const kept = localStorage.getItem(KEY);
    if (kept) return cleanSpeech(JSON.parse(kept));
  } catch {
    // private window, or not ours
  }
  return cleanSpeech(unstored);
}

export function saveSpeech(change) {
  const next = cleanSpeech({ ...speechSettings(), ...change });
  unstored = next;
  try {
    localStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    // private window
  }
  window.dispatchEvent(new CustomEvent("speech-settings"));
  return next;
}

export const speechTag = (choice = speechSettings().language, app = language()) => TAGS[choice] || TAGS[app] || TAGS.en;

const Recognition = () => globalThis.SpeechRecognition || globalThis.webkitSpeechRecognition;
export const deviceListens = () => Boolean(Recognition());
export const deviceReads = () => Boolean(globalThis.speechSynthesis && globalThis.SpeechSynthesisUtterance);
/** Whether what is chosen here can listen, and read. */
export const canListen = () => (speechSettings().listen === "service" ? canRecord() : deviceListens());
export const canRead = () => {
  const { read } = speechSettings();
  return read === "service" || (read === "device" && deviceReads());
};

/** The coach's text as sentences to say: no marks of the card notation. */
export function speakable(text) {
  const doc = parseRich(text);
  const lines = [doc.title, ...doc.lead.map((i) => i.text), ...doc.sections.flatMap((s) => [s.head, ...s.items.map((i) => i.text)])];
  return lines
    .flatMap((line) => String(line || "").split("\n"))
    .map((line) => line.replaceAll("**", "").replace(/\[([^\]]+)\]\([^)]*\)/g, "$1").replace(/[`#*_|]+/g, " ").replace(/\s+/g, " ").trim())
    .filter(Boolean)
    .map((line) => (/[.!?:;…]$/.test(line) ? line : `${line}.`))
    .join(" ");
}

/** Pieces of whole sentences; a sentence that is longer by itself breaks at a space. */
export function pieces(text, max = CHUNK) {
  const out = [];
  let now = "";
  for (const sentence of text.match(/.+?(?:[.!?…](?=\s|$)|$)\s*/g) || []) {
    for (let rest = sentence.trim(); rest;) {
      const cut = rest.length > max ? rest.lastIndexOf(" ", max) : -1;
      const part = rest.length > max ? rest.slice(0, cut > 0 ? cut : max) : rest;
      if (now && now.length + part.length + 1 > max) {
        out.push(now);
        now = "";
      }
      now = now ? `${now} ${part}` : part;
      rest = rest.slice(part.length).trim();
    }
  }
  if (now) out.push(now);
  return out;
}

/** This device's voices for the spoken language. */
export function voicesFor(tag = speechTag()) {
  if (!deviceReads()) return [];
  const short = tag.slice(0, 2).toLowerCase();
  return speechSynthesis.getVoices().filter((v) => v.lang.toLowerCase().startsWith(short));
}

// --- reading aloud: one text at a time, wherever it was asked ---------------------------------

let reading = null; // {id, stop}
const changed = () => window.dispatchEvent(new CustomEvent("speech-reading", { detail: { id: reading?.id ?? null } }));
export const readingId = () => reading?.id ?? null;

export function stopReading() {
  if (!reading) return;
  const { stop } = reading;
  reading = null;
  stop();
  changed();
}

/** Read `text` aloud; `id` says whose it is. `failed(problem)` hears that it was not read, with
 * the service's own sentence when it has one. */
export function readAloud(text, id, failed = () => {}) {
  if (!canRead()) return failed("");
  const { pace, voice, read, serviceVoice, readModel } = speechSettings();
  const parts = pieces(speakable(text), read === "service" ? SERVICE_CHUNK : CHUNK);
  if (!parts.length) return undefined;
  const tag = speechTag();
  if (read === "service") {
    stopReading();
    const own = { id };
    reading = own;
    own.stop = speak(parts, { voice: serviceVoice, tag, pace: Number(pace), model: readModel }, (problem) => {
      if (reading !== own) return;
      reading = null;
      changed();
      if (problem) failed(problem === "player" ? "" : problem);
    });
    changed();
    return undefined;
  }
  const chosen = voicesFor(tag).find((v) => v.voiceURI === voice);
  const mine = { id, stop: () => speechSynthesis.cancel() };
  reading?.stop();
  reading = null;
  speechSynthesis.cancel(); // what another text left behind
  reading = mine;
  changed();
  const over = (bad) => {
    if (reading !== mine) return; // stopped, or another text took over
    reading = null;
    if (bad) speechSynthesis.cancel();
    changed();
    if (bad) failed("");
  };
  mine.parts = parts.map((part, n) => {
    const say = new SpeechSynthesisUtterance(part);
    say.lang = tag;
    say.rate = Number(pace);
    if (chosen) say.voice = chosen;
    say.onerror = () => over(true);
    if (n === parts.length - 1) say.onend = () => over(false);
    return say; // kept in `mine`: a browser may drop an utterance nobody holds, with its events
  });
  for (const say of mine.parts) speechSynthesis.speak(say);
  return undefined;
}

/** Inside a tap: a phone reads an answer that comes later only when a tap spoke before. */
export function allowReading() {
  if (!canRead() || reading) return;
  if (speechSettings().read === "service") return void allowPlaying();
  const silent = new SpeechSynthesisUtterance(" ");
  silent.volume = 0;
  speechSynthesis.speak(silent);
}

// --- listening --------------------------------------------------------------------------------

/** Listen until `stop()`, the browser's own end or an error. `words(text, final)` gets all that
 * was said so far; `end(problem)` comes once: "" (done), "denied", "broken", "silent" or a
 * sentence of the service. `busy()`: the listening is over, the words are on their way. */
export function listen({ words, end, busy = () => {}, tag = speechTag(), startMs = START_MS }) {
  const { listen: who, listenModel: model, captionModel } = speechSettings();
  if (who === "service") return record({ words, end, busy, tag, model, captionModel });
  let over = false;
  let alive = false;
  let heard = "";
  const finish = (problem) => {
    if (over) return;
    over = true;
    clearTimeout(timer);
    end(problem);
  };
  const ears = new (Recognition())();
  ears.lang = tag;
  ears.continuous = true;
  ears.interimResults = true;
  const awake = () => {
    alive = true;
  };
  ears.onaudiostart = awake;
  ears.onresult = (event) => {
    awake();
    if (over) return;
    const results = [...event.results];
    heard = results.map((r) => r[0].transcript.trim()).filter(Boolean).join(" ");
    words(heard, results.every((r) => r.isFinal));
  };
  ears.onerror = ({ error }) => {
    if (error === "aborted") return finish("");
    if (error === "not-allowed") return finish("denied");
    return finish(error === "no-speech" ? "silent" : "broken");
  };
  ears.onend = () => finish(heard || alive ? "" : "broken");
  const timer = setTimeout(() => {
    if (alive) return;
    finish("broken");
    ears.abort();
  }, startMs);
  try {
    ears.start();
  } catch {
    queueMicrotask(() => finish("broken"));
  }
  return {
    stop: () => ears.stop(),
    cancel: () => {
      finish("");
      ears.abort();
    },
  };
}
