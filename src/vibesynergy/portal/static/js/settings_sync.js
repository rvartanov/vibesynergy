// Settings → Publishing and sync (split from pages/settings.js): what VibeSynergy
// writes from one service to another (publishing workouts, calendars).
import { summarySpan } from "./accordion.js";
import { ago, esc, number, sourceName, userDate } from "./format.js";
import { language, N, t } from "./i18n.js";
import { select } from "./settings_pieces.js";

// Where the quotes come from (8-11): name and who, all public domain, none religious.
const QUOTE_PROVIDERS = {
  builtin: [N("Built-in list"), N("127 quotes checked against their source")],
  wikiquote: [N("Wikiquote"), N("topic pages with author and work")],
  quotable: [N("Quotable"), N("free quote API with topics")],
  zenquotes: [N("ZenQuotes"), N("free quote API; shown with 'via zenquotes.io'")],
};
const QUOTE_SOURCES = {
  writers: [N("Writers and poets"), N("Shakespeare, Thoreau, Emerson, Whitman, Austen and others")],
  stoics: [N("Stoics"), N("Marcus Aurelius, Epictetus, Juvenal")],
  science: [N("Scientists"), N("Darwin, Faraday, Franklin, Adam Smith")],
  explorers: [N("Explorers and nature"), N("Shackleton, John Muir")],
  maxims: [N("Maxims"), N("La Rochefoucauld")],
};

// Settings → Publishing and sync: what VibeSynergy writes from one service to another.
export function statusLine(tone, text) {
  return `<li><span class="chip ${tone}">${esc(tone === "good" ? t("OK") : t("Needs action"))}</span> ${text}</li>`;
}

const PLATFORM = { strava: "Strava", garmin: "Garmin" };

// One line per place under "Publish to" (#175): connected, may write, last synced and
// the workouts that need a look, with a link to the first one.
function targetLine(platform, login, pub) {
  const sources = `<a href="#/settings/sources">${t("Connect in Sources")}</a>`;
  if (login?.state !== "logged in") {
    const text = platform === "strava" ? t("Strava is not connected.") : t("Garmin is not connected.");
    return statusLine("warning", `${esc(text)} ${sources}`);
  }
  if (platform === "strava" && login.write_access !== "granted") {
    return statusLine("warning", `${esc(t("Strava is connected, but VibeSynergy may not edit descriptions. Sign in to Strava again and allow uploads."))} <a href="#/settings/sources">${t("Sources")}</a>`);
  }
  const ok = platform === "strava"
    ? t("Strava is connected and VibeSynergy may edit descriptions.")
    : t("Garmin is connected and VibeSynergy may edit descriptions.");
  const last = pub.last_at
    ? t("Last synced {when}.", { when: ago(pub.last_at) })
    : t("Nothing published here yet.");
  if (!pub.needs_review) return statusLine("good", `${esc(ok)} ${esc(last)}`);
  const look = pub.needs_review === 1
    ? t("1 workout needs a look.")
    : t("{n} workouts need a look.", { n: number(pub.needs_review) });
  const link = pub.review_activity
    ? ` <a href="#/activity/${encodeURIComponent(pub.review_activity)}">${t("Open the workout")}</a>`
    : "";
  return statusLine("warning", `${esc(ok)} ${esc(last)} ${esc(look)}${link}`);
}

export function publicationStatus(s) {
  const byId = Object.fromEntries(s.sources.map((src) => [src.id, src]));
  const pub = s.cross_sync?.publication || {};
  const targets = s.publication?.targets || ["strava", "garmin"];
  const lines = targets.map((platform) => targetLine(platform, byId[platform]?.login, pub[platform] || {}));
  // The figures come from Garmin even when nothing is published there.
  if (!targets.includes("garmin") && byId.garmin?.login?.state !== "logged in") {
    lines.push(statusLine("warning", `${esc(t("Garmin is not connected, so there are no figures to publish."))} <a href="#/settings/sources">${t("Connect in Sources")}</a>`));
  }
  return `<ul class="sync-status">${lines.join("")}</ul>`;
}

