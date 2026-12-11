// Settings → Sources (split from pages/settings.js): each source's card with its
// connection, data and sync frequency, Garmin delivery per sport and intervals.icu notes.
import { summarySpan } from "./accordion.js";
import { get } from "./api.js";
import { esc, longDate, number, sourceName, timeOfDay, userDateTime } from "./format.js";
import { N, t } from "./i18n.js";
import { icuConnectHtml } from "./icu_connect.js";
import { runsynergyConnectHtml } from "./runsynergy_connect.js";
import { saveRow } from "./settings_pieces.js";

export function sourcesTabHtml(s, { focus = null, shared = false } = {}) {
  const rows = s.sources.filter((src) => src.id !== "demo" && src.id !== "caldav" && !src.import_only);
  const byId = Object.fromEntries(rows.map((src) => [src.id, src]));
  const preferred = ["garmin", "strava", "withings"];
  const ids = [
    ...preferred.filter((id) => byId[id]),
    ...rows.map((src) => src.id).filter((id) => !preferred.includes(id)),
  ];
  const cards = ids.map((id) => connectionCard(byId[id], { shared, settings: s }));
  const calendar = shared
    ? ""
    : `<details name="sources-extra"${focus === "calendar" ? " open" : ""}><summary>${t("Calendar")} ${summarySpan(t("Calendar link and feed"))}</summary><section class="card" data-caldav></section></details>`;
  const upload = shared
    ? ""
    : `<details name="sources-extra"><summary>${t("Upload activity files")} ${summarySpan(t("FIT, GPX, TCX or zip"))}</summary><div data-file-import></div></details>`;
  const parts = focus === "calendar" ? [calendar, ...cards, upload] : [...cards, calendar, upload];
  return [shared ? "" : addressNoticeHtml(s.address_notice), ...parts].filter(Boolean).join("");
}

// One-time notice after [server] public_url moved: what the owner still has to redo (#530).
function addressNoticeHtml(notice) {
  if (!notice) return "";
  return `<section class="card" data-address-notice role="status">
    <p>${t("Your public address changed. Connect your AI coach again with {url}, and update the callback address at Strava (and Withings).", { url: `<code>${esc(notice.mcp_url)}</code>` })}</p>
    <p><button class="btn" type="button" data-address-notice-dismiss>${t("Dismiss")}</button></p>
  </section>`;
}

export function accountLine(src) {
  const login = src.login;
  if (!login) return "";
  if (login.state === "logged in" && login.account) return t("Connected as {name}", { name: login.account });
  if (login.state === "logged in") return t("Connected");
  if (login.state === "login failing") return t(login.state);
  return t("Not connected");
}

// Sources whose past comes from an account export uploaded on their card.
export const ARCHIVE_TITLES = { garmin: N("Garmin history"), strava: N("Strava history") };

export function connectionCard(src, { shared, settings }) {
  const id = src.id;
  return `<section class="card" data-source="${esc(id)}">
    <div class="page-head"><h2>${esc(sourceName(id))}</h2><div>${esc(accountLine(src))}</div></div>
    ${budgetHtml(src.budget_wait)}
    ${shared ? "" : id === "garmin" ? garminConnect(src) : ""}
    ${shared ? "" : id === "strava" ? stravaConnect(src) : ""}
    ${shared ? "" : id === "intervals_icu" ? icuConnectHtml(src) : ""}
    ${shared ? "" : id === "intervals_icu" ? icuNotesHtml(src) : ""}
    ${shared ? "" : id === "intervals_icu" ? icuRidesHtml(src.garmin_rides) : ""}
    ${shared ? "" : id === "intervals_icu" ? icuPlanCopyHtml(src.plan_copy) + icuCopyErrorsHtml(src.plan_copy_errors) : ""}
    ${shared ? "" : id === "runsynergy" ? runsynergyConnectHtml(src) : ""}
    ${shared ? "" : id === "garmin" ? garminDeliveryHtml(src) : ""}
    ${shared ? "" : `<p><button class="btn" type="button" data-sync-now="${esc(id)}">${t("Sync now")}</button></p>
      <p class="sub" data-sync-status role="status"></p>`}
    ${!shared && ARCHIVE_TITLES[id] ? `<details name="source-${esc(id)}"><summary>${t(ARCHIVE_TITLES[id])} ${summarySpan(t("Import an export file"))}</summary><div data-archive-import="${esc(id)}"></div></details>` : ""}
    ${!shared && id === "withings" ? `<p class="sub">${t("Your Withings history comes in automatically, back to your first measurement. You don't need a Withings export.")}</p>` : ""}
    ${shared ? "" : sourceDataHtml(src, settings)}
  </section>`;
}

