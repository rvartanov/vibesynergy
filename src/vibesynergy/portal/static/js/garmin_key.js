// Settings → Sources → Garmin: the athlete's own key for Garmin's official Personal API
// (#907), a backup for when the normal connection fails. Step 1: save the key and run a trial
// that shows which data it gives. The key field is write-only: the page only learns whether a
// key is set and when it ends.
import { summarySpan } from "./accordion.js";
import { get, post } from "./api.js";
import { esc, userDate } from "./format.js";
import { N, t } from "./i18n.js";

const GARMIN_PAGE = "https://connect.garmin.com/app/settings/personalApiToken";
const EXPIRY_DAYS = 7;
const KINDS = {
  activities: N("Activities"),
  fit_file: N("Original activity file"),
  summary: N("Daily summary"),
  sleep: N("Sleep"),
  hrv: N("HRV"),
  heart_rate: N("Heart rate"),
  stress: N("Stress"),
  body_battery: N("Body Battery"),
  steps: N("Steps"),
  spo2: N("Blood oxygen"),
  weight: N("Weight"),
  vo2max: N("VO2max"),
  fitness_age: N("Fitness age"),
  readiness: N("Training readiness"),
  training_status: N("Training status"),
  race_predictions: N("Race predictions"),
  endurance_score: N("Endurance score"),
};
const GROUPS = [
  ["available", N("Available with your key")],
  ["empty", N("Offered, but nothing found for last week")],
  ["missing", N("Not found with this key")],
  ["unclear", N("Not clear yet")],
];
const STOPPED = {
  rate_limit: N("Garmin asked to slow down, so the test stopped. Try again in an hour."),
  refused: N("Garmin no longer accepts this key. Make a new one and save it here."),
};

function kindText(kind, result) {
  const name = t(KINDS[kind] || kind);
  if (!result.years) return name;
  return result.years === 1
    ? t("{name} (at least 1 year back)", { name })
    : t("{name} (at least {years} years back)", { name, years: result.years });
}

export function trialHtml(trial) {
  if (!trial) return "";
  const entries = Object.entries(trial.results || {});
  const groups = GROUPS.map(([state, title]) => {
    const found = entries.filter(([, result]) => result.state === state);
    if (!found.length) return "";
    return `<li><strong>${esc(t(title))}:</strong> ${esc(found.map(([kind, result]) => kindText(kind, result)).join(", "))}</li>`;
  }).join("");
  const lead = trial.state === "running"
    ? t("Testing your key. This takes a few minutes; you can leave this page.")
    : trial.state === "done"
      ? t("The test is done.")
      : t(STOPPED[trial.reason] || N("The test did not finish. Start it again."));
  return `<p>${esc(lead)}</p>${groups ? `<ul>${groups}</ul>` : ""}`;
}

function stateText(key) {
  if (!key.set) return t("Not set");
  if (key.days_left < 0) return t("Expired");
  return t("Valid until {date}", { date: userDate(key.expires) });
}

function savedHtml(key) {
  if (!key.set) return "";
  const running = key.trial?.state === "running";
  const renew = key.days_left <= EXPIRY_DAYS
    ? `<p>${esc(key.days_left < 0 ? t("Your key has expired. Make a new one at Garmin and save it here.") : t("Your key ends on {date}. Make a new one at Garmin and save it here.", { date: userDate(key.expires) }))}</p>`
    : "";
  return `${renew}<div data-garmin-key-trial>${trialHtml(key.trial)}</div>
    <p><button class="btn" type="button" data-test-garmin-key${running ? " disabled" : ""}>${t("Test what this key gives")}</button>
      <button class="btn" type="button" data-remove-garmin-key>${t("Remove key")}</button></p>`;
}

