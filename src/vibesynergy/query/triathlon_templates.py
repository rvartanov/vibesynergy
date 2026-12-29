"""Plan templates for a season with three sports (docs/design/plan-templates.md).

The same technique as :mod:`plan_templates`, with the same four questions: :func:`season`
puts the weeks together, :func:`card` adds them up, :func:`faults` names what breaks a rule
and :func:`outlook` says whether it is enough. What differs: length, growth and hard work are
kept per sport, two sessions can share a day, and a long ride with the run after it is one
whole. The weekends take turns: when the long ride goes first the long run is shorter, and the
other way round.

Nothing here reads or writes an athlete's plan: the plan builder does not use it yet.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

from vibesynergy.query import plan_templates
from vibesynergy.query.plan_templates import DAYS, FEEL, STRENGTH, Start, Unknown
from vibesynergy.query.workout_method import Method

SPORTS = ("swim", "ride", "run")
BRICK = "brick"
# The ride of a brick, with race pace and without: no cool-down, the run follows at once.
RACE_RIDE, PLAIN_RIDE = "ride_brick", "ride_to_run"


@dataclass(frozen=True)
class Athlete:
    """Where the athlete is per sport, and what they choose. A sport that is missing starts
    where the template does."""

    sports: dict[str, Start] = field(default_factory=dict)
    days: tuple[str, ...] = ()
    never: frozenset[str] = frozenset()
    strength: int | None = None
    race_day: str = "sun"

    def start(self, sport: str) -> Start:
        return self.sports.get(sport) or Start()


def methods(
    kb: dict[str, Any], base: Method, race: str, measures: dict[str, str] | None = None
) -> dict[str, Method]:
    """The workout method per sport, each in its own measure; without one by feel."""
    chosen = measures or {}
    return {
        sport: plan_templates.measured(kb, base, sport, chosen.get(sport, FEEL), race)
        for sport in SPORTS
    }


def _rules(kb: dict[str, Any], sport: str) -> dict[str, Any]:
    return {**kb["rules"], **kb["rules"]["by_sport"][sport]}


def _params(entry: list[Any]) -> dict[str, Any]:
    """The parameters of a key session or a swim, as the article writes them."""
    if entry[0] == "swim_continuous":
        return {"hundreds": entry[1]}
    names = ("reps", "metres") if entry[0].startswith("swim_") else ("reps", "work_min")
    return dict(zip(names, entry[1:], strict=False))


class _Season:
    """The state of a season while its weeks are made."""

    def __init__(
        self,
        kb: dict[str, Any],
        base: Method,
        names: tuple[str, str, str],
        weeks: int | None,
        athlete: Athlete | None,
    ) -> None:
        method, goal, size = names
        try:
            self.m, self.g = kb["methods"][method], kb["goals"][goal]
            self.z, self.keys = self.g["sizes"][size], self.m["keys"][size]
            self.week = self.m["week"][size]
        except KeyError as exc:
            raise Unknown(f"no template for {method}, {goal}, {size}: {exc}") from exc
        self.kb, self.rules = kb, kb["rules"]
        self.template, self.athlete = athlete is None, athlete or Athlete()
        self.methods = methods(kb, base, self.g["race"])
        self.kinds = plan_templates._kinds(self.m, self.g["taper_weeks"], weeks or self.m["weeks"])
        self.work = [left for left, kind, _ in self.kinds if kind in ("load", "peak")]
        turns = ("ride", "run")
        self.focus = {left: turns[n % 2] for n, left in enumerate(reversed(self.work))}
        self.never = Start(never=self.athlete.never)
        self.first, self.longs, self.weekly, self.intro = {}, {}, {}, {}
        for sport in SPORTS:
            own = self.athlete.start(sport)
            least = self._swim(self.keys["swim"][0]) if sport == "swim" else self.z[sport][0]
            self.first[sport] = float(own.longest or least)
            rules = _rules(kb, sport)
            self.longs[sport] = plan_templates._recent(rules, "long", self.first[sport])
            self.weekly[sport] = plan_templates._recent(rules, "week", own.week)
            known = self.template or own.quality
            self.intro[sport] = 0 if known else self.m["intro_weeks"]
        given = [self.athlete.start(s).week for s in SPORTS]
        total = sum(w for w in given if w) if any(given) else None
        self.total = plan_templates._recent(kb["rules"], "week", total)
        self.bricks = self._bricks()
        self.ladders = {
            (sport, phase): plan_templates._Ladder(
                plan_templates._entry(self.keys[sport][phase], self.athlete.start(sport).quality),
                sum(
                    f == phase and k == "load" and self.focus[left] != other
                    for left, k, f in self.kinds
                    if left in self.focus
                ),
                self.m,
                self.never,
            )
            # The long ride week has its key session in running, and the other way round.
            for sport, other in (("run", "run"), ("ride", "ride"))
            for phase in ("base", "build")
        }

    def _bricks(self) -> dict[int, list[int]]:
        """The race pace in the last long rides that have a run after them, per week."""
        rule = self.g[BRICK]
        fits = [
            left
            for left in self.work
            if self.focus[left] == "ride" and rule["last_before_weeks"] <= left < rule["last_weeks"]
        ][-rule["count"][1] :]
        blocks = self.z.get("blocks", rule["blocks"])
        return dict(zip(fits, blocks[len(blocks) - len(fits) :], strict=True))

    # --- lengths ---

    def minutes(self, sport: str, ident: str, params: dict[str, Any]) -> int:
        return plan_templates._minutes(self.methods[sport], ident, params)

    def _swim(self, entry: list[Any]) -> int:
        return self.minutes("swim", entry[0], _params(entry))

    def cap(self, sport: str) -> float:
        most = self.longs[sport].most()
        return 1e9 if most is None else most

    def floor(self, value: float) -> int:
        to = self.rules["round_minutes"]
        return int((value + 1e-6) / to) * to

    def share(self, sport: str, left: int) -> float:
        """How far the season is on its way to the longest session of ``sport``."""
        last = max((n for n, x in enumerate(self.work) if self.focus[x] == sport), default=0)
        at, extra = self.work.index(left), 0 if self.template else 1
        return min((at + extra) / max(last + extra, 1), 1.0)

    def long(self, sport: str, left: int, kind: str) -> int:
        """The long ride or run of a week, before the two are weighed against each other."""
        if kind in ("load", "peak"):
            top = float(self.z[sport][1])
            # Who is there already does not ride and run at the top for months.
            start = min(self.first[sport], top * self.g["start_share_max"])
            wanted = start * (top / start) ** self.share(sport, left)
        else:
            shares = self.g["long_shares"].get(
                "recovery" if kind == "recovery" else f"taper_{left}"
            )
            if shares is None:
                return 0
            window = self.longs[sport].found[-self.rules["long_window_weeks"] :]
            wanted = max(window, default=0) * shares[0 if sport == "ride" else 1]
            wanted = max(wanted, self.z["easy_minutes"][sport][0])
        wanted = plan_templates._round(wanted, self.rules["round_minutes"])
        return self.floor(min(wanted, self.cap(sport)))

    def both(self, left: int, kind: str) -> dict[str, int]:
        """The long ride and the long run of one weekend: at most one of them a long day."""
        found = {sport: self.long(sport, left, kind) for sport in ("ride", "run")}
        limit = {
            "ride": self.rules["long_day_ride_minutes"],
            "run": self.rules["long_day_run_minutes"],
        }
        if any(found[s] >= limit[s] for s in found):
            first = self.focus.get(left, "ride")
            for sport in found:
                if sport != first or kind not in ("load", "peak"):
                    less = found[sport] * (self.g["other_share"] if sport != first else 1)
                    # What is still short needs no shortening: it is behind, and grows on.
                    less = max(less, min(found[sport], self.z[sport][0]))
                    most = limit[sport] - self.rules["round_minutes"]
                    found[sport] = min(self.floor(less), most)
        return found

    # --- a week ---

    def pattern(self, left: int, kind: str) -> list[list[Any]]:
        if kind in ("load", "peak"):
            return self.week[self.focus[left]]
        if kind == "taper":
            return self.week.get(f"taper_{left}") or self.week["recovery"]
        return self.week[kind]

    def test(self, left: int) -> str | None:
        """The sport to test in a recovery week, in turn, counting back from the race."""
        order = self.m["test_order"]
        sport = order[(left // self.m["recovery_every"] - 1) % len(order)]
        if (
            left == self.kinds[0][0]
            or self.intro[sport]
            or self.athlete.never & set(self.m["tests"][sport])
        ):
            return None
        return sport

    def session(
        self, slot: list[Any], left: int, kind: str, phase: str, longs: dict[str, int]
    ) -> dict[str, Any] | None:
        """What a place in the week holds."""
        day, sport, role, rank = slot
        low, top = self.z["easy_minutes"].get(sport, [0, 0])
        share = self.share(sport, left) if kind == "load" and sport != "swim" else 0.0
        easy = plan_templates._round(low + (top - low) * share, self.rules["round_minutes"])
        plain = {"swim": "swim_technique", "ride": "ride_endurance", "run": "run_easy"}
        drills, sets = self.z["technique"]
        params: dict[str, Any] = (
            {"drills": drills, "sets": sets} if sport == "swim" else {"minutes": easy}
        )
        ident, kept = plain[sport], "easy"
        entry: list[Any] | None = None
        if role == "test":
            tested = self.test(left)
            if tested:
                sport, kept = tested, "test"
                entry = [self.m["tests"][tested][0]]
        elif role == "key" and not self.intro[sport]:
            if kind == "load":
                entry = self.ladders[(sport, phase)].next(0)
            elif kind == "peak":
                entry = self.keys[sport]["build"][-1]
            else:
                entry = self.m["keys"]["taper"]["race" if kind == "race" else f"taper_{left}"]
            kept = "key"
        elif role == "css" and not self.intro["swim"]:
            rungs = self.keys["css"]
            at = self.work.index(left) * len(rungs) // len(self.work) if left in self.work else 0
            entry, kept = rungs[at], "css"
        elif role == "long" and sport == "swim":
            entry, kept = self._long_swim(left), "long"
        elif role == "long":
            if not longs[sport]:
                return None
            ident = "ride_long" if sport == "ride" else "run_long"
            params, kept = {"minutes": longs[sport]}, "long"
        elif role == BRICK:
            if phase == "base":
                return None
            ident, params, kept = "run_brick", {"minutes": self.z["brick_run"]}, BRICK
        if (role == "key" and entry is None and sport == "run") or role == "strides":
            ident, params = "run_strides", {"minutes": low}
        if entry:
            entry = plan_templates._wanted(self.m, self.never, entry)
            if entry[0] == "swim_technique":
                kept = "easy"  # in place of a session the athlete does not want
            else:
                ident, params = entry[0], _params(entry)
        row = plan_templates._row(day, kept, rank, ident, params)
        return {**row, "sport": sport}

    def _long_swim(self, left: int) -> list[Any]:
        rungs = self.keys["swim"]
        known = [r for r in rungs if self._swim(r) <= self.cap("swim") + 1e-6]
        at = self.work.index(left) if left in self.work else 0
        behind = sum(self._swim(r) < self.first["swim"] for r in rungs[:-1])
        wanted = behind + at * (len(rungs) - behind) // len(self.work)
        return known[min(wanted, len(known) - 1)] if known else ["swim_technique"]

    def place(self, sessions: list[dict[str, Any]]) -> tuple[list[dict], list[dict]]:
        """The sessions on the athlete's own days. One whose day they do not have goes to the
        nearest day with room; what fits nowhere is left out, the least important first."""
        days = self.athlete.days or DAYS
        out: list[dict[str, Any]] = []
        dropped: list[dict[str, Any]] = []
        heavy = ("key", "test")

        def fits(s: dict[str, Any], day: str) -> bool:
            here = [x for x in out if x["day"] == day]
            if len(here) >= 2 or any(x["sport"] == s["sport"] for x in here):
                return False
            if s["role"] == "long" and s["sport"] != "swim":
                if any(x["role"] == "long" and x["sport"] != "swim" for x in here):
                    return False
                near = heavy
            elif s["role"] in heavy:
                near = ("long",)
            else:
                return not any(x["role"] == BRICK for x in here)
            room = -(-self.rules["hours_between"] // 24)
            return all(
                plan_templates._gap(day, x["day"]) >= room
                for x in out
                if x["role"] in near and x["sport"] != "swim"
            )

        order = {"long": 0, BRICK: 1}
        for s in sorted(sessions, key=lambda s: (s["rank"], order.get(s["role"], 2))):
            if s["role"] == BRICK:
                ride = next((x for x in out if x["role"] == "long" and x["sport"] == "ride"), None)
                if ride:
                    out.append({**s, "day": ride["day"]})
                continue
            near = sorted(days, key=lambda d: (plan_templates._gap(d, s["day"]), DAYS.index(d)))
            day = next((d for d in near if fits(s, d)), None)
            if day is None:
                dropped.append(s)
            else:
                out.append({**s, "day": day})
        return out, dropped

    def available(self, sessions: list[dict], left: int) -> tuple[list[dict], list[dict]]:
        """Without the days on which a limit pauses the sport. A brick is whole or no brick."""
        off = {(sport, *x) for sport in SPORTS for x in self.athlete.start(sport).off}
        gone = [s for s in sessions if (s["sport"], left, s["day"]) in off]
        kept = [s for s in sessions if s not in gone]
        if not any(s["role"] == "long" and s["sport"] == "ride" for s in kept):
            gone += [s for s in kept if s["role"] == BRICK]
            kept = [s for s in kept if s["role"] != BRICK]
        return kept, gone

    def blocks(self, sessions: list[dict[str, Any]], left: int) -> None:
        """Race pace in the long ride, when its brick is there and the work is ready for it."""
        ride = next((s for s in sessions if s["role"] == "long" and s["sport"] == "ride"), None)
        brick = any(s["role"] == BRICK for s in sessions)
        if ride is None or not brick:
            return
        minutes = ride["params"]["minutes"]
        ride.update(template=PLAIN_RIDE, params={"minutes": minutes})
        if left in self.bricks and not self.intro["ride"]:
            reps, work = self.bricks[left]
            params = {"minutes": minutes, "reps": reps, "work_min": work}
            ride.update(template=RACE_RIDE, params=params)
            self._whole_blocks(ride)

    def _whole_blocks(self, ride: dict[str, Any], less: int = 0) -> None:
        """No more race pace than the ride can hold, and never a name without its blocks."""
        if ride["template"] != RACE_RIDE:
            return
        params = ride["params"]
        for reps in range(params["reps"] - less, 0, -1):
            ride["params"] = {**params, "reps": reps}
            if self.size(ride)["pace"] + 1e-6 >= reps * params["work_min"]:
                return
        ride.update(template=PLAIN_RIDE, params={"minutes": params["minutes"]})

    def size(self, s: dict[str, Any]) -> dict[str, float]:
        return plan_templates._session(self.methods[s["sport"]], s)

    def _over(self, sessions: list[dict[str, Any]]) -> tuple[set[str], bool]:
        """The sports with more than follows safely, and whether the week is too hard."""
        found = [(s, self.size(s)) for s in sessions]
        by = Counter[str]()
        for s, x in found:
            by[s["sport"]] += x["minutes"]  # pyright: ignore[reportArgumentType]
        over = {sport for sport in by if by[sport] > (self.weekly[sport].most() or 1e9) + 1e-6}
        over |= {s["sport"] for s, x in found if x["minutes"] > self.cap(s["sport"]) + 1e-6}
        total = sum(x["minutes"] for _, x in found)
        if not over and total > (self.total.most() or 1e9) + 1e-6:
            over = set(by)
        easy = max(self.m["easy_share_week"], 0 if self.template else self.m["easy_share_phase"])
        return over, 100 * sum(x["work"] for _, x in found) > total * (100 - easy)

    def lighten(self, sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The week, with less of it until it follows safely on the last weeks and is easy
        enough: easy sessions shorter, then the least important one gone, then the rest."""
        sessions = [dict(s) for s in sessions]
        while sessions:
            over, hard = self._over(sessions)
            if over:
                sessions = self._less(sessions, over)
            elif hard:
                sessions = self._softer(sessions)
            else:
                break
        return sessions

    def _less(self, sessions: list[dict[str, Any]], over: set[str]) -> list[dict[str, Any]]:
        to = self.rules["round_minutes"]
        here = [s for s in sessions if s["sport"] in over]
        easy = [
            s
            for s in here
            if s["role"] == "easy"
            and s["params"].get("minutes", 0) > self.z["easy_minutes"].get(s["sport"], [1e9])[0]
        ]
        if easy:
            longest = max(easy, key=lambda s: s["params"]["minutes"])
            longest["params"] = {"minutes": longest["params"]["minutes"] - to}
            return sessions
        last = max(here, key=lambda s: (s["rank"], s["role"] == BRICK, DAYS.index(s["day"])))
        shorter = last["params"].get("minutes", 0) - to
        if last["rank"] > 1 or last["role"] == BRICK or shorter < 2 * to:
            sessions.remove(last)
            if last["role"] == BRICK:
                ride = next(s for s in sessions if s["template"] in (RACE_RIDE, PLAIN_RIDE))
                ride.update(template="ride_long", params={"minutes": ride["params"]["minutes"]})
            return sessions
        last["params"] = {**last["params"], "minutes": shorter}
        self._whole_blocks(last)
        return sessions

    def _softer(self, sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """One step less hard work: a repeat of the key session, then of the race pace."""
        keys = [s for s in sessions if s["role"] == "key"]
        if keys and keys[0]["params"].get("reps", 0) > 2:
            keys[0]["params"] = {**keys[0]["params"], "reps": keys[0]["params"]["reps"] - 1}
            return sessions
        ride = next((s for s in sessions if s["template"] == RACE_RIDE), None)
        if ride:
            self._whole_blocks(ride, less=1)
            return sessions
        hard = max(sessions, key=lambda s: self.size(s)["work"])
        return [s for s in sessions if s is not hard]

    def strength(self, sessions: list[dict], kind: str, phase: str, first: bool) -> list[dict]:
        m, own = self.m, self.athlete
        names = m["strength_templates"].get("start" if first else phase) or []
        n = m["strength"][f"load_{phase}" if kind == "load" else kind]
        n = n if own.strength is None else min(n, own.strength)
        long = {s["day"] for s in sessions if s["role"] == "long" and s["sport"] != "swim"}
        days = [d for d in m["strength_days"] if not own.days or d in own.days]
        days += [d for d in own.days if d not in days and d not in long]
        return [
            {**plan_templates._row(d, STRENGTH, 5 + 2 * i, names[i % len(names)], {}), "sport": ""}
            for i, d in enumerate(days[:n])
        ]

    def make(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for left, kind, phase in self.kinds:
            for sport in SPORTS:
                if self.longs[sport].broken:
                    self.intro[sport] = max(self.intro[sport], self.m["intro_weeks"])
            longs = self.both(left, kind)
            slots = self.pattern(left, kind)
            sessions = [self.session(s, left, kind, phase, longs) for s in slots]
            sessions, dropped = self.place([s for s in sessions if s])
            if kind == "race":
                last = DAYS.index(self.athlete.race_day)
                sessions = [s for s in sessions if DAYS.index(s["day"]) < last]
            sessions, off = self.available(sessions, left)
            self.blocks(sessions, left)
            sessions = self.lighten(sessions)
            self.total.add(sum(self.size(s)["minutes"] for s in sessions))
            for sport in SPORTS:
                lengths = [self.size(s)["minutes"] for s in sessions if s["sport"] == sport]
                self.longs[sport].add(max(lengths, default=0))
                self.weekly[sport].add(sum(lengths))
                if kind == "load" and lengths:
                    self.intro[sport] = max(self.intro[sport] - 1, 0)
            first = phase == "base" and len(out) < self.m["strength_start_weeks"]
            sessions += self.strength(sessions, kind, phase, first)
            sessions.sort(
                key=lambda s: (DAYS.index(s["day"]), s["role"] == STRENGTH, s["role"] == BRICK)
            )
            week = {"to_race": left, "kind": kind, "phase": phase, "sessions": sessions}
            out.append({**week, "off": off, "dropped": dropped})
        return out


def season(
    kb: dict[str, Any],
    base: Method,
    method: str,
    goal: str,
    size: str,
    *,
    weeks: int | None = None,
    athlete: Athlete | None = None,
) -> dict[str, Any]:
    """The template with its weeks, the first week first; ``athlete`` fits it to someone.
    A week also says what a limit took out (``off``) and what found no day (``dropped``)."""
    made = _Season(kb, base, (method, goal, size), weeks, athlete)
    return {
        "method": method,
        "goal": goal,
        "size": size,
        "sport": made.g["sport"],
        "race": made.g["race"],
        "start": athlete,
        "kept": sorted(i for i in made.athlete.never if i not in made.m["instead"]),
        "weeks": made.make(),
    }


# --- the card --------------------------------------------------------------------------------


def card(kb: dict[str, Any], base: Method, template: dict[str, Any]) -> list[dict[str, Any]]:
    """The season in numbers, a row per week, in total and per sport."""
    rules, g = kb["rules"], kb["goals"][template["goal"]]
    size, own = g["sizes"][template["size"]], template["start"] or Athlete()
    made = methods(kb, base, template["race"])
    first = kb["methods"][template["method"]]["keys"][template["size"]]["swim"][0]
    swim = plan_templates._minutes(made["swim"], first[0], _params(first))
    shares = kb["methods"][template["method"]]["week_shares"]
    longs, weekly, most = {}, {}, Counter[str]()
    for sport in SPORTS:
        start, least = own.start(sport), swim if sport == "swim" else size[sport][0]
        longs[sport] = plan_templates._recent(
            _rules(kb, sport), "long", float(start.longest or least)
        )
        weekly[sport] = plan_templates._recent(_rules(kb, sport), "week", start.week)
    given = [own.start(s).week or 0 for s in SPORTS]
    total = plan_templates._recent(rules, "week", sum(given) or None)
    rows = []
    for week in template["weeks"]:
        found = [
            (s, plan_templates._session(made[s["sport"]], s))
            for s in week["sessions"]
            if s["role"] != STRENGTH
        ]
        minutes, work, load = (sum(x[k] for _, x in found) for k in ("minutes", "work", "load"))
        hard, long_days = set(), set()
        for n, day in enumerate(DAYS):
            here = [(s["sport"], x) for s, x in found if s["day"] == day]
            dry = [x for sport, x in here if sport != "swim"]
            wet = [x for sport, x in here if sport == "swim"]
            threshold = sum(x["threshold"] for x in dry)
            if (
                threshold >= rules["hard_threshold_minutes"]
                or threshold + sum(x["race"] for x in dry) >= rules["hard_race_minutes"]
                or sum(x["threshold"] for x in wet) >= rules["hard_swim_minutes"]
            ):
                hard.add(n)
            for sport in ("ride", "run"):
                long = max((x["minutes"] for s, x in here if s == sport), default=0)
                if long >= rules[f"long_day_{sport}_minutes"]:
                    long_days.add(n)
        by = {}
        for sport in SPORTS:
            mine = [(s, x) for s, x in found if s["sport"] == sport]
            by[sport] = {
                "minutes": sum(x["minutes"] for _, x in mine),
                "sessions": len(mine),
                "longest": max((x["minutes"] for _, x in mine), default=0.0),
                "long_most": longs[sport].most(),
                "week_most": weekly[sport].most(),
                "broken": longs[sport].broken,
                "work": sum(x["work"] for _, x in mine),
                "usual": most[sport] * shares.get(week["kind"], 1),
            }
        row = {
            "to_race": week["to_race"],
            "kind": week["kind"],
            "phase": week["phase"],
            "minutes": minutes,
            "work": work,
            "load": load,
            "easy_share": 100 * (1 - work / minutes) if minutes else 100.0,
            "hard_days": sorted(hard),
            "long_days": sorted(long_days),
            "sports": by,
            "week_most": total.most(),
            "above": sum(x["above"] for _, x in found),
            "pace": sum(x["pace"] for _, x in found),
            "brick": _brick(g, found),
            "missing_pace": [
                s["day"]
                for s, x in found
                if s["template"] == RACE_RIDE
                and x["pace"] + 1e-6 < s["params"]["reps"] * s["params"]["work_min"]
            ],
            "continuous": max((100 * s["params"].get("hundreds", 0) for s, _ in found), default=0),
            "strength": sum(s["role"] == STRENGTH for s in week["sessions"]),
        }
        rows.append(row)
        total.add(minutes)
        for sport in SPORTS:
            longs[sport].add(by[sport]["longest"])
            weekly[sport].add(by[sport]["minutes"])
            most[sport] = max(most[sport], by[sport]["minutes"])
    return rows


def _brick(g: dict[str, Any], found: list[tuple[dict, dict[str, float]]]) -> bool:
    """Whether the week holds a long brick as the goal means it: a long enough ride with race
    pace, and right after it a run of the right length."""
    rule = g[BRICK]
    rides = {
        s["day"]
        for s, x in found
        if s["template"] == RACE_RIDE and x["minutes"] >= rule["ride_minutes"] and x["pace"]
    }
    low, high = rule["run_minutes"]
    return any(
        s["role"] == BRICK and s["day"] in rides and low <= x["minutes"] <= high for s, x in found
    )


def _long_bricks(g: dict[str, Any], rows: list[dict[str, Any]]) -> int:
    rule = g[BRICK]
    return sum(
        r["brick"] and rule["last_before_weeks"] <= r["to_race"] < rule["last_weeks"] for r in rows
    )


def faults(kb: dict[str, Any], base: Method, template: dict[str, Any]) -> list[str]:
    """What breaks a rule, in words; empty for a template that can be used."""
    rules, m, g = kb["rules"], kb["methods"][template["method"]], kb["goals"][template["goal"]]
    size, athlete = g["sizes"][template["size"]], template["start"]
    rows, out = card(kb, base, template), []
    intro = {s: m["intro_weeks"] if athlete and not athlete.start(s).quality else 0 for s in SPORTS}
    for week, row in zip(template["weeks"], rows, strict=True):
        name = f"{row['to_race']} weeks to go"
        if row["easy_share"] < m["easy_share_week"] - 1e-6:
            out.append(f"{name}: only {row['easy_share']:.0f}% easy")
        if len(row["hard_days"]) > m["hard_days_max"]:
            out.append(f"{name}: {len(row['hard_days'])} hard days")
        if row["minutes"] > (row["week_most"] or 1e9) + 1e-6:
            out.append(f"{name}: the week grows to {row['minutes']:.0f}")
        for sport, x in row["sports"].items():
            if x["longest"] > x["long_most"] + 1e-6:
                out.append(f"{name}: {sport} {x['longest']:.0f}, at most {x['long_most']:.0f}")
            if x["minutes"] > (x["week_most"] or 1e9) + 1e-6:
                out.append(f"{name}: {sport} grows to {x['minutes']:.0f}")
            if x["broken"]:
                intro[sport] = max(intro[sport], m["intro_weeks"])
            if intro[sport] and x["work"]:
                out.append(f"{name}: hard {sport} work before {m['intro_weeks']} easy weeks")
            if row["kind"] == "load" and x["sessions"]:
                intro[sport] = max(intro[sport] - 1, 0)
        if row["kind"] == "race" and row["above"]:
            out.append(f"{name}: harder than race pace")
        if row["missing_pace"]:
            out.append(f"{name}: the race pace in the long ride is missing")
        out += [f"{name}: {f}" for f in _day_faults(week, athlete)]
        if athlete is None:
            least = g["enough"]["sessions"]
            if row["kind"] in ("load", "peak"):
                few = [s for s in SPORTS if row["sports"][s]["sessions"] < least[s]]
                out += [f"{name}: too few times {s}" for s in few]
                if "key" not in {s["role"] for s in week["sessions"]}:
                    out.append(f"{name}: no key session")
            if week["dropped"]:
                out.append(f"{name}: a session without a day")
    heavy = [
        7 * n + d for n, r in enumerate(rows) for d in sorted({*r["hard_days"], *r["long_days"]})
    ]
    for a, b in pairwise(heavy):
        if 24 * (b - a) < rules["hours_between"]:
            out.append(f"hard days {24 * (b - a)} hours apart in week {b // 7 + 1}")
    for phase in ("base", "build"):
        found = [r for r in rows if r["phase"] == phase]
        minutes = sum(r["minutes"] for r in found)
        share = 100 * (1 - sum(r["work"] for r in found) / minutes) if minutes else 100
        if share < m["easy_share_phase"] - 1e-6:
            out.append(f"{phase}: only {share:.0f}% easy")
    if athlete is None:
        for sport in ("ride", "run"):
            if max(r["sports"][sport]["longest"] for r in rows) < size[sport][1]:
                out.append(f"the longest {sport} is not {size[sport][1]} minutes")
        if not rows[-1]["pace"]:
            out.append("no race pace in the race week")
        if _long_bricks(g, rows) != g[BRICK]["count"][1]:
            out.append(f"{_long_bricks(g, rows)} long bricks")
        out += [f"not enough: {r['code']}" for r in outlook(kb, base, template)["reasons"]]
    return out


def _day_faults(week: dict[str, Any], athlete: Athlete | None) -> list[str]:
    """What does not fit on its day."""
    out = []
    sessions = [s for s in week["sessions"] if s["role"] != STRENGTH]
    for (day, sport), n in Counter((s["day"], s["sport"]) for s in sessions).items():
        if n > 1:
            out.append(f"twice {sport} on {day}")
    for day, n in Counter(s["day"] for s in sessions).items():
        if n > 2:
            out.append(f"{n} sessions on {day}")
    if len({s["day"] for s in sessions}) == len(DAYS):
        out.append("no day without training")
    rides = {s["day"] for s in sessions if s["template"] in (RACE_RIDE, PLAIN_RIDE)}
    bricks = {s["day"] for s in sessions if s["role"] == BRICK}
    if rides != bricks:
        out.append("half a brick")
    if athlete is None:
        return out
    for s in week["sessions"]:
        if athlete.days and s["day"] not in athlete.days:
            out.append(f"{s['day']} is not a day to train")
        off = athlete.start(s["sport"]).off
        if s["role"] != STRENGTH and (week["to_race"], s["day"]) in off:
            out.append(f"{s['sport']} on {s['day']}, a day without it")
    return out


def size_for(kb: dict[str, Any], goal: str, athlete: Athlete) -> str:
    """The largest size whose days the athlete has and which starts where they are in every
    sport; the smallest one for everybody else."""
    sizes = kb["goals"][goal]["sizes"]
    order = sorted(sizes, key=lambda s: sizes[s]["week_from"])
    week = sum(athlete.start(s).week or 0 for s in SPORTS) * (1 + kb["rules"]["week_growth"])
    fits = [
        s
        for s in order
        if (not athlete.days or len(athlete.days) >= sizes[s]["days_min"])
        and week >= sizes[s]["week_from"]
        and all((athlete.start(x).longest or 0) >= sizes[s][x][0] for x in ("ride", "run"))
    ]
    return fits[-1] if fits else order[0]


def outlook(kb: dict[str, Any], base: Method, template: dict[str, Any]) -> dict[str, Any]:
    """Whether the season brings the athlete to what the goal asks, as in
    :func:`plan_templates.outlook`, per sport and with the long bricks and the open water."""
    rows, rules, g = card(kb, base, template), kb["rules"], kb["goals"][template["goal"]]
    enough, last = g["enough"], [r for r in rows if r["to_race"] <= rules["enough_weeks"] + 1]
    reasons, worst = [], 1.0

    def ask(code: str, reached: float, wanted: float) -> None:
        nonlocal worst
        if reached < wanted:
            reasons.append({"code": code, "reached": round(reached, 1), "wanted": wanted})
            worst = min(worst, reached / wanted)

    ask("minutes", max(r["minutes"] for r in last), enough["minutes"])
    for sport in ("ride", "run"):
        ask(sport, max(r["sports"][sport]["longest"] for r in last), enough[sport])
    ask("bricks", _long_bricks(g, rows), enough["bricks"])
    times, metres = enough["continuous"]
    ask("continuous", sum(r["continuous"] >= metres for r in rows), times)
    full = [r for r in last if r["kind"] in ("load", "peak")]
    for sport, wanted in enough["sessions"].items():
        times_a_week = [r["sports"][sport]["sessions"] for r in full] or [0]
        ask(f"{sport}_sessions", sum(times_a_week) / len(times_a_week), wanted)
    for sport in SPORTS:
        found = [r["sports"][sport] for r in last]
        missed = sum(x["minutes"] < rules["missed_share"] * x["usual"] for x in found)
        if missed >= rules["missed_tight"]:
            reasons.append({"code": "missed", "sport": sport, "weeks": missed})
            worst = min(worst, rules["tight_share"] if missed < rules["missed_most"] else 0.0)
    start = template["start"]
    if start and any((0, start.race_day) in start.start(s).off for s in SPORTS):
        reasons.append({"code": "race_day"})
        worst = 0.0
    state = (
        "on_course" if not reasons else "tight" if worst >= rules["tight_share"] else "not_enough"
    )
    return {"state": state, "reasons": reasons}