// Connected: the sign-in form waits in a closed "Sign in again" disclosure. Not connected:
// the form is the first thing on the card. One connection serves data and publishing.
export function signInBlock(src, form) {
  if (src.login?.state !== "logged in") return form;
  return `<details name="source-${esc(src.id)}"><summary>${t("Sign in again")} ${summarySpan(t("Signed in"))}</summary>${form}</details>`;
}

export function garminConnect(src) {
  const connected = src.login?.state === "logged in";
  const form = `<div class="settings-grid">
      <label>${t("Garmin email")} <input class="btn" name="garmin_email" type="email" autocomplete="username"></label>
      <label>${t("Garmin password")} <input class="btn" name="garmin_password" type="password" autocomplete="current-password"></label>
    </div>
    <p><button class="btn${connected ? "" : " primary"}" type="button" data-connect-garmin>${t(connected ? N("Sign in to Garmin") : N("Connect Garmin"))}</button></p>
    <div data-garmin-mfa hidden><label>${t("Sign-in code")} <input class="btn" name="garmin_code" inputmode="numeric" autocomplete="one-time-code"></label>
      <button class="btn" type="button" data-submit-mfa>${t("Continue sign-in")}</button></div>`;
  return `<div data-source-connect>
    ${signInBlock(src, form)}
    ${connected ? `<p><button class="btn" type="button" data-disconnect="garmin">${t("Disconnect Garmin")}</button></p>` : ""}
    <p class="sub" role="status" data-connect-status></p>
  </div>
`;
}

// Workouts VibeSynergy puts on Garmin itself, per sport; off = intervals.icu's push only.
export const DELIVERY_SPORTS = [["swim", N("Swimming")], ["run", N("Running")], ["ride", N("Cycling (outdoor and MTB)")]];

export function garminDeliveryHtml(src) {
  const on = new Set(src.garmin_delivery || []);
  return `<fieldset class="garmin-delivery"><legend>${t("Workouts from VibeSynergy on your Garmin")}</legend>
    ${DELIVERY_SPORTS.map(([k, label]) => `<label class="check"><input type="checkbox" name="garmin_delivery" value="${k}" data-autosave-skip${on.has(k) ? " checked" : ""}> ${t(label)}</label>`).join("")}
    <p class="sub">${t("VibeSynergy puts these workouts on your Garmin calendar itself. Strength and pilates always come from VibeSynergy. Indoor rides keep going to Zwift through intervals.icu.")}</p>
    ${garminMarksHtml(src)}
    <p class="sub" data-delivery-status role="status"></p></fieldset>`;
}

// The mark in front of VibeSynergy's workouts on Garmin: one for all, one per workout type, or
// none. A combined workout (multisport) joins its sports' marks unless it has its own.
export const MARK_TYPES = [["strength_training", N("Strength")], ["pilates", N("Pilates")], ["yoga", N("Yoga")], ["mobility", N("Mobility")], ["run", N("Running")], ["ride", N("Cycling")], ["swim", N("Swimming")]];

