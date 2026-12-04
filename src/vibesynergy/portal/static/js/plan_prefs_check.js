// Day choices in the plan builder that contradict each other (#290 F19), as the form warns
// before you build. The same rules as plan_preferences.conflicts on the server: a key or
// long-session day that is also a day that stays easy (key) or a rest day, a key or
// long-session day outside the sport's own days, and a sport whose own days all go to its
// long session. A preference stays soft: the plan still builds and names what it could not
// keep. Pure: no page access, so node tests it (tests/plan_prefs_check.test.mjs).

const LONG_SPORTS = new Set(["run", "ride"]);

const days = (value) => new Set((value || []).map(Number));
const sorted = (set) => [...set].sort((a, b) => a - b);
const minus = (a, b) => new Set([...a].filter((d) => !b.has(d)));
const and = (a, b) => new Set([...a].filter((d) => b.has(d)));

// [{ kind, sport, days }] for the plan's sports; kind is key_easy, key_rest, long_rest,
// key_outside, long_outside or only_long.
export function prefConflicts(prefs, { sports = ["run", "ride", "swim"], rest = [] } = {}) {
  const p = prefs || {};
  const easy = days(p.easy_days);
  const off = days(rest);
  const out = [];
  for (const sport of sports) {
    const own = days(p[`${sport}_days`]);
    const key = days(p[`key_${sport}_days`]);
    const long = LONG_SPORTS.has(sport) ? days(p[`long_${sport}_days`]) : new Set();
    if (and(key, easy).size) out.push({ kind: "key_easy", sport, days: sorted(and(key, easy)) });
    for (const [role, chosen] of [["key", key], ["long", long]]) {
      if (and(chosen, off).size) out.push({ kind: `${role}_rest`, sport, days: sorted(and(chosen, off)) });
      if (own.size && minus(chosen, own).size) out.push({ kind: `${role}_outside`, sport, days: sorted(minus(chosen, own)) });
    }
    if (own.size && long.size && !minus(own, long).size) out.push({ kind: "only_long", sport, days: sorted(own) });
  }
  return out;
}
