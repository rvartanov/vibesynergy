// VibeSynergy's service worker: an offline page and push notifications. When a page
// can't be loaded because the connection (or Tailscale) is down, it shows a short notice
// instead of the browser's error, which tries the same address again. Nothing else is cached: data and API answers always come
// from the server, so nothing personal lands in the browser's cache. A push message (an
// alert, encrypted for this browser) becomes a notification; tapping it opens the portal.
const CACHE = "vibesynergy-offline-v2";
const OFFLINE = "/static/offline.html";
const OFFLINE_SCRIPT = "/static/offline.js"; // looks whether the server is back (#1177)
// Where a tapped notification's page waits for a page that is not listening yet (#262).
// session_state.js (PENDING_CACHE) deletes this cache on logout and when a session is revoked (#677).
const PENDING = "vibesynergy-pending-open";
const PENDING_URL = "/__pending-open";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll([OFFLINE, OFFLINE_SCRIPT])).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((key) => key !== CACHE && key !== PENDING).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  if (new URL(event.request.url).pathname === OFFLINE_SCRIPT) {
    event.respondWith(caches.match(OFFLINE_SCRIPT).then((kept) => kept || fetch(event.request)));
    return;
  }
  if (event.request.mode !== "navigate") return; // pages only; never API calls or assets
  event.respondWith(fetch(event.request).catch(() => caches.match(OFFLINE)));
});

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = { body: event.data ? event.data.text() : "" };
  }
  event.waitUntil(
    self.registration.showNotification(data.title || "VibeSynergy", {
      body: data.body || "",
      icon: "/static/brand/icon-192.png",
      badge: "/static/brand/icon-192.png",
      data: { url: data.url || "/" },
      // One notification per tag (a new version of the day's advice replaces the old one).
      ...(data.tag ? { tag: data.tag, renotify: true } : {}),
    }),
  );
});

// Tapping a notification opens its own page (#262). `WindowClient.navigate()` to an address
// that only differs after the `#` is unreliable on iOS, so the open window gets a message
// and sets its own address; the target also waits in Cache Storage for a cold start. Only
// when the page has not picked it up shortly after, `navigate()` is tried.
async function rememberTarget(url) {
  const cache = await caches.open(PENDING);
  await cache.put(PENDING_URL, new Response(JSON.stringify({ url, at: Date.now() })));
}

async function stillPending() {
  const cache = await caches.open(PENDING);
  return Boolean(await cache.match(PENDING_URL));
}

async function openTarget(event) {
  // The server sends the canonical address (#117); a window already open there is reused.
  // This app may be installed on another of the portal's names: the same page, here. Only
  // the page (`/#/…`) is taken over from another origin, never its address.
  let target = new URL(event.notification.data?.url || "/", self.location.origin);
  if (target.origin !== self.location.origin) {
    const page = target.pathname === "/" && target.hash.startsWith("#/") ? target.hash : "";
    target = new URL(`/${page}`, self.location.origin);
  }
  const url = target.href;
  await rememberTarget(url).catch(() => {});
  const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  const open = windows.find((w) => w.url.startsWith(self.location.origin));
  if (!open) return self.clients.openWindow(url);
  open.postMessage({ type: "open", url });
  try {
    await open.focus();
  } catch {
    // some browsers refuse; the message still arrives
  }
  await new Promise((done) => setTimeout(done, 1500));
  if (await stillPending().catch(() => false)) {
    try {
      await open.navigate(url);
    } catch {
      // not supported here; the waiting target is read when the page wakes up
    }
  }
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(openTarget(event));
});
