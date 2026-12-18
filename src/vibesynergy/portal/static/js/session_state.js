// What the browser keeps for one signed-in athlete (#677): unsaved drafts (sessionStorage), the
// unsent chat text (localStorage) and the target of a tapped notification (Cache Storage, written by sw.js). It is theirs until it
// is saved, discarded, or the athlete logs out or the session is revoked.
//
// - Every draft key starts with `vs:draft:<athlete>:`, so another athlete signing in on the
//   same tab never sees it, and a reload or a new sign-in by the same athlete keeps it.
// - `clearSessionBound()` is the one owner of cleanup. It runs on an explicit logout, "Log out
//   everywhere" and when the portal sees that its session was revoked (api.js). It is not run
//   by a reload, a network error or a session that only expired.
export const DRAFT_PREFIX = "vs:draft:";
// Where sw.js keeps a tapped notification's page until a window picks it up.
export const PENDING_CACHE = "vibesynergy-pending-open";
const LAST = "vs:athlete";
// Draft keys from before the athlete prefix: carried over once, so an update loses nothing.
const LEGACY = [["vibesynergy-unsaved:", ""], ["vs-workout-draft:", "vs-workout-draft:"]];
// chat.js keeps what you typed and did not send in localStorage, one per chat session.
const CHAT_DRAFT = "vibesynergy-chat-draft";

function keysOf(store) {
  const keys = [];
  for (let index = 0; index < store.length; index += 1) keys.push(store.key(index));
  return keys;
}

let athlete = "local";

function storageOf(storage) {
  return storage ?? globalThis.sessionStorage;
}

/** Who is signed in, from the portal's meta (`athlete`: an opaque id; "local" without a login). */
export function setAthlete(id, storage) {
  const next = id === undefined || id === null || id === "" ? "local" : String(id);
  const store = storageOf(storage);
  try {
    const last = store.getItem(LAST);
    // A different athlete on this tab: what the last one left is gone before anything draws.
    if (last !== null && last !== next) clearSessionBound({ storage: store, local: storage ? null : undefined, caches: null });
    store.setItem(LAST, next);
    for (const key of keysOf(store)) {
      const legacy = LEGACY.find(([prefix]) => key?.startsWith(prefix));
      if (!legacy) continue;
      store.setItem(`${DRAFT_PREFIX}${next}:${legacy[1]}${key.slice(legacy[0].length)}`, store.getItem(key));
      store.removeItem(key);
    }
  } catch {
    // private mode: keys still carry the athlete, only the sweep is skipped
  }
  athlete = next;
}

export function currentAthlete() {
  return athlete;
}

/** The storage key of the draft `key` for the signed-in athlete. */
export function draftKey(key) {
  return `${DRAFT_PREFIX}${athlete}:${key}`;
}

/**
 * Remove every draft (of any athlete), the unsent chat text and the pending notification
 * target. `storage`, `local` and `caches` are for tests; a null `caches` leaves Cache Storage
 * alone, and a given `storage` without `local` leaves localStorage alone.
 */
export async function clearSessionBound({ storage, local, caches = globalThis.caches } = {}) {
  try {
    const store = storageOf(storage);
    for (const key of keysOf(store)) if (key?.startsWith(DRAFT_PREFIX)) store.removeItem(key);
  } catch {
    // nothing kept
  }
  try {
    const device = local ?? (storage ? null : globalThis.localStorage);
    for (const key of device ? keysOf(device) : []) if (key?.startsWith(CHAT_DRAFT)) device.removeItem(key);
  } catch {
    // nothing kept
  }
  if (!caches) return;
  try {
    await caches.delete(PENDING_CACHE);
  } catch {
    // no Cache Storage here (an insecure context)
  }
}
