// This morning's readiness in its parts (#125), a closed row on Health → Recovery & sleep.
// After a badly measured night the parts that come from it are greyed with the reason; the
// others still count. The server decides which count (query/readiness_parts.py).
import { esc, isNum, number } from "./format.js";
import { N, t } from "./i18n.js";

const NAMES = {
  sleep: N("Sleep last night"),
  sleep_history: N("Sleep over the last days"),
  hrv: N("HRV"),
  recovery_time: N("Recovery time"),
  acute_load: N("Training load"),
  stress_history: N("Stress over the last days"),
};

export function readinessParts(data) {
  const parts = (data?.parts || []).filter((p) => NAMES[p.key] && isNum(p.pct));
  if (!parts.length) return null;
  const score = isNum(data.score) ? number(data.score) : "—";
  const line = (p) => {
    const why = p.counts ? "" : p.key === "sleep_history"
      ? t("Doesn't count: last night is part of it.")
      : t("Doesn't count: last night was not measured well.");
    return `<li data-part="${esc(p.key)}"${p.counts ? "" : ' class="sub"'}>${esc(t(NAMES[p.key]))}: ${p.counts ? `<b>${esc(number(Math.round(p.pct)))}%</b>` : `${esc(number(Math.round(p.pct)))}%. ${esc(why)}`}</li>`;
  };
  return {
    summary: data.score_counts ? t("Score {n}", { n: score }) : t("Score {n}, doesn't count", { n: score }),
    html: `${data.score_counts ? "" : `<p>${esc(t("The score as a whole doesn't count today; the other parts do."))}</p>`}
      <ul>${parts.map(line).join("")}</ul>
      <p class="sub">${esc(t("What Garmin builds the score from. Higher is better."))}</p>`,
  };
}
