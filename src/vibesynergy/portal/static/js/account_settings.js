// Settings → Account: the login. Change the password, the optional second step (an
// authenticator app with backup codes and a code by mail, each on by itself; an authenticator
// setup that is not finished waits on the server and resumes here, #548), passkeys (#405), the devices you are
// logged in on, and log out here or everywhere. The account's own API lives under /auth.
import { clearSessionBound } from "./session_state.js";
import { auth as call } from "./api.js";
import { deviceName, esc, userDate, userDateTime } from "./format.js";
import { t } from "./i18n.js";
import { serviceProblem } from "./sign_in_service.js";
import { createPasskey, passkeyBlocker, passkeyProblem } from "./passkey.js";

const MFA = { mail: "A code by mail", totp: "An authenticator app" };

function html(a) {
  const sessions = a.sessions
    .map((s) => `<li><span title="${esc(s.agent)}">${esc(deviceName(s.agent) || t("Unknown device"))}</span> · ${esc(s.client || "?")} · ${esc(t("last used {when}", { when: userDateTime(s.last_seen) }))}${s.current ? ` <span class="chip good">${esc(t("This device"))}</span>` : ` <button class="btn" type="button" data-end-session="${esc(s.id)}">${esc(t("Log out"))}</button>`}</li>`)
    .join("");
  return `<section class="card settings-section" aria-labelledby="account-title">
    <h2 id="account-title">${esc(t("Account"))}</h2>
    <p>${esc(a.email)}</p>
    <h3 class="settings-subhead">${esc(t("Password"))}</h3>
    <form data-dirty-key="account-password" data-account-password novalidate class="settings-grid">
      ${a.password_set ? `<label for="account-current">${esc(t("Current password"))}</label><input class="btn" id="account-current" type="password" autocomplete="current-password" required>` : ""}
      <label for="account-new">${esc(t("New password"))}</label>
      <input class="btn" id="account-new" type="password" autocomplete="new-password" minlength="12" required aria-describedby="account-new-hint">
      <p class="sub" id="account-new-hint">${esc(t("At least 12 characters. A short sentence works well."))}</p>
      <div class="settings-save"><button class="btn" type="submit">${esc(t("Change password"))}</button></div>
    </form>
    <h3 class="settings-subhead">${esc(t("Second step when logging in"))}</h3>
    <p>${esc(t("Now: {method}", { method: a.mfa.length ? a.mfa.map((m) => t(MFA[m])).join(", ") : t("Off") }))}${a.mfa.includes("totp") ? ` · ${esc(t("{n} backup codes left", { n: a.backup_codes_left }))}` : ""}</p>
    ${a.password_set ? `<div class="settings-grid"><label for="account-mfa-current">${esc(t("Your password, to confirm the change"))}</label><input class="btn" id="account-mfa-current" type="password" autocomplete="current-password"></div>` : ""}
    <div class="settings-save" data-mfa-choices>
      ${a.mfa.includes("totp") ? `<button class="btn" type="button" data-mfa="totp-off">${esc(t("Turn off the authenticator app"))}</button>` : `<button class="btn" type="button" data-mfa="totp">${esc(t("Use an authenticator app"))}</button>`}
      ${a.mfa.includes("mail") ? `<button class="btn" type="button" data-mfa="mail-off">${esc(t("Turn off the code by mail"))}</button>` : `<button class="btn" type="button" data-mfa="mail"${a.mail_configured ? "" : " disabled aria-describedby=\"account-mail-hint\""}>${esc(t("Use a code by mail"))}</button>`}
    </div>
    <p class="sub" role="status" aria-live="polite" data-mfa-status></p>
    ${a.mail_configured ? "" : `<p class="sub" id="account-mail-hint">${esc(t("A code by mail needs mail to be set up (Settings → Alerts)."))}</p>`}
    <div data-totp-setup>${a.totp_pending ? totpSetupHtml(a.totp_pending) : ""}</div>
    ${passkeysHtml(a)}
    ${serviceHtml(a)}
    <h3 class="settings-subhead">${esc(t("Where you are logged in"))}</h3>
    <ul class="plain">${sessions}</ul>
    <div class="settings-save">
      <button class="btn" type="button" data-logout>${esc(t("Log out"))}</button>
      <button class="btn" type="button" data-logout-all>${esc(t("Log out everywhere"))}</button>
    </div>
    <p class="sub" role="status" aria-live="polite" data-account-status></p>
  </section>`;
}

