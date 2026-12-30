// Settings → Sharing: coach apps, tokens and the access log, split from
// pages/settings.js. `draw` redraws the whole Settings page after a change.
import { get, post } from "./api.js";
import { ago, esc, userDateTime } from "./format.js";
import { N, t } from "./i18n.js";

const SCOPE_LABELS = [
  N("See my training and health data"),
  N("Search my history in detail"),
  N("Log check-ins, notes and pain for me"),
  N("Write messages to me"),
  N("Suggest changes to my plan"),
  N("Change my training plan"),
  N("Fetch new data from my accounts"),
  N("Publish stats to Strava or Garmin"),
  N("Run read-only database queries"),
  N("See the photos and videos of my activities"),
  N("Add and edit photos and videos of my activities"),
  N("Hide photos and videos of my activities"),
  N("See my lab results"),
  N("Add, change and delete my lab results"),
  N("Draft bug reports and feature requests"),
  N("File those reports on GitHub by itself, in public"),
];

// The role of a connection among the AI coaches (#118). The server sends the ids.
const ROLE_LABELS = {
  own: N("My own agent"),
  primary: N("Primary AI coach"),
  advisory: N("Advisory AI coach"),
};

function roleSelect(access, clientId, role, name, only) {
  const options = (access.roles || [])
    .filter((item) => !only || only.includes(item.id))
    .map((item) => `<option value="${esc(item.id)}"${item.id === role ? " selected" : ""}>${esc(t(ROLE_LABELS[item.id] || item.label))}</option>`)
    .join("");
  return `<select class="btn" data-role-client="${esc(clientId)}" aria-label="${esc(t("Role of {app}", { app: name }))}" aria-describedby="role-explain-${esc(role)}">${options}</select>`;
}

// Photos and videos (#624): three rights per connection, each its own switch.
const MEDIA_RIGHTS = [
  { id: "media.read", label: N("Look") },
  { id: "media.write", label: N("Add and edit") },
  { id: "media.delete", label: N("Hide") },
];
const MEDIA_EVENTS = {
  vibesynergy_media_list: N("looked at the photos and videos of an activity"),
  vibesynergy_media_show: N("looked at a photo or video"),
  vibesynergy_media_download_link: N("asked to download a photo or video"),
  vibesynergy_media_upload_start: N("started adding a photo or video"),
  vibesynergy_media_upload_finish: N("finished adding a photo or video"),
  vibesynergy_media_update: N("changed a caption or who sees a photo or video"),
  vibesynergy_media_restore: N("showed a hidden photo or video again"),
  vibesynergy_media_delete: N("hid a photo or video"),
  "media.link.issued": N("got a download address"),
  "media.link.used": N("downloaded a photo or video"),
  "media.link.refused": N("was refused a download"),
  "media.upload.issued": N("got an upload address"),
  "media.upload.used": N("started sending a file"),
  "media.upload.finished": N("finished sending a file"),
  "media.upload.refused": N("was refused an upload"),
};

function mediaRows(access) {
  const apps = (access.clients || []).filter((c) => !c.revoked && c.approved).map((c) => ({
    id: c.client_id,
    name: c.display_name || c.name || c.client_id,
    media: c.media || [],
    offered: c.media_offered || [],
    app: true,
  }));
  const tokens = (access.tokens || []).filter((row) => !tokenEnded(row)).map((row) => ({
    id: `pat:${row.id}`,
    name: row.display_name || row.name,
    media: row.media || [],
    offered: [],
    app: false,
  }));
  return [...apps, ...tokens];
}

function mediaSwitch(row, right) {
  const on = row.media.includes(right.id);
  const asks = !on && row.offered.includes(right.id);
  const name = `${t(right.label)}: ${row.name}`;
  return `<label class="check media-right"><input type="checkbox" data-media-right="${esc(right.id)}" data-media-client="${esc(row.id)}"${on ? " checked" : ""} aria-label="${esc(name)}"> ${esc(t(right.label))}${asks ? ` <span class="sub">${esc(t("may ask for it"))}</span>` : ""}</label>`;
}

