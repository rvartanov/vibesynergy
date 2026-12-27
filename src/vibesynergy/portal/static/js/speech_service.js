// Speech by a paid service (#1047), chosen per device in Settings → AI coach → Speech. This module
// records and plays; the server calls the service with its key (coach_runner/speech.py) and keeps
// nothing of the sound or the text.
import { t } from "./i18n.js";

const WRITE = { "x-vibesynergy": "portal" };
const KINDS = ["audio/webm", "audio/mp4", "audio/ogg"];

export const canRecord = () => Boolean(navigator.mediaDevices?.getUserMedia && globalThis.MediaRecorder);

async function ask(path, options) {
  let reply;
  try {
    reply = await fetch(`api/speech/${path}`, { method: "POST", cache: "no-store", ...options });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error(t("The speech service could not be reached."));
  }
  if (reply.ok) return reply;
  const body = await reply.json().catch(() => ({}));
  throw new Error(t(body.error || "The speech service could not do this."));
}

/** The words while someone talks, over a connection of its own. They are a first sketch: the
 * recording says what was really said, so a failure here stops nothing. Returns `{text, close}`. */
function captions(stream, { tag, model, words }) {
  if (!globalThis.RTCPeerConnection) return { text: () => "", close: () => {} };
  const peer = new RTCPeerConnection();
  const parts = new Map(); // one per piece of talk, in the order they came
  const text = () => [...parts.values()].map((part) => part.trim()).filter(Boolean).join(" ");
  const channel = peer.createDataChannel("oai-events");
  channel.onmessage = ({ data }) => {
    const { type, item_id: id, delta, transcript } = JSON.parse(data);
    if (type === "conversation.item.input_audio_transcription.delta") parts.set(id, (parts.get(id) || "") + delta);
    else if (type === "conversation.item.input_audio_transcription.completed") parts.set(id, transcript);
    else return;
    words(text(), false);
  };
  (async () => {
    stream.getAudioTracks().forEach((track) => peer.addTrack(track, stream));
    await peer.setLocalDescription(await peer.createOffer());
    await gathered(peer);
    const reply = await ask("captions", { body: JSON.stringify({ sdp: peer.localDescription.sdp, language: tag.slice(0, 2), model }), headers: { ...WRITE, "content-type": "application/json" } });
    const { data } = await reply.json();
    if (peer.signalingState !== "closed") await peer.setRemoteDescription({ type: "answer", sdp: data.sdp });
  })().catch(() => {});
  return { text, close: () => peer.close() };
}

/** Wait until the browser knows its own addresses, two seconds at most. */
export function gathered(peer) {
  if (peer.iceGatheringState === "complete") return Promise.resolve();
  return new Promise((resolve) => {
    setTimeout(resolve, 2000);
    peer.addEventListener("icegatheringstatechange", () => peer.iceGatheringState === "complete" && resolve());
  });
}

/** Record until `stop()`, then hear the words. As `listen` in speech.js: `words(text, final)`
 * and once `end(problem)`; a problem of the service is its own sentence. `busy()` says that the
 * recording is over and the words are on their way. `captionModel` "off": no words before that. */
export function record({ words, end, busy, tag, model = "", captionModel = "" }) {
  const away = new AbortController();
  let over = false;
  let stopped = false;
  let recorder = null;
  let stream = null;
  let sketch = null;
  const quiet = () => {
    stream?.getTracks().forEach((track) => track.stop());
    sketch?.close();
  };
  const finish = (problem) => {
    quiet();
    if (over) return;
    over = true;
    end(problem);
  };
  const written = async (blob) => {
    if (over) return;
    busy();
    try {
      const reply = await ask(`listen?${new URLSearchParams({ language: tag.slice(0, 2), model })}`, { body: blob, headers: { ...WRITE, "content-type": blob.type }, signal: away.signal });
      const text = (await reply.json()).data.text;
      if (over) return;
      if (text) words(text, true);
      finish(text || sketch?.text() ? "" : "silent");
    } catch (error) {
      finish(over || !sketch?.text() ? error.message : ""); // the sketch stays: he checks it
    }
  };
  navigator.mediaDevices.getUserMedia({ audio: true }).then(
    (given) => {
      stream = given;
      if (over || stopped) return finish("");
      const kind = KINDS.find((k) => MediaRecorder.isTypeSupported(k));
      recorder = new MediaRecorder(stream, kind ? { mimeType: kind } : {});
      const heard = [];
      recorder.ondataavailable = ({ data }) => heard.push(data);
      recorder.onerror = () => finish("broken");
      recorder.onstop = () => {
        quiet();
        written(new Blob(heard, { type: recorder.mimeType || kind || "" }));
      };
      if (captionModel !== "off") sketch = captions(stream, { tag, model: captionModel, words: (text) => !over && !stopped && words(text, false) });
      return recorder.start();
    },
  ).catch((error) => finish(error.name === "NotAllowedError" ? "denied" : "broken"));
  return {
    stop: () => {
      stopped = true;
      if (recorder?.state === "recording") recorder.stop();
    },
    cancel: () => {
      finish("");
      away.abort();
      if (recorder?.state === "recording") recorder.stop();
    },
  };
}

// One player: a phone lets the element play later that played inside a tap before.
let player = null;
const theirs = () => (player ||= new Audio());

/** Inside a tap: play nothing, so that an answer may play when it comes. */
export function allowPlaying() {
  const silence = new Uint8Array(44 + 800);
  const view = new DataView(silence.buffer);
  silence.set(new TextEncoder().encode("RIFF____WAVEfmt "));
  view.setUint32(4, 36 + 800, true);
  [[16, 16, 4], [20, 1, 2], [22, 1, 2], [24, 8000, 4], [28, 16000, 4], [32, 2, 2], [34, 16, 2], [40, 800, 4]].forEach(([at, value, size]) => (size === 4 ? view.setUint32(at, value, true) : view.setUint16(at, value, true)));
  silence.set(new TextEncoder().encode("data"), 36);
  play(new Blob([silence], { type: "audio/wav" }), 1).catch(() => {});
}

function play(blob, rate) {
  const audio = theirs();
  const address = URL.createObjectURL(blob);
  audio.src = address;
  audio.playbackRate = rate;
  return new Promise((resolve, reject) => {
    audio.onended = resolve;
    audio.onerror = () => reject(new Error("player"));
    audio.play().catch(reject);
  }).finally(() => URL.revokeObjectURL(address));
}

/** Read the pieces one after the other; the next one is fetched while one plays. `over(problem)`
 * comes once at the end, not after the returned `stop()`. */
export function speak(parts, { voice, tag, pace, model = "" }, over) {
  const away = new AbortController();
  const fetched = (text) => ask("read", { body: JSON.stringify({ text, voice, language: tag.slice(0, 2), model }), headers: { ...WRITE, "content-type": "application/json" }, signal: away.signal }).then((r) => r.blob());
  const next = (n) => {
    const sound = n < parts.length ? fetched(parts[n]) : null;
    sound?.catch(() => {}); // heard when its turn comes
    return sound;
  };
  (async () => {
    let sound = next(0);
    for (let n = 0; sound; n += 1) {
      const blob = await sound;
      if (away.signal.aborted) return;
      sound = next(n + 1);
      await play(blob, pace);
      if (away.signal.aborted) return;
    }
    over("");
  })().catch((error) => {
    if (away.signal.aborted) return;
    away.abort();
    // "" stands for no sentence of the service: the player was not allowed or failed.
    over(error.name === "Error" && error.message !== "player" ? error.message : "player");
  });
  return () => {
    away.abort();
    player?.pause();
  };
}