// The authenticator setup: the key to add and the field for the first code. Also what a reload
// brings back while the setup is pending on the server.
function totpSetupHtml(setup) {
  return `<p>${esc(t("Add this key to your authenticator app, then enter the code it shows."))}</p>
    <p><code data-totp-secret>${esc(setup.secret.match(/.{1,4}/g).join(" "))}</code></p>
    <p class="sub"><a href="${esc(setup.uri)}">${esc(t("Open in the app on this device"))}</a></p>
    <form data-dirty-key="account-totp" data-totp-confirm novalidate class="settings-grid">
      <label for="totp-code">${esc(t("Code"))}</label>
      <input class="btn" id="totp-code" inputmode="numeric" autocomplete="one-time-code" required>
      <div class="settings-save">
        <button class="btn" type="submit">${esc(t("Turn on"))}</button>
        <button class="btn" type="button" data-mfa="totp-cancel">${esc(t("Cancel"))}</button>
      </div>
    </form>
    <p class="sub">${esc(t("You can leave this page and come back: the setup stays for 30 minutes."))}</p>`;
}

// A passkey belongs to the address it was made on; name it when that is not this one.
function elsewhere(rpId) {
  const here = location.hostname;
  return here === rpId || here.endsWith(`.${rpId}`) ? "" : ` · ${esc(t("for {address}", { address: rpId }))}`;
}

function passkeysHtml(a) {
  const blocker = passkeyBlocker();
  const items = (a.passkeys || [])
    .map((p) => `<li><strong>${esc(p.name)}</strong> · ${esc(t("added {when}", { when: userDate(p.created_at) }))} · ${esc(p.last_used_at ? t("last used {when}", { when: userDateTime(p.last_used_at) }) : t("not used yet"))}${elsewhere(p.rp_id)} <button class="btn" type="button" data-passkey-remove="${esc(p.id)}" data-name="${esc(p.name)}">${esc(t("Remove"))}</button></li>`)
    .join("");
  return `<h3 class="settings-subhead">${esc(t("Passkeys"))}</h3>
    <p class="sub">${esc(t("Log in with Face ID, a fingerprint or your device's PIN. A passkey replaces the second step; your password keeps working."))}</p>
    ${items ? `<ul class="plain">${items}</ul>` : `<p>${esc(t("No passkeys yet."))}</p>`}
    <form data-dirty-key="account-passkey" data-passkey-add novalidate class="settings-grid">
      <label for="passkey-name">${esc(t("Name of the passkey"))}</label>
      <input class="btn" id="passkey-name" maxlength="60" autocomplete="off" value="${esc(deviceName(navigator.userAgent))}">
      ${a.password_set ? `<label for="passkey-current">${esc(t("Your password, to confirm the change"))}</label><input class="btn" id="passkey-current" type="password" autocomplete="current-password" required>` : ""}
      <div class="settings-save"><button class="btn" type="submit" aria-describedby="passkey-add-hint"${blocker ? " disabled" : ""}>${esc(t("Add a passkey"))}</button></div>
      <p class="sub" id="passkey-add-hint">${esc(blocker ? t(blocker) : t("Your device asks for Face ID, a fingerprint or its PIN."))}</p>
    </form>`;
}

// Your own sign-in service (#1139): connect it, say yes to the name it gave, disconnect.
function serviceHtml(a) {
  const s = a.service;
  if (!s) return "";
  const head = `<h3 class="settings-subhead">${esc(t("Log in with {name}", { name: s.name }))}</h3>`;
  const status = `<p class="sub" role="status" aria-live="polite" data-service-status></p>`;
  if (s.waiting) {
    return `${head}
      <p>${esc(s.waiting.name ? t("{service} says you are {name}. Connect this to your VibeSynergy account?", { service: s.name, name: s.waiting.name }) : t("Connect the account you just used at {service} to your VibeSynergy account?", { service: s.name }))}</p>
      <div class="settings-save">
        <button class="btn primary" type="button" data-service="confirm" data-waiting="${esc(s.waiting.id)}">${esc(t("Connect"))}</button>
        <button class="btn" type="button" data-service="cancel">${esc(t("Cancel"))}</button>
      </div>${status}`;
  }
  const blocker = s.connected ? "" : s.blocker || (a.password_set ? "" : "Choose a password for VibeSynergy first, so you always have another way in.");
  const now = s.connected
    ? `<p>${esc(s.connected.name ? t("Connected as {name} since {when}.", { name: s.connected.name, when: userDate(s.connected.at) }) : t("Connected since {when}.", { when: userDate(s.connected.at) }))}</p>`
    : `<p class="sub">${esc(t("An extra way to log in. Your password and passkeys keep working."))}</p>`;
  return `${head}${now}
    <form data-dirty-key="account-service" data-service-form="${s.connected ? "disconnect" : "connect"}" novalidate class="settings-grid">
      ${a.password_set ? `<label for="service-current">${esc(t("Your password, to confirm the change"))}</label><input class="btn" id="service-current" type="password" autocomplete="current-password" required>` : ""}
      <div class="settings-save"><button class="btn" type="submit"${blocker ? ' disabled aria-describedby="service-hint"' : ""}>${esc(t(s.connected ? "Disconnect" : "Connect"))}</button></div>
      ${blocker ? `<p class="sub" id="service-hint">${esc(t(blocker))}</p>` : ""}
    </form>${status}`;
}

