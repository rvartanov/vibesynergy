// Settings → System (split from pages/settings.js): localisation (region, language, time
// zone and the display parts), appearance (theme, palette), the configuration file and the portal addresses.
// `draw` redraws the whole Settings page after a change.
import { summarySpan } from "./accordion.js";
import { get, invalidateMeta, post } from "./api.js";
import { esc, localisation, REGIONS, regionParts, setLocalisation } from "./format.js";
import { languageChoice, N, t } from "./i18n.js";
import { PALETTES, storedPalette, storedTheme } from "./theme.js";
import { reportSaveError } from "./settings_autosave.js";
import { saveRow, select } from "./settings_pieces.js";

export const ZONES = [
  "Europe/Amsterdam",
  "Europe/Brussels",
  "Europe/Berlin",
  "Europe/Paris",
  "Europe/London",
  "Europe/Madrid",
  "UTC",
  "America/New_York",
  "America/Chicago",
  "America/Denver",
  "America/Los_Angeles",
];

export const PALETTE_NAMES = {
  vibesynergy: N("VibeSynergy (standard)"),
  volt: N("Volt"),
  stroom: N("Stroom"),
  hartslag: N("Hartslag"),
};

export function appearanceHtml(prefs) {
  const themeChoice = storedTheme();
  const paletteChoice = storedPalette() || prefs.palette || "vibesynergy";
  return `<section class="card settings-section" data-section="appearance">
    <h2>${t("Theme")}</h2>
    <div class="settings-grid">
      <label>${t("Colour theme")} <select class="btn" name="palette" data-autosave-skip>${PALETTES.map((v) => `<option value="${esc(v)}"${v === paletteChoice ? " selected" : ""}>${esc(t(PALETTE_NAMES[v]))}</option>`).join("")}</select></label>
      <label>${t("Light or dark")} <select class="btn" name="theme" data-autosave-skip>${[["auto", t("System")], ["light", t("Light")], ["dark", t("Dark")]].map(([v, label]) => `<option value="${esc(v)}"${v === themeChoice ? " selected" : ""}>${esc(label)}</option>`).join("")}</select></label>
    </div>
    <p class="sub" data-appearance-status role="status" aria-live="polite"></p>
  </section>
  <section class="card" data-refresh>
    <h2>${t("Page refresh")}</h2>
    <p class="sub">${t("Pages with data reload by themselves while open, so a finished sync shows up. Pages with forms (Settings, Diary, SQL) never do.")}</p>
    <div class="settings-grid"><label>${t("Reload every")} ${select("refresh_min", [["0", t("never")], ["1", t("minute")], ["5", t("5 minutes")], ["15", t("15 minutes")], ["30", t("30 minutes")]], String(prefs.refresh_min ?? 5))}</label></div>
    <div class="settings-save"><span class="sub" data-refresh-status>${t("Saved at once; the same on every device.")}</span></div>
  </section>`;
}

// Daily advice (#89): who decides today's colour, safety and words.
export function dailyAdviceHtml(prefs) {
  const chosen = ["ai", "rules", "off"].includes(prefs.daily_advice) ? prefs.daily_advice : "ai";
  return `<section class="card" data-daily-advice aria-labelledby="daily-advice-title">
    <h2 id="daily-advice-title">${t("Daily advice")}</h2>
    <div class="settings-grid"><label>${t("Today's advice comes from")} ${select("daily_advice", [["ai", t("Your AI coach (recommended)")], ["rules", t("The fixed rules only")], ["off", t("Off: no daily advice")]], chosen)}</label></div>
    <p class="sub">${t("With your AI coach, its advice decides the colour, the safety level and the reasons. When there is no valid advice from it, the fixed rules give the advice and the page says why. One rule stays fixed: on its own, your AI coach can never make illness, a red-flag complaint, pain of 7 or more, or an injury that changes how you move milder than the rules.")}</p>
    <div class="settings-save"><span class="sub" data-daily-advice-status role="status" aria-live="polite">${t("Saved at once; the same on every device.")}</span></div>
  </section>`;
}

// Localisation (#436): language, time zone and one region that fills every display part
// (dates, clock, first weekday, numbers, distance, elevation, weather, body measures). Behind
// "Custom" each part can be set on its own. The region and the parts are a preference: they
// save at once and apply on every device; the time zone is in the config file.
export const REGION_NAMES = {
  nl: N("Netherlands"),
  us: N("United States"),
  uk: N("United Kingdom"),
  de: N("Germany/Europe"),
};