function garminMarksHtml(src) {
  const mode = src.garmin_mark_mode || "one";
  const perType = mode === "per_type";
  const radio = (value, label) => `<label class="check"><input type="radio" name="garmin_mark_mode" value="${value}" data-autosave-skip${mode === value ? " checked" : ""}> ${t(label)}</label>`;
  const marks = src.garmin_marks || {};
  const defaults = src.garmin_marks_default || {};
  const field = (name, value, placeholder, extra = "") => `<input class="btn garmin-mark" name="${name}" maxlength="8" autocomplete="off" data-autosave-skip value="${esc(value || "")}" placeholder="${esc(placeholder || "")}"${extra}>`;
  return `<div class="garmin-marks">
    <p>${t("Mark in front of the name")}</p>
    ${radio("one", N("One mark for all workouts"))}
    ${radio("per_type", N("A mark per workout type"))}
    ${radio("none", N("No mark"))}
    <div data-mark-one${mode === "one" ? "" : " hidden"}><label>${t("Mark")} ${field("garmin_mark", src.garmin_mark, src.garmin_mark_default)}</label></div>
    <div class="garmin-mark-types" data-mark-types${perType ? "" : " hidden"}>
      ${MARK_TYPES.map(([kind, label]) => `<label>${t(label)} ${field("garmin_marks", marks[kind] || defaults[kind], defaults[kind], ` data-kind="${kind}"`)}</label>`).join("")}
      <label>${t("Multisport")} ${field("garmin_marks", marks.multisport, "", ' data-kind="multisport"')}</label>
      <p class="sub">${t("Multisport (a brick, duathlon or triathlon) gets the marks of its sports in order, such as {example}, unless you fill in one mark for it.", { example: (defaults.ride || "") + (defaults.run || "") })}</p>
    </div>
    <p class="sub" data-mark-hint${mode === "none" ? " hidden" : ""}>${t("An emoji or symbol, so you see on your watch which workouts come from VibeSynergy. Empty: the default.")}</p>
  </div>`;
}

// Diary notes to intervals.icu: off by default, and only sent while intervals.icu
// keeps wellness comments private (Settings there: Private wellness data → Comments).
export function icuNotesHtml(src) {
  return `<label class="check"><input type="checkbox" name="icu_private_notes" data-autosave-skip${src.private_notes ? " checked" : ""}> ${t("Copy my diary notes to intervals.icu")}</label>
  <p class="sub">${t("They go to the day's wellness comments, only while those are private on intervals.icu (Settings → Private wellness data → Comments). Otherwise they stay in VibeSynergy.")}</p>
  <p class="sub" data-icu-notes-status role="status"></p>`;
}

// New indoor rides to Garmin (#477): one switch, off by default, greyed with its reason while
// Garmin is not linked. Details are behind a tap; a failure shows as a quiet warning icon
// there, never as a pop-up. "Remove from Garmin" undoes one upload (one confirmation).
export function icuRidesHtml(card) {
  if (!card) return "";
  const blocked = !card.garmin_ready;
  const last = card.last
    ? t("Last: {when}, {name}", { when: userDateTime(card.last.at), name: card.last.name || t("Ride") })
    : t("Nothing sent yet");
  const counts = t("{sent} sent, {skipped} skipped", { sent: card.sent, skipped: card.skipped });
  const warn = card.failure
    ? ` <span class="warn-icon" role="img" aria-label="${esc(t("Last upload failed"))}">⚠</span>`
    : "";
  const failure = card.failure
    ? `<p class="sub error-text">${esc(t("Last upload failed: {error}", { error: card.failure.error || "" }))}</p>`
    : "";
  const undo = card.last?.removable
    ? `<p><button class="btn" type="button" data-ride-remove="${esc(card.last.id)}">${t("Remove from Garmin")}</button></p>`
    : "";
  return `<div data-icu-rides>
  <label class="check"><input type="checkbox" name="garmin_rides" data-autosave-skip${card.on ? " checked" : ""}${blocked ? " disabled aria-describedby=\"rides-hint\"" : ""}> ${t("Send indoor rides to Garmin")}</label>
  <p class="sub" id="rides-hint">${blocked ? t("Connect Garmin first.") : t("New MyWhoosh rides on intervals.icu are uploaded to Garmin once. Rides Garmin already has are skipped.")}</p>
  <details><summary>${t("Details")}${warn} ${summarySpan(counts)}</summary>
    <p class="sub">${esc(last)}</p>${failure}${undo}
    <p class="sub" data-rides-status role="status"></p>
  </details>
  </div>`;
}

