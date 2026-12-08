// Settings → Sources → RunSynergy: two read-only links. "Connect with RunSynergy" links
// RunSynergy's MCP with OAuth (#166): schedule and today, results and messages with the group coach.
// The personal calendar link (Mijn gegevens → Agendalink) stays as the fallback and carries the
// group trainings he gives as coach. Both are secrets kept encrypted on the server; the page
// only learns whether each is set, the host and the role per running group.
import { summarySpan } from "./accordion.js";
import { post } from "./api.js";
import { esc } from "./format.js";
import { N, t } from "./i18n.js";
import { signInUrl } from "./sign_in_url.js";

// What RunSynergy's sign-in came back with (?runsynergy= on the page address).
const OUTCOME = {
  ok: N("Linked with RunSynergy. Your schedule, results and messages come in within a few minutes."),
  denied: N("RunSynergy sign-in was cancelled."),
  state_invalid: N("This sign-in has expired; start again"),
  reauth: N("Link RunSynergy again under Settings → Sources"),
  network: N("RunSynergy could not be reached"),
  token_failed: N("RunSynergy did not hand out a token"),
};
// Which trainings come in as events (#425): a tick box per role, each with its one-line hint.
const ROLE_CHOICES = [
  ["coach", N("I am a coach"), N("Trainings you give become a Training geven event with the trainer workout. Nothing in your plan moves.")],
  ["athlete", N("I am an athlete"), N("Trainings you join as a runner become a group training event with the group's workout.")],
];
const ROLE = { loper: N("runner"), coach: N("coach"), assistent: N("assistant"), beheerder: N("manager"), ledenadministratie: N("member admin") };

function mcpHtml(mcp, server) {
  if (mcp.linked) {
    const clubs = (mcp.clubs || []).map((c) => `<li>${esc(c.name)}: ${esc((c.roles || []).map((r) => t(ROLE[r] || r)).join(", ") || t("no role"))}</li>`).join("");
    return `<p>${esc(t("Linked with RunSynergy ({host}).", { host: mcp.host || "" }))}</p>
      ${clubs ? `<ul class="sub" data-runsynergy-roles>${clubs}</ul>` : ""}
      <p class="sub">${esc(t("Read only: your schedule and today, your results and your messages with the group coach. Messages stay private and never go into public texts."))}</p>
      <p><button class="btn" type="button" data-unlink-runsynergy>${t("Unlink RunSynergy")}</button></p>`;
  }
  return `<p class="sub">${esc(t("Link RunSynergy with your own login and two-factor step. VibeSynergy then reads your schedule, results and messages with the group coach. Nothing goes back."))}</p>
    <label>${t("RunSynergy address")} <input class="btn" name="runsynergy_server" type="url" autocomplete="off" spellcheck="false" maxlength="300" value="${esc(server || "")}" placeholder="https://runsynergy.example.com"></label>
    <p><button class="btn primary" type="button" data-connect-runsynergy>${t("Connect with RunSynergy")}</button></p>`;
}

/** The role choice: which trainings come in as events. Saved at once on every tick. */
export function rolesHtml(roles) {
  const chosen = new Set(roles || []);
  const boxes = ROLE_CHOICES.map(([value, label, hint]) => `<label class="check"><input type="checkbox" name="runsynergy_role" value="${value}"${chosen.has(value) ? " checked" : ""} aria-describedby="runsynergy-role-${value}-hint"> <span>${esc(t(label))}<span class="sub" id="runsynergy-role-${value}-hint">${esc(t(hint))}</span></span></label>`).join("");
  const none = roles ? "" : `<p class="sub">${esc(t("Tick your role to let the trainings appear as events by themselves."))}</p>`;
  return `<fieldset class="runsynergy-roles" data-runsynergy-role-choice>
    <legend>${esc(t("Which trainings come in"))}</legend>${none}${boxes}
    <p class="sub">${esc(t("Each training becomes an event in Races and events, with its workout. A change or cancellation in RunSynergy follows; what you change here stays yours."))}</p>
  </fieldset>`;
}

