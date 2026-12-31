// The season chart (#1191) with the athlete's own season: read after the page is drawn, so a
// page is never later because of it. The chart itself (season_chart.js, which asks no server
// for anything) is loaded here too: when that or the read fails, the place says so.
import { get } from "./api.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";

/**
 * Fill `host` with the season, or with the weeks beside `around` (`before` and `after` it).
 * The other options go to `seasonChartHtml`; `line` gives the switch for the fitness line.
 * Once per drawn page, also when a tile opens again; `again` reads it anew after a change.
 */
export async function mountSeasonChart(host, { around = "", before = 4, after = 4, line = false, again = false, ...options } = {}, stale = () => false) {
  if (!host || (host.dataset.season && !again)) return;
  const turn = String(Number(host.dataset.season || 0) + 1);
  host.dataset.season = turn;
  const params = around ? { around, before, after } : {};
  // What stands there stays until the new answer is in.
  if (!host.querySelector("[data-season-chart]")) host.innerHTML = `<p class="sub" role="status">${esc(t("Loading…"))}</p>`;
  const late = () => stale() || !host.isConnected || host.dataset.season !== turn;
  try {
    const [{ seasonChartHtml, showWeek }, { data }] = await Promise.all([import("./season_chart.js"), get("season-chart", params)]);
    if (late()) return;
    const loadFitness = line ? async () => (await get("season-chart", { ...params, fitness: true })).data : null;
    host.innerHTML = seasonChartHtml(data, { ...options, around, loadFitness });
    showWeek(host);
  } catch {
    if (late()) return;
    host.innerHTML = `<p class="notice error" role="alert">${esc(t("The season could not be loaded."))} · <button type="button" class="btn" data-season-retry>${esc(t("Retry"))}</button></p>`;
    host.querySelector("[data-season-retry]").addEventListener("click", () => {
      host.tabIndex = -1; // the button goes: the focus stays in its place
      host.focus();
      mountSeasonChart(host, { around, before, after, line, ...options, again: true }, stale);
    });
  }
}
