// Settings → Publishing and sync → "Calendar subscription" (#132): a secret link to an iCal
// feed of your plan (every session of the season with its workout text, your races and
// events, the week notes). Add it to Apple Calendar, Google Calendar or any calendar app as
// a subscription. "New link" makes a new address; the old one stops working at once.
import { get, post } from "./api.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";

function cardHtml(state) {
  if (!state.public_address) {
    return `<p class="sub">${esc(t("A calendar link needs VibeSynergy's public address. Ask whoever runs VibeSynergy to set it up."))}</p>`;
  }
  if (!state.active) {
    return `<p><button class="btn" type="button" data-ical-make>${esc(t("Make a calendar link"))}</button></p>`;
  }
  return `<p><label for="ical-feed-url">${esc(t("Your calendar link"))}</label>
      <input id="ical-feed-url" type="text" readonly value="${esc(state.url || "")}" aria-describedby="ical-feed-help" spellcheck="false"></p>
    <p class="sub" id="ical-feed-help">${esc(t("Anyone with this link can see your plan. Keep it to yourself; make a new link if it got out."))}</p>
    <p class="actions">
      <button class="btn" type="button" data-ical-copy>${esc(t("Copy link"))}</button>
      <button class="btn" type="button" data-ical-renew>${esc(t("Make a new link"))}</button>
      <button class="btn" type="button" data-ical-stop>${esc(t("Stop the link"))}</button>
    </p>`;
}

/** Draw the card's body into ``el`` and wire its buttons. */
export async function icalFeedSettings(el, { stale }) {
  const draw = async (state, message = "") => {
    if (stale()) return;
    el.innerHTML = `${cardHtml(state)}<p class="sub" data-ical-status role="status" aria-live="polite" tabindex="-1"></p>`;
    const status = el.querySelector("[data-ical-status]");
    if (message) {
      status.textContent = message;
      status.focus();
    }
    const act = async (path, done, confirmText) => {
      if (confirmText && !window.confirm(confirmText)) return;
      status.textContent = t("Saving…");
      try {
        const reply = await post(path, {});
        await draw(reply.data, done);
      } catch (error) {
        status.textContent = t("Not saved: {error}", { error: t(error.message) });
      }
    };
    el.querySelector("[data-ical-make]")?.addEventListener("click", () => act("ical_feed/renew", t("Your calendar link is ready. Add it to your calendar app as a subscription.")));
    el.querySelector("[data-ical-renew]")?.addEventListener("click", () => act("ical_feed/renew", t("New link made. The old link no longer works; add the new one to your calendar app."), t("Make a new link? The old link stops working at once.")));
    el.querySelector("[data-ical-stop]")?.addEventListener("click", () => act("ical_feed/stop", t("The link no longer works."), t("Stop the link? Calendars that use it no longer get your plan.")));
    el.querySelector("[data-ical-copy]")?.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(state.url);
        status.textContent = t("Copied");
      } catch {
        el.querySelector("#ical-feed-url")?.select();
        status.textContent = t("Select the link above and copy it");
      }
    });
  };
  const reply = await get("ical_feed");
  await draw(reply.data);
}
