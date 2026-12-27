// A live conversation in the chat (#1048): the speech service listens and talks, the AI coach
// thinks. What you ask goes into the chat as your message, with everything the chat can do; the
// voice tells its answer. What is said stands on the screen while it is said. Costs run by the
// minute, so the time shows, and it ends by itself after a silence or at the monthly maximum.
import { post } from "./api.js";
import { t } from "./i18n.js";
import { pieces, speakable, speechSettings, speechTag } from "./speech.js";
import { gathered } from "./speech_service.js";

const QUIET_END_MS = 60_000; // without a word
const HIDDEN_END_MS = 60_000; // the screen is locked or another app is open: nobody sees that it runs
const ANSWER_MAX_MS = 5 * 60_000; // an answer that takes longer is read in the chat
const HEARD_MS = 700; // the last words of a question come a little after the hand-over
const HEARD_MAX_MS = 6000;
const COUNT_S = 15; // how often the server hears how long it lasts
const CLOSE_MS = 5000; // how long we wait for the service's own goodbye
const PART = 700; // characters of an answer handed over at once: well under its limit

export const canLive = () => Boolean(globalThis.RTCPeerConnection && navigator.mediaDevices?.getUserMedia);

const el = (tag, className, text = "") => Object.assign(document.createElement(tag), { className, textContent: text });
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
export const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;

/** What was said, as lines per speaker. `said(who, text)` adds words; `question()` gives what
 * the athlete said since the last question. */
export function captionLines() {
  const lines = [];
  let taken = 0; // characters of the athlete's words that already went to the AI coach
  let back = ""; // a question that could not go yet
  const mine = () => lines.filter((line) => line.who === "you").map((line) => line.text).join("\n");
  return {
    lines,
    said(who, text) {
      const last = lines.at(-1);
      if (last?.who === who) last.text += text;
      else lines.push({ who, text: text.trimStart() });
    },
    length: () => mine().length,
    fresh: () => Boolean(back || mine().slice(taken).trim()),
    question() {
      const all = mine();
      const text = `${back} ${all.slice(taken)}`.replace(/\s+/g, " ").trim();
      taken = all.length;
      back = "";
      return text;
    },
    again(text) {
      back = text;
    },
  };
}

/** Start a conversation. `host`: where its panel comes. `ask(text)`: put a question in the chat;
 * gives "answer" (it comes through `answered`), "elsewhere" (somebody else answers later), "busy"
 * or "failed". `end(problem)`: it is over; the problem is a sentence, or "denied". */
