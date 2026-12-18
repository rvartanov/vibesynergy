// What the browser keeps for one signed-in athlete (#677): unsaved drafts (sessionStorage) and
// the target of a tapped notification (Cache Storage, written by sw.js). It is theirs until it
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
    if (last !== null && last !== next) clearSessionBound({ storage: store, caches: null });
    store.setItem(LAST, next);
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
 * Remove every draft (of any athlete) and the pending notification target. `storage` and
 * `caches` are for tests; a null `caches` leaves Cache Storage alone.
 */
export async function clearSessionBound({ storage, caches = globalThis.caches } = {}) {
  const store = storageOf(storage);
  try {
    const keys = [];
    for (let index = 0; index < store.length; index += 1) keys.push(store.key(index));
    for (const key of keys) if (key?.startsWith(DRAFT_PREFIX)) store.removeItem(key);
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
