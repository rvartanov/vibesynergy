// Speech in a chat window (#1047): the microphone next to the message field and "Read aloud"
// under an answer. Off until it is chosen in Settings → AI coach → Speech.
import { ICONS, iconSvg } from "./ds_icons.js";
import { N, t } from "./i18n.js";
import { canLive, startLive } from "./speech_live.js";
import { allowReading, canListen, canRead, listen, readAloud, readingId, speechSettings, stopReading } from "./speech.js";

// Lucide shapes (ISC licence) the design system's set does not have yet.
ICONS.mic ||= '<path d="M12 19v3M19 10v2a7 7 0 0 1-14 0v-2"/><rect x="9" y="2" width="6" height="13" rx="3"/>';

const KEYBOARD = N("Listening does not work here. Tap the message field and use the microphone on your keyboard.");
const PROBLEMS = {
  denied: N("The microphone is not allowed here. Allow it in the settings of your browser or phone."),
  broken: KEYBOARD,
  silent: N("I heard nothing. Tap the microphone and try again."),
};

const canBeRead = (message) => message.role !== "user" && message.status === "done" && Boolean(message.text?.trim());

/** "Read aloud" under an answer, or nothing. */
export function readButton(message) {
  if (!speechSettings().on || !canRead() || !canBeRead(message)) return null;
  const row = document.createElement("p");
  row.className = "chat-read";
  const button = document.createElement("button");
  button.type = "button";
  button.className = "btn small";
  button.dataset.chatRead = String(message.id);
  label(button);
  row.append(button);
  return row;
}

function label(button) {
  button.textContent = readingId() === button.dataset.chatRead ? t("Stop reading") : t("Read aloud");
}

/** Bind speech to one chat window. Returns `{sent, answered, leave}`: a message goes, its
 * answer came, the window closes. */
export function bindSpeech({ root, input, host, log, say, keep, messageText, liveHost, session, ask, agent }) {
  let ears = null;
  let live = null; // a live conversation (#1048)
  let spoken = false; // the message in the field was said, not typed
  let wanted = false; // its answer is read aloud when it comes
  const button = document.createElement("button");
  button.type = "button";
  button.className = "btn chat-mic";
  button.innerHTML = iconSvg("mic");
  host.append(button);

  const draw = () => {
    host.hidden = !speechSettings().on;
    button.setAttribute("aria-pressed", String(Boolean(ears || live)));
    button.setAttribute("aria-label", speechSettings().mode === "live" ? t("Talk live") : t("Talk"));
  };
  const setting = () => {
    draw();
    if (!speechSettings().on) leave();
  };

  function talkLive() {
    stopReading();
    if (!canLive()) return say(t("Live talking does not work in this browser."));
    if (agent()) return say(t("Live talking needs the AI coach inside the app. Your own AI agent answers here."));
    say("");
    const own = startLive({
      host: liveHost,
      session,
      ask,
      end: (problem) => {
        if (live !== own) return;
        live = null;
        draw();
        say(PROBLEMS[problem] ? t(PROBLEMS[problem]) : problem);
      },
    });
    live = own;
    draw();
  }
  function start() {
    if (speechSettings().mode === "live") return talkLive();
    stopReading();
    if (!canListen()) {
      say(t(KEYBOARD));
      input.focus();
      return;
    }
    const before = input.value.trimEnd();
    say(t("I am listening… Tap the microphone again when you are done."));
    const own = listen({
      words: (text) => {
        input.value = [before, text].filter(Boolean).join(" ");
        spoken = true;
        keep(input.value);
        input.scrollTop = input.scrollHeight;
      },
      busy: () => say(t("Writing down what you said…")),
      end: (problem) => {
        if (ears !== own) return;
        ears = null;
        draw();
        if (problem) say(PROBLEMS[problem] ? t(PROBLEMS[problem]) : problem);
        else say(input.value.trim() ? t("Check the text, then send it.") : "");
      },
    });
    ears = own;
    draw();
  }
  // Without a word: the message goes, you type, or the window closes.
  function quiet() {
    const own = ears;
    ears = null;
    own?.cancel();
    draw();
    return Boolean(own);
  }
  function leave() {
    quiet();
    live?.leave();
    wanted = false;
    stopReading();
  }

  button.addEventListener("click", () => (live ? live.stop() : ears ? ears.stop() : start()));
  input.addEventListener("input", () => {
    if (quiet()) say("");
    if (!input.value.trim()) spoken = false;
  });
  log.addEventListener("click", (event) => {
    const read = event.target.closest?.("[data-chat-read]");
    if (!read) return;
    if (readingId() === read.dataset.chatRead) stopReading();
    else aloud(read.dataset.chatRead);
  });
  function aloud(id) {
    const text = messageText(id);
    if (text) readAloud(text, id, (problem) => say(problem || t("This device could not read it aloud.")));
  }
  let aloudHere = false;
  const relabel = () => {
    root.querySelectorAll("[data-chat-read]").forEach(label);
    const now = Boolean(readingId() && messageText(readingId()));
    if (now) say(t("I am reading the answer aloud…"));
    else if (aloudHere) say("");
    aloudHere = now;
  };
  const hidden = () => {
    if (!document.hidden) return;
    if (speechSettings().listen === "service") ears?.stop(); // what was said is still written down
    else if (quiet()) say("");
  };
  window.addEventListener("speech-reading", relabel);
  window.addEventListener("speech-settings", setting);
  document.addEventListener("visibilitychange", hidden);
  draw();

  return {
    // Called inside the tap on Send, which is what lets a phone read the answer later.
    sending: () => {
      quiet();
      const { on, auto } = speechSettings();
      wanted = on && spoken && auto && canRead();
      if (wanted) allowReading();
    },
    sent: () => {
      spoken = false;
    },
    answered: (message) => {
      live?.answered(message);
      const now = wanted;
      wanted = false;
      if (now && message && canBeRead(message)) readAloud(message.text, String(message.id), (problem) => say(problem || t("Tap “Read aloud” under the answer to hear it.")));
    },
    // The chat was read again after a broken connection: `message` is an answer that is ready.
    reloaded: (message) => {
      live?.answered(message, true);
      if (wanted && message) {
        wanted = false;
        if (canBeRead(message)) readAloud(message.text, String(message.id), (problem) => say(problem || t("Tap “Read aloud” under the answer to hear it.")));
      }
    },
    leave,
    destroy: () => {
      leave();
      window.removeEventListener("speech-reading", relabel);
      window.removeEventListener("speech-settings", setting);
      document.removeEventListener("visibilitychange", hidden);
    },
  };
}