export const PART_CHOICES = {
  date_order: [N("Date"), [["dmy", N("dd-mm-yyyy")], ["mdy", N("mm/dd/yyyy")]]],
  clock: [N("Time"), [["24", N("24 hours (19:30)")], ["12", N("12 hours (7:30 PM)")]]],
  week_start: [N("Week starts on"), [["mon", N("Monday")], ["sun", N("Sunday")]]],
  decimal: [N("Numbers"), [["comma", N("1.234,5 (decimal comma)")], ["point", N("1,234.5 (decimal point)")]]],
  distance: [N("Distance, pace and speed"), [["km", N("km, min/km, km/h")], ["mi", N("mi, min/mi, mph")]]],
  elevation: [N("Elevation"), [["m", N("Metres (m)")], ["ft", N("Feet (ft)")]]],
  temperature: [N("Temperature"), [["c", N("Celsius (°C)")], ["f", N("Fahrenheit (°F)")]]],
  wind: [N("Wind"), [["kmh", N("km/h")], ["ms", "m/s"], ["kn", N("Knots (kn)")], ["bft", N("Beaufort (Bft)")], ["mph", "mph"]]],
  weight: [N("Weight"), [["kg", N("Kilograms (kg)")], ["lb", N("Pounds (lb)")]]],
  height: [N("Height"), [["cm", N("Centimetres (cm)")], ["in", N("Inches (in)")]]],
};

// The parts that differ from the region's own, for the closed "Custom" row.
export function customParts(loc) {
  const base = regionParts(loc.region);
  return Object.keys(PART_CHOICES).filter((part) => loc[part] !== base[part]);
}

function customSummary(loc) {
  const parts = customParts(loc);
  return parts.length ? parts.map((part) => t(PART_CHOICES[part][0])).join(", ") : t("All as the region");
}

function localSelect(name, options, current) {
  return `<select class="btn" name="${name}" data-autosave-skip>${options.map(([v, label]) => `<option value="${esc(v)}"${v === current ? " selected" : ""}>${esc(label)}</option>`).join("")}</select>`;
}

export function regionHtml(s, prefs = {}) {
  const loc = localisation();
  const zones = ZONES.includes(s.user.timezone) ? ZONES : [s.user.timezone, ...ZONES];
  const langChoice = languageChoice() || prefs.language || "auto";
  const parts = Object.entries(PART_CHOICES).map(([part, [label, options]]) =>
    `<label>${esc(t(label))} ${localSelect(`loc_${part}`, options.map(([v, text]) => [v, t(text)]), loc[part])}</label>`).join("");
  return `<section class="card settings-section" data-section="user" data-localisation aria-labelledby="localisation-title">
    <h2 id="localisation-title">${t("Localisation")}</h2>
    <div class="settings-grid">
      <label>${t("Region")} ${localSelect("region", REGIONS.map((r) => [r, t(REGION_NAMES[r])]), loc.region)}</label>
      <label>${t("Language")} ${localSelect("language", [["auto", t("Like this browser")], ["en", "English"], ["nl", "Nederlands"]], langChoice)}</label>
      <label>${t("Time zone")} ${select("timezone", zones.map((zone) => [zone, zone]), s.user.timezone)}</label>
    </div>
    <p class="sub">${t("The region sets how dates, times, numbers and units look; values are kept in metric. The language sets the portal's texts and the Dashboard's advice; alert emails use it too (English when it follows the browser).")}</p>
    <details class="collapsible settings-more" data-localisation-custom><summary>${t("Custom choices")} ${summarySpan(customSummary(loc), "data-custom-summary")}</summary>
      <div class="settings-grid">${parts}</div>
      <p class="sub">${t("Picking a region sets all of these again.")}</p>
    </details>
    <p class="sub" data-localisation-status role="status" aria-live="polite">${t("Saved at once; the same on every device.")}</p>
    <p class="sub">${t("Sex, heart rates and thresholds are under Training.")} <a href="#/zones">${t("Zones & thresholds")}</a>
      · ${t("Notes for your AI coach and what to remember are on the Coach page.")} <a href="#/coach/memory">${t("Coach settings")}</a></p>
    ${saveRow()}
  </section>`;
}

