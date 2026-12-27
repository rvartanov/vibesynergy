// A live conversation in the chat (#1048): the speech service listens and talks, the AI coach
// thinks. What you ask goes into the chat as your message, with everything the chat can do; the
// voice tells its answer. What is said stands on the screen while it is said. Costs run by the
// minute, so the time shows, and it ends by itself after a silence or at the monthly maximum.
import { post } from "./api.js";
import { t } from "./i18n.js";
import { pieces, speakable, speechSettings, speechTag } from "./speech.js";
import { gathered } from "./speech_service.js";

const QUIET_END_MS = 60_000; // without a word
const MUTED_MS = 1500; // a phone gives the microphone back a moment after you return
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
  const { liveModel: model, serviceVoice: voice, background } = speechSettings();
  const hiddenMs = background === "" ? Infinity : Number(background) * 60_000;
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
  let heardAt = Date.now(); // the last word
  let hiddenAt = document.hidden ? Date.now() : 0;
  let reportedAt = 0;
  let promised = 0; // the seconds the server heard that we still have
  let lost = false; // the device took the microphone, not you
  let fetching = false; // asking for the microphone again
  let clockTimer = 0;
  let peer = null;
  let channel = null;
  let sender = null;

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
  const listening = () => {
    if (microphone?.getAudioTracks()[0]?.enabled === false) return t("Your microphone is off");
    return lost ? t("Your device paused the microphone") : t("I am listening…");
  };
  // How long it still goes on when nobody says a word. Timers of a page that nobody sees run late
  // or not at all, so this counts by the clock, and the server keeps the same moment.
  const leftMs = () => {
    const now = Date.now();
    const quiet = answering || waiting.length ? (asked || now) + ANSWER_MAX_MS - now : heardAt + QUIET_END_MS - now;
    return Math.min(quiet, hiddenAt ? hiddenAt + hiddenMs - now : Infinity);
  };
  const send = (type, more = {}) => {
    if (channel?.readyState !== "open") return;
    channel.send(JSON.stringify({ type, event_id: `page_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`, ...more }));
  };
  const report = (ended = false) => {
    if (!id || !began) return;
    const now = (counted = seconds());
    reportedAt = Date.now();
    promised = Math.max(0, Math.ceil(leftMs() / 1000));
    // At the end the server makes sure of it when the service did not say so itself.
    post("speech/live/used", { id, seconds: now, hang_up: ended && !confirmed, over: ended && confirmed, stop_in: promised }, { keepalive: ended || document.hidden }).then(({ data }) => {
      left = data.left_s === null ? null : now + data.left_s; // another device may talk as well
    }, () => {});
  };
  const tick = () => {
    const now = seconds();
    time.textContent = t("{time} · about ${cost}", { time: clock(now), cost: ((now / 60) * perMinute).toFixed(2) });
    if (now - counted >= COUNT_S) report();
    if (left !== null && now >= left) finish(t("Live talking reached its monthly maximum. You can raise it in Settings."));
    else if (leftMs() <= 0) tooLong();
  };
  const tooLong = () => {
    if (answering || waiting.length) {
      if (Date.now() - asked > ANSWER_MAX_MS) return finish(t("The answer takes long. It comes in the chat."));
    }
    finish(hiddenAt ? t("The live conversation ended in the background. Tap the microphone to start again.") : "");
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
    heardAt = Date.now();
    // In the background the clock below may stand still: a word tells the server as well.
    const since = heardAt - reportedAt;
    if (since > COUNT_S * 1000 || (since > 3000 && promised < QUIET_END_MS / 2000)) report();
  };

  function drop(problem) {
    if (over) return;
    over = true;
    closing = true;
    clearInterval(clockTimer);
    report(true);
    microphone?.getTracks().forEach((track) => track.stop());
    peer?.close();
    audio.srcObject = null;
    window.removeEventListener("pagehide", leave);
    document.removeEventListener("visibilitychange", seen);
    panel.remove();
    end(problem);
  }
  let reason = "";
  function finish(problem = "") {
    if (closing) return;
    closing = true;
    reason = problem;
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

  const seen = () => {
    if (began && leftMs() <= 0) tick(); // it was over before you came back
    if (over || closing) return;
    hiddenAt = document.hidden ? Date.now() : 0;
    report();
    if (!document.hidden && lost) setTimeout(() => lost && !document.hidden && regain(), MUTED_MS);
  };

  // A phone can pause or end the microphone when another app comes in front. Say so, count it as
  // silence, and take the microphone again in this same conversation.
  const drawMicrophone = () => {
    const track = microphone.getAudioTracks()[0];
    mute.textContent = lost ? t("Turn the microphone on") : t("Microphone off");
    if (lost) mute.removeAttribute("aria-pressed");
    else mute.setAttribute("aria-pressed", String(!track.enabled));
    if (!answering && !closing) say(listening());
  };
  function follow(track) {
    const paused = (now) => () => {
      if (over || track !== microphone.getAudioTracks()[0]) return;
      lost = now;
      drawMicrophone();
    };
    track.addEventListener("mute", paused(true));
    track.addEventListener("ended", paused(true));
    track.addEventListener("unmute", paused(false));
  }
  async function regain() {
    if (fetching || closing) return;
    fetching = true;
    let fresh = null;
    try {
      fresh = await navigator.mediaDevices.getUserMedia({ audio: true });
      const [track] = fresh.getAudioTracks();
      const [before] = microphone.getAudioTracks();
      if (closing) throw new Error("over");
      track.enabled = before.enabled;
      await sender.replaceTrack(track);
      if (closing) throw new Error("over");
      microphone = fresh;
      before.stop();
      lost = track.muted;
      follow(track);
      drawMicrophone();
    } catch {
      fresh?.getTracks().forEach((track) => track.stop());
      if (!closing) say(t("The microphone did not come back. Tap the button to try again."));
    } finally {
      fetching = false;
    }
  }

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
    if (lost) return regain();
    const [track] = microphone.getAudioTracks();
    track.enabled = !track.enabled;
    drawMicrophone();
  });
  window.addEventListener("pagehide", leave);
  document.addEventListener("visibilitychange", seen);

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
    const [track] = microphone.getAudioTracks();
    follow(track);
    sender = peer.addTrack(track, microphone);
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
