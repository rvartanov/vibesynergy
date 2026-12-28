// The login page (/login): sign in with a password or a link by mail, a second factor when
// one is set, setting the first password, and choosing a new one after a reset link. Or with
// a passkey (#405), which replaces the password and its second step; where the browser can,
// the address field also offers the device's passkeys.
// Tokens from mail arrive after "#" and are posted, never sent in a URL to the server.
import { N, setLanguage, t } from "./i18n.js";
import { serviceProblem } from "./sign_in_service.js";
import { getPasskey, passkeyAutofill, passkeyBlocker, passkeyProblem } from "./passkey.js";

const host = document.querySelector("[data-login]");
const title = document.querySelector("[data-login-title]");
const status = document.querySelector("[data-login-status]");

async function send(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "content-type": "application/json", "x-vibesynergy": "portal" },
    body: JSON.stringify(body),
    credentials: "same-origin",
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || data.detail || "Something went wrong. Try again.");
  return data;
}

function say(text, error = false) {
  status.textContent = text ? t(text) : "";
  status.setAttribute("role", error ? "alert" : "status");
}

function next() {
  const wanted = new URLSearchParams(location.search).get("next") || "/";
  // Only paths on this site: never an absolute or protocol-relative address. The browser
  // decides what the address means ("/\\host" leaves the site too), so let it resolve first.
  try {
    const url = new URL(wanted, location.origin);
    return url.origin === location.origin && wanted.startsWith("/")
      ? url.pathname + url.search + url.hash
      : "/";
  } catch {
    return "/";
  }
}

function field(id, label, type, autocomplete, extra = "") {
  return `<label for="${id}">${t(label)}</label>
    <input class="btn" id="${id}" name="${id}" type="${type}" autocomplete="${autocomplete}" required ${extra}>`;
}

const VIEWS = {
  signin: {
    title: N("Log in"),
    html: () => `<form data-form="signin" novalidate>
      ${field("email", N("Email address"), "email", "username webauthn", 'inputmode="email"')}
      ${field("password", N("Password"), "password", "current-password")}
      <button class="btn primary" type="submit">${t("Log in")}</button>
    </form>
    ${passkeyButton()}
    ${serviceButton()}
    <p><button class="btn link" type="button" data-go="link">${t("Log in with a link by mail")}</button></p>
    <p><button class="btn link" type="button" data-go="forgot">${t("Forgot your password?")}</button></p>`,
  },
  link: {
    title: N("Log in with a link"),
    html: () => `<p class="sub">${t("We mail you a link that logs you in. It works once, for 15 minutes.")}</p>
    <form data-form="link" novalidate>
      ${field("email", N("Email address"), "email", "username", 'inputmode="email"')}
      <button class="btn primary" type="submit">${t("Send the link")}</button>
    </form>
    <p><button class="btn link" type="button" data-go="signin">${t("Back to log in")}</button></p>`,
  },
  forgot: {
    title: N("Forgot your password?"),
    html: () => `<p class="sub">${t("We mail you a link to choose a new password. It works once, for 15 minutes.")}</p>
    <form data-form="forgot" novalidate>
      ${field("email", N("Email address"), "email", "username", 'inputmode="email"')}
      <button class="btn primary" type="submit">${t("Send the link")}</button>
    </form>
    <p><button class="btn link" type="button" data-go="signin">${t("Back to log in")}</button></p>`,
  },
  mfa: {
    title: N("One more step"),
    html: ({ method, methods }) => `<p class="sub">${t(method === "mail" ? "We mailed you a code. Enter it here." : "Enter the code from your authenticator app, or one of your backup codes.")}</p>
    <form data-form="mfa" novalidate>
      ${field("code", N("Code"), "text", "one-time-code", 'inputmode="numeric" autocapitalize="off" spellcheck="false"')}
      <button class="btn primary" type="submit">${t("Continue")}</button>
    </form>
    ${method === "totp" && methods.includes("mail") ? `<p><button class="btn link" type="button" data-mfa-mail>${t("Send a code by mail instead")}</button></p>` : ""}`,
  },
  password: {
    title: N("Choose your password"),
    html: () => `<p class="sub">${t("At least 12 characters. A short sentence works well.")}</p>
    <form data-form="password" novalidate>
      ${field("password", N("New password"), "password", "new-password", 'minlength="12"')}
      <button class="btn primary" type="submit">${t("Save and continue")}</button>
    </form>`,
  },
  reset: {
    title: N("Choose a new password"),
    html: () => `<p class="sub">${t("At least 12 characters. A short sentence works well.")}</p>
    <form data-form="reset" novalidate>
      ${field("password", N("New password"), "password", "new-password", 'minlength="12"')}
      <button class="btn primary" type="submit">${t("Save and log in")}</button>
    </form>`,
  },
};

function passkeyButton() {
  const blocker = passkeyBlocker();
  return `<div class="login-passkey">
      <button class="btn" type="button" data-passkey aria-describedby="passkey-hint"${blocker ? " disabled" : ""}>${t("Log in with a passkey")}</button>
      <p class="sub" id="passkey-hint">${blocker ? t(blocker) : t("Face ID, a fingerprint or your device's PIN. No second step needed.")}</p>
    </div>`;
}

// Your own sign-in service (#1139): only when one is set. The page never waits for it.
let service = null;

function serviceButton() {
  if (!service) return "";
  const { blocker } = service;
  return `<div class="login-passkey">
      <button class="btn" type="button" data-service${blocker ? ' disabled aria-describedby="service-hint"' : ""}></button>
      ${blocker ? `<p class="sub" id="service-hint">${t(blocker)}</p>` : ""}
    </div>`;
}