export function mediaRightsHtml(access) {
  const all = mediaRows(access);
  const withRights = all.filter((row) => row.media.length || row.offered.length);
  const without = all.filter((row) => !withRights.includes(row));
  const line = (row) => `<li data-media-row="${esc(row.id)}">
      <div class="media-row-head"><strong>${esc(row.name)}</strong></div>
      <div class="media-switches">${MEDIA_RIGHTS.map((right) => mediaSwitch(row, right)).join("")}</div>
      <details data-media-log="${esc(row.id)}"><summary>${esc(t("Details"))}</summary><div class="sub" data-media-events>${esc(t("Loading…"))}</div></details>
    </li>`;
  const secret = access.confirm && access.confirm !== "none"
    ? `<p><label>${esc(t(access.confirm === "password" ? "Your password" : "Your coach passphrase"))} <input class="btn" type="password" name="media_passphrase" autocomplete="current-password" aria-describedby="media-secret-hint"></label></p>
       <p class="sub" id="media-secret-hint">${esc(t("Needed to give a right. Taking one away needs nothing."))}</p>`
    : "";
  return `<section class="card" data-media-rights>
      <h2>${t("Photos and videos")}</h2>
      <p class="sub">${t("Each app and token gets only the rights you switch on. Taking a right away works at once.")}</p>
      ${secret}
      <ul class="media-rights-list">${withRights.length ? withRights.map(line).join("") : `<li class="empty">${esc(t("No app or token may use your photos and videos."))}</li>`}</ul>
      ${without.length ? `<details><summary>${esc(t("Other apps and tokens"))}</summary><ul class="media-rights-list">${without.map(line).join("")}</ul></details>` : ""}
      <p class="sub" data-media-status role="status"></p>
    </section>`;
}

function lastUsed(when) {
  return when ? t("Last used {when}", { when: ago(when) }) : t("Never used");
}

// Per app (#319): may it apply plan changes you agreed to in the chat? Off by default; the
// athlete's own agent writes directly anyway, so it has no switch.
function chatApply(clientId, row, name) {
  if (row.role === "own") return "";
  return `<label class="check chat-apply"><input type="checkbox" data-chat-apply="${esc(clientId)}"${row.chat_apply ? " checked" : ""} aria-label="${esc(t("{app}: may apply plan changes I agreed to in the chat", { app: name }))}"> ${esc(t("May apply plan changes I agreed to in the chat"))}</label>`;
}

// Read from the rows of apps, tokens and share links: the lists show only what works.
const ACCESS_VERBS = {
  "access.app_revoked": N("app access revoked"),
  "access.token_revoked": N("token revoked"),
  "access.token_expired": N("token expired"),
  "access.link_revoked": N("share link revoked"),
  "access.link_expired": N("share link expired"),
};
const ACTIVITY_VERBS = {
  vibesynergy_coach_write: N("wrote advice"),
  vibesynergy_coach_entries: N("read coach notes"),
  vibesynergy_prediction_scores: N("checked predictions"),
  vibesynergy_coach_log: N("wrote a note"),
  vibesynergy_model_run_write: N("saved model settings"),
  vibesynergy_model_runs: N("looked up model settings"),
  vibesynergy_add_note: N("logged a note"),
  vibesynergy_edit_note: N("changed a note"),
  vibesynergy_checkin: N("logged a check-in"),
  vibesynergy_manual_add: N("saved a measurement or an activity"),
  vibesynergy_sleep_check_set: N("marked a night's sleep"),
  vibesynergy_strength_baseline_set: N("saved a strength baseline"),
  vibesynergy_strength_loads: N("looked up strength loads"),
  vibesynergy_log_injury: N("logged pain"),
  // Removed tools (#207), for the older lines in the log.
  vibesynergy_icu_create_event: N("added a plan session"),
  vibesynergy_icu_update_event: N("changed a plan session"),
  vibesynergy_icu_move_event: N("moved a plan session"),
  vibesynergy_icu_delete_event: N("removed a plan session"),
  vibesynergy_icu_revert: N("undid a plan change"),
  vibesynergy_kb_search: N("searched knowledge"),
  vibesynergy_kb_get: N("opened a knowledge article"),
  vibesynergy_kb_upsert: N("updated knowledge"),
  vibesynergy_kb_propose_change: N("suggested a knowledge change"),
  vibesynergy_coach_threshold_propose: N("suggested a threshold change"),
  vibesynergy_refresh: N("fetched new data"),
  vibesynergy_garmin_retry: N("sent a workout to Garmin again"),
  vibesynergy_activity_publish: N("published stats"),
  vibesynergy_activity_unpublish: N("removed published stats"),
  vibesynergy_sql: N("ran a database query"),
  "issue.filed": N("filed a report on GitHub"),
  "issue.commented": N("commented on GitHub"),
};

