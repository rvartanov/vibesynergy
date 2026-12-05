// Day choices in the plan builder that contradict the rest days (#290 F19, trimmed in #335),
// as the form warns before you build. The same rules as plan_preferences.conflicts on the
// server: a long-session day (running, cycling) or a swim day that is a rest day. A
// preference stays soft: the rest day wins, the plan still builds and names what it could
// not keep. Pure: no page access, so node tests it (tests/plan_prefs_check.test.mjs).

const days = (value) => new Set((value || []).map(Number));
const sorted = (set) => [...set].sort((a, b) => a - b);
const and = (a, b) => new Set([...a].filter((d) => b.has(d)));

// [{ kind, sport, days }] for the plan's sports; kind is long_rest or swim_rest.
export function prefConflicts(prefs, { sports = ["run", "ride", "swim"], rest = [] } = {}) {
  const p = prefs || {};
  const off = days(rest);
  const out = [];
  for (const sport of sports) {
    const swim = sport === "swim";
    const chosen = days(swim ? p.swim_days : p[`long_${sport}_days`]);
    const both = and(chosen, off);
    if (both.size) out.push({ kind: swim ? "swim_rest" : "long_rest", sport, days: sorted(both) });
  }
  return out;
}