function sayService(host, text, error = false) {
  const status = host.querySelector("[data-service-status]");
  if (!status) return say(host, text, error);
  status.textContent = t(text);
  status.setAttribute("role", error ? "alert" : "status");
}

function bindService(host) {
  const form = host.querySelector("[data-service-form]");
  form?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button[type=submit]");
    const current = form.querySelector("#service-current")?.value || null;
    button.disabled = true;
    try {
      if (form.dataset.serviceForm === "connect") {
        location.assign((await call("POST", "/auth/openid/connect/start", { current })).url);
        return;
      }
      const { logged_in: stays } = await call("POST", "/auth/openid/disconnect", { current });
      if (!stays) {
        // This session came through the service, so it ended with the connection.
        await clearSessionBound();
        location.assign("/login");
        return;
      }
      await mountAccount(host);
      sayService(host, "Disconnected. Log in with your password or a passkey.");
    } catch (error) {
      sayService(host, error.message, true);
      if (button.isConnected) button.disabled = false;
    }
  });
}

// Hosts whose click handler is already there.
const bound = new WeakSet();

export async function mountAccount(host) {
  if (!host) return;
  let data;
  try {
    data = await call("GET", "/auth/account");
  } catch (error) {
    // Without any account nobody can log in here: say that instead of asking for it.
    const state = await call("GET", "/auth/state").catch(() => null);
    const text = state?.account === false ? "You use VibeSynergy here without an account. There is nothing to set." : error.message;
    host.innerHTML = `<section class="card"><p class="sub">${esc(t(text))}</p></section>`;
    return;
  }
  host.innerHTML = html(data);
  // A redraw replaces the card but not the host: its click handler is bound once.
  bindPassword(host);
  bindPasskeyAdd(host);
  bindTotpConfirm(host);
  bindService(host);
  if (data.totp_pending) host.querySelector("#totp-code")?.focus();
  const problem = serviceProblem();
  if (problem) sayService(host, problem, true);
  if (problem || data.service?.waiting) {
    host.querySelector("[data-service-status]")?.scrollIntoView({ block: "center" });
  }
  if (bound.has(host)) return;
  bound.add(host);
  bindButtons(host);
}

// The status line of the card as drawn now (a redraw makes a new one). Server messages
// are translated too: the catalogue has them.
function say(host, text, error = false) {
  const status = host.querySelector("[data-account-status]");
  if (!status) return;
  status.textContent = t(text);
  status.setAttribute("role", error ? "alert" : "status");
}

// The answer to a second-step button goes next to the buttons, not to the status line at the
// bottom of the page, where it would sit out of sight on a phone.
function sayMfa(host, text, error = false) {
  const status = host.querySelector("[data-mfa-status]");
  if (!status) return say(host, text, error);
  status.textContent = t(text);
  status.setAttribute("role", error ? "alert" : "status");
  if (error) status.scrollIntoView({ block: "nearest" });
}

// With a password set, the change asks for it; say so before calling, and put the cursor there.
function passwordMissing(host) {
  const field = host.querySelector("#account-mfa-current");
  if (!field || field.value) return false;
  sayMfa(host, "Type your password above first, to confirm this change.", true);
  field.setAttribute("aria-invalid", "true");
  field.focus();
  return true;
}

function confirmPassword(host) {
  return host.querySelector("#account-mfa-current")?.value || null;
}