function scopeChecks(access) {
  const chosen = new Set(access.coach_scopes || []);
  return (access.scopes || [])
    .map(
      (scope) => `<label class="check"><input type="checkbox" name="scope" value="${esc(scope.id)}"${chosen.has(scope.id) ? " checked" : ""}> ${esc(t(scope.label))}</label>`,
    )
    .join("");
}

// A token that expired works no more than a revoked one, so both leave the main list.
function tokenEnded(row, now = Date.now()) {
  return Boolean(row.revoked) || (row.expires_at && Date.parse(row.expires_at) <= now);
}

export function coachAppsHtml(access) {
  const allApps = access.clients || [];
  const allTokens = access.tokens || [];
  const apps = allApps.filter((c) => !c.revoked);
  const tokens = allTokens.filter((row) => !tokenEnded(row));
  const appRows = apps.length
    ? apps.map((c) => `<tr>
        <td><input class="btn" data-rename-client="${esc(c.client_id)}" value="${esc(c.display_name || c.name || c.client_id)}" aria-label="${esc(t("Name for {app}", { app: c.name || c.client_id }))}"></td>
        <td>${roleSelect(access, c.client_id, c.role, c.display_name || c.name || c.client_id)}${chatApply(c.client_id, c, c.display_name || c.name || c.client_id)}</td>
        <td>${esc(c.redirect || "–")}</td>
        <td>${c.approved ? esc(ago(c.approved)) : `<span class="muted">${t("not approved")}</span>`} <span class="sub last-used">· ${esc(lastUsed(c.last_used))}</span></td>
        <td><button class="btn" type="button" data-revoke="${esc(c.client_id)}" data-name="${esc(c.display_name || c.name || c.client_id)}">${t("Revoke")}</button></td>
      </tr>`).join("")
    : `<tr><td colspan="5">${esc(t(allApps.length ? N("No apps have access now.") : N("No apps have connected yet.")))}</td></tr>`;
  const tokenRows = tokens.length
    ? tokens.map((row) => `<tr>
        <td>${esc(row.display_name || row.name)} <span class="sub">${esc(row.prefix)}</span>${row.stale ? ` <span class="chip warning">${esc(t("Not used for a long time"))}</span>` : ""}</td>
        <td>${roleSelect(access, `pat:${row.id}`, row.role, row.display_name || row.name)}${chatApply(`pat:${row.id}`, row, row.display_name || row.name)}</td>
        <td>${esc((row.scopes || []).join(", "))}</td>
        <td>${row.expires_at ? esc(userDateTime(row.expires_at)) : "–"}</td>
        <td><span class="last-used">${esc(lastUsed(row.last_used))}</span></td>
        <td><button class="btn" type="button" data-revoke-pat="${esc(row.id)}" data-name="${esc(row.display_name || row.name)}">${t("Revoke")}</button></td>
      </tr>`).join("")
    : `<tr><td colspan="6">${esc(t(allTokens.length ? N("No tokens have access now.") : N("No tokens yet.")))}</td></tr>`;
  const runner = access.runner
    ? `<p><label>${esc(t("The AI coach inside VibeSynergy"))} ${roleSelect(access, access.runner.client_id, access.runner.role, t("The AI coach inside VibeSynergy"), ["primary", "advisory"])}</label></p>`
    : "";
  // With a portal account, apps are approved by logging in with it (#298); the passphrase
  // is only for an installation without one, or for an account without a password while
  // the portal login is off (then a token and Update now still ask it: confirm "passphrase").
  const passphrase = access.account && access.confirm !== "passphrase"
    ? `<p class="sub" data-passphrase-status role="status"></p>`
    : `<h3 class="settings-subhead">${t("Passphrase")}</h3>
      <p class="sub">${t("Only needed while there is no portal account. Once there is one, you approve apps by logging in with it.")}</p>
      <p class="sub" role="status">${access.passphrase_set ? t("A passphrase is set.") : t("No passphrase yet.")}</p>
      <form data-dirty-key="access-passphrase" data-passphrase novalidate>
        ${access.passphrase_set ? `<label>${t("Current passphrase")} <input class="btn" type="password" name="current" autocomplete="current-password" required data-empty="${esc(t("Fill in your passphrase."))}"></label>` : ""}
        <label>${t("New passphrase")} <input class="btn" type="password" name="new" autocomplete="new-password" minlength="12" required></label>
        <label>${t("Again")} <input class="btn" type="password" name="again" autocomplete="new-password" minlength="12" required></label>
        <p><button class="btn" type="submit">${t("Save passphrase")}</button></p>
        <p class="sub" data-passphrase-status role="status"></p>
      </form>`;
  const confirm = access.confirm || "passphrase";
  const patSecret = confirm === "none"
    ? ""
    : confirm === "password"
      ? `<div class="settings-grid"><label>${t("Your password")} <input class="btn" type="password" name="pat_passphrase" autocomplete="current-password" required data-empty="${esc(t("Fill in your password."))}" aria-describedby="pat-passphrase-hint"></label></div>
        <p class="sub" id="pat-passphrase-hint">${t("A token lets an app into your data, so confirm it with your password.")}</p>`
      : `<div class="settings-grid"><label>${t("Your coach passphrase")} <input class="btn" type="password" name="pat_passphrase" autocomplete="current-password" required data-empty="${esc(access.passphrase_set ? t("Fill in your passphrase.") : t("Set the coach passphrase first."))}" aria-describedby="pat-passphrase-hint"></label></div>
        <p class="sub" id="pat-passphrase-hint">${access.passphrase_set ? t("A token lets an app into your data, so confirm it with your passphrase.") : t("Set the coach passphrase above first. A token lets an app into your data.")}</p>`;
  return `
    <section class="card" data-coach-apps>
      <h2>${t("Coach apps")}</h2>
      <p class="sub">${access.account ? t("Connect an AI app here. It uses this address; you approve it by logging in with your VibeSynergy account. No command is needed.") : t("Connect an AI app here. It uses this address and a passphrase you choose. No command is needed.")}</p>
      <p><label>${t("Coach address")}<br><input class="btn wide" readonly value="${esc(access.mcp_url || t("Set the public address first."))}"></label></p>
      ${passphrase}
      <h3 class="settings-subhead">${t("Roles")}</h3>
      <div data-coach-roles>
        <p class="sub">${t("Each app and token has a role. It decides what the app may write, whatever its permissions.")}</p>
        <ul class="sub">
          ${(access.roles || []).map((item) => `<li id="role-explain-${esc(item.id)}"><strong>${esc(t(ROLE_LABELS[item.id] || item.label))}:</strong> ${esc(t(item.explanation || ""))}</li>`).join("")}
        </ul>
        ${runner}
        <p class="sub" data-role-status role="status"></p>
      </div>
      <h3 class="settings-subhead">${t("Connected apps")}</h3>
      <div class="table-wrap"><table><thead><tr><th>${t("App")}</th><th>${t("Role")}</th><th>${t("Returns to")}</th><th>${t("Approved")}</th><th>${t("Action")}</th></tr></thead><tbody>${appRows}</tbody></table></div>
    </section>
    <section class="card" data-pat-card>
      <h2>${t("Personal tokens")}</h2>
      <p class="sub">${t("A token expires. Choose 30, 90 or 365 days. It is shown once.")}</p>
      <form data-dirty-key="access-pat" data-pat novalidate>
        <div class="settings-grid">
          <label>${t("Name")} <input class="btn" name="name" required maxlength="80" data-empty="${esc(t("Give the token a name."))}"></label>
          <label>${t("Expires")} <select class="btn" name="days">
            <option value="30">${t("30 days")}</option>
            <option value="90" selected>${t("90 days")}</option>
            <option value="365">${t("365 days")}</option>
          </select></label>
        </div>
        <details>
          <summary>${t("What this token may do")}</summary>
          <fieldset>
            <legend>${t("What this token may do")}</legend>
            ${scopeChecks(access)}
          </fieldset>
        </details>
        ${patSecret}
        <p><button class="btn" type="submit">${t("Create token")}</button></p>
        <p class="sub" data-pat-status role="status"></p>
      </form>
      <div data-revealed></div>
      <div class="table-wrap"><table><thead><tr><th>${t("Token")}</th><th>${t("Role")}</th><th>${t("Permissions")}</th><th>${t("Expires")}</th><th>${t("Last used")}</th><th>${t("Action")}</th></tr></thead><tbody>${tokenRows}</tbody></table></div>
    </section>
    ${mediaRightsHtml(access)}`;
}