export function startLive({ host, session = null, ask, end }) {
  const { liveModel: model, serviceVoice: voice } = speechSettings();
  const heard = captionLines();
  const waiting = []; // hand-overs the AI coach still has to answer
  let answering = null; // the hand-over whose answer comes next
  let asked = 0; // when that question went
  let id = "";
  let left = null;
  let perMinute = 0;
  let began = 0;
  let billed = 0;
  let counted = 0;
  let over = false;
  let closing = false;
  let microphone = null;
  let posting = false; // the service is making the conversation: it exists before we know it
  let confirmed = false; // the service said that it is over
  let quietTimer = 0;
  let hiddenTimer = 0;
  let clockTimer = 0;
  let peer = null;
  let channel = null;

  // Made inside the tap, which is what lets a phone play the voice.
  const audio = new Audio();
  audio.autoplay = true;

  const panel = el("section", "chat-live");
  panel.setAttribute("aria-label", t("Live conversation"));
  const top = el("p", "chat-live-top");
  const status = el("strong", "", t("Connecting…"));
  status.setAttribute("role", "status");
  const time = el("span", "sub");
  top.append(status, time);
  const words = el("div", "chat-live-words");
  words.tabIndex = 0;
  words.setAttribute("role", "log");
  words.setAttribute("aria-live", "off"); // it is already heard
  words.setAttribute("aria-label", t("What is said"));
  const buttons = el("div", "chat-live-buttons");
  const mute = el("button", "btn", t("Microphone off"));
  const hear = el("button", "btn", t("Turn the sound on"));
  const stop = el("button", "btn primary", t("End the conversation"));
  for (const button of [mute, hear, stop]) button.type = "button";
  mute.setAttribute("aria-pressed", "false");
  mute.disabled = true;
  hear.hidden = true;
  buttons.append(mute, hear, stop);
  panel.append(top, words, buttons);
  host.append(panel);

  const seconds = () => (began ? Math.max(billed, Math.ceil((Date.now() - began) / 1000)) : 0);
  const say = (text) => {
    if (status.textContent !== text) status.textContent = text;
  };
  const listening = () => (microphone?.getAudioTracks()[0]?.enabled === false ? t("Your microphone is off") : t("I am listening…"));
  const send = (type, more = {}) => {
    if (channel?.readyState !== "open") return;
    channel.send(JSON.stringify({ type, event_id: `page_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`, ...more }));
  };
  const report = (ended = false) => {
    if (!id || !began) return;
    const now = (counted = seconds());
    // At the end the server makes sure of it when the service did not say so itself.
    post("speech/live/used", { id, seconds: now, hang_up: ended && !confirmed }, { keepalive: ended }).then(({ data }) => {
      left = data.left_s === null ? null : now + data.left_s; // another device may talk as well
    }, () => {});
  };
  const tick = () => {
    const now = seconds();
    time.textContent = t("{time} · about ${cost}", { time: clock(now), cost: ((now / 60) * perMinute).toFixed(2) });
    if (now - counted >= COUNT_S) report();
    if (left !== null && now >= left) finish(t("Live talking reached its monthly maximum. You can raise it in Settings."));
  };
  const drawWords = () => {
    while (words.children.length < heard.lines.length) {
      const { who } = heard.lines[words.children.length];
      const line = el("p", `chat-live-line${who === "you" ? " mine" : ""}`);
      line.append(el("strong", "", who === "you" ? t("You") : t("AI coach")), document.createTextNode(""));
      words.append(line);
    }
    const last = heard.lines.length - 1;
    if (last >= 0) words.children[last].lastChild.nodeValue = ` ${heard.lines[last].text}`;
    words.scrollTop = words.scrollHeight;
  };
  // Somebody talks, or the AI coach is still at work: this is no silence.
  const alive = () => {
    clearTimeout(quietTimer);
    if (!closing) quietTimer = setTimeout(() => {
      if (!answering && !waiting.length) finish("");
      else if (asked && Date.now() - asked > ANSWER_MAX_MS) finish(t("The answer takes long. It comes in the chat."));
      else alive();
    }, QUIET_END_MS);
  };

  function drop(problem) {
    if (over) return;
    over = true;
    closing = true;
    clearTimeout(quietTimer);
    clearTimeout(hiddenTimer);
    clearInterval(clockTimer);
    report(true);
    microphone?.getTracks().forEach((track) => track.stop());
    peer?.close();
    audio.srcObject = null;
    window.removeEventListener("pagehide", leave);
    document.removeEventListener("visibilitychange", hidden);
    panel.remove();
    end(problem);
  }
  let reason = "";
  function finish(problem = "") {
    if (closing) return;
    closing = true;
    reason = problem;
    clearTimeout(quietTimer);
    microphone?.getTracks().forEach((track) => track.stop());
    if (channel?.readyState !== "open" && !posting) return drop(problem);
    say(t("Ending…"));
    send("session.close"); // not open yet: it goes when it opens
    setTimeout(() => drop(problem), CLOSE_MS);
  }
  const leave = () => {
    if (channel?.readyState === "open") send("session.close");
    drop("");
  };

  const hidden = () => {
    clearTimeout(hiddenTimer);
    if (document.hidden) hiddenTimer = setTimeout(() => finish(""), HIDDEN_END_MS);
  };

  // The service says only that there is a question; the question itself is in what we heard.
  async function handOver(delegation) {
    const until = Date.now() + HEARD_MAX_MS;
    for (let before = -1; (before !== heard.length() || !heard.fresh()) && Date.now() < until; ) {
      before = heard.length();
      await wait(HEARD_MS);
    }
    if (closing) return;
    waiting.push(delegation);
    next();
  }
  async function next() {
    if (answering || !waiting.length || closing) return;
    answering = waiting.shift();
    const now = answering;
    const text = heard.question();
    if (!text) {
      // Handed over twice, or nothing was understood: no word about it, the voice just goes on.
      send("session.thinking.append", { delegation_id: now, content: "" });
      return settle(now);
    }
    asked = Date.now();
    say(t("The AI coach is thinking…"));
    const how = await ask(text);
    if (how === "answer" || answering !== now) return;
    if (how === "busy") {
      // An answer to something else is still coming: this question follows it.
      heard.again(text);
      waiting.unshift(now);
      answering = null;
      return;
    }
    tell(now, how === "elsewhere" ? t("The question is in the chat. The answer comes on the screen later.") : t("The AI coach could not take the question. What is wrong stands on the screen."));
    settle(now);
  }
  function settle(delegation) {
    if (answering === delegation) answering = null;
    asked = 0;
    if (!closing) say(listening());
    alive();
    next();
  }
  function tell(delegation, text, type = "session.commentary.append") {
    for (const content of pieces(text, PART)) send(type, { delegation_id: delegation, content });
  }

  function hearEvent(event) {
    if (over) return;
    if (event.type === "session.started") {
      mute.disabled = false;
      say(listening());
      alive();
    } else if (event.type === "session.input_transcript.delta" || event.type === "session.output_transcript.delta") {
      const you = event.type === "session.input_transcript.delta";
      heard.said(you ? "you" : "coach", event.delta || "");
      drawWords();
      if (!answering && !closing) say(you ? listening() : t("The AI coach is talking"));
      alive();
    } else if (event.type === "session.delegation.created") {
      alive();
      handOver(event.delegation.id);
    } else if (event.type === "session.usage.updated") {
      billed = Math.max(billed, Math.ceil(event.usage?.seconds || 0));
    } else if (event.type === "session.closed") {
      confirmed = true;
      billed = Math.max(billed, Math.ceil(event.usage?.seconds || 0));
      drop(reason || (["connection_lost", "content"].includes(event.reason) ? t("The live conversation stopped. Tap the microphone to start again.") : ""));
    } else if (event.type === "error") {
      console.warn("Live conversation:", event.error?.code || event.error?.type || "error");
      if (!closing) say(t("Something went wrong with the voice. The answer stands on the screen."));
    }
  }

  stop.addEventListener("click", () => finish(""));
  hear.addEventListener("click", () => audio.play().then(() => { hear.hidden = true; }, () => {}));
  mute.addEventListener("click", () => {
    const [track] = microphone.getAudioTracks();
    track.enabled = !track.enabled;
    mute.setAttribute("aria-pressed", String(!track.enabled));
    if (!answering) say(listening());
  });
  window.addEventListener("pagehide", leave);
  document.addEventListener("visibilitychange", hidden);

  (async () => {
    try {
      microphone = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (error) {
      return drop(error.name === "NotAllowedError" ? "denied" : t("No microphone was found."));
    }
    if (closing) return microphone.getTracks().forEach((track) => track.stop());
    peer = new RTCPeerConnection();
    peer.addEventListener("track", ({ track }) => {
      audio.srcObject = new MediaStream([track]);
      audio.play().catch(() => { hear.hidden = false; });
    });
    peer.addEventListener("connectionstatechange", () => {
      if (peer.connectionState === "failed") drop(t("The live conversation stopped. Tap the microphone to start again."));
    });
    for (const track of microphone.getAudioTracks()) peer.addTrack(track, microphone);
    channel = peer.createDataChannel("oai-events");
    channel.addEventListener("message", ({ data }) => hearEvent(JSON.parse(data)));
    channel.addEventListener("open", () => closing && send("session.close"));
    channel.addEventListener("close", () => drop(reason || t("The live conversation stopped. Tap the microphone to start again.")));
    try {
      await peer.setLocalDescription(await peer.createOffer());
      await gathered(peer);
      if (closing) return;
      posting = true;
      const { data } = await post("speech/live", { sdp: peer.localDescription.sdp, language: speechTag().slice(0, 2), model, voice, ...(session ? { session_id: session } : {}) });
      id = data.id;
      began = Date.now();
      if (over) return report(true);
      left = data.left_s;
      perMinute = data.usd_per_minute;
      tick();
      clockTimer = setInterval(tick, 1000);
      alive();
      await peer.setRemoteDescription({ type: "answer", sdp: data.sdp });
      posting = false;
    } catch (error) {
      posting = false;
      drop(t(error.message || "The speech service could not be reached."));
    }
  })();

  return {
    stop: () => finish(""),
    leave,
    /** An answer in this chat is ready: tell it, or let the voice know it when it was typed.
     * `again`: the chat was read again, so it only counts for a question that still waits. */
    answered(message, again = false) {
      if (over || (again && !answering && !waiting.length)) return;
      const done = message?.status === "done" && message.text?.trim();
      const now = answering;
      const text = done ? speakable(message.text) || t("The answer stands on the screen.") : t("The AI coach could not answer. What is wrong stands on the screen.");
      if (now) tell(now, text);
      else if (done) tell(null, text, "session.thinking.append");
      settle(now);
    },
  };
}