// The plan mirror's last copy to intervals.icu (#141): a quiet line with the audit as
// details. A copy is not a plan change, so it is not in the AI coach's messages.
const COPY_ACTIONS = {
  "icu.create": N("Added"),
  "icu.update": N("Updated"),
  "icu.move": N("Moved"),
  "icu.delete": N("Removed"),
};

export function icuPlanCopyHtml(copy) {
  if (!copy || !copy.at) return "";
  const when = userDateTime(copy.at);
  const line = copy.changes === 1
    ? t("Last copy of your plan to intervals.icu: {when}, 1 change", { when })
    : t("Last copy of your plan to intervals.icu: {when}, {n} changes", { when, n: copy.changes });
  const items = (copy.items || []).map((item) => {
    const action = COPY_ACTIONS[item.action] ? t(COPY_ACTIONS[item.action]) : item.action;
    return `<li>${esc(action)}: ${esc(item.name || "")} <span class="sub">${esc(userDateTime(item.at))}</span></li>`;
  });
  const more = copy.changes > items.length
    ? `<p class="sub">${esc(t("And {n} more.", { n: copy.changes - items.length }))}</p>`
    : "";
  return `<div data-icu-plan-copy>
    <p class="sub">${esc(line)}</p>
    <details><summary>${t("Details")}</summary>
    <p class="sub">${t("VibeSynergy copies your plan to intervals.icu after every sync, only what differs. A copy is not a plan change, so it is not in your AI coach's messages.")}</p>
    ${items.length ? `<ul>${items.join("")}</ul>` : ""}${more}
    </details>
  </div>`;
}

// Sessions intervals.icu did not accept at the last copy (#232), each with its reason. They
// still reach Garmin when VibeSynergy delivers that sport itself.
export function icuCopyErrorsHtml(errors) {
  if (!Array.isArray(errors) || !errors.length) return "";
  const line = errors.length === 1
    ? t("intervals.icu did not accept 1 session of your plan.")
    : t("intervals.icu did not accept {n} sessions of your plan.", { n: errors.length });
  const items = errors.map((e) => `<li>${esc(e.name || "")} (${esc(longDate(e.date))})<br><span class="sub">${esc(e.error || "")}</span></li>`);
  return `<div data-icu-copy-errors>
    <p><span class="chip warning">${esc(t("Not copied"))}</span> ${esc(line)}</p>
    <details><summary>${t("Details")}</summary><ul>${items.join("")}</ul></details>
  </div>`;
}

export async function icuNotesCheck(status) {
  try {
    const { data } = await get("icu-notes/status");
    if (!status.isConnected) return;
    status.textContent = !data.connected
      ? t("intervals.icu is not connected, so nothing is copied.")
      : data.private
        ? t("Comments are private on intervals.icu: notes are copied.")
        : t("Comments are not private on intervals.icu yet, so nothing is copied.");
  } catch (error) {
    if (status.isConnected) status.textContent = t("Not saved: {error}", { error: error.message });
  }
}

export function stravaConnect(src) {
  const connected = src.login?.state === "logged in";
  const form = `${src.login?.app_set ? "" : `<div class="settings-grid">
      <label>${t("Strava app ID")} <input class="btn" name="client_id" inputmode="numeric" autocomplete="off"></label>
      <label>${t("Strava app secret")} <input class="btn" name="client_secret" type="password" autocomplete="off"></label>
    </div>`}
    <p><button class="btn${connected ? "" : " primary"}" type="button" data-connect-strava>${t(connected ? N("Sign in to Strava") : N("Connect Strava"))}</button></p>`;
  return `<div data-source-connect>
    ${signInBlock(src, form)}
    ${connected ? `<p><button class="btn" type="button" data-disconnect="strava">${t("Disconnect Strava")}</button></p>` : ""}
    <p class="sub" role="status" data-connect-status></p>
  </div>`;
}