export function logHtml() {
  return `<section class="card" data-log>
      <h2>${t("Log")}</h2>
      <p class="sub">${t("What coach apps did, and when an app, token or link stopped working.")}</p>
      <div data-activity class="sub">${t("Loading…")}</div>
    </section>`;
}

// The first field that is not filled in as asked: said on the form's own line and marked,
// because not every browser shows its own message for a required field.
function refusal(form, status) {
  for (const input of form.querySelectorAll("input[required]")) input.removeAttribute("aria-invalid");
  const bad = [...form.querySelectorAll("input[required]")].find((input) => !input.value.trim() || input.value.length < input.minLength);
  if (!bad) return false;
  status.textContent = bad.dataset.empty || t("Use at least 12 characters.");
  bad.setAttribute("aria-invalid", "true");
  bad.focus();
  return true;
}

export function bindCoachApps(view, ctx, draw) {
  const { stale } = ctx;
  const root = view.querySelector("[data-coach-apps]");
  if (!root) return;
  const refresh = (reply, flash) => {
    if (stale()) return;
    draw(view, { ...ctx, clients: reply.data.clients, access: reply.data }, flash || "");
  };
  root.querySelector("[data-passphrase]")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const status = root.querySelector("[data-passphrase-status]");
    if (refusal(form, status)) return;
    const next = form.querySelector("[name=new]").value;
    const again = form.querySelector("[name=again]").value;
    if (next !== again) {
      status.textContent = t("The two entries differ. Nothing was saved.");
      return;
    }
    try {
      const current = form.querySelector("[name=current]");
      await post("mcp/passphrase", { new: next, current: current ? current.value : null });
      form.reset();
      const reply = await get("mcp_clients");
      refresh(reply, t("Passphrase saved."));
    } catch (error) {
      status.textContent = t(error.message);
    }
  });
  view.querySelector("[data-pat]")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.target;
    const status = view.querySelector("[data-pat-status]");
    if (refusal(form, status)) return;
    const scopes = [...form.querySelectorAll("[name=scope]:checked")].map((box) => box.value);
    if (!scopes.length) {
      status.textContent = t("Choose at least one permission.");
      return;
    }
    const secret = form.querySelector("[name=pat_passphrase]");
    secret?.removeAttribute("aria-invalid");
    try {
      const reply = await post("mcp/pats", {
        name: form.querySelector("[name=name]").value.trim(),
        days: Number(form.querySelector("[name=days]").value),
        scopes,
        passphrase: secret ? secret.value : "",
      });
      const token = reply.data.token;
      refresh(reply, t("Token created. Copy it now. It will not be shown again."));
      const slot = view.querySelector("[data-revealed]");
      if (slot && token) {
        slot.innerHTML = `<p role="status">${esc(t("Copy this token now. VibeSynergy will not show it again."))}</p><p><input class="btn wide" readonly value="${esc(token)}" aria-label="${esc(t("New token"))}"></p>`;
      }
    } catch (error) {
      status.textContent = t(error.message);
      // A password or passphrase problem: mark the field and put the cursor back in it.
      if (secret && /passphrase|password|attempts/i.test(error.english)) {
        secret.value = "";
        secret.setAttribute("aria-invalid", "true");
        secret.focus();
      }
    }
  });
  view.querySelectorAll("[data-revoke-pat]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (!window.confirm(t("Revoke {name}? It loses access to VibeSynergy at once.", { name: button.dataset.name }))) return;
      try {
        const reply = await post("mcp/pats/revoke", { id: button.dataset.revokePat });
        refresh(reply, t("Revoked {name}.", { name: button.dataset.name }));
      } catch (error) {
        view.querySelector("[data-pat-status]").textContent = t(error.message);
      }
    });
  });
  view.querySelectorAll("[data-role-client]").forEach((select) => {
    select.addEventListener("change", async () => {
      try {
        const reply = await post("mcp/role", { client_id: select.dataset.roleClient, role: select.value });
        refresh(reply, t("Role saved."));
      } catch (error) {
        select.setAttribute("aria-invalid", "true");
        const status = root.querySelector("[data-role-status]");
        if (status) status.textContent = t(error.message);
      }
    });
  });
  bindMediaRights(view, refresh);
  view.querySelectorAll("[data-chat-apply]").forEach((box) => {
    box.addEventListener("change", async () => {
      try {
        const reply = await post("mcp/chat_apply", { client_id: box.dataset.chatApply, on: box.checked });
        refresh(reply, box.checked ? t("This app may now apply changes you agreed to in the chat.") : t("Changes from this app wait for you again."));
      } catch (error) {
        box.checked = !box.checked;
        const status = root.querySelector("[data-role-status]");
        if (status) status.textContent = t(error.message);
      }
    });
  });
  root.querySelectorAll("[data-rename-client]").forEach((input) => {
    input.addEventListener("change", async () => {
      try {
        const reply = await post("mcp_clients/rename", {
          client_id: input.dataset.renameClient,
          display_name: input.value.trim(),
        });
        refresh(reply, t("Saved."));
      } catch (error) {
        input.setAttribute("aria-invalid", "true");
        root.querySelector("[data-passphrase-status]").textContent = t(error.message);
      }
    });
  });
  loadActivity(view, accessClientId(ctx), stale);
}

