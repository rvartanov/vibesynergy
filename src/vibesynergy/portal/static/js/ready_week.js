// Walking and running (run-start): after a week's last workout you choose to go on, do the
// week again or go a week back. The question shows on Today until next week's first workout.
import { get, post } from "./api.js";
import { esc, userDate } from "./format.js";
import { language, t } from "./i18n.js";

const LABELS = {
  on: (q) => (q.last ? t("Done with this plan") : t("On to week {n}", { n: q.week + 1 })),
  again: (q) => t("Week {n} again", { n: q.week }),
  back: (q) => t("Back to week {n}", { n: q.week - 1 }),
};

export function questionHtml(q) {
  const lead = q.last
    ? t("You did the last week: 30 minutes of running without a break. A plan for a next distance can follow now.")
    : t("Week {n} of {total} is behind you. How do you want to go on?", { n: q.week, total: q.weeks });
  return `<section class="card ready-week-ask" aria-labelledby="ready-week-title"><h2 id="ready-week-title" tabindex="-1">${esc(q.last ? t("You made it") : t("Next week"))}</h2>
    <p>${esc(lead)}</p>
    <p class="actions">${q.last ? `<a class="btn primary" href="#/planning/builder">${esc(t("Make a new plan"))}</a>` : ""}${q.choices
      .map((choice, i) => `<button class="btn${i === 0 && !q.last ? " primary" : ""}" type="button" data-ready-step="${choice}">${esc(LABELS[choice](q))}</button>`)
      .join("")}</p>
    ${q.last ? "" : `<p class="sub">${esc(t("Doing a week again or going back is normal. Choose nothing and the plan simply goes on."))}</p>`}
    <p role="status" data-ready-step-status></p></section>`;
}

export async function mountReadyWeek(host, { stale, changed }) {
  const q = await get("plan/ready/week").then((reply) => reply.data.question, () => null);
  if (stale() || !host?.isConnected) return;
  host.hidden = !q;
  host.innerHTML = q ? questionHtml(q) : "";
  if (!q) return;
  const title = host.querySelector("h2");
  const status = (text) => { host.querySelector("[data-ready-step-status]").textContent = text; };
  const buttons = host.querySelectorAll("[data-ready-step]");
  const busy = (on) => { for (const button of buttons) button.disabled = on; };
  for (const button of buttons) {
    button.addEventListener("click", async () => {
      busy(true);
      status(t("Saving…"));
      try {
        const { data } = await post("plan/ready/week", { monday: q.monday, choice: button.dataset.readyStep, lang: language() === "nl" ? "nl" : "en" });
        if (stale() || !host.isConnected) return;
        done(host, q, data, { stale, changed });
      } catch (error) {
        const now = await get("plan/ready/week").then((reply) => reply.data.question, () => q);
        if (now?.monday !== q.monday) { // chosen in another window, or the week has begun
          status(t("This week is no longer open to choose about."));
          title.focus();
          return;
        }
        busy(false);
        status(t("Not saved: {error}", { error: error?.message || "" }));
        title.focus();
      }
    });
  }
}

function done(host, q, data, ctx) {
  const week = data.choice === "back" ? q.week - 1 : q.week;
  const said = data.revision
    ? t("Next week you do week {n}. Your plan now ends on {date}.", { n: week, date: userDate(data.end) })
    : q.last ? t("Well done.") : t("Next week you do week {n}.", { n: q.week + 1 });
  const own = data.replaces_own ? `<p>${esc(t("A run you planned or changed yourself made way for it. Undo brings it back."))}</p>` : "";
  host.querySelector("section").innerHTML = `<h2 id="ready-week-title" tabindex="-1">${esc(t("Next week"))}</h2><p>${esc(said)}</p>${own}
    ${data.revision ? `<p class="actions"><button class="btn" type="button" data-ready-step-undo>${esc(t("Undo"))}</button></p>` : ""}<p role="status" data-ready-step-status></p>`;
  host.querySelector("h2").focus();
  if (!data.revision) return;
  ctx.changed?.();
  host.querySelector("[data-ready-step-undo]").addEventListener("click", async (event) => {
    event.currentTarget.disabled = true;
    try {
      await post(`plan/revisions/${data.revision}/revert`, {});
      ctx.changed?.();
      await mountReadyWeek(host, ctx);
      host.querySelector("h2")?.focus();
    } catch (error) {
      const again = host.querySelector("[data-ready-step-undo]");
      if (again) again.disabled = false;
      host.querySelector("[data-ready-step-status]").textContent = t("Not saved: {error}", { error: error?.message || "" });
    }
  });
}
