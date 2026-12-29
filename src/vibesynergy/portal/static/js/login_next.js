// The page to open after logging in: always one of this portal's own.
export function pageAfterLogin(wanted, origin) {
  // The browser decides what an address means, so let it resolve first; and what goes back is
  // resolved once more by whoever opens it, so that must give the same page.
  try {
    const url = new URL(wanted || "/", origin);
    const page = url.pathname + url.search + url.hash;
    return wanted.startsWith("/") && url.origin === origin && new URL(page, origin).href === url.href
      ? page
      : "/";
  } catch {
    return "/";
  }
}