// Region and parts save at once as the `localisation` preference. Picking a region fills all
// parts; a part chosen on its own is kept as custom. The select that changed is never redrawn.
export function bindLocalisation(view) {
  const root = view.querySelector("[data-localisation]");
  if (!root) return;
  const status = root.querySelector("[data-localisation-status]");
  const regionEl = root.querySelector("[name=region]");
  const show = (loc) => {
    for (const part of Object.keys(PART_CHOICES)) {
      const el = root.querySelector(`[name=loc_${part}]`);
      if (el && document.activeElement !== el) el.value = loc[part];
    }
    root.querySelector("[data-custom-summary]").textContent = customSummary(loc);
  };
  const save = async (region, custom, control) => {
    const next = { ...regionParts(region, custom), chosen: true };
    setLocalisation(next);
    show(next);
    try {
      await post("prefs", { changes: { localisation: { region, custom } } });
      invalidateMeta();
      window.dispatchEvent(new Event("vibesynergy-prefs"));
      status.classList.remove("error-text");
      status.textContent = t("Saved.");
    } catch {
      reportSaveError(status, () => control.dispatchEvent(new Event("change")));
    }
  };
  regionEl.addEventListener("change", () => save(regionEl.value, {}, regionEl));
  for (const part of Object.keys(PART_CHOICES)) {
    const el = root.querySelector(`[name=loc_${part}]`);
    el?.addEventListener("change", () => {
      const loc = { ...localisation(), [part]: el.value };
      const custom = Object.fromEntries(customParts(loc).map((p) => [p, loc[p]]));
      save(loc.region, custom, el);
    });
  }
}

export function configurationHtml(s) {
  const ro = s.read_only;
  const here = location.hostname.toLowerCase();
  const hosts = s.portal_hosts || [];
  const main = ro.canonical_url || ro.portal_url;
  let mainHost = "";
  try { mainHost = main ? new URL(main).hostname.toLowerCase() : ""; } catch { mainHost = ""; }
  const aliases = ro.aliases || [];
  const aliasList = aliases.length
    ? `<ul class="alias-list">${aliases.map((url) => `<li><code>${esc(url)}</code></li>`).join("")}</ul>`
    : `<span class="sub">${t("No other addresses.")}</span>`;
  const list = hosts.length
    ? `<ul class="host-list">${hosts.map((host) => `<li><code>${esc(host)}</code>${host === mainHost ? ` <span class="chip">${t("main address")}</span>` : ""}${host === here ? ` <span class="chip">${t("you are here")}</span>` : ""}
        <button class="btn" type="button" data-remove-host="${esc(host)}" aria-label="${esc(t("Remove {host}", { host }))}">${t("Remove")}</button></li>`).join("")}</ul>`
    : `<p class="sub">${t("No extra domains.")}</p>`;
  return `<section class="card" data-configuration>
        <h2>${t("Configuration")}</h2>
        <dl class="settings-system">
          <dt>${t("Address")}</dt><dd data-canonical>${main ? `<code>${esc(main)}</code><br><span class="sub">${t("Every link in mail, notices and push uses this address.")}</span>` : `<code>${esc(t("port {n}", { n: s.portal.port }))}</code>`}</dd>
          <dt>${t("Also reachable at")}</dt><dd data-aliases>${aliasList}${ro.redirect_aliases && aliases.length ? `<br><span class="sub">${t("Pages opened there go on to the address above.")}</span>` : ""}</dd>
          <dt>${t("Portal on this server")}</dt><dd><code>${esc(ro.local_url)}</code></dd>
          <dt>${t("Public address")}</dt><dd>${ro.public_url ? `<code>${esc(ro.public_url)}/vibesynergy</code><br><span class="sub">${t("For coach apps and webhooks: services on the internet reach VibeSynergy here.")}</span>` : esc(t("not set: [server] public_url is empty"))}</dd>
          <dt>${t("Share links")}</dt><dd data-share-base>${ro.share_base ? `<code>${esc(ro.share_base)}/vibesynergy/share/…</code>` : esc(t("no address set"))}</dd>
          <dt>${t("MCP endpoint (public)")}</dt><dd><code>${esc(ro.mcp_url || t("not set: [server] public_url is empty"))}</code></dd>
          <dt>${t("Config file")}</dt><dd><code>${esc(s.config_path)}</code></dd>
          <dt>${t("Data folder")}</dt><dd><code>${esc(ro.data_dir)}</code></dd>
        </dl>
        <h3 class="settings-subhead" id="portal-domains">${t("Portal domains")}</h3>
        <p class="sub">${t("Names the portal answers on. The first one is the main address, unless canonical_url is set under [server]. DNS and the web server in front (Caddy) must also send the name to the portal; VibeSynergy only allows it. A change applies after a restart.")}</p>
        ${list}
        <form data-dirty-key="portal-host-add" class="host-add" data-add-host aria-labelledby="portal-domains">
          <label>${t("Add a domain")} <input class="btn" name="host" autocomplete="off" spellcheck="false" inputmode="url" placeholder="vibesynergy.example.org" required></label>
          <button class="btn" type="submit">${t("Add")}</button>
        </form>
        <p class="sub" data-host-status role="status" aria-live="polite"></p>
        ${addressesHtml(s)}
        <p class="sub">${t("The ports and the folders change only in the config file, because a wrong value can cut off this portal.")}</p>
      </section>`;
}