export function garminKeyHtml(key) {
  return `<details name="source-garmin" data-garmin-key data-autosave-skip><summary>${t("Backup with your own Garmin key")} ${summarySpan(stateText(key))}</summary>
    <p>${esc(t("With your own key VibeSynergy can test which data Garmin gives without the normal connection. Your data does not change."))}</p>
    <div data-garmin-key-saved>${savedHtml(key)}</div>
    <p class="sub" id="garmin-key-note">${esc(t("Only use your own key: Garmin does not allow sharing it. It is kept encrypted."))} <a href="${GARMIN_PAGE}" target="_blank" rel="noopener noreferrer">${esc(t("Make a key at Garmin"))}</a></p>
    <div class="settings-grid">
      <label>${t("Garmin key")} <input class="btn" name="garmin_key" type="password" autocomplete="off" spellcheck="false" maxlength="8192" placeholder="${esc(key.set ? t("saved") : "")}" aria-describedby="garmin-key-note"></label>
      <label>${t("End date")} <input class="btn" name="garmin_key_expires" type="date"></label>
    </div>
    <p><button class="btn" type="button" data-save-garmin-key>${t("Save key")}</button></p>
    <p class="sub" role="status" data-garmin-key-status></p>
  </details>`;
}

export function bindGarminKey(view, { stale }) {
  const box = view.querySelector("[data-garmin-key]");
  if (!box) return;
  const status = box.querySelector("[data-garmin-key-status]");
  const saved = box.querySelector("[data-garmin-key-saved]");
  const field = box.querySelector("[name=garmin_key]");
  const expires = box.querySelector("[name=garmin_key_expires]");
  let watching = false;

  // Only the saved part is drawn again; the fields keep what is being typed.
  const show = (key) => {
    saved.innerHTML = savedHtml(key);
    box.querySelector("[data-summary]").textContent = stateText(key);
    field.placeholder = key.set ? t("saved") : "";
    if (key.trial?.state === "running") watch();
  };
  const watch = async () => {
    if (watching) return;
    watching = true;
    try {
      while (!stale() && box.isConnected) {
        await new Promise((resolve) => setTimeout(resolve, 3000));
        if (stale() || !box.isConnected) return;
        const { data } = await get("sources/garmin/key");
        if (data.trial?.state !== "running") {
          show(data);
          status.textContent = data.trial ? t("The test has ended.") : "";
          return;
        }
        const part = saved.querySelector("[data-garmin-key-trial]");
        if (part) part.innerHTML = trialHtml(data.trial);
      }
    } catch (error) {
      status.textContent = t(error.message);
      const button = saved.querySelector("[data-test-garmin-key]");
      if (button) button.disabled = false; // pressing it again picks the running test up
    } finally {
      watching = false;
    }
  };
  const act = async (button, work) => {
    button.disabled = true;
    status.textContent = "";
    try {
      await work();
    } catch (error) {
      status.textContent = t(error.message);
    } finally {
      if (button.isConnected && !(button.matches("[data-test-garmin-key]") && watching)) button.disabled = false;
    }
  };

  box.querySelector("[data-save-garmin-key]").addEventListener("click", (event) => {
    for (const input of [field, expires]) input.removeAttribute("aria-invalid");
    const empty = !field.value.trim() ? field : !expires.value ? expires : null;
    if (empty) {
      empty.setAttribute("aria-invalid", "true");
      empty.focus();
      status.textContent = empty === field ? t("Paste the whole key from Garmin.") : t("Enter the date the key ends, at most a year from now.");
      return;
    }
    act(event.currentTarget, async () => {
      status.textContent = t("Checking the key with Garmin…");
      const { data } = await post("sources/garmin/key", { api_key: field.value.trim(), expires: expires.value });
      field.value = "";
      expires.value = "";
      show(data);
      status.textContent = t("Key saved. Garmin accepts it.");
    });
  });
  saved.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.matches("[data-test-garmin-key]")) {
      act(button, async () => show((await post("sources/garmin/key/trial")).data));
    } else if (button.matches("[data-remove-garmin-key]")) {
      act(button, async () => {
        show((await post("sources/garmin/key/remove")).data);
        expires.value = "";
        status.textContent = t("Key removed. You can also delete it at Garmin.");
        field.focus();
      });
    }
  });
  if (saved.querySelector("[data-test-garmin-key][disabled]")) watch();
}
