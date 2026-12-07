// A tap on a push notification opens the page the notification is about (#262). On iOS
// (home-screen app) the service worker's `WindowClient.navigate()` to an address that only
// differs in the `#` part does not make the router draw it, and a cold start may open the
// last page. So the service worker does two things: it posts `{type: "open", url}` to the
// open window, and it leaves the target in Cache Storage for a page that was not listening
// (cold start, or woken up later). This file reads both and sets `location.hash` itself.
export const PENDING_CACHE = "vibesynergy-pending-open";
export const PENDING_URL = "/__pending-open";
export const PENDING_MAX_AGE_MS = 10 * 60_000;

/** The `#/…` route of a push address on this origin, or null (another site, another path). */
export function pushRoute(url, origin = location.origin) {
  try {
    const target = new URL(String(url), origin);
    if (target.origin !== origin || target.pathname !== "/" || !target.hash.startsWith("#/")) return null;
    return target.hash;
  } catch {
    return null;
  }
}

/** Go to the push's page; false when the address is not one of the portal's pages. */
export function openPushTarget(url, win = window) {
  const hash = pushRoute(url, win.location.origin);
  if (!hash) return false;
  if (win.location.hash !== hash) win.location.hash = hash;
  return true;
}

async function takePending(now = Date.now()) {
  if (typeof caches === "undefined") return null;
  try {
    const cache = await caches.open(PENDING_CACHE);
    const reply = await cache.match(PENDING_URL);
    if (!reply) return null;
    await cache.delete(PENDING_URL);
    const pending = await reply.json();
    return now - Number(pending.at) <= PENDING_MAX_AGE_MS ? String(pending.url) : null;
  } catch {
    return null;
  }
}

/** Open a target left by the service worker, if there is a fresh one. True when it did. */
export async function openPending() {
  const url = await takePending();
  return url ? openPushTarget(url) : false;
}

/** Listen for the service worker's message and for waking up with a target waiting. */
export function mountPushOpen() {
  navigator.serviceWorker?.addEventListener("message", (event) => {
    if (event.data?.type !== "open") return;
    openPushTarget(event.data.url);
    takePending(); // handled: the service worker's fallback must not navigate again
  });
  window.addEventListener("pageshow", openPending);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) openPending();
  });
}
