// The season chart (#1191) with the athlete's own season: reads it after the page is drawn, so
// a page is never later because of it. season_chart.js itself asks no server for anything.
import { get } from "./api.js";
import { esc } from "./format.js";
import { t } from "./i18n.js";
import { seasonChartHtml, showWeek } from "./season_chart.js";

/**
 * Fill `host` with the season, or with the weeks beside `around` (`before` and `after` it).
 * The other options go to `seasonChartHtml`; `line` gives the switch for the fitness line.
 */
export async function mountSeasonChart(host, { around = "", before = 4, after = 4, line = false, ...options } = {}, stale = () => false) {
  if (!host || host.dataset.season) return;
  host.dataset.season = "1"; // once per drawn page, also when a tile opens again
  const params = around ? { around, before, after } : {};
  host.innerHTML = `<p class="sub" role="status">${esc(t("Loading…"))}</p>`;
  try {
    const { data } = await get("season-chart", params);
    if (stale() || !host.isConnected) return;
    const loadFitness = line ? async () => (await get("season-chart", { ...params, fitness: true })).data : null;
    host.innerHTML = seasonChartHtml(data, { ...options, around, loadFitness });
    showWeek(host);
  } catch {
    if (stale() || !host.isConnected) return;
    delete host.dataset.season;
    host.innerHTML = `<p class="notice error" role="alert">${esc(t("The season could not be loaded."))}</p>`;
  }
}