function bindMediaRights(view, refresh) {
  const card = view.querySelector("[data-media-rights]");
  if (!card) return;
  const status = card.querySelector("[data-media-status]");
  card.querySelectorAll("[data-media-right]").forEach((box) => {
    box.addEventListener("change", async () => {
      const secret = card.querySelector("[name=media_passphrase]");
      secret?.removeAttribute("aria-invalid");
      const on = box.checked;
      try {
        const reply = await post("mcp/media_rights", {
          client_id: box.dataset.mediaClient,
          scope: box.dataset.mediaRight,
          on,
          passphrase: secret ? secret.value : "",
        });
        if (secret) secret.value = "";
        refresh(reply, on ? t("Right given.") : t("Right taken away."));
      } catch (error) {
        box.checked = !on;
        if (status) status.textContent = t(error.message);
        if (secret && /passphrase|password|attempts/i.test(error.english)) {
          secret.setAttribute("aria-invalid", "true");
          secret.focus();
        }
      }
    });
  });
  card.querySelectorAll("[data-media-log]").forEach((details) => {
    details.addEventListener("toggle", async () => {
      if (!details.open || details.dataset.loaded) return;
      details.dataset.loaded = "1";
      const slot = details.querySelector("[data-media-events]");
      try {
        const reply = await get("mcp/media_activity", { client_id: details.dataset.mediaLog });
        const events = reply.data.events || [];
        slot.innerHTML = events.length
          ? `<ul class="activity-log">${events.map((event) => `<li>${esc(userDateTime(event.at))} · ${esc(mediaEventText(event))}</li>`).join("")}</ul>`
          : esc(t("Nothing yet."));
      } catch (error) {
        slot.textContent = t(error.message);
      }
    });
  });
}