// What a source collects and how often it syncs, on its own card, collapsed.
export function sourceDataHtml(src, s) {
  const datasets = src.datasets?.length && src.id !== "demo" ? datasetSection(src) : "";
  const schedule = scheduleHtml(s, { only: src.id });
  if (!datasets && !schedule) return "";
  const synced = (src.datasets || []).filter((d) => d.synced).length;
  const summary = src.datasets?.length
    ? `${esc(t("Data and frequency"))} ${summarySpan(t("{n} of {total} kinds of data", { n: number(synced), total: number(src.datasets.length) }))}`
    : `${esc(t("How often"))} ${summarySpan(t("Per kind of data"))}`;
  return `<details class="collapsible" name="source-${esc(src.id)}"><summary>${summary}</summary>${datasets}${schedule}</details>`;
}

export function datasetSection(src) {
  return `<div class="settings-section" data-section="source" data-source="${esc(src.id)}">
    <h3>${esc(t("Data to collect"))}</h3>
    <label class="check"><input type="checkbox" name="enabled"${src.enabled ? " checked" : ""}> ${t("Enabled")}</label>
    <div class="settings-datasets">${src.datasets.map((d) => `<label class="check" title="${esc(t(d.description))}"><input type="checkbox" name="dataset" value="${esc(d.name)}"${d.synced ? " checked" : ""}>
      <span>${esc(d.name)}<span class="muted"> · ${esc(t(d.description))}${d.default ? "" : ` (${t("off by default")})`}</span></span></label>`).join("")}</div>
    ${saveRow()}
  </div>`;
}

// How often each source (and the Garmin calendar, the drop folder, the alert check) runs.
export const INTERVALS = [
  ["garmin", N("Garmin Connect: everything")],
  ["garmin.scheduled_workouts", N("Garmin training calendar (plans and races)")],
  ["withings", N("Withings (instant updates arrive anyway; this is the safety net)")],
  ["strava", N("Strava (instant updates arrive anyway; this is the safety net)")],
  ["dropfolder", N("Drop folder check")],
  ["alerts", N("Alert check")],
];

// `only`: the rows of one source (on its card); without it the service rows (System).
export function scheduleHtml(s, { only = null } = {}) {
  const enabled = new Set(s.sources.filter((src) => src.enabled).map((src) => src.id));
  const service = new Set(["dropfolder", "alerts"]);
  const rows = INTERVALS.filter(([key]) =>
    only ? key.split(".")[0] === only && enabled.has(only) : service.has(key))
    .map(([key, label]) => {
      const configured = s.schedule.configured[key];
      const fallback = s.schedule.defaults[key];
      return `<label>${esc(t(label))} <input class="btn" type="number" min="0" step="1" data-interval="${esc(key)}" value="${esc(configured ?? "")}" placeholder="${esc(fallback ? t("{n} (default)", { n: number(fallback) }) : t("off"))}"></label>`;
    })
    .join("");
  if (!rows) return "";
  const head = only ? `<h3>${t("How often")}</h3>` : `<h2>${t("How often")}</h2>`;
  const tag = only ? "div" : "section";
  return `<${tag} class="${only ? "" : "card "}settings-section" data-section="schedule">
    ${head}
    <p class="sub">${t("Minutes between syncs; 0 turns one off, empty is the default. Applies straight away.")}</p>
    <div class="settings-grid">${rows}</div>
    ${saveRow()}
  </${tag}>`;
}

// Strava asked us to wait: what that means, in plain words.
export function budgetHtml(wait) {
  if (!wait) return "";
  const text = t("Strava is busy; new activities will come in after {time}.", { time: timeOfDay(wait.until) });
  return `<div class="notice info" role="status">${esc(text)}</div>`;
}
