// Settings → Sources → Garmin: the backup with the athlete's own key for Garmin's official
// Personal API (#907). VibeSynergy uses it by itself while the normal connection fails. The
// key field is write-only: the page only learns whether a key is set, when it ends and
// whether it stands in now.
import { summarySpan } from "./accordion.js";
import { post } from "./api.js";
import { esc, userDate } from "./format.js";
import { N, t } from "./i18n.js";

const GARMIN_PAGE = "https://connect.garmin.com/app/settings/personalApiToken";
const EXPIRY_DAYS = 7;
const SHORT = {
  none: N("Not set"),
  active: N("In use now"),
  refused: N("Key refused"),
  expired: N("Expired"),
  off: N("Waiting"),
};

export function stateText(backup) {
  if (backup.state === "ready") return t("Ready, valid until {date}", { date: userDate(backup.expires) });
  return t(SHORT[backup.state]);
}

// What needs saying about the stored key: what is missing while it stands in, or a new key.
export function noticeHtml(backup) {
  const lines = [];
  if (backup.state === "active") lines.push(t("Garmin now runs through your backup. Training readiness and training status are missing for now. Sign in to Garmin again to get everything back."));
  if (backup.state === "off") lines.push(t("Garmin is not connected here, so the backup does nothing."));
  if (backup.state === "refused") lines.push(t("Garmin no longer accepts your key. Make a new one at Garmin and save it here."));
  if (backup.state === "expired") lines.push(t("Your key has expired. Make a new one at Garmin and save it here."));
  else if (backup.state !== "none" && backup.state !== "refused" && backup.days_left <= EXPIRY_DAYS) {
    lines.push(t("Your key ends on {date}. Make a new one at Garmin and save it here.", { date: userDate(backup.expires) }));
  }
  return lines.map((line) => `<p>${esc(line)}</p>`).join("");
}

function savedHtml(backup) {
  if (backup.state === "none") return "";
  return `<p><button class="btn" type="button" data-remove-garmin-key>${t("Remove key")}</button></p>`;
}

export function garminBackupHtml(backup) {
  if (!backup) return "";
  return `<div data-garmin-backup data-autosave-skip>
    <div data-garmin-backup-notice>${noticeHtml(backup)}</div>
    <details name="source-garmin"><summary>${t("Backup with your own Garmin key")} ${summarySpan(stateText(backup))}</summary>
    <p>${esc(t("If the normal Garmin connection fails for a day, VibeSynergy keeps getting your workouts, sleep and recovery with your own key. It stops by itself when the connection works again."))}</p>
    <p class="sub" id="garmin-key-note">${esc(t("Only use your own key: Garmin does not allow sharing it. It is kept encrypted."))} <a href="${GARMIN_PAGE}" target="_blank" rel="noopener noreferrer">${esc(t("Make a key at Garmin"))}</a></p>
    <div class="settings-grid">
      <label>${t("Garmin key")} <input class="btn" name="garmin_key" type="password" autocomplete="off" spellcheck="false" maxlength="8192" placeholder="${esc(backup.state === "none" ? "" : t("saved"))}" aria-describedby="garmin-key-note"></label>
      <label>${t("End date")} <input class="btn" name="garmin_key_expires" type="date"></label>
    </div>
    <p><button class="btn" type="button" data-save-garmin-key>${t("Save key")}</button></p>
    <div data-garmin-backup-saved>${savedHtml(backup)}</div>
    <p class="sub" role="status" data-garmin-backup-status></p>
  </details></div>`;
}

export function bindGarminBackup(view) {
  const box = view.querySelector("[data-garmin-backup]");
  if (!box) return;
  const part = (name) => box.querySelector(`[data-garmin-backup-${name}]`);
  const status = part("status");
  const field = box.querySelector("[name=garmin_key]");
  const expires = box.querySelector("[name=garmin_key_expires]");

  // The fields keep what is being typed; only what is known about the stored key changes.
  const show = (backup) => {
    part("notice").innerHTML = noticeHtml(backup);
    part("saved").innerHTML = savedHtml(backup);
    box.querySelector("[data-summary]").textContent = stateText(backup);
    field.placeholder = backup.state === "none" ? "" : t("saved");
  };
  const act = async (button, work) => {
    button.disabled = true;
    try {
      await work();
    } catch (error) {
      status.textContent = t(error.message);
    } finally {
      if (button.isConnected) button.disabled = false;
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
      const { data } = await post("sources/garmin/backup", { api_key: field.value.trim(), expires: expires.value });
      field.value = "";
      expires.value = "";
      show(data);
      status.textContent = t("Key saved. Garmin accepts it.");
    });
  });
  part("saved").addEventListener("click", (event) => {
    const button = event.target.closest("[data-remove-garmin-key]");
    if (!button) return;
    act(button, async () => {
      show((await post("sources/garmin/backup/remove")).data);
      status.textContent = t("Key removed; the data it brought in stays. You can also delete the key at Garmin.");
      field.focus();
    });
  });
}
