// Where a sign-in button may send the browser (RunSynergy's link #166, the AI providers #399).
// Only an https sign-in address (or one on this portal) is followed: the server checks it too,
// this keeps a bad answer from sending the browser anywhere else.
export function signInUrl(value, origin) {
  if (!value) return null;
  try {
    const url = new URL(String(value || ""), origin);
    if (url.username || url.password) return null;
    if (url.protocol === "https:" || url.origin === origin) return url.href;
  } catch {
    // not an address
  }
  return null;
}