export function publicationOptions(s) {
  const pub = s.publication;
  const pubLabelDefaults = pub.defaults.labels[language()] || pub.defaults.labels.en;
  const lang = pub.language || pub.auto?.language || language();
  const targets = pub.targets || ["strava", "garmin"];
  return `<div data-publication>
    <fieldset class="settings-field" aria-describedby="sync-auto-help"><legend>${t("New workouts")}</legend>
      <label class="check"><input type="radio" name="new_workouts" value="public"${pub.auto_publish ? " checked" : ""}> ${t("Public: published by themselves")}</label>
      <label class="check"><input type="radio" name="new_workouts" value="only_me"${pub.auto_publish ? "" : " checked"}> ${t("Only me: you publish them yourself")}</label>
    </fieldset>
    <fieldset class="settings-field" aria-describedby="sync-targets-help"><legend>${t("Publish to")}</legend>
      ${["strava", "garmin"].map((p) => `<label class="check"><input type="checkbox" name="publish_target" value="${p}"${targets.includes(p) ? " checked" : ""}> ${PLATFORM[p]}</label>`).join("")}
    </fieldset>
    <label class="check"><input type="checkbox" name="text_sync_enabled" aria-describedby="sync-texts-help"${pub.text_sync_enabled ? " checked" : ""}> ${t("Keep name, texts and gear the same everywhere")}</label>
    <label class="check"><input type="checkbox" name="auto_name_enabled" aria-describedby="sync-names-help"${pub.auto_name_enabled !== false ? " checked" : ""}> ${t("Give workouts a name automatically")}</label>
    <details class="sub-more" name="sync-help"><summary>${t("How publishing works")} ${summarySpan(t("When, where and what"))}</summary><p class="sub" id="sync-auto-help">${t("Public: a new workout is published within about 15 minutes, and the Publish tick on the workout starts on. Only me: nothing is published until you tick Publish on the workout. Who can see the activity on Strava itself is still set on Strava. Workouts from before you choose Public stay as they are.")}</p><p class="sub" id="sync-targets-help">${t("A published workout gets VibeSynergy's section on each place you tick, below the text that is already there.")}</p><p class="sub" id="sync-texts-help">${t("A published workout gets the same name, public text and gear in VibeSynergy and on the places you publish to. Change it in one place and the others follow within a few minutes; every version stays in the workout's history. Strava takes one bike or pair of shoes, Garmin the gear you matched on the Gear page; swim gear such as a pull buoy stays in VibeSynergy. Your private text is never sent. Who can see the activity on Strava stays set on Strava.")} <a href="#/gear">${t("Match your gear")}</a></p><p class="sub" id="sync-names-help">${t("When the AI coach writes the insight of a new workout, it gives the workout a name that fits what you did, in the language of the text. Without an insight the workout keeps its name from Garmin or Strava. Change a name yourself, here or on Strava or Garmin, and it stays: the AI coach no longer names that workout. Workouts from before this setting keep their name.")}</p></details>
    <details><summary>${t("What goes in the text")}</summary>
      <div class="settings-grid"><label>${t("Language of the text")} <select class="btn" name="publication_language">${[["nl", "Nederlands"], ["en", "English"]].map(([v, label]) => `<option value="${v}"${v === lang ? " selected" : ""}>${label}</option>`).join("")}</select></label></div>
      <label class="check"><input type="checkbox" name="quote_enabled"${pub.quote_enabled ? " checked" : ""}> ${t("Add a sourced quote")}</label>
      <label class="check"><input type="checkbox" name="weather_enabled"${pub.weather_enabled ? " checked" : ""}> ${t("Add the weather during the activity")}</label>
      <fieldset class="settings-field"><legend>${t("Where quotes are fetched")}</legend>
        <p class="sub">${t("New quotes are fetched from the sources you switch on whenever a topic runs low. Only authors who died more than 70 years ago, nothing religious; every quote is used once.")}</p>
        ${pub.providers.map((p) => `<label class="check"><input type="checkbox" name="quote_provider" value="${esc(p)}"${pub.quote_providers.includes(p) ? " checked" : ""}> ${esc(t(QUOTE_PROVIDERS[p]?.[0] || p))} <span class="sub">(${esc(t(QUOTE_PROVIDERS[p]?.[1] || ""))}${p === "builtin" ? "" : `; ${t("{n} left", { n: (pub.quotes_left || {})[p] ?? 0 })}`})</span></label>`).join("")}
      </fieldset>
      <fieldset class="settings-field"><legend>${t("Built-in list")}</legend>
        <p class="sub">${t("Every quote is used only once. Switch off a source you don't want; the number is how many are not used yet.")}</p>
        ${pub.sources.map((source) => `<label class="check"><input type="checkbox" name="quote_source" value="${esc(source)}"${pub.quote_sources.includes(source) ? " checked" : ""}> ${esc(t(QUOTE_SOURCES[source]?.[0] || source))} <span class="sub">(${esc(t(QUOTE_SOURCES[source]?.[1] || ""))}; ${esc(t("{n} left", { n: (pub.quotes_left || {})[source] ?? 0 }))})</span></label>`).join("")}
      </fieldset>
      <details><summary>${t("Quote themes")}</summary><div class="settings-datasets">
        ${pub.themes.map((theme) => `<label class="check"><input type="checkbox" name="quote_theme" value="${esc(theme)}"${pub.quote_themes.includes(theme) ? " checked" : ""}> ${esc(t(theme))}</label>`).join("")}
      </div></details>
      <h3 class="settings-subhead">${t("Section names in the published block")}</h3>
      <p class="sub">${t("Optional names for the statistics and quote sections. Leave blank for the default in your language.")}</p>
      <div class="settings-grid">
        <label>${t("Statistics section name")}<input class="btn" type="text" name="label_stats" maxlength="40" placeholder="${esc(pubLabelDefaults.stats)}" value="${esc(pub.label_stats || "")}"></label>
        <label>${t("Quote section name")}<input class="btn" type="text" name="label_quote" maxlength="40" placeholder="${esc(pubLabelDefaults.quote)}" value="${esc(pub.label_quote || "")}"></label>
      </div>
    </details>
    <p class="sub" role="status" data-publication-status></p>
  </div>`;
}