function bindPasskeyAdd(host) {
  host.querySelector("[data-passkey-add]").addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = event.target.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      const options = await call("POST", "/auth/passkey/register/start", {
        current: host.querySelector("#passkey-current")?.value || null,
      });
      let credential;
      try {
        credential = await createPasskey(options);
      } catch (error) {
        const problem = passkeyProblem(error);
        if (problem) say(host, problem.text, problem.error);
        return;
      }
      await call("POST", "/auth/passkey/register", { credential, name: host.querySelector("#passkey-name").value });
      await mountAccount(host);
      say(host, "Passkey added. Next time you can log in with it.");
    } catch (error) {
      say(host, error.message, true);
    } finally {
      if (button.isConnected) button.disabled = Boolean(passkeyBlocker());
    }
  });
}

function bindTotpConfirm(host) {
  const form = host.querySelector("[data-totp-confirm]");
  if (!form) return;
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const box = host.querySelector("[data-totp-setup]");
    try {
      const done = await call("POST", "/auth/totp/confirm", { code: box.querySelector("#totp-code").value });
      box.innerHTML = `<p>${esc(t("Done. Keep these backup codes somewhere safe; each works once if you lose your phone."))}</p>
        <ul class="plain backup-codes">${done.backup_codes.map((c) => `<li><code>${esc(c)}</code></li>`).join("")}</ul>
        <button class="btn" type="button" data-refresh>${esc(t("I have saved them"))}</button>`;
    } catch (error) {
      sayMfa(host, error.message, true);
    }
  });
}

function bindPassword(host) {
  host.querySelector("[data-account-password]").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      await call("POST", "/auth/password", {
        password: host.querySelector("#account-new").value,
        current: host.querySelector("#account-current")?.value || null,
      });
      say(host, "Password changed. Other devices are logged out.");
      event.target.reset();
    } catch (error) {
      say(host, error.message, true);
    }
  });
}

function bindButtons(host) {
  const redraw = () => mountAccount(host);
  host.addEventListener("click", async (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    const mfa = button.dataset.mfa !== undefined;
    if (mfa && button.dataset.mfa !== "totp-cancel" && passwordMissing(host)) return;
    host.querySelector("#account-mfa-current")?.removeAttribute("aria-invalid");
    if (mfa) host.querySelector("[data-mfa-status]").textContent = "";
    try {
      if (button.dataset.mfa === "totp") {
        const setup = await call("POST", "/auth/totp/start", { current: confirmPassword(host) });
        const box = host.querySelector("[data-totp-setup]");
        box.innerHTML = totpSetupHtml(setup);
        bindTotpConfirm(host);
        box.querySelector("#totp-code").focus();
      } else if (button.dataset.mfa === "totp-cancel") {
        await call("POST", "/auth/totp/cancel", {});
        await redraw();
        sayMfa(host, "The setup is cancelled.");
      } else if (button.dataset.mfa === "totp-off") {
        await call("POST", "/auth/totp/off", { current: confirmPassword(host) });
        await redraw();
        sayMfa(host, "The authenticator app is off.");
      } else if (button.dataset.mfa === "mail") {
        await call("POST", "/auth/mfa/mail", { on: true, current: confirmPassword(host) });
        await redraw();
        sayMfa(host, "From now on you get a code by mail when you log in.");
      } else if (button.dataset.mfa === "mail-off") {
        await call("POST", "/auth/mfa/mail", { on: false, current: confirmPassword(host) });
        await redraw();
        sayMfa(host, "The code by mail is off.");
      } else if (button.dataset.service) {
        try {
          await call("POST", `/auth/openid/connect/${button.dataset.service}`, { id: button.dataset.waiting || "" });
        } catch (error) {
          await redraw();
          sayService(host, error.message, true);
          return;
        }
        await redraw();
        sayService(host, button.dataset.service === "confirm" ? "Connected. Next time you can log in with it." : "Not connected.");
      } else if (button.dataset.refresh !== undefined) {
        redraw();
      } else if (button.dataset.passkeyRemove) {
        if (!window.confirm(t("Remove the passkey {name}? You can still log in with your password.", { name: button.dataset.name }))) return;
        await call("POST", "/auth/passkey/remove", { id: Number(button.dataset.passkeyRemove) });
        await mountAccount(host);
        say(host, "Passkey removed.");
      } else if (button.dataset.endSession) {
        await call("POST", "/auth/sessions/end", { id: button.dataset.endSession });
        redraw();
      } else if (button.dataset.logout !== undefined) {
        await call("POST", "/auth/logout");
        await clearSessionBound();
        location.assign("/login");
      } else if (button.dataset.logoutAll !== undefined) {
        await call("POST", "/auth/logout-all");
        await clearSessionBound();
        location.assign("/login");
      }
    } catch (error) {
      say(host, error.message, true);
    }
  });
}