function mediaEventText(event) {
  if (event.granted || event.withdrawn) {
    const names = (list) => (list || []).map((id) => t(MEDIA_RIGHTS.find((r) => r.id === id)?.label || id)).join(", ");
    return [
      event.granted?.length ? t("right given: {rights}", { rights: names(event.granted) }) : "",
      event.withdrawn?.length ? t("right taken away: {rights}", { rights: names(event.withdrawn) }) : "",
    ].filter(Boolean).join("; ");
  }
  const text = t(MEDIA_EVENTS[event.action] || N("used a photo or video tool"));
  const refused = /^(error|denied|refused|crash)/.test(event.outcome || "") || event.action.endsWith(".refused");
  return refused ? `${text} (${t("refused")})` : text;
}

// The log card after a change elsewhere on the page (a revoked share link).
export function refreshLog(stale) {
  const view = document.querySelector("[data-log]")?.closest("#view") || document;
  loadActivity(view, "", stale);
}

function accessClientId(ctx) {
  return ctx.activityClient || "";
}

async function loadActivity(root, clientId, stale) {
  const slot = root.querySelector("[data-activity]");
  if (!slot) return;
  try {
    const reply = await get("mcp/activity", clientId ? { client_id: clientId } : {});
    if (stale() || !slot.isConnected) return;
    const events = reply.data.events || [];
    if (!events.length) {
      slot.innerHTML = `<p class="empty">${esc(t("No coach activity yet."))}</p>`;
      return;
    }
    slot.innerHTML = `<ul class="activity-log">${events.map((event) => {
      const filing = event.action === "issue.filed" || event.action === "issue.commented";
      if (filing && event.outcome !== "ok") {
        return `<li>${esc(event.at ? userDateTime(event.at) : "")} · ${esc(event.author || event.client_id || "")} · ${esc(t("tried to file on GitHub; it did not arrive or that is not sure"))}</li>`;
      }
      const verb = t(ACTIVITY_VERBS[event.action] || ACCESS_VERBS[event.action] || N("used a tool"));
      const who = event.author || event.client_id || "";
      const when = event.at ? userDateTime(event.at) : "";
      return `<li>${esc(when)} · ${esc(who)} · ${esc(verb)}${filing && event.target ? ` ${esc(event.target)}` : ""}</li>`;
    }).join("")}</ul>`;
  } catch (error) {
    if (!stale() && slot.isConnected) slot.textContent = t(error.message);
  }
}