async function serviceSignin(button) {
  stopWaiting();
  button.disabled = true;
  say("");
  try {
    const { url } = await send("/auth/openid/start", { next: next() });
    location.assign(url);
  } catch (error) {
    say(error.message, true);
    button.disabled = false;
    waitForAutofill();
  }
}

let resetToken = null;
// The passkey request waiting in the address field's suggestions, and its start request.
let waiting = null;
let starting = Promise.resolve();

function stopWaiting() {
  waiting?.abort();
  waiting = null;
}

// Log in with a passkey: from the button (``auto`` false) or from the address field's
// suggestions (``auto`` true, waits quietly until the person picks one).
async function passkeySignin(auto = false) {
  await starting.catch(() => {}); // one ceremony at a time: its cookie must be the last set
  stopWaiting();
  const controller = new AbortController();
  if (auto) waiting = controller;
  let options;
  starting = send("/auth/passkey/signin/start", {});
  try {
    options = await starting;
  } catch (error) {
    if (!auto) say(error.message, true);
    return;
  }
  let credential;
  try {
    credential = await getPasskey(options, { signal: controller.signal, conditional: auto });
  } catch (error) {
    const problem = auto ? null : passkeyProblem(error);
    if (problem) say(problem.text, problem.error);
    if (!auto && error?.name !== "AbortError") waitForAutofill();
    return;
  }
  if (waiting === controller) waiting = null;
  say("Logging you in…");
  try {
    const result = await send("/auth/passkey/signin", { credential });
    say("");
    await after(result);
  } catch (error) {
    say(error.message, true);
    waitForAutofill();
  }
}

async function waitForAutofill() {
  if (!host.querySelector("[data-form=signin]") || waiting) return;
  if (await passkeyAutofill()) passkeySignin(true);
}

function show(view, arg) {
  stopWaiting();
  title.textContent = t(VIEWS[view].title);
  host.innerHTML = VIEWS[view].html(arg);
  const outside = host.querySelector("[data-service]");
  if (outside) outside.textContent = t("Log in with {name}", { name: service.name });
  host.querySelector("input")?.focus();
  if (view === "signin") waitForAutofill();
}

async function after(result) {
  stopWaiting();
  if (result.next === "mfa") return show("mfa", { method: result.method, methods: result.methods || [result.method] });
  if (result.next === "password") return show("password");
  location.replace(next());
}

host.addEventListener("click", (event) => {
  if (event.target.closest("[data-passkey]")) {
    say("");
    passkeySignin(false);
    return;
  }
  const outside = event.target.closest("[data-service]");
  if (outside) {
    serviceSignin(outside);
    return;
  }
  if (event.target.closest("[data-mfa-mail]")) {
    say("");
    send("/auth/mfa/send", {}).then(
      () => show("mfa", { method: "mail", methods: ["mail"] }),
      (error) => say(error.message, true),
    );
    return;
  }
  const go = event.target.closest("[data-go]");
  if (go) {
    say("");
    show(go.dataset.go);
  }
});

host.addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const value = (name) => form.elements[name]?.value || "";
  const button = form.querySelector("button[type=submit]");
  button.disabled = true;
  say("");
  try {
    const kind = form.dataset.form;
    if (kind === "signin") await after(await send("/auth/login", { email: value("email"), password: value("password") }));
    else if (kind === "link" || kind === "forgot") {
      await send(kind === "link" ? "/auth/link" : "/auth/reset", { email: value("email") });
      say(kind === "link" ? "If this address belongs to the account, a link is on its way." : "If this address belongs to the account, a link to choose a new password is on its way.");
    } else if (kind === "mfa") await after(await send("/auth/mfa", { code: value("code") }));
    else if (kind === "password") {
      await send("/auth/password", { password: value("password") });
      location.replace(next());
    } else if (kind === "reset") await after(await send("/auth/reset/use", { token: resetToken, password: value("password") }));
  } catch (error) {
    say(error.message, true);
  } finally {
    if (button.isConnected) button.disabled = false;
  }
});

async function start() {
  await setLanguage("auto");
  const problem = serviceProblem();
  const hash = new URLSearchParams(location.hash.slice(1));
  history.replaceState(null, "", location.pathname + location.search); // the token leaves the address bar
  if (hash.get("link")) {
    show("signin");
    say("Logging you in…");
    try {
      await after(await send("/auth/link/use", { token: hash.get("link") }));
      say("");
    } catch (error) {
      // A link opened a second time (a mail app that opens it twice, a second mail, a tap
      // on an older link) is refused, but you may already be logged in by the first one:
      // then go on instead of showing an error (18-11-2026).
      const state = await fetch("/auth/state", { credentials: "same-origin" })
        .then((reply) => reply.json())
        .catch(() => ({}));
      if (state.logged_in) return location.replace(next());
      say(error.message, true);
    }
    return;
  }
  if (hash.get("reset")) {
    resetToken = hash.get("reset");
    return show("reset");
  }
  const state = await (await fetch("/auth/state", { credentials: "same-origin" })).json();
  service = state.service || null;
  if (state.logged_in && state.password_set === false) return show("password");
  if (state.logged_in) return location.replace(next());
  if (state.mfa_pending) return show("mfa", { method: state.method, methods: state.methods || [state.method] });
  show("signin");
  if (problem) say(problem, true);
}

// Back from the service with the browser's back button: the page as it was, button and all.
window.addEventListener("pageshow", (event) => {
  const outside = event.persisted && host.querySelector("[data-service]");
  if (outside && !service?.blocker) outside.disabled = false;
});

start();