// Settings → System → Addresses (#231): the public and the own address, and which one
// new share links use. Saved with its button, after a reachability check.
function addressesHtml(s) {
  const a = s.addresses || {};
  const input = (name, value, placeholder) =>
    `<input class="btn" type="url" name="${name}" value="${esc(value || "")}" placeholder="${esc(placeholder)}" autocomplete="off" spellcheck="false" inputmode="url" data-autosave-skip>`;
  return `<h3 class="settings-subhead" id="addresses-title">${t("Addresses")}</h3>
        <form data-dirty-key="portal-addresses" class="addresses-form" data-addresses aria-labelledby="addresses-title" novalidate>
          <div class="settings-grid">
            <label>${t("Public address")} ${input("public_url", a.public_url, "https://server.example.ts.net")}
              <span class="sub">${t("Where services on the internet reach VibeSynergy: logins, webhooks and coach apps. Usually the Tailscale Funnel name.")}</span></label>
            <label>${t("Own address")} ${input("canonical_url", a.canonical_url, "https://app.example.org")}
              <span class="sub">${t("The address of this portal, used in mail, notices and login links. Empty: the first portal domain, else the tailnet name.")}</span></label>
            <label>${t("Share links use")} ${select("share_links", [["public", t("The public address")], ["own", t("The own address")]], a.share_links === "own" ? "own" : "public")}
              <span class="sub">${t("Existing links keep working on both addresses: only the start of a new link changes.")}</span></label>
          </div>
          <p class="notice" data-address-warning role="alert" hidden></p>
          <div class="settings-save"><button class="btn primary" type="submit" data-address-save>${t("Save addresses")}</button>
            <span class="sub" data-address-status role="status" aria-live="polite">${t("Applies after a restart.")}</span></div>
        </form>`;
}

// Messages the server sends for this form, so they show translated.
export const ADDRESS_MESSAGES = [
  N("The public address must be https://name, without a path."),
  N("The own address must be https://name, without a path."),
  N("This address is only reachable inside your own network; people outside cannot open the link."),
  N("This address cannot be found in DNS now; people outside cannot open the link until it can."),
];

export function bindAddresses(view, ctx, draw) {
  const form = view.querySelector("[data-addresses]");
  if (!form) return;
  const warning = form.querySelector("[data-address-warning]");
  const status = form.querySelector("[data-address-status]");
  const button = form.querySelector("[data-address-save]");
  const values = () => ({
    public_url: form.querySelector("[name=public_url]").value,
    canonical_url: form.querySelector("[name=canonical_url]").value,
    share_links: form.querySelector("[name=share_links]").value,
  });
  const say = (message) => (ADDRESS_MESSAGES.includes(message) ? t(message) : message);
  // A warning asks for a second press; changing a value asks for a new check.
  let confirmed = null;
  form.addEventListener("input", () => {
    confirmed = null;
    warning.hidden = true;
    button.textContent = t("Save addresses");
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const wanted = values();
    const key = JSON.stringify(wanted);
    status.classList.remove("error-text");
    try {
      if (confirmed !== key) {
        status.textContent = t("Checking the address…");
        const check = await post("settings/addresses/check", wanted);
        if (ctx.stale()) return;
        if (check.data.warning) {
          warning.textContent = `${say(check.data.warning)} (${check.data.share_base})`;
          warning.hidden = false;
          confirmed = key;
          button.textContent = t("Save anyway");
          status.textContent = t("The choice is yours: save anyway, or change the address.");
          return;
        }
      }
      const reply = await post("settings", { changes: { server: wanted } });
      if (ctx.stale()) return;
      draw(view, { ...ctx, s: reply.data }, t("Addresses saved. Restart VibeSynergy to use them."));
    } catch (error) {
      status.classList.add("error-text");
      status.textContent = t("Not saved: {error}", { error: say(error.message) });
    }
  });
}

// The server refuses to drop the name this page runs on without a second yes.
export const CURRENT_HOST_WARNING = N("You opened this page on that address. After the restart it will no longer work here.");

