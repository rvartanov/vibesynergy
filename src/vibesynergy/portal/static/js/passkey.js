// Passkeys in the browser (#405): Face ID, a fingerprint or the device's PIN instead of the
// password and its second step. Shared by the login page and Settings → Account, so the
// conversions and the messages live in one place. The server sends the WebAuthn options as
// JSON with base64url; the browser wants ArrayBuffers, and back again for the answer.
import { N } from "./i18n.js";

// Why the passkey button is greyed out (rule 9), or null when passkeys can be used here.
export function passkeyBlocker() {
  if (!window.isSecureContext) return N("Passkeys need the portal's https address. Open the portal there to use one.");
  if (!window.PublicKeyCredential || !navigator.credentials) return N("This browser cannot use passkeys. Log in with your password.");
  return null;
}

// Does the browser offer passkeys in the address field's suggestions (conditional UI)?
export async function passkeyAutofill() {
  try {
    return !passkeyBlocker() && Boolean(await window.PublicKeyCredential.isConditionalMediationAvailable?.());
  } catch {
    return false;
  }
}

function decode(text) {
  const base64 = text.replace(/-/g, "+").replace(/_/g, "/");
  const binary = atob(base64 + "=".repeat((4 - (base64.length % 4)) % 4));
  return Uint8Array.from(binary, (c) => c.charCodeAt(0)).buffer;
}

function encode(buffer) {
  if (!buffer) return undefined;
  let binary = "";
  for (const byte of new Uint8Array(buffer)) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

const descriptors = (list) => list?.map((item) => ({ ...item, id: decode(item.id) }));

export async function createPasskey(options) {
  const key = options.publicKey;
  const credential = await navigator.credentials.create({
    publicKey: {
      ...key,
      challenge: decode(key.challenge),
      user: { ...key.user, id: decode(key.user.id) },
      excludeCredentials: descriptors(key.excludeCredentials) || [],
    },
  });
  return {
    id: credential.id,
    rawId: encode(credential.rawId),
    type: credential.type,
    response: {
      clientDataJSON: encode(credential.response.clientDataJSON),
      attestationObject: encode(credential.response.attestationObject),
      transports: credential.response.getTransports?.() || [],
    },
    clientExtensionResults: {},
  };
}

// ``conditional``: wait for a passkey chosen from the address field's suggestions.
export async function getPasskey(options, { signal, conditional = false } = {}) {
  const key = options.publicKey;
  const credential = await navigator.credentials.get({
    publicKey: { ...key, challenge: decode(key.challenge), allowCredentials: descriptors(key.allowCredentials) },
    signal,
    ...(conditional ? { mediation: "conditional" } : {}),
  });
  return {
    id: credential.id,
    rawId: encode(credential.rawId),
    type: credential.type,
    response: {
      clientDataJSON: encode(credential.response.clientDataJSON),
      authenticatorData: encode(credential.response.authenticatorData),
      signature: encode(credential.response.signature),
      userHandle: encode(credential.response.userHandle),
    },
    clientExtensionResults: {},
  };
}

// What to say when the browser's passkey step did not finish: { text, error } or null to
// say nothing. Cancelling is not an error; the browser does not tell "cancelled" from "no
// passkey for this site" (on purpose, for privacy), so one calm message covers both.
export function passkeyProblem(error) {
  const name = error?.name;
  if (name === "AbortError") return null;
  if (name === "NotAllowedError") return { text: N("No passkey was used. No passkey for this site on this device? Log in with your password."), error: false };
  if (name === "InvalidStateError") return { text: N("This device already has a passkey for this account."), error: false };
  if (name === "SecurityError") return { text: N("Passkeys need the portal's https address. Open the portal there to use one."), error: true };
  return { text: error?.message || N("Something went wrong. Try again."), error: true };
}