// "Send missing activities" (#559): one row per target, Garmin and Strava. The ledger list
// behind a tap has what was sent, what was skipped and why, and Undo for what was sent.
const SEND_TARGETS = {
  garmin: {
    label: N("Send activities that are missing on Garmin"),
    first: N("Connect Garmin first."),
    states: {
      sent: N("Sent"),
      unverified: N("Sent, not yet seen on Garmin"),
      skipped: N("Garmin already has it"),
      no_file: N("No original file"),
      failed: N("Failed, tries again"),
      removed: N("Removed from Garmin"),
    },
    undo: N("Remove from Garmin"),
  },
  strava: {
    label: N("Send activities that are missing on Strava"),
    first: N("Connect Strava first."),
    states: {
      sent: N("Sent"),
      unverified: N("Sent, not yet seen on Strava"),
      skipped: N("Strava already has it"),
      no_file: N("No original file"),
      failed: N("Failed, tries again"),
      removed: N("Taken off the list"),
    },
    undo: N("Undo"),
  },
  intervals: {
    label: N("Send activities that are missing on intervals.icu"),
    first: N("Connect intervals.icu first."),
    states: {
      sent: N("Sent"),
      unverified: N("Sent, not yet seen on intervals.icu"),
      skipped: N("intervals.icu already has it"),
      no_file: N("No original file"),
      failed: N("Failed, tries again"),
      removed: N("Removed from intervals.icu"),
    },
    undo: N("Remove from intervals.icu"),
  },
};

function ledgerItem(target, item) {
  const config = SEND_TARGETS[target];
  const state = config.states[item.state] ? t(config.states[item.state]) : item.state;
  const undo = item.removable
    ? ` <button class="btn" type="button" data-ride-remove="${esc(item.id)}" data-target="${target}">${t(config.undo)}</button>`
    : "";
  return `<li>${esc(userDate(item.at))} · ${esc(item.name || t("Activity"))} <span class="sub">${esc(sourceName(item.source))} · ${esc(state)}</span>${undo}</li>`;
}