export const HOST_MESSAGES = [
  CURRENT_HOST_WARNING,
  N("Enter a domain name, for example vibesynergy.example.org."),
  N("Enter a domain name, not an IP address."),
  N("That is not a valid domain name."),
  N("That address is already allowed."),
  N("That address is not in the list."),
];

export function bindPortalHosts(view, ctx, draw) {
  const root = view.querySelector("[data-configuration]");
  if (!root) return;
  const status = root.querySelector("[data-host-status]");
  const say = (error) => {
    status.classList.add("error-text");
    status.textContent = HOST_MESSAGES.includes(error.english) ? error.message : t("Not saved: {error}", { error: error.message });
  };
  const done = (reply, message) => {
    if (ctx.stale()) return;
    draw(view, { ...ctx, s: reply.data }, message);
  };
  root.querySelector("[data-add-host]")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const input = event.target.querySelector("[name=host]");
    try {
      const reply = await post("settings/portal_hosts", { action: "add", host: input.value });
      done(reply, t("{host} added. Restart VibeSynergy to use it.", { host: input.value.trim().toLowerCase() }));
    } catch (error) {
      input.setAttribute("aria-invalid", "true");
      say(error);
    }
  });
  root.querySelectorAll("[data-remove-host]").forEach((button) => {
    button.addEventListener("click", async () => {
      const host = button.dataset.removeHost;
      const current = host === location.hostname.toLowerCase();
      const question = current
        ? `${t(CURRENT_HOST_WARNING)} ${t("Remove {host} anyway?", { host })}`
        : t("Remove {host}? The portal stops answering on it after the restart.", { host });
      if (!window.confirm(question)) return;
      const send = (confirm) => post("settings/portal_hosts", { action: "remove", host, confirm });
      try {
        let reply;
        try {
          reply = await send(current);
        } catch (error) {
          if (error.english !== CURRENT_HOST_WARNING || !window.confirm(`${t(CURRENT_HOST_WARNING)} ${t("Remove {host} anyway?", { host })}`)) throw error;
          reply = await send(true);
        }
        done(reply, t("{host} removed. This applies after a restart.", { host }));
      } catch (error) {
        say(error);
      }
    });
  });
}

// Exercise pictures (#300): which installed picture set the exercise library shows, or none,
// and whether an exercise it lacks takes its pictures from the other sets (on by default).
// Only offered when more than one set is installed; a choice saves at once. Each option
// names the set's licence, so the credit is visible where the choice is made.
export async function mountExercisePictures(host) {
  if (!host) return;
  let state;
  try {
    state = (await get("exercises/picture-sets"))?.data;
  } catch {
    return;
  }
  const sets = state?.sets || [];
  if (sets.length < 2) return;
  const current = state.choice === "none" ? "none" : state.active;
  const options = [...sets.map((s) => [s.id, `${s.name} (${s.licence})`]), ["none", t("No pictures")]];
  host.innerHTML = `<section class="card settings-section" data-exercise-pictures aria-labelledby="exercise-pictures-title">
    <h2 id="exercise-pictures-title">${esc(t("Exercise pictures"))}</h2>
    <div class="settings-grid"><label>${esc(t("Picture set"))} <select class="btn" name="exercise_pictures" data-autosave-skip>${options.map(([v, label]) => `<option value="${esc(v)}"${v === current ? " selected" : ""}>${esc(label)}</option>`).join("")}</select></label>
      <label class="check"><input type="checkbox" name="exercise_pictures_fill" data-autosave-skip${state.fill === false ? "" : " checked"}> ${esc(t("Fill gaps from the other sets"))}</label></div>
    <p class="sub" data-exercise-pictures-status role="status" aria-live="polite">${esc(t("Saved at once; the same on every device."))}</p>
  </section>`;
  const status = host.querySelector("[data-exercise-pictures-status]");
  const fill = host.querySelector("[name=exercise_pictures_fill]");
  const save = async (changes, control) => {
    try {
      await post("prefs", { changes });
      window.dispatchEvent(new Event("vibesynergy-exercise-pictures"));
      status.classList.remove("error-text");
      status.textContent = t("Saved.");
    } catch {
      reportSaveError(status, () => control.dispatchEvent(new Event("change")));
    }
  };
  // Filling gaps means nothing without pictures.
  const sync = (value) => { fill.disabled = value === "none"; };
  sync(current);
  host.querySelector("select").addEventListener("change", (event) => {
    sync(event.target.value);
    save({ exercise_pictures: event.target.value }, event.target);
  });
  fill.addEventListener("change", (event) => save({ exercise_pictures_fill: event.target.checked }, event.target));
}