export function runsynergyConnectHtml(src) {
  const login = src.login || {};
  const connected = login.state === "logged in";
  const mcp = login.mcp || { linked: false, clubs: [] };
  const hasLink = login.calendar_link ?? connected;
  const server = login.account && hasLink ? `https://${login.account}` : "";
  const summary = hasLink ? t("Change the RunSynergy calendar link") : t("Calendar link (fallback)");
  return `<div data-source-connect data-runsynergy-connect data-autosave-skip>
    <p class="sub">${esc(t("Your group trainings come from RunSynergy, read only. Nothing goes back."))}</p>
    ${connected ? rolesHtml(login.roles) : ""}
    <div data-runsynergy-mcp>${mcpHtml(mcp, server)}</div>
    <details name="source-runsynergy"${hasLink || mcp.linked ? "" : " open"}><summary>${esc(summary)} ${summarySpan(hasLink || mcp.linked ? t("Connected") : t("Not connected"))}</summary>
    <label>${t("Calendar link")} <input class="btn" name="runsynergy_url" type="password" autocomplete="off" spellcheck="false" maxlength="600" placeholder="${esc(hasLink ? t("saved") : "https://…/agenda/….ics")}" aria-describedby="runsynergy-note"></label>
    <p class="sub" id="runsynergy-note">${esc(t("Find it in RunSynergy under My details → Calendar link. Anyone with the link can read your schedule, so it is kept encrypted."))}</p>
    <p><button class="btn primary" type="button" data-save-runsynergy>${t("Save link")}</button></p>
    </details>
    ${connected ? `<p><button class="btn" type="button" data-disconnect="runsynergy">${t("Disconnect RunSynergy")}</button></p>` : ""}
    <p class="sub" role="status" data-connect-status></p>
  </div>`;
}

function bindMcp(box, status) {
  box.querySelector("[data-connect-runsynergy]")?.addEventListener("click", async (event) => {
    const go = event.currentTarget;
    go.disabled = true;
    status.textContent = t("Opening RunSynergy sign-in…");
    try {
      const server = box.querySelector("[name=runsynergy_server]")?.value.trim() || null;
      const { data } = await post("sources/runsynergy/mcp/connect", { server });
      const url = signInUrl(data.url, window.location.origin);
      if (!url) throw new Error("RunSynergy's sign-in addresses must start with https://");
      window.location.assign(url);
    } catch (error) {
      status.textContent = t(error.message);
      go.disabled = false;
    }
  });
  box.querySelector("[data-unlink-runsynergy]")?.addEventListener("click", async (event) => {
    const unlink = event.currentTarget;
    if (!window.confirm(t("Unlink RunSynergy? The calendar link stays."))) return;
    unlink.disabled = true;
    try {
      const { data } = await post("sources/runsynergy/mcp/disconnect");
      box.querySelector("[data-runsynergy-mcp]").innerHTML = mcpHtml(data, "");
      status.textContent = t("Unlinked. RunSynergy no longer gives VibeSynergy access.");
      bindMcp(box, status);
    } catch (error) {
      status.textContent = t(error.message);
      unlink.disabled = false;
    }
  });
}

function bindRoles(box, status) {
  const choice = box.querySelector("[data-runsynergy-role-choice]");
  if (!choice) return;
  choice.addEventListener("change", async () => {
    const roles = [...choice.querySelectorAll("[name=runsynergy_role]:checked")].map((b) => b.value);
    try {
      await post("sources/runsynergy/roles", { roles });
      status.textContent = roles.length
        ? t("Saved. Your trainings appear under Races and events.")
        : t("Saved. No training comes in as an event.");
    } catch (error) {
      status.textContent = t(error.message);
    }
  });
}

export function bindRunsynergyConnect(view) {
  const box = view.querySelector("[data-runsynergy-connect]");
  if (!box) return;
  const button = box.querySelector("[data-save-runsynergy]");
  const status = box.querySelector("[data-connect-status]");
  const field = box.querySelector("[name=runsynergy_url]");
  const outcome = new URLSearchParams(location.hash.split("?")[1] || "").get("runsynergy");
  if (outcome) {
    status.textContent = t(OUTCOME[outcome] || N("RunSynergy did not link. Try again."));
    history.replaceState(null, "", location.pathname + location.search + "#/settings/sources");
  }
  bindMcp(box, status);
  bindRoles(box, status);
  button.addEventListener("click", async () => {
    field.removeAttribute("aria-invalid");
    if (!field.value.trim()) {
      field.setAttribute("aria-invalid", "true");
      field.focus();
      status.textContent = t("Paste your RunSynergy calendar link.");
      return;
    }
    button.disabled = true;
    try {
      const { data } = await post("sources/runsynergy/link", { url: field.value.trim() });
      field.value = "";
      field.placeholder = t("saved");
      status.textContent = t("RunSynergy connected ({host}). The group trainings come in within a few minutes.", { host: data.host });
    } catch (error) {
      status.textContent = t(error.message);
      field.setAttribute("aria-invalid", "true");
      field.focus();
    } finally {
      button.disabled = false;
    }
  });
}
