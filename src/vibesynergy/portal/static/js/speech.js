// Speech in steps (#1047): you talk, the words come in the message field, the answer is read
// aloud. Both are done by this device's own browser, so nothing here goes to VibeSynergy or
// costs money. The choices stay on this device: another one has other voices and rights.
import { language, N } from "./i18n.js";
import { parseRich } from "./rich_text.js";

const KEY = "vibesynergy-speech";
export const PACES = [["0.85", N("Slow")], ["1", N("Normal")], ["1.2", N("Fast")]];
export const SPOKEN = [["auto", N("As the app")], ["en", "English"], ["nl", "Nederlands"]];
const DEFAULTS = { on: false, read: "device", auto: true, language: "auto", pace: "1", voice: "" };
const TAGS = { nl: "nl-NL", en: "en-GB" };
const CHUNK = 200; // some browsers stop in a long text: it is read in pieces of whole sentences
const START_MS = 5000; // no sign of life after this: listening does not work here

/** What is stored, made whole: an unknown value is the default. */
export function cleanSpeech(value) {
  const v = value && typeof value === "object" ? value : {};
  const one = (key, choices) => (choices.includes(v[key]) ? v[key] : DEFAULTS[key]);
  return {
    on: v.on === true,
    read: one("read", ["device", "nobody"]),
    auto: v.auto !== false,
    language: one("language", SPOKEN.map(([id]) => id)),
    pace: one("pace", PACES.map(([id]) => id)),
    voice: typeof v.voice === "string" ? v.voice : "",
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
export const canListen = () => Boolean(Recognition());
export const canRead = () => Boolean(globalThis.speechSynthesis && globalThis.SpeechSynthesisUtterance);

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
  if (!canRead()) return [];
  const short = tag.slice(0, 2).toLowerCase();
  return speechSynthesis.getVoices().filter((v) => v.lang.toLowerCase().startsWith(short));
}

// --- reading aloud: one text at a time, wherever it was asked ---------------------------------

let reading = null; // {id}
const changed = () => window.dispatchEvent(new CustomEvent("speech-reading", { detail: { id: reading?.id ?? null } }));
export const readingId = () => reading?.id ?? null;

export function stopReading() {
  if (!reading) return;
  reading = null;
  speechSynthesis.cancel();
  changed();
}

/** Read `text` aloud; `id` says whose it is. `failed` hears that this device did not read. */
export function readAloud(text, id, failed = () => {}) {
  if (!canRead()) return failed();
  const parts = pieces(speakable(text));
  if (!parts.length) return undefined;
  const { pace, voice } = speechSettings();
  const tag = speechTag();
  const chosen = voicesFor(tag).find((v) => v.voiceURI === voice);
  const mine = { id };
  reading = null;
  speechSynthesis.cancel(); // what another text left behind
  reading = mine;
  changed();
  const over = (bad) => {
    if (reading !== mine) return; // stopped, or another text took over
    reading = null;
    if (bad) speechSynthesis.cancel();
    changed();
    if (bad) failed();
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
  const silent = new SpeechSynthesisUtterance(" ");
  silent.volume = 0;
  speechSynthesis.speak(silent);
}

// --- listening --------------------------------------------------------------------------------

/** Listen until `stop()`, the browser's own end or an error. `words(text, final)` gets all that
 * was said so far; `end(problem)` comes once: "" (done), "denied", "broken" or "silent". */
export function listen({ words, end, tag = speechTag(), startMs = START_MS }) {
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