function sendTargetHtml(row) {
  const target = row.target;
  const config = SEND_TARGETS[target];
  const blocked = !row.ready;
  const line = row.since
    ? t("since {date} · {sent} sent · {skipped} skipped", { date: userDate(row.since), sent: row.sent, skipped: row.skipped })
    : t("Off. Nothing is sent until you switch it on.");
  let hint;
  if (target === "garmin") {
    hint = blocked
      ? t(config.first)
      : t("From the moment you switch it on, every new activity from your other services that Garmin does not have yet is sent to Garmin once, so its training load and recovery are complete. Strava does not hand out the original file, so an activity only on Strava is only sent when you tick the box below.");
  } else if (row.blocked === "not_connected") {
    hint = t(config.first);
  } else if (target === "intervals") {
    hint = t("New activities from Garmin and imported files that intervals.icu does not have yet are added to intervals.icu once, as the original file, two hours after they end. Activities from before you switch it on are left alone. Undo deletes the activity on intervals.icu again.");
  } else if (row.blocked === "no_write") {
    hint = t("Strava needs permission to add activities.");
  } else {
    hint = t("New activities from your other services that Strava does not have yet are added to Strava once, as the original file, two hours after they end. Activities from before you switch it on are left alone. Strava does not let VibeSynergy delete an activity, so Undo only stops VibeSynergy keeping track of it.");
  }
  const grant = row.blocked === "no_write"
    ? ` <button class="btn" type="button" data-grant-strava>${t("Allow adding activities")}</button>`
    : "";
  const items = (row.items || []).map((item) => ledgerItem(target, item)).join("");
  const warn = row.failure
    ? ` <span class="warn-icon" role="img" aria-label="${esc(t("Last upload failed"))}">⚠</span>`
    : "";
  const failure = row.failure
    ? `<p class="sub error-text">${esc(t("Last upload failed: {error}", { error: row.failure.error || "" }))}</p>`
    : "";
  const fromStrava = target === "garmin"
    ? `<label class="check"><input type="checkbox" name="sync_target_strava" value="garmin" data-autosave-skip aria-describedby="send-strava-hint"${row.strava ? " checked" : ""}${blocked || !row.on ? " disabled" : ""}> ${t("Also send activities that are only on Strava")}</label>
    <p class="sub" id="send-strava-hint">${esc(t("VibeSynergy builds a file from what Strava gives (route, heart rate, power, cadence, altitude) and sends it two hours after the activity ends. An activity without that data, entered by hand, becomes a manual activity on Garmin with its time, distance and duration. Strava's API terms limit passing its data on to other services; if Strava objects, it can stop VibeSynergy's access to Strava. Off by default."))}</p>`
    : "";
  return `<div data-send-missing data-target="${target}">
    <label class="check"><input type="checkbox" name="sync_target" value="${target}" data-autosave-skip aria-describedby="send-${target}-hint"${row.on ? " checked" : ""}${blocked ? " disabled" : ""}> ${t(config.label)}</label>
    ${blocked ? `<p class="sub" id="send-${target}-hint">${esc(hint)}${grant}</p>` : ""}
    ${fromStrava}
    <details><summary>${t("Details")}${warn} ${summarySpan(line)}</summary>
      ${blocked ? "" : `<p class="sub" id="send-${target}-hint">${esc(hint)}</p>`}${failure}${items ? `<ul class="ledger-list">${items}</ul>` : `<p class="sub">${t("Nothing sent yet")}</p>`}
    </details>
    <p class="sub" role="status" data-send-missing-status></p>
  </div>`;
}

export function sendMissingHtml(targets) {
  const rows = (targets || []).filter((row) => SEND_TARGETS[row.target]);
  if (!rows.length) return "";
  return `<div data-send-missing-all>
    <h3 class="settings-subhead">${t("Send missing activities")}</h3>
    ${rows.map(sendTargetHtml).join("")}
  </div>`;
}

export function calendarStatus(s) {
  const cal = s.cross_sync?.calendar || {};
  const parts = [];
  if (cal.copies) parts.push(t("{n} items of your plan are on your calendar.", { n: number(cal.copies) }));
  if (cal.last_run?.finished_at) parts.push(t("Last checked {when}.", { when: ago(cal.last_run.finished_at) }));
  if (cal.conflicts) parts.push(t("{n} copies need a look; VibeSynergy leaves them alone.", { n: number(cal.conflicts) }));
  return parts.length ? `<p>${esc(parts.join(" "))}</p>` : "";
}

export function syncTabHtml(s) {
  return `<section class="card" data-sync-publication>
      <h2>${t("Publish workouts")}</h2>
      <p class="sub">${t("Your workouts are VibeSynergy's. When you publish one, VibeSynergy keeps its name, public text, statistics and gear the same on Strava and Garmin.")}</p>
      ${publicationStatus(s)}
      ${publicationOptions(s)}
      ${sendMissingHtml(s.publication?.send_missing)}
    </section>
    <section class="card" data-sync-calendar>
      <h2>${t("Your plan → calendar")}</h2>
      <p class="sub">${t("Copy the sessions, races and events of your plan onto your own calendar, such as iCloud. Your appointments stay untouched.")}</p>
      ${calendarStatus(s)}
      <div data-calendar-copy></div>
    </section>
    <section class="card" aria-labelledby="ical-feed-title">
      <h2 id="ical-feed-title">${t("Calendar subscription")}</h2>
      <p class="sub">${t("A link to your whole plan for any calendar app.")}</p>
      <details class="sub-more" name="sync-help"><summary>${t("What is in the link")} ${summarySpan(t("Every session, race and note"))}</summary><p class="sub">${t("Works in Apple Calendar, Google Calendar and Outlook: every session with its workout, your races and events and the week notes. The app checks it every few hours.")}</p></details>
      <div data-ical-feed><p class="sub" role="status" aria-busy="true">${t("Loading…")}</p></div>
    </section>`;
}
