"""Plan templates for a season with three sports (docs/design/plan-templates.md).

The same technique as :mod:`plan_templates`, with the same four questions: :func:`season`
puts the weeks together, :func:`card` adds them up, :func:`faults` names what breaks a rule
and :func:`outlook` says whether it is enough. What differs: length, growth and hard work are
kept per sport, two sessions can share a day, and a long ride with the run after it is one
whole. The weekends take turns: when the long ride goes first the long run is shorter, and the
other way round.

A season that is under way follows the same rule as one sport's (``plan_templates._Level``),
per sport and for all three together.

Nothing here reads or writes an athlete's plan: who uses it hands over the athlete and what
was done, and stores what comes out.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from functools import partial
from itertools import pairwise
from typing import Any

from vibesynergy.query import plan_templates, template_events, template_races
from vibesynergy.query.plan_templates import DAYS, FEEL, STRENGTH, Start, Unknown
from vibesynergy.query.template_events import FIXED
from vibesynergy.query.workout_method import Method

SPORTS = ("swim", "ride", "run")
BRICK = "brick"
# The ride of a brick, with race pace and without: no cool-down, the run follows at once.
RACE_RIDE, PLAIN_RIDE = "ride_brick", "ride_to_run"
# The run after it, with race pace at its end and without.
RACE_RUN, PLAIN_RUN = "run_brick_race", "run_brick"
# Of a goal: the swimming a plan aims for, above what is enough; of a method: how many weeks a
# sport goes without a test at most. A plan that was stored before them has neither.
AIM, TEST_WEEKS = "aim", "test_weeks"
# What takes the place of hard work that does not fit.
EASY = {"swim": "swim_technique", "ride": "ride_endurance", "run": "run_strides"}


@dataclass(frozen=True)
class Athlete:
    """Where the athlete is per sport, and what they choose. A sport that is missing starts
    with the first steps of a beginner. ``days`` and ``never`` hold for every sport; those of a
    sport's own ``Start`` come on top of them, and its ``long_day`` is for its long session.
    ``css``: the swim threshold in seconds per 100 m, so a slower swimmer's times are true."""

    sports: dict[str, Start] = field(default_factory=dict)
    days: tuple[str, ...] = ()
    never: frozenset[str] = frozenset()
    strength: int | None = None
    race_day: str = "sun"
    css: float | None = None
    races: tuple[template_races.Race, ...] = ()  # the other races of the season
    events: template_events.Events = template_events.NONE  # its events and fixed moments
    # The weeks, in weeks to the race, without room for the swimming a plan aims for (``AIM``):
    # they hold what is enough.
    lean: frozenset[int] = frozenset()

    def start(self, sport: str) -> Start:
        return self.sports.get(sport) or Start()

    def known(self, kb: dict[str, Any]) -> Athlete:
        """With what is not known per sport filled in (``plan_templates.known``)."""
        sports = {s: plan_templates.known(_rules(kb, s), self.start(s)) for s in SPORTS}
        never = self.never.union(*(x.never for x in sports.values()))
        return replace(self, sports=sports, never=never)


def methods(
    kb: dict[str, Any], base: Method, race: str, measures: dict[str, str] | None = None
) -> dict[str, Method]:
    """The workout method per sport, each in its own measure; without one by feel."""
    chosen = measures or {}
    return {
        sport: plan_templates.measured(kb, base, sport, chosen.get(sport, FEEL), race)
        for sport in SPORTS
    }


def method_for(kb: dict[str, Any], method: str, goal: str) -> dict[str, Any]:
    """How ``method`` trains for ``goal``: its own values, with those of the distance
    (``by_goal``) in their place."""
    m = kb["methods"][method]
    return {**m, **(m.get("by_goal") or {}).get(goal, {})}


def before_aims(kb: dict[str, Any], method: str, goal: str) -> dict[str, Any]:
    """The knowledge base as it was for a plan that was stored before the aims for swimming and
    the longest time between two tests: made again it stays what it was."""
    m = {k: v for k, v in kb["methods"][method].items() if k != TEST_WEEKS}
    g = {k: v for k, v in kb["goals"][goal].items() if k != AIM}
    return {**kb, "methods": {**kb["methods"], method: m}, "goals": {**kb["goals"], goal: g}}


def _rules(kb: dict[str, Any], sport: str) -> dict[str, Any]:
    return {**kb["rules"], **kb["rules"]["by_sport"][sport]}


def _goal_rules(kb: dict[str, Any], g: dict[str, Any]) -> dict[str, Any]:
    """The rules of every template, with what the distance says itself (``rules``): from how
    long a ride or run is a long day follows the length of the race."""
    return {**kb["rules"], **g.get("rules", {})}


def _least_swim(made: dict[str, Method], g: dict[str, Any], css: float | None) -> int:
    """The minutes this swimmer needs for the shortest swim there is."""
    drills, sets = g["technique_steps"][0]
    params = {"drills": drills, "sets": sets}
    return plan_templates._minutes(made["swim"], EASY["swim"], params, css)


def _swim_rules(
    kb: dict[str, Any], made: dict[str, Method], g: dict[str, Any], css: float | None
) -> dict[str, Any]:
    """The rules for swimming. The shortest swim there is always fits, also when a slow
    swimmer needs more time for it: else there would never be a first one."""
    rules, least = _rules(kb, "swim"), _least_swim(made, g, css)
    names = ("first_long_minutes", "first_week_minutes")
    return {**rules, **{name: max(rules[name], least) for name in names}}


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
        past: plan_templates.Past = (),
        plain: list[dict[str, Any]] | None = None,
    ) -> None:
        self.plain = plain  # the weeks of the same season without the other races
        self.past = past = plan_templates.behind(past)
        # The season from the start: no week under way holds more than it did there.
        first = _Season(kb, base, names, weeks, athlete, plain=plain) if past else None
        self.first_plan = first.make() if first else []
        # The endurance of each week before its strength was placed: a later look at the
        # season is held against the week at that same stage (:meth:`no_more`).
        self.first_laid = first.laid if first else []
        self.laid: list[list[dict[str, Any]]] = []
        self.limit: dict[str, dict[str, float]] = {}  # the limit of this week, per sport
        plan_templates.check_weeks(weeks)
        method, goal, size = names
        try:
            self.m, self.g = method_for(kb, method, goal), kb["goals"][goal]
            self.z, self.keys = self.g["sizes"][size], self.m["keys"][size]
            self.week = self.m["week"][size]
        except KeyError as exc:
            raise Unknown(f"no template for {method}, {goal}, {size}: {exc}") from exc
        self.kb, self.base, self.rules = kb, base, _goal_rules(kb, self.g)
        self.template = athlete is None
        self.methods = methods(kb, base, self.g["race"])
        self.athlete = athlete.known(kb) if athlete else Athlete()
        if athlete:
            swim = self.athlete.start("swim")
            least = _least_swim(self.methods, self.g, self.athlete.css)
            swim = replace(
                swim, longest=max(swim.longest or 0, least), week=max(swim.week or 0, least)
            )
            self.athlete.sports["swim"] = swim
        css = self.athlete.css
        missed = plan_templates.MISSED
        self.skipped = [[s for s in week if s.get(missed)] for week in past]  # asked, not done
        # Strength belongs to no sport: its rows stay as they are, only endurance is counted.
        self.past = [
            [
                s
                if s["role"] == STRENGTH
                else plan_templates.as_counted(self.rules, self.methods[s["sport"]], s, css)
                for s in week
                if not s.get(missed)
            ]
            for week in past
        ]
        self.behind: set[str] = set()  # whose long session is not where the season has it
        self.before: int | None = None  # the last hard or long day of the week before
        self.kinds = plan_templates._kinds(self.m, self.g["taper_weeks"], weeks or self.m["weeks"])
        self.kinds, _ = template_events.rhythm(self.kinds, self.athlete, self.m, ())
        self.aim: dict[str, Any] | None = self.g.get(AIM)
        # What the block before it leaves a recovery week beside the athlete's own moments.
        self.held: dict[int, tuple[float | None, dict[str, float]]] = first.held if first else {}
        self.lean = {*self.athlete.lean, *(first.lean if first else ())}
        # The sports to test per recovery week, and the week in which each was tested last.
        self.tests: dict[int, tuple[str, ...]] = dict(first.tests) if first else {}
        self.tested = dict.fromkeys(SPORTS, self.kinds[0][0])
        self.near = template_races.NONE  # what other races mean for this week
        self.most: float | None = None  # and the minutes they leave for the training
        self.longest: dict[str, float] = {}  # and the longest long ride and run they leave
        self.no_key: set[str] = set()  # the sports whose key session had no room this week
        self.as_long: set[str] = set()  # the sports whose long session one of them is
        self.given = 0  # the minutes the long sessions of this week gave up for them
        self.work = [left for left, kind, _ in self.kinds if kind in ("load", "peak")]
        turns = ("ride", "run")
        self.focus = {left: turns[n % 2] for n, left in enumerate(reversed(self.work))}
        self.never = Start(never=self.athlete.never)
        self.first, self.longs, self.weekly, self.intro = {}, {}, {}, {}
        self.hard = {}
        for sport in SPORTS:
            own = self.athlete.start(sport)
            least = self._swim(self.keys["swim"][0]) if sport == "swim" else self.z[sport][0]
            self.first[sport] = float(own.longest or least)
            rules = _rules(kb, sport)
            if sport == "swim":
                rules = _swim_rules(kb, self.methods, self.g, self.athlete.css)
            self.longs[sport] = plan_templates._recent(rules, "long", self.first[sport])
            self.weekly[sport] = plan_templates._recent(rules, "week", own.week)
            known = self.template or own.quality
            self.intro[sport] = 0 if known else self.m["intro_weeks"]
            self.hard[sport] = _hard(rules, None if self.template else own)
        given = [self.athlete.start(s).week for s in SPORTS]
        total = sum(w for w in given if w) if any(given) else None
        self.total = plan_templates._recent(_rules(kb, "together"), "week", total)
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

    def _bricks(self) -> dict[int, tuple[list[int], int]]:
        """The race pace in the last long rides that have a run after them, and in that run."""
        rule = self.g[BRICK]
        fits = [
            left
            for left in self.work
            if self.focus[left] == "ride" and rule["last_before_weeks"] <= left < rule["last_weeks"]
        ][-rule["count"][1] :]
        blocks = self.z.get("blocks", rule["blocks"])
        both = list(zip(blocks, rule["run_blocks"], strict=True))
        return dict(zip(fits, both[len(both) - len(fits) :], strict=True))

    # --- lengths ---

    def minutes(self, sport: str, ident: str, params: dict[str, Any]) -> int:
        return plan_templates._minutes(self.methods[sport], ident, params, self.athlete.css)

    def _swim(self, entry: list[Any]) -> int:
        return self.minutes("swim", entry[0], _params(entry))

    def cap(self, sport: str, role: str = "") -> float:
        most = self.longs[sport].most()
        most = 1e9 if most is None else most
        if role == "long":
            most = min(most, self.longest.get(sport, most))
        return min(most, self.limit[sport]["longest"]) if self.limit else most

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
            wanted = float(self.wanted(sport, left))
        else:
            shares = self.g["long_shares"].get(
                "recovery" if kind == "recovery" else f"taper_{left}"
            )
            if shares is None:
                return 0
            # A share of what this season reached, not of what the athlete once did: else the
            # lighter week of who is far ahead is the heaviest of them all.
            weeks = [x for x in self.work if x > left] or self.work[:1]
            wanted = self.longs[sport].holds
            wanted = min(wanted, self.wanted(sport, weeks[-1])) if weeks else wanted
            wanted *= shares[0 if sport == "ride" else 1]
            wanted = max(wanted, self.z["easy_minutes"][sport][0])
        wanted = plan_templates._round(wanted, self.rules["round_minutes"])
        if left == 1 and plan_templates.early_race(self.athlete.race_day):
            wanted = min(wanted, self.z["easy_minutes"][sport][0])
        most = min(self.cap(sport), self._room(sport)) if kind == "load" else self.cap(sport)
        # Behind what the season has for this week: the weekend of the other does not shorten it.
        if most + self.rules["round_minutes"] <= wanted:
            self.behind.add(sport)
        return self.floor(min(wanted, most))

    def wanted(self, sport: str, left: int) -> int:
        """What the season has for the long ride or run of a load week."""
        top = float(self.z[sport][1])
        # Who is there already does not ride and run at the top for months.
        start = min(self.first[sport], top * self.g["start_share_max"])
        found = start * (top / start) ** self.share(sport, left)
        return max(
            plan_templates._round(found, self.rules["round_minutes"]), self._needed(sport, left)
        )

    def _room(self, sport: str) -> float:
        """The most a long ride or run may be to leave a place for the shortest easy one beside
        it: once a long one, and little else, is no reason for one session a week."""
        own, week = self.athlete.start(sport), self.weekly[sport].most()
        low = self.z["easy_minutes"][sport][0]
        if self.template or week is None or len(own.days or self.athlete.days or DAYS) < 2:
            return 1e9
        return max(week - low, low)

    def _needed(self, sport: str, left: int, goal: int | None = None) -> int:
        """The least a long ride or run may hold to still reach the longest (or ``goal``) by
        safe steps, one in every week that is its turn."""
        rules, to = _rules(self.kb, sport), self.rules["round_minutes"]
        growth, step = rules["long_growth"], rules["long_step_minutes"]
        need: int = self.z[sport][1] if goal is None else goal
        for _ in range(sum(x < left and self.focus[x] == sport for x in self.work)):
            before = need
            while (
                before > to and self.floor(plan_templates.safe(before - to, growth, step)) >= need
            ):
                before -= to
            need = before
        return need

    def _no_week_to_lose(self, sport: str) -> bool:
        """Whether the long session of ``sport`` falls short of what the distance asks when it
        does not grow this week, also when it grows in every later one."""
        left, rules = self.kinds[len(self.laid)][0], _rules(self.kb, sport)
        found = float(self.longs[sport].holds)
        for _ in range(sum(x < left for x in self.work)):
            grown = plan_templates.safe(found, rules["long_growth"], rules["long_step_minutes"])
            found = max(found, self.floor(grown))
        return left in self.work and found < self.g["enough"][sport]

    def both(self, left: int, kind: str) -> dict[str, int]:
        """The long ride and the long run of one weekend: at most one of them a long day."""
        self.behind = set()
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
                    short = found[sport] < self.z[sport][0] or sport in self.behind
                    least = self.g.get("other_least", {}).get(sport, 0)  # short enough beside it
                    if kind == "load":
                        need = self._needed(sport, left, self.g["enough"][sport])
                        # No week to lose on the way to what the distance asks.
                        least = max(least, need) if self.longs[sport].holds <= need else least
                    less = min(found[sport], max(less, self.z[sport][0], least))
                    less = found[sport] if short else less
                    most = limit[sport] - self.rules["round_minutes"]
                    found[sport] = min(self.floor(less), most)
        self.given, self.as_long = sum(found.values()), set()
        for sport in found:
            least = self.z["easy_minutes"][sport][0]
            if (self.near.races or self.near.moments) and found[sport]:
                left_over = self.near.long(sport, found[sport])
                if not left_over:  # the race, or the moment, is this week's long one
                    self.as_long.add(sport)
                found[sport] = max(self.floor(left_over), least) if left_over else 0
            if self.near.after_long is not None:
                top = self.floor(self.longs[sport].holds * self.near.after_long)
                found[sport] = min(found[sport], max(top, least))
        self.given -= sum(found.values())
        return found

    # --- a week ---

    def pattern(self, left: int, kind: str) -> list[list[Any]]:
        if kind in ("load", "peak"):
            slots = self.week[self.focus[left]]
            aim = self.aim if self.aim and self._aims(left) else {}
            short = sum(x[1] == "swim" for x in slots) < aim.get("swims", 0)
            return [*slots, aim["extra"]] if short and "extra" in aim else slots
        if kind == "recovery" and len(self.test(left)) > 1:
            # The swim test takes the place of a technique swim.
            slots = list(self.week[kind])
            at = next(n for n, x in enumerate(slots) if x[1] == "swim")
            slots[at] = [*slots[at][:2], "second_test", *slots[at][3:]]
            return slots
        if kind == "taper":
            return self.week.get(f"taper_{left}") or self.week["recovery"]
        return self.week[kind]

    def _aims(self, left: int) -> bool:
        """Whether this week has room for the swimming the plan aims for."""
        return self.aim is not None and left not in self.lean

    def test(self, left: int) -> tuple[str, ...]:
        """The sports to test in a recovery week. None in the easy week after a long race, in
        the first week, and of a sport that has no hard work yet."""
        if self.near.after_long is not None or left == self.kinds[0][0]:
            return ()
        if left not in self.tests:
            self.tests[left] = self._due(left)[0]
        return tuple(s for s in self.tests[left] if not self.intro[s])

    def _due(self, left: int) -> list[tuple[str, ...]]:
        """What to test in a recovery week, the best first: the sport that would wait longer
        than its own rule (``TEST_WEEKS``) when the next recovery week is its first chance
        again, with a swim test beside that of another sport when both would. The next ones are
        for a week without room for those."""
        order, limits = self.m["test_order"], self.m.get(TEST_WEEKS)
        away = template_events.rests(self.athlete)
        later = [x for x, kind, _ in self.kinds if kind == "recovery" and x < left]
        later = [x for x in later if x not in away]
        if limits is None:  # in turn, counted back from the race
            return [(order[len(later) % len(order)],)]
        then = max((x for x in later if self._may_test(x)), default=0)
        over = {s: self.tested[s] - then - limits[s] for s in order if not self.intro[s]}
        # While none waits too long it is the turn of riding or running: swimming can also
        # stand beside another test.
        turns = sorted(over, key=lambda s: (max(over[s], 0), s != "swim", over[s]), reverse=True)
        both = [s for s in turns if over[s] > 0 and s != "swim"][:1]
        pair = [(both[0], "swim")] if both and over.get("swim", 0) > 0 else []
        return [*pair, *((s,) for s in turns)] or [()]

    def _may_test(self, left: int) -> bool:
        """Whether a recovery week has a day for a test beside the other races."""
        near = template_events.week(self.athlete, left)
        days = {*(self.athlete.days or DAYS)} - near.no_test - near.closed
        return near.after_long is None and bool(days)

    def drills(self) -> list[list[int]]:
        """The technique swims up to this size's own, the shortest first."""
        top = self.z["technique"]
        return [*(x for x in self.g["technique_steps"] if x[0] < top[0]), top]

    def technique(self) -> dict[str, Any]:
        """The longest technique swim the swimmer is ready for."""
        found = [{"drills": d, "sets": n} for d, n in self.drills()]
        fits = [p for p in found if self.minutes("swim", EASY["swim"], p) <= self.cap("swim")]
        return (fits or found[:1])[-1]

    def css(self, entry: list[Any]) -> list[Any]:
        """The threshold swim, with as many repeats as leave room below a hard day."""
        for reps in range(entry[1], 3, -1):
            now = [entry[0], reps, *entry[2:]]
            x = self.size({"sport": "swim", "template": now[0], "params": _params(now)})
            fits = x["minutes"] <= self.cap("swim")
            if fits and x["threshold"] <= self.rules["css_most_minutes"]:
                return now
        return [EASY["swim"]]

    def session(
        self, slot: list[Any], left: int, kind: str, phase: str, longs: dict[str, int]
    ) -> dict[str, Any] | None:
        """What a place in the week holds."""
        day, sport, role, rank = slot
        lengths = self.z["easy_minutes"]
        low, top = lengths.get(sport, [0, 0])
        share = self.share(sport, left) if kind == "load" and sport != "swim" else 0.0
        easy = plan_templates._round(low + (top - low) * share, self.rules["round_minutes"])
        plain = {"swim": "swim_technique", "ride": "ride_endurance", "run": "run_easy"}
        params: dict[str, Any] = self.technique() if sport == "swim" else {"minutes": easy}
        ident, kept = plain[sport], "easy"
        entry: list[Any] | None = None
        if role in ("test", "second_test"):
            if tested := self.test(left)[int(role != "test") :]:
                sport, kept = tested[0], "test"
                entry = [self.m["tests"][sport][0]]
                low = lengths.get(sport, [0, 0])[0]  # what takes its place is of that sport
        elif role == "key" and not self.intro[sport]:
            if kind == "load":
                entry = self.ladders[(sport, phase)].peek()
            elif kind == "peak":
                entry = self.m["keys"]["peak"][sport]
            else:
                own = self.m["keys"]["taper"]  # a longer taper goes on with the peak's
                name = "race" if kind == "race" else f"taper_{left}"
                entry = own.get(name) or self.m["keys"]["peak"][sport]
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
            long = self.focus.get(left) == "ride"
            minutes = self.z["brick_run"] if long else self.g[BRICK]["short_run"]
            ident, params, kept = PLAIN_RUN, {"minutes": minutes}, BRICK
        if (role == "key" and entry is None and sport == "run") or role == "strides":
            ident, params = "run_strides", {"minutes": low}
        if entry:
            entry = plan_templates._wanted(self.m, self.never, entry)
            entry = self.css(entry) if kept == "css" and len(entry) > 1 else entry
            if entry[0] == "swim_technique":
                kept, ident, params = "easy", entry[0], self.technique()
            elif entry[0] in EASY.values():
                kept, ident, params = "easy", entry[0], {"minutes": low}
            else:
                ident, params = entry[0], _params(entry)
        row = plan_templates._row(day, kept, rank, ident, params)
        return {**row, "sport": sport}

    def _long_swim(self, left: int) -> list[Any]:
        rungs, on = self.keys["swim"], self.keys.get("swim_on")
        if on and self._aims(left):
            # Further without a stop than what is enough goes in steps, also after weeks without
            # room for it.
            far = self._unbroken() * (1 + _rules(self.kb, "swim")["long_growth"])
            most = int(max(far, self.g["enough"]["continuous"][1] / 100) + 1e-6)
            rungs = [
                [r[0], min(r[1], most)] if r[0] == "swim_continuous" else r for r in [*rungs, *on]
            ]
        known = [r for r in rungs if self._swim(r) <= self.cap("swim") + 1e-6]
        at = self.work.index(left) if left in self.work else 0
        behind = sum(self._swim(r) < self.first["swim"] for r in rungs[:-1])
        path = [behind + n * (len(rungs) - behind) // len(self.work) for n in range(len(self.work))]
        wanted = path[at] if path else behind
        # A short season steps over rungs. When that leaves too few swims without a stop, the
        # last weeks hold them.
        times, metres = self.g["enough"]["continuous"]
        whole = [r[0] == "swim_continuous" and 100 * r[1] >= metres for r in rungs]
        last = [n for n, x in zip(path, self.work, strict=True) if x <= self.rules["enough_weeks"]]
        few = at >= len(self.work) - times and sum(whole[n] for n in last) < times
        planned = {x for n, x in zip(path, self.work, strict=True) if whole[n]}
        if few or self._lost_swim(left, planned, times, metres):
            ready = [r for r, far in zip(rungs, whole, strict=True) if far and r in known]
            if ready:
                return ([r for r in ready if rungs.index(r) <= wanted] or ready[:1])[-1]
        found = known[min(wanted, len(known) - 1)] if known else ["swim_technique"]
        entry, least = rungs[wanted], self._swim(found) if known else 0
        # A step too large is made smaller, or the swims would stay at the step before it.
        for count in range(entry[1], 0, -1):
            less = [entry[0], count, *entry[2:]]
            if self._swim(less) <= self.cap("swim") + 1e-6:
                return less if self._swim(less) > least else found
        return found

    def _unbroken(self) -> int:
        """The longest swim without a stop so far, in hundreds of metres."""
        swims = (s for week in self.laid for s in week if s["template"] == "swim_continuous")
        return max((s["params"]["hundreds"] for s in swims), default=0)

    def _lost_swim(self, left: int, planned: set[int], times: int, metres: int) -> bool:
        """Whether this week takes over a long swim without a stop: in the last weeks one that
        was ``planned`` had no room, or falls in a week off or that of a race with swimming, and
        too few are left."""
        weeks, away = self.rules["enough_weeks"], template_events.rests(self.athlete)
        if self.aim:  # a race with swimming in it takes the long swim of its week
            away |= {-(r.day // len(DAYS)) for r in self.athlete.races if "swim" in r.sports}
        planned = {x for x in planned if x <= weeks}
        if left > weeks or left not in self.work or left in planned:
            return False
        held = {
            x
            for (x, *_), laid in zip(self.kinds, self.laid, strict=False)
            if x <= weeks
            and any(
                s["template"] == "swim_continuous" and 100 * s["params"]["hundreds"] >= metres
                for s in laid
            )
        }
        lost = {x for x in planned if (x > left and x not in held) or x in away}
        return bool(lost) and len(held) + len({x for x in planned if x < left} - away) < times

    def race_room(self, left: int, day: str) -> bool:
        return not plan_templates.near_race(left, day, self.athlete.race_day, self.rules)

    def place(self, sessions: list[dict[str, Any]], left: int) -> tuple[list[dict], list[dict]]:
        """The sessions on the athlete's own days. One whose day they do not have goes to the
        nearest day with room; what fits nowhere is left out, the least important first. The
        last hard or long day of the week before counts too."""
        days = self.athlete.days or DAYS
        fixed = [s for s in sessions if s["role"] == FIXED]
        sessions = [s for s in sessions if s["role"] != FIXED]
        out: list[dict[str, Any]] = list(fixed)
        dropped: list[dict[str, Any]] = []
        heavy, between = ("key", "test"), self.rules["hours_between"]
        room = -(-between // 24)

        def fits(s: dict[str, Any], day: str, beside: bool = False) -> bool:
            here, own = [x for x in out if x["day"] == day], self.athlete.start(s["sport"])
            near = self.near
            if day in near.away or (day in near.quiet and s["role"] in (*heavy, "css")):
                return False
            # Beside a moment of its own sport only when no other day has room.
            if beside and s["role"] != "easy" and day not in near.alone(s["sport"]):
                here = [x for x in here if (x["role"], x["sport"]) != (FIXED, s["sport"])]
            # A long swim is easy, and one of the few without a stop: it stays beside a race or a
            # hard day, but not beside a race with swimming.
            easy = s["role"] == "easy" or (s["role"], s["sport"]) == ("long", "swim")
            if day in near.shut or (not easy and day in near.calm):
                return False
            if s["role"] == "long" and day in near.eased_swim:
                return False
            if s["role"] == "test" and day in near.no_test:
                return False
            if s["role"] == "test" and any(
                x["role"] == "test" and plan_templates._gap(day, x["day"]) < room for x in out
            ):
                return False
            if own.days and day not in own.days:
                return False
            if s["role"] == "test" and (left, day) in own.off:
                return False  # a test moves; the other sessions wait for the limit
            count = sum(x["day"] == day for x in out)
            if count >= 2 or any(x["sport"] == s["sport"] for x in here):
                return False
            used = {x["day"] for x in out} - near.away | near.shut
            if day not in used and not near.away and len(used) >= len(DAYS) - 1:
                return False  # one day a week without training
            if s["role"] == "long" and s["sport"] != "swim":
                if any(x["role"] == "long" and x["sport"] != "swim" for x in here):
                    return False
                apart = heavy
            elif s["role"] in heavy and not (s["sport"] == "swim" and TEST_WEEKS in self.m):
                apart = ("long",)
            else:
                if s["role"] in ("css", "test") and not self.race_room(left, day):
                    return False
                return not any(x["role"] == BRICK for x in here)
            if s["role"] in heavy and not self.race_room(left, day):
                return False
            if self.before is not None:
                since = DAYS.index(day) + 7 - self.before
                if s["sport"] != "swim" and 24 * since < between:
                    return False
            return all(
                plan_templates._gap(day, x["day"]) >= room
                for x in out
                if x["role"] in apart and x["sport"] != "swim"
            )

        order = {"long": 0, BRICK: 1}
        run_after = bool(fixed) and any(s["role"] == BRICK for s in sessions)
        for s in sorted(sessions, key=lambda s: (s["rank"], order.get(s["role"], 2))):
            own = self.athlete.start(s["sport"])
            if s["day"] in self.near.shut and s["role"] == "easy":
                dropped.append(s)  # the race is that day's training
                continue
            if s["day"] in self.near.away and s["role"] == "easy":
                out.append(s)  # it is missed with the rest of that day (:meth:`available`)
                continue
            if s["role"] == BRICK:
                ride = next((x for x in out if x["role"] == "long" and x["sport"] == "ride"), None)
                day = ride["day"] if ride else None
                if day and sum(x["day"] == day for x in out) < 2 and day in (own.days or DAYS):
                    out.append({**s, "day": day})
                elif self.near.gives:
                    dropped.append(s)
                continue
            wish = own.long_day if s["role"] == "long" and own.long_day else s["day"]
            order_of = sorted(days, key=lambda d: (plan_templates._gap(d, wish), DAYS.index(d)))
            if self.near.gives:  # not from the end of the week to right after the one before
                order_of.sort(key=lambda d: abs(DAYS.index(d) - DAYS.index(wish)))
            if self.near.stays and order_of[0] in self.near.closed and s["role"] != "easy":
                order_of = order_of[:1]  # a B race's week gets lighter, its other days no fuller
            if self.near.away and s["role"] == "easy" and not fits(s, s["day"]):
                # A long or key session took its day: the days that are left get no fuller.
                out.append({**s, "day": min(self.near.away, key=DAYS.index)})
                continue
            stays = s["day"] not in self.near.busy(s["sport"])
            day = None
            if run_after and (s["role"], s["sport"]) == ("long", "ride"):
                # The run of the brick follows it: a day with a moment has no room for both.
                free = [d for d in order_of if all(x["day"] != d for x in fixed)]
                day = next((d for d in free if fits(s, d)), None)
            day = day or next((d for d in order_of if fits(s, d, beside=stays and d == wish)), None)
            day = day or next((d for d in order_of if fits(s, d, beside=True)), None)
            if day is None and s["day"] in self.near.away:
                out.append(s)  # no other day for it: missed too
            elif day is None:
                dropped.append(s)
            else:
                out.append({**s, "day": day})
        return out, dropped

    def available(self, sessions: list[dict], left: int) -> tuple[list[dict], list[dict]]:
        """Without the days on which a limit pauses the sport. A brick is whole or no brick."""
        off = {(sport, *x) for sport in SPORTS for x in self.athlete.start(sport).off}
        off |= {(sport, left, day) for sport in SPORTS for day in self.near.away}
        gone = [s for s in sessions if (s["sport"], left, s["day"]) in off]
        kept = [s for s in sessions if s not in gone]
        for s in gone:  # without its run a ride has no race pace and gets its cool-down back
            kept = self._without(kept, s) if s["role"] == BRICK else kept
        if not any(s["role"] == "long" and s["sport"] == "ride" for s in kept):
            gone += [s for s in kept if s["role"] == BRICK]
            kept = [s for s in kept if s["role"] != BRICK]
        return kept, gone

    def blocks(self, sessions: list[dict[str, Any]], left: int) -> None:
        """Race pace in the long ride and in the run after it, when both are there and the
        work is ready for it."""
        ride = next((s for s in sessions if s["role"] == "long" and s["sport"] == "ride"), None)
        brick = next((s for s in sessions if s["role"] == BRICK), None)
        if ride is None or brick is None:
            return
        minutes = ride["params"]["minutes"]
        ride.update(template=PLAIN_RIDE, params={"minutes": minutes})
        if left not in self.bricks:
            return
        (reps, work), block = self.bricks[left]
        if not self.intro["ride"]:
            params = {"minutes": minutes, "reps": reps, "work_min": work}
            ride.update(template=RACE_RIDE, params=params)
            self._whole_blocks(ride)
        if not self.intro["run"]:
            brick.update(template=RACE_RUN, params={**brick["params"], "block_minutes": block})

    def _whole_blocks(self, s: dict[str, Any], less: int = 0) -> None:
        """No more race pace than the session can hold, and never a name without its blocks."""
        params = s["params"]
        if s["template"] == RACE_RUN:
            if self.size(s)["minutes"] > params["minutes"] + 1e-6:
                s.update(template=PLAIN_RUN, params={"minutes": params["minutes"]})
        elif s["template"] == RACE_RIDE:
            for reps in range(params["reps"] - less, 0, -1):
                s["params"] = {**params, "reps": reps}
                if self.size(s)["pace"] + 1e-6 >= reps * params["work_min"]:
                    return
            s.update(template=PLAIN_RIDE, params={"minutes": params["minutes"]})

    def achieved(self, s: dict[str, Any]) -> bool:
        method = self.methods[s["sport"]]
        return plan_templates.achieved(method, s, "work", self.rules, self.athlete.css)

    def size(self, s: dict[str, Any]) -> dict[str, float]:
        return plan_templates._session(self.methods[s["sport"]], s, self.athlete.css)

    def _over(self, sessions: list[dict[str, Any]]) -> tuple[set[str], set[str], bool]:
        """The sports with more than follows safely, those with too much hard work at once, and
        whether the week as a whole is too hard."""
        found = [(s, self.size(s)) for s in sessions]
        by, hard = Counter[str](), Counter[str]()
        for s, x in found:
            by[s["sport"]] += x["minutes"]  # pyright: ignore[reportArgumentType]
            hard[s["sport"]] += _above(self.g, x)  # pyright: ignore[reportArgumentType]
        over = {sport for sport in by if by[sport] > (self.weekly[sport].most() or 1e9) + 1e-6}
        if self.limit:
            over |= {sport for sport in by if by[sport] > self.limit[sport]["minutes"] + 1e-6}
        own = {s["sport"] for s in sessions if s["role"] != FIXED}
        over |= {
            s["sport"]
            for s, x in found
            if s["role"] != FIXED and x["minutes"] > self.cap(s["sport"], s["role"]) + 1e-6
        }
        over &= own  # the athlete's own moments stay as they are
        total = sum(x["minutes"] for _, x in found)
        most = min(self.total.most() or 1e9, 1e9 if self.most is None else self.most)
        if not over and total > most + 1e-6:
            over = set(own)
        easy = max(self.m["easy_share_week"], 0 if self.template else self.m["easy_share_phase"])
        steep = {x for x in ("ride", "run") if hard[x] > plan_templates._most(self.hard[x]) + 1e-6}
        steep |= {x for x in hard if self.limit and hard[x] > self.limit[x]["hard"] + 1e-6}
        return over, steep, 100 * sum(x["work"] for _, x in found) > total * (100 - easy)

    def lighten(self, sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The week made light enough (:meth:`_lighten`). A long ride or run that got shorter
        for a key session that had no room in the end either, gets its minutes back, unless a
        sport holds less that way."""
        found = self._lighten(sessions)

        def hard(rows: list[dict[str, Any]], sport: str) -> bool:
            return any(s["sport"] == sport and s["role"] in ("key", "test") for s in rows)

        mine = {m.sport for m in self.near.moments}
        lost = {x for x in ("ride", "run") if x in mine and hard(sessions, x) > hard(found, x)}
        if not lost:
            return found
        self.no_key = lost
        other, self.no_key = self._lighten(sessions), set()

        def held(rows: list[dict[str, Any]], sport: str) -> float:
            return sum(self.size(s)["minutes"] for s in rows if s["sport"] == sport)

        # Never at the cost of another sport.
        return other if all(held(other, x) >= held(found, x) for x in SPORTS) else found

    def _lighten(self, sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The week, with less of it until it follows safely on the last weeks and is easy
        enough: easy sessions shorter, then the least important one gone, then the rest."""
        sessions = [dict(s) for s in sessions]
        while sessions:
            over, steep, hard = self._over(sessions)
            if over:
                sessions = self._less(sessions, over)
            elif steep:
                here = [s for s in sessions if s["sport"] in steep]
                if self.g[BRICK].get("before_key") and any(s["template"] == RACE_RUN for s in here):
                    here = [s for s in here if s["role"] == "key"] or here
                self._softer_one(max(here, key=lambda s: _above(self.g, self.size(s))))
            elif hard:
                self._softer(sessions)
            else:
                break
        return sessions

    def one_swim(self, sessions: list[dict[str, Any]], laid: list[dict[str, Any]]) -> None:
        """When the week holds one swim because two do not fit in it yet, that one takes the
        room there is, before hard work: with the shortest swim every week the swims would
        never grow to two."""
        swims = [s for s in sessions if s["sport"] == "swim"]
        if len(swims) != 1 or sum(s["sport"] == "swim" for s in laid) < 2:
            return
        s = swims[0]
        if s["role"] in ("test", FIXED):
            return
        was, least = dict(s), self.size(s)["minutes"]
        top = self.keys["swim"][0]
        long = [[top[0], n, *top[2:]] for n in range(top[1], 0, -1)]
        found = [("long", x[0], _params(x)) for x in long]
        found += [("easy", EASY["swim"], {"drills": d, "sets": n}) for d, n in self.drills()]
        for role, ident, params in sorted(
            found, key=lambda x: self.minutes("swim", x[1], x[2]), reverse=True
        ):
            s.update(role=role, template=ident, params=params)
            if self.size(s)["minutes"] <= least:
                break
            if not self._over(sessions)[0]:
                return
        s.update(was)

    def no_more(self, sessions: list[dict[str, Any]], first: list[dict[str, Any]]) -> list[dict]:
        """The week, no heavier in any sport than it was in the season from the start. What
        was done says what the athlete can take; more of it is no reason for a harder rest.
        ``first``: that week before its strength was placed, as ``sessions`` is here: placing
        strength can take an easy session out, and that is no reason for a lighter week."""
        self.limit = {x: {"minutes": 0.0, "longest": 0.0, "hard": 0.0} for x in SPORTS}
        pace = dict.fromkeys(SPORTS, 0.0)
        for s in first:
            if s["role"] != STRENGTH:
                x, most = self.size(s), self.limit[s["sport"]]
                most["minutes"] += x["minutes"]
                most["longest"] = max(most["longest"], x["minutes"])
                most["hard"] += _above(self.g, x)
                pace[s["sport"]] += x["pace"]
        sessions = self.lighten(sessions)
        self.limit = {}
        # Race pace too. In the season from the start a week that was too hard as a whole
        # gave up a block of it; a week that is lighter elsewhere now, with a sport skipped
        # and its hard session gone, would keep that block.
        for sport in SPORTS:
            for _ in range(len(sessions) * 8):
                paced = [s for s in sessions if s["sport"] == sport and self.size(s)["pace"]]
                if sum(self.size(s)["pace"] for s in paced) <= pace[sport] + 1e-6:
                    break
                self._softer_one(max(paced, key=lambda s: self.size(s)["pace"]))
        return sessions

    def _without(self, sessions: list[dict[str, Any]], gone: dict[str, Any]) -> list[dict]:
        """Without this one. A brick stays whole: with its ride goes its run, and without its
        run it is a ride like any other."""
        kept = [s for s in sessions if s is not gone]
        if gone["template"] in (RACE_RIDE, PLAIN_RIDE):
            return [s for s in kept if s["role"] != BRICK]
        if gone["role"] == BRICK:
            for s in kept:
                if s["template"] in (RACE_RIDE, PLAIN_RIDE):
                    s.update(template="ride_long", params={"minutes": s["params"]["minutes"]})
        return kept

    def _less(self, sessions: list[dict[str, Any]], over: set[str]) -> list[dict[str, Any]]:
        here = [s for s in sessions if s["sport"] in over and s["role"] != FIXED]
        fixed = [s for s in sessions if s["role"] == FIXED]
        long = next(
            (s for s in here if self.size(s)["minutes"] > self.cap(s["sport"], s["role"]) + 1e-6),
            None,
        )
        if long:  # one session is too long by itself: less of the others does not help
            if long["params"].get("hundreds", 0) > 1:  # a little less far, still without a stop
                long["params"] = {**long["params"], "hundreds": long["params"]["hundreds"] - 1}
                return sessions
            return self._shorter(sessions, long)
        low = {**{x: v[0] for x, v in self.z["easy_minutes"].items()}, "swim": 0}
        if any(m.sport == "run" for m in self.near.moments):
            # Beside the athlete's own run the shortest there is, or the week of running never
            # holds another one and never grows.
            low["run"] = min(low["run"], self.rules["strides"]["least_minutes"])
        easy = [
            s
            for s in here
            if s["role"] == "easy" and s["params"].get("minutes", 0) > low[s["sport"]]
        ]
        if easy:
            return self._shorter(sessions, max(easy, key=lambda s: s["params"]["minutes"]))
        drills = [s for s in here if s["params"].get("drills", 0) > self.drills()[0][0]]
        if drills:
            return self._shorter(sessions, drills[-1])
        if less := self._for_the_key(sessions, here):
            return less
        held = Counter(s["sport"] for s in (*here, *fixed) if s["role"] != BRICK)
        enough = self.g["enough"]["sessions"]

        def least(found: list[dict[str, Any]]) -> dict[str, Any]:
            return max(found, key=lambda s: (s["rank"], s["role"] == BRICK, DAYS.index(s["day"])))

        # The run of a brick with race pace goes before the key session, not the other way round.
        paced = self.g[BRICK].get("before_key") and any(s["template"] == RACE_RUN for s in here)
        spare = [s for s in here if s["role"] == BRICK or held[s["sport"]] > enough[s["sport"]]]
        spare = [s for s in spare if not (paced and s["template"] == RACE_RUN)]
        spare = [s for s in spare if s["rank"] > 1 or s["role"] == BRICK]
        if spare:
            return self._without(sessions, least(spare))
        keys = [s for s in here if s["role"] == "key" and s["params"].get("reps", 0) > 2]
        # A long ride or run that is short of what the distance asks weighs more than the key
        # session: that one gets shorter first, and beside race pace easy in the end.
        short = any(
            s["role"] == "long" and self.size(s)["minutes"] <= self.g["enough"].get(s["sport"], 0)
            for s in here
        )
        if short:
            smallest = 2 * self.rules["round_minutes"]
            keys = [
                s
                for s in here
                if s["role"] == "key"
                and (
                    paced
                    or s["params"].get("reps", 0) > 2
                    or s["params"].get("work_min", 0) >= smallest
                )
            ]
        if (paced or short) and keys:
            return self._shorter(sessions, keys[0])
        # The long ones wait with growing when that is enough; else a session goes, so they
        # can grow on. A sport keeps its place in the week as long as it can.
        grown = {id(s): self._grown(s) for s in here if s["role"] == "long"}
        most = max(here, key=lambda s: grown.get(id(s), 0))
        rest = [s for s in here if s["rank"] > 1]
        if grown.get(id(most), 0) > 0 and (not rest or self._waits(sessions, grown)):
            return self._shorter(sessions, most)
        twice = [s for s in rest if held[s["sport"]] > 1]
        if rest and not twice:  # the last one of its sport: rather a shorter long ride or run
            first = [s for s in here if s["role"] == "long" and "minutes" in s["params"]]
            first = [s for s in first if s["params"]["minutes"] > low[s["sport"]]]
            if first:
                return self._shorter(sessions, max(first, key=lambda s: s["params"]["minutes"]))
        if rest:
            gone = least(twice or rest)
            css = [s for s in rest if s["role"] == "css"]
            left = self.kinds[len(self.laid)][0]
            late = left <= self.rules["enough_weeks"] and template_events.rests(self.athlete)
            if gone["template"] == "swim_continuous" and (self.near.moments or late) and css:
                # Beside a moment, and in the last weeks of a season with a week off, the swim
                # without a stop is the last to go.
                gone = css[0]
            if gone["sport"] == "swim" and gone["template"] != EASY["swim"]:
                return self._shorter(sessions, gone)  # an easier swim before no swim
            if gone["role"] == "key" and self.g[BRICK].get("before_key"):
                return self._shorter(sessions, gone)  # and less hard work, then easy, before none
            return self._without(sessions, gone)
        long = [s for s in here if s["role"] == "long"] if paced else []
        return self._shorter(sessions, least(long or here))

    def _for_the_key(
        self, sessions: list[dict[str, Any]], here: list[dict[str, Any]]
    ) -> list[dict[str, Any]] | None:
        """One step less for the key session or the test of a sport in which the athlete has an
        easy or moderate moment, and for work at race pace beside a hard one: a moment takes
        other work, and the long session of a week with such a key session is the shorter one of
        the two weekends. That gets shorter first, down to an easy one, then the key session
        itself has fewer repeats, and then the long one is as short as an easy one can be. None
        when there is nothing left to take."""
        for sport in ("run", "ride"):
            if sport in self.no_key or not any(m.sport == sport for m in self.near.moments):
                continue
            mine = [s for s in here if s["sport"] == sport]
            key = next((s for s in mine if s["role"] in ("key", "test") or self._opens(s)), None)
            if key is None or (self.near.hard_moment(sport) and not self.size(key)["pace"]):
                continue
            most = self.z["easy_minutes"][sport][1]
            long = next((s for s in mine if s["role"] == "long"), None)
            if long and long["params"]["minutes"] > most:
                if key["role"] == "key" and self._no_week_to_lose(sport):
                    continue  # a session on the way to what the distance asks goes first
                return self._shorter(sessions, long)
            if key["params"].get("reps", 0) > 2:
                return self._shorter(sessions, key)
            if long and long["params"]["minutes"] > self.z["easy_minutes"][sport][0]:
                return self._shorter(sessions, long)
        return None

    def _waits(self, sessions: list[dict[str, Any]], grown: dict[int, float]) -> bool:
        """Whether the week fits once its long ones are no longer than they were."""
        same = []
        for s in sessions:
            less = max(grown.get(id(s), 0), 0)
            minutes = {"minutes": s["params"]["minutes"] - less} if less else {}
            same.append({**s, "params": {**s["params"], **minutes}})
        return not self._over(same)[0]

    def _grown(self, s: dict[str, Any]) -> float:
        """How much longer a long ride or run is than what the athlete last showed, and never
        so much that less than an easy one would be left of it."""
        if s["sport"] == "swim":
            return 0
        known = self.longs[s["sport"]]
        least = max(known.shown, self.z["easy_minutes"][s["sport"]][0]) if known.levels else 0
        return self.size(s)["minutes"] - least

    def _shorter(self, sessions: list[dict[str, Any]], s: dict[str, Any]) -> list[dict]:
        """One step less of this session, and without it when there is no step left."""
        to, params = self.rules["round_minutes"], s["params"]
        if s["role"] in ("key", "test", "css"):
            self._softer_one(s)
        elif params.get("minutes", 0) - to >= 2 * to:
            s["params"] = {**params, "minutes": params["minutes"] - to}
            self._whole_blocks(s)
        elif params.get("drills", 0) > self.drills()[0][0]:
            drills, sets = [x for x in self.drills() if x[0] < params["drills"]][-1]
            s["params"] = {"drills": drills, "sets": sets}
        elif s["sport"] == "swim" and s["template"] != EASY["swim"]:
            s.update(role="easy", template=EASY["swim"], params=self.technique())
        else:
            return self._without(sessions, s)
        return sessions

    def _softer(self, sessions: list[dict[str, Any]]) -> None:
        """One step less hard work: a repeat of the key session, then of the race pace, and in
        the end easy work in its place."""
        keys = [s for s in sessions if s["role"] == "key" and s["params"].get("reps", 0) > 2]
        paced = [s for s in sessions if s["template"] in (RACE_RIDE, RACE_RUN)]
        rest = [max(sessions, key=lambda s: self.size(s)["work"])]
        self._softer_one((keys or paced or rest)[0])

    def _softer_one(self, s: dict[str, Any]) -> None:
        reps = s["params"].get("reps", 0)
        if s["template"] == RACE_RUN:
            s.update(template=PLAIN_RUN, params={"minutes": s["params"]["minutes"]})
        elif s["template"] == RACE_RIDE:
            self._whole_blocks(s, less=1)
        elif s["role"] != "test" and reps > (3 if s["role"] == "css" else 2):
            s["params"] = {**s["params"], "reps": reps - 1}
        elif (
            s["role"] == "key" and s["params"].get("work_min", 0) >= 2 * self.rules["round_minutes"]
        ):
            to = self.rules["round_minutes"]
            less = (s["params"]["work_min"] - 1) // to * to  # 12 minutes becomes 10
            s["params"] = {**s["params"], "work_min": less}
        else:
            low = self.z["easy_minutes"].get(s["sport"], [0])[0]
            params = self.technique() if s["sport"] == "swim" else {"minutes": low}
            s.update(role="easy", template=EASY[s["sport"]], params=params)

    def strength(
        self, sessions: list[dict], left: int, kind: str, phase: str, first: bool
    ) -> list[dict]:
        """The week with its strength, which counts as a training: never a third one on a day,
        and never on the last free day. Without room the least important easy one makes way."""
        m, own = self.m, self.athlete
        names = m["strength_templates"].get("start" if first else phase) or []
        n = m["strength"][f"load_{phase}" if kind == "load" else kind]
        n = n if own.strength is None else min(n, own.strength)
        long = {s["day"] for s in sessions if s["role"] == "long" and s["sport"] != "swim"}
        days = [d for d in m["strength_days"] if not own.days or d in own.days]
        days = [d for d in (*days, *(d for d in own.days if d not in days)) if d not in long]
        days = [d for d in days if self.race_room(left, d)]
        days = [d for d in days if d not in self.near.shut | self.near.no_strength]
        n = max(n - len(self.near.counts_as(STRENGTH)), 0)
        out, used = list(sessions), Counter(s["day"] for s in sessions)
        used.update(self.near.shut)  # a race is a training day
        for i in range(n):
            taken = {s["day"] for s in out if s["role"] == STRENGTH}
            free = [d for d in days if d not in taken]
            day = next((d for d in free if used[d] < 2 and (used[d] or len(+used) < 6)), None)
            if day is None:
                over = m["strength_over"]
                less = [s for s in out if s["role"] == "easy" and s["rank"] >= over[s["sport"]]]
                less = [s for s in less if s["day"] in free]
                if not less:
                    break
                out.remove(less[0])
                day = less[0]["day"]
                used[day] -= 1
            ident = template_races.strength(self.near, self.base, day, names[i % len(names)])
            if ident is None:
                continue
            used[day] += 1
            row = plan_templates._row(day, STRENGTH, 5 + 2 * i, ident, {})
            out.append({**row, "sport": ""})
        return out

    def strides(self, sessions: list[dict[str, Any]]) -> None:
        """In the first weeks one easy run holds strides, whatever else the week holds."""
        runs = [s for s in sessions if s["sport"] == "run" and s["role"] == "easy"]
        if self.near.after_long is not None:  # first an easy week after a long race
            for s in runs:
                s["template"] = "run_easy"
            return
        if self.intro["run"] and runs and all(s["template"] != EASY["run"] for s in runs):
            runs[0]["template"] = EASY["run"]

    def _laid_out(
        self, out: list[dict[str, Any]], left: int, kind: str, phase: str
    ) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
        """The week as the athlete can do it: its sessions, those before its strength was placed,
        and what a limit and the days took out. With the swimming the plan aims for when riding,
        running and strength lose nothing for it, else with what is enough."""
        more = self._lay(out, left, kind, phase)
        if len(out) < len(self.past):
            return more
        looks = kind == "recovery" and TEST_WEEKS in self.m and not self.first_plan
        if looks and self.test(left):
            for n, tests in enumerate(self._due(left)):
                if n:  # the first is laid out already
                    self.tests[left] = tests
                    more = self._lay(out, left, kind, phase)
                if {*tests} <= {s["sport"] for s in more[0] if s["role"] == "test"}:
                    break
        if not self._aims(left):
            return more
        self.lean.add(left)
        enough = self._lay(out, left, kind, phase)
        if self._takes(more[0], enough[0]):
            return enough
        self.lean.discard(left)
        return more

    def _takes(self, more: list[dict[str, Any]], enough: list[dict[str, Any]]) -> bool:
        """Whether a week with more swimming holds less of anything else, or fewer swims."""

        def held(sessions: list[dict[str, Any]]) -> list[float]:
            found = [float(sum(s["role"] == STRENGTH for s in sessions))]
            found.append(sum(s["sport"] == "swim" for s in sessions))
            for sport in ("ride", "run"):
                mine = [self.size(s) for s in sessions if s["sport"] == sport]
                found.append(sum(x["minutes"] for x in mine))
                found.append(max((x["minutes"] for x in mine), default=0.0))
                found.append(sum(_above(self.g, x) for x in mine))
            return found

        return any(a < b - 1e-6 for a, b in zip(held(more), held(enough), strict=True))

    def _lay(
        self, out: list[dict[str, Any]], left: int, kind: str, phase: str
    ) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
        self.near, self.most = template_events.week(self.athlete, left), None
        self.longest = {}
        longs = self.both(left, kind)
        slots = self.pattern(left, kind)
        sessions = [s for x in slots if (s := self.session(x, left, kind, phase, longs))]
        sessions, gave = self.beside_race(sessions)
        sessions, own = self.beside_moments(sessions, kind)
        sessions, dropped = self.place(sessions, left)
        dropped += gave
        sessions = self.no_longer(self.before_race(sessions), len(out))
        dropped += own
        if kind == "race":
            last = DAYS.index(self.athlete.race_day)
            sessions = [s for s in sessions if DAYS.index(s["day"]) < last]
        self.strides(sessions)
        self.blocks(sessions, left)
        own = any(s["role"] == FIXED for s in sessions)
        if own and kind == "recovery":
            if not self.first_plan:
                self.below_the_block(out)
                self.held[left] = self.most, self.longest
            elif self.aim and left in self.held:  # a week under way is held as at the start
                self.most, self.longest = self.held[left]
        laid = sessions
        # The whole week first: what a limit takes out makes the rest no heavier.
        sessions, off = self.available(self.lighten(sessions), left)
        sessions = self.lighten(sessions) if off else sessions
        if not off:
            self.one_swim(sessions, laid)
        if self.first_plan:  # a week under way holds no more than it did from the start
            sessions = self.no_more(sessions, self.first_laid[len(out)])
        held = [dict(s) for s in sessions]
        first = phase == "base" and len(out) < self.m["strength_start_weeks"]
        sessions = self.strength(sessions, left, kind, phase, first)
        sessions.sort(
            key=lambda s: (DAYS.index(s["day"]), s["role"] == STRENGTH, s["role"] == BRICK)
        )
        return sessions, held, off, dropped

    def make(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for left, kind, phase in self.kinds:
            for sport in SPORTS:
                if self.longs[sport].broken:
                    self.intro[sport] = max(self.intro[sport], self.m["intro_weeks"])
            sessions, held, off, dropped = self._laid_out(out, left, kind, phase)
            self.laid.append(held)
            self.tested |= {s["sport"]: left for s in held if s["role"] == "test"}
            asked = self.asks([*sessions, *off])
            if self.first_plan:  # read against the season from the start, whatever came before
                asked = self.first_plan[len(out)]["asked"]
            if past := len(out) < len(self.past):
                sessions, off, dropped = list(self.past[len(out)]), [], []
            skipped = self.skipped[len(out)] if past else []
            held = [s for s in sessions if s["role"] != STRENGTH]
            meant = self.done(held, kind, phase, asked, skipped)
            week = {"to_race": left, "kind": kind, "phase": phase, "sessions": sessions}
            # Asked and not done at all: no session of the week, and read back from here.
            week |= {"past": past, plan_templates.MISSED: skipped, "asked": asked, "meant": meant}
            week[template_races.GAVE] = []  # what makes way for another race
            out.append({**week, "off": off, "dropped": dropped})
        return out

    def beside_race(self, sessions: list[dict[str, Any]]) -> tuple[list[dict], list[dict]]:
        """The sessions of a week with another race, and those that make way for it: a race that
        is a training takes the place of a key session, and a B race leaves so many hard ones
        per sport. The race's own time and its lighter week come off the minutes."""
        near, gave = self.near, []
        if not near.races:
            return sessions, gave
        asked = sum(self.size(s)["minutes"] for s in sessions) + self.given
        self.most = near.minutes(min(asked, self.total.most() or 1e9))
        hard = [s for s in sessions if s["role"] in ("key", "test", "css")]
        for race in near.races:
            mine = [s for s in hard if s not in gave and s["sport"] in race.sports]
            if race.keys is None:
                # Of its own sport, else the other hard one on land: a race is hard for both.
                dry = [s for s in hard if s not in gave and s["sport"] != "swim"]
                gave += (mine or (dry if set(race.sports) - {"swim"} else []))[:1]
                continue
            seen = Counter[str]()
            for s in mine:
                seen[s["sport"]] += 1
                gave += [s] if seen[s["sport"]] > race.keys else []
        return [s for s in sessions if s not in gave], gave

    def below_the_block(self, out: list[dict[str, Any]]) -> None:
        """A recovery week holds no more than the largest load week of its block, and no longer
        ride or run: beside the athlete's own moments a load week can have less room for
        training than a recovery week, whose easy sessions and long run then stay."""
        block = []
        for week, laid in zip(reversed(out), reversed(self.laid), strict=True):
            if week["kind"] not in ("load", "peak"):
                break
            if week["off"]:
                return  # a limit took days out: that says nothing about the block
            block.append([(s, self.size(s)["minutes"]) for s in laid])
        if not block:
            return
        most = max(sum(minutes for _, minutes in laid) for laid in block)
        self.most = most if self.most is None else min(self.most, most)
        for sport in ("ride", "run"):
            own = [minutes for laid in block for s, minutes in laid if s["sport"] == sport]
            self.longest[sport] = max(own, default=1e9)

    def _opens(self, s: dict[str, Any]) -> bool:
        """Whether this is the run with strides of the first weeks: until those are done there
        is no hard running, so without it there would never be."""
        return bool(self.intro["run"]) and s["template"] == EASY["run"]

    @staticmethod
    def _same_place(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return all(a[what] == b[what] for what in ("sport", "role", "rank"))

    def _no_more(
        self, sessions: list[dict[str, Any]], was: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Without the easy sessions and the run of the brick that the week has no room for
        without the athlete's own moments (``was``): those never bring extra work along."""
        kept = list(sessions)
        for sport in SPORTS:
            for roles in ((BRICK,), ("easy", "key", "test", "css")):
                mine = [s for s in kept if s["sport"] == sport and s["role"] in roles]
                room = sum(s["sport"] == sport and s["role"] in roles for s in was)
                spare = [s for s in mine if s["role"] in ("easy", BRICK) and not self._opens(s)]
                spare.sort(key=lambda s: s["rank"])
                gone = spare[-(len(mine) - room) :] if len(mine) > room else []
                kept = [s for s in kept if s not in gone]
        return kept

    def beside_moments(
        self, sessions: list[dict[str, Any]], kind: str
    ) -> tuple[list[dict], list[dict]]:
        """The sessions of a week with the athlete's own moments among them, and those whose
        place they take: a hard moment that of the key session of its sport, another that of
        an easy one, on its own day when there is one. The week holds no more minutes."""
        fixed = template_events.rows(self.near, self.kb["efforts"]["easy"]["load"])
        took: list[dict[str, Any]] = []
        if not fixed:
            return sessions, took
        was: list[dict[str, Any]] = []
        if self.plain and not self.near.races:
            was = [s for s in self.plain[len(self.laid)]["sessions"] if s["role"] != STRENGTH]
            sessions = self._no_more(sessions, was)
        asked = sum(self.size(s)["minutes"] for s in sessions) + self.given
        self.most, more = min(asked, 1e9 if self.most is None else self.most), 0.0
        long = set(self.as_long)
        for moment, row in zip([m for m in self.near.moments if m.sport], fixed, strict=True):
            if moment.sport in long:
                long.discard(moment.sport)  # it is the long one of the week
                mine = [s for s in was if (s["sport"], s["role"]) == (moment.sport, "long")]
                held = sum(self.size(s)["minutes"] for s in mine)
                more += max(row["did"]["minutes"] - held, 0) if mine else 0
                continue
            mine = [s for s in sessions if s["sport"] == moment.sport and s not in took]
            easy = [s for s in mine if s["role"] == "easy"]
            # The run with strides opens the way to hard running: that one goes last.
            easy.sort(key=lambda s: (self._opens(s), s["day"] != row["day"], -s["rank"]))
            # Never a test or the work at race pace; an easier one, in the water, takes at most
            # the threshold swim: the lightest one left there.
            roles = ("key", "css") if moment.load == "hard" else ("css",)
            hard = [s for s in mine if s["role"] in roles and not self.size(s)["pace"]]
            one = (hard + easy if moment.load == "hard" else easy + hard)[:1]
            one = [s for s in one if not self._opens(s)]
            took += one
            if (moment.load != "hard" or not one) and not self.near.races:
                # Longer than what it takes the place of, or beside the work at race pace: no
                # key session pays for the rest, as long as the week follows safely on the last
                # ones.
                held = sum(self.size(s)["minutes"] for s in one)
                there = [s for s in was if one and self._same_place(s, one[0])]
                if there:  # as long as that one is in the week without the moment
                    held = min(held, *(self.size(s)["minutes"] for s in there))
                more += max(row["did"]["minutes"] - held, 0)
        if was:  # never more than its own minutes, in a taper none
            asked = min(asked, sum(self.size(s)["minutes"] for s in was))
            self.most = min(self.most, asked)
            self.most += 0 if kind in ("taper", "race") else more
        return [*(s for s in sessions if s not in took), *fixed], took

    def before_race(self, sessions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Without the run of the brick when a race with running is so soon after it: the long
        ride is then an easy one."""
        brick = next((s for s in sessions if s["role"] == BRICK), None)
        if brick is None:
            return sessions
        room = -(-self.rules["hours_between"] // 24)
        on = DAYS.index(brick["day"])
        raced = [r.day % len(DAYS) for r in self.near.races if "run" in r.sports]
        soon = any(0 < day - on <= room for day in raced)
        return self._without(sessions, brick) if soon else sessions

    def no_longer(self, sessions: list[dict[str, Any]], at: int) -> list[dict[str, Any]]:
        """The week with a race: no easy ride or run is longer than without that race, and one
        on the day before a B race is as short as they come."""
        if not self.plain or not (self.near.races or self.near.eve):
            return sessions
        for s in sessions:
            if s["role"] != "easy" or "minutes" not in s["params"]:
                continue
            low, sport = self.z["easy_minutes"][s["sport"]][0], s["sport"]
            was = [x for x in self.plain[at]["sessions"] if x["role"] == "easy"]
            most = [x["params"].get("minutes", 0) for x in was if x["sport"] == sport]
            most = low if s["day"] in self.near.eve else max(most, default=low)
            s["params"] = {**s["params"], "minutes": min(s["params"]["minutes"], most)}
        return sessions

    def asks(self, sessions: list[dict[str, Any]]) -> dict[str, Any]:
        """What this week asks on all its days, in all and per sport, with the most the last
        weeks asked (``plan_templates._Level.asks``)."""
        found = [(s, self.size(s)) for s in sessions if s["role"] != STRENGTH]
        asked: dict[str, Any] = {"together": self.total.asks(sum(x["minutes"] for _, x in found))}
        for sport in SPORTS:
            mine = [x for s, x in found if s["sport"] == sport]
            asked[sport] = {
                "week": self.weekly[sport].asks(sum(x["minutes"] for x in mine)),
                "long": self.longs[sport].asks(max((x["minutes"] for x in mine), default=0.0)),
                "hard": self.hard[sport].asks(sum(_above(self.g, x) for x in mine)),
            }
        return asked

    def meant(self, sessions: list[dict[str, Any]]) -> dict[str, Any]:
        """What the athlete was to do in a week, in all and per sport: for a week that is
        behind what its sessions held as planned (``plan_templates.planned``)."""
        css = self.athlete.css
        found = [
            (s, plan_templates.planned(self.methods[s["sport"]], s, css))
            for s in sessions
            if s["role"] != STRENGTH
        ]
        return _lengths(self.g, found)

    def done(
        self,
        sessions: list[dict[str, Any]],
        kind: str,
        phase: str,
        asked: dict[str, Any],
        skipped: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """What the week held, for the weeks after it. ``asked``: what the season from the
        start asked of it (:meth:`asks`); ``skipped``: its sessions that were not done at
        all. Gives what the athlete was to do (:meth:`meant`)."""
        found = [(s, self.size(s)) for s in sessions]
        held, meant = _lengths(self.g, found), self.meant([*sessions, *(skipped or [])])
        self.total.add(held["together"], asked["together"], meant["together"])
        self.before = max((n for x in _heavy(self.rules, found) for n in x), default=None)
        for sport in SPORTS:
            mine = [x for s, x in found if s["sport"] == sport]
            _add(self.longs[sport], self.weekly[sport], self.hard[sport], held, asked, meant, sport)
            if kind != "load":
                continue
            keys = [s for s in sessions if s["role"] == "key" and s["sport"] == sport]
            if any(self.achieved(s) for s in keys):
                self.ladders[(sport, phase)].n += 1
            # Running starts with strides; on the bike and in the water easy weeks are enough.
            if any(x["strides"] for x in mine) if sport == "run" else mine:
                self.intro[sport] = max(self.intro[sport] - 1, 0)
        return meant


def _lengths(
    g: dict[str, Any], found: list[tuple[dict[str, Any], dict[str, float]]]
) -> dict[str, Any]:
    """The lengths of a week: all minutes together, and per sport the week, the longest
    session and the hard minutes."""
    out: dict[str, Any] = {"together": sum(x["minutes"] for _, x in found)}
    for sport in SPORTS:
        mine = [x for s, x in found if s["sport"] == sport]
        out[sport] = {
            "week": sum(x["minutes"] for x in mine),
            "long": max((x["minutes"] for x in mine), default=0.0),
            "hard": sum(_above(g, x) for x in mine),
        }
    return out


def _add(
    long: plan_templates._Level,
    week: plan_templates._Level,
    hard: plan_templates._Level,
    held: dict[str, Any],
    asked: dict[str, Any],
    meant: dict[str, Any],
    sport: str,
) -> None:
    """One sport's week into its three levels."""
    for what, level in (("long", long), ("week", week), ("hard", hard)):
        level.add(held[sport][what], asked[sport][what], meant[sport][what])


def _hard(rules: dict[str, Any], start: Start | None) -> plan_templates._Level:
    return plan_templates._hard_work(rules, None if start is None else start.quality or 0)


def _above(g: dict[str, Any], x: dict[str, float]) -> float:
    """The hard minutes that must grow slowly. The race pace of a full distance is near easy;
    that of a shorter one counts (``hard_race`` of the goal)."""
    return x["work"] - (0 if g.get("hard_race") else x["pace"])


def _heavy(
    rules: dict[str, Any], found: list[tuple[dict[str, Any], dict[str, float]]]
) -> tuple[set[int], set[int]]:
    """The hard days and the long days of a week, over everything a day holds."""
    hard, long = set(), set()
    for n, day in enumerate(DAYS):
        here = [(s["sport"], x) for s, x in found if s["day"] == day]
        dry = [x for sport, x in here if sport != "swim"]
        wet = [x for sport, x in here if sport == "swim"]
        # With what a recording showed besides the plan: for the room around the day only.
        threshold = sum(x["threshold"] + x.get(plan_templates.SHOWN, 0.0) for x in dry)
        if (
            threshold >= rules["hard_threshold_minutes"]
            or threshold + sum(x["race"] for x in dry) >= rules["hard_race_minutes"]
            or sum(x["threshold"] for x in wet) >= rules["hard_swim_minutes"]
        ):
            hard.add(n)
        for sport in ("ride", "run"):
            most = max((x["minutes"] for s, x in here if s == sport), default=0)
            if most >= rules[f"long_day_{sport}_minutes"]:
                long.add(n)
    return hard, long


def season(
    kb: dict[str, Any],
    base: Method,
    method: str,
    goal: str,
    size: str,
    *,
    weeks: int | None = None,
    athlete: Athlete | None = None,
    done: plan_templates.Past = (),
) -> dict[str, Any]:
    """The template with its weeks, the first week first; ``athlete`` fits it to someone, and
    ``done`` holds the first weeks as they really went (``plan_templates.season``).
    A week also says what a limit took out (``off``) and what found no day (``dropped``)."""
    done = plan_templates.behind(done)
    names, plain, begun = (method, goal, size), None, None
    if athlete and (athlete.races or athlete.events != template_events.NONE):
        # The same season without them: what they cost is read from it.
        alone = replace(athlete, races=(), events=template_events.NONE)
        plain = _Season(kb, base, names, weeks, alone, done).make()
        begun = plain
        kinds = _Season(kb, base, names, weeks, athlete).kinds
        rested = tuple((left, kind == "recovery") for left, kind, _ in kinds)
        eased = any(template_races.eased(r) for r in athlete.races)  # the easy week after a race
        moved = template_events.rests(athlete) or athlete.events.behind or eased
        if done or moved:
            # What the athlete's own moments take is read against the season from the start,
            # with the recovery weeks where the weeks off and the long races put them.
            held = replace(alone, events=template_events.Events(behind=rested if moved else ()))
            begun = _Season(kb, base, names, weeks, held).make()
    made = _Season(kb, base, names, weeks, athlete, done, begun)
    out = made.make()
    if athlete and plain:
        near_of = partial(template_events.week, athlete)
        template_races.name_missing(plain, out, near_of)
        plan_templates.count_race_pace(  # the run of a brick is one with its ride
            plain,
            out,
            near_of,
            lambda s: s["role"] in ("key", "long") and made.size(s)["pace"] > 0,
        )
    return {
        "method": method,
        "goal": goal,
        "size": size,
        "sport": made.g["sport"],
        "race": made.g["race"],
        "start": None if athlete is None else made.athlete,
        # The sports the athlete does not do at all: a zero, not a start that was not given.
        # Until the first session of it in this season is done.
        "from_nothing": [
            sport
            for sport in SPORTS
            if athlete
            and plan_templates.from_nothing(athlete.sports.get(sport))
            and not any("did" in s and s.get("sport") == sport for week in done for s in week)
        ],
        "under_way": bool(done),
        "kept": sorted(i for i in made.athlete.never if i not in made.m["instead"]),
        "weeks": out,
    }


# --- the card --------------------------------------------------------------------------------


def card(kb: dict[str, Any], base: Method, template: dict[str, Any]) -> list[dict[str, Any]]:
    """The season in numbers, a row per week, in total and per sport."""
    g = kb["goals"][template["goal"]]
    rules = _goal_rules(kb, g)
    size, own = g["sizes"][template["size"]], template["start"] or Athlete()
    made = methods(kb, base, template["race"])
    m = method_for(kb, template["method"], template["goal"])
    first = m["keys"][template["size"]]["swim"][0]
    swim = plan_templates._minutes(made["swim"], first[0], _params(first))
    longs, weekly, steep = {}, {}, {}
    for sport in SPORTS:
        start, least = own.start(sport), swim if sport == "swim" else size[sport][0]
        own_rules = _rules(kb, sport) if sport != "swim" else _swim_rules(kb, made, g, own.css)
        longs[sport] = plan_templates._recent(own_rules, "long", float(start.longest or least))
        weekly[sport] = plan_templates._recent(own_rules, "week", start.week)
        steep[sport] = _hard(_rules(kb, sport), template["start"] and start)
    given = [own.start(s).week or 0 for s in SPORTS]
    total = plan_templates._recent(_rules(kb, "together"), "week", sum(given) or None)
    rows = []
    for week in template["weeks"]:
        found = [
            (s, plan_templates._session(made[s["sport"]], s, own.css))
            for s in week["sessions"]
            if s["role"] != STRENGTH
        ]
        near = template_events.week(own, week["to_race"])
        minutes, work, load = (sum(x[k] for _, x in found) for k in ("minutes", "work", "load"))
        plan = [(s, x) for s, x in found if s["role"] != FIXED]
        hard, long_days = _heavy(rules, plan)
        sizes = [
            *((s, x, DAYS.index(s["day"]) in long_days) for s, x in plan),
            *((s, {}, False) for s in week["sessions"] if s["role"] == STRENGTH),
        ]
        by = {}
        for sport in SPORTS:
            mine = [(s, x) for s, x in found if s["sport"] == sport]
            by[sport] = {
                "minutes": sum(x["minutes"] for _, x in mine),
                "sessions": len(mine),
                "longest": max((x["minutes"] for _, x in mine), default=0.0),
                # What the plan asks itself, besides the athlete's own moments.
                "own": max((x["minutes"] for s, x in plan if s["sport"] == sport), default=0.0),
                "long_most": longs[sport].most(),
                "week_most": weekly[sport].most(),
                "broken": longs[sport].broken,
                "work": sum(x["work"] for _, x in mine),
                "hard": sum(_above(g, x) for _, x in mine),
                "hard_most": plan_templates._most(steep[sport]) if sport != "swim" else 1e9,
                "strides": sum(x["strides"] for _, x in mine),
                "usual": week["asked"][sport]["week"][1],
            }
        row = {
            "raced": near,
            "own": bool(plan),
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
            "brick": _brick(g, rules, made, found),
            "near_brick": _brick(g, rules, made, found, rules["tight_share"]),
            "missing_pace": [
                s["day"]
                for s, x in found
                if (s["template"] == RACE_RIDE and x["pace"] + 1e-6 < _promised(s))
                or (s["template"] == RACE_RUN and x["pace"] + 1e-6 < s["params"]["block_minutes"])
            ],
            "continuous": max((x["metres"] for s, x in found if s["sport"] == "swim"), default=0),
            "key_work": sum(x["work"] for s, x in found if s["role"] == "key"),
            "empty": plan_templates._empty_roles(found),
            "near_race": plan_templates.race_faults(rules, week, sizes, own.race_day)
            + template_races.faults(near, sizes),
            "strength": sum(s["role"] == STRENGTH for s in week["sessions"]),
        }
        rows.append(row)
        asked, meant = week["asked"], week["meant"]
        total.add(minutes, asked["together"], meant["together"])
        held = {
            x: {"long": by[x]["longest"], "week": by[x]["minutes"], "hard": by[x]["hard"]}
            for x in SPORTS
        }
        for sport in SPORTS:
            _add(longs[sport], weekly[sport], steep[sport], held, asked, meant, sport)
    return rows


def _promised(s: dict[str, Any]) -> float:
    return s["params"]["reps"] * s["params"]["work_min"]


def _brick(
    g: dict[str, Any],
    rules: dict[str, Any],
    made: dict[str, Method],
    found: list[tuple[dict, dict[str, float]]],
    share: float = 1.0,
) -> bool:
    """Whether the week holds a long brick as the goal means it: a long enough ride and right
    after it a run of the right length, both with their race pace. The sessions of a day stand
    in the order in which they are done, also in a week that is behind the athlete. The most
    a run is to be is for laying one out: a run that was done for longer was a brick too.
    With a ``share`` also one that came that close to the lengths."""
    rule = g[BRICK]
    low, high = rule["run_minutes"]
    return any(
        (ride["sport"], run["sport"]) == ("ride", "run")
        and ride["day"] == run["day"]
        and x["minutes"] >= share * rule["ride_minutes"]
        and y["minutes"] >= share * low
        and ("did" in run or y["minutes"] <= high)
        and plan_templates.achieved(made["ride"], ride, "pace", rules)
        and plan_templates.achieved(made["run"], run, "pace", rules)
        for (ride, x), (run, y) in pairwise(found)
    )


def _long_bricks(g: dict[str, Any], rows: list[dict[str, Any]], key: str = "brick") -> int:
    rule = g[BRICK]
    return sum(
        (r[key] or _raced_brick(g, r["raced"]))
        and rule["last_before_weeks"] <= r["to_race"] < rule["last_weeks"]
        for r in rows
    )


def short_of_aim(
    kb: dict[str, Any], base: Method, template: dict[str, Any]
) -> dict[str, list[float]]:
    """What a season has less of than the swimming it aims for, as what it has and the aim:
    ``swims`` a week in the build, and the longest swim without a stop (``metres``)."""
    g, rows = kb["goals"][template["goal"]], card(kb, base, template)
    if not (aim := g.get(AIM)):
        return {}
    weeks = [
        r["sports"]["swim"]["sessions"] + r["raced"].held("swim")
        for w, r in zip(template["weeks"], rows, strict=True)
        if w["phase"] in ("build", "peak") and w["kind"] in ("load", "peak")
    ]
    swims = sum(weeks) / len(weeks) if weeks else aim["swims"]
    far = max((r["continuous"] for r in rows), default=0)
    out = {}
    if swims < _rules(kb, "swim")["tight_share"] * aim["swims"]:
        out["swims"] = [round(swims, 1), aim["swims"]]
    if far < aim["continuous"]:
        out["metres"] = [far, aim["continuous"]]
    return out


def _raced_brick(g: dict[str, Any], week: template_races.Week) -> bool:
    """Whether a race of this week does what a long brick does: a ride with a run right after
    it at race pace, about as long as one (``race_minutes``)."""
    least = g[BRICK]["race_minutes"] if AIM in g else float("inf")
    return any({"ride", "run"} <= {*r.sports} and r.minutes >= least for r in week.races)


def raced_bricks(kb: dict[str, Any], base: Method, template: dict[str, Any]) -> int:
    """How many of the long bricks of a season are another race of the athlete."""
    g, rows = kb["goals"][template["goal"]], card(kb, base, template)
    alone = [{**r, "raced": template_races.NONE} for r in rows]
    return _long_bricks(g, rows) - _long_bricks(g, alone)


def faults(kb: dict[str, Any], base: Method, template: dict[str, Any]) -> list[str]:
    """What breaks a rule, in words; empty for a template that can be used."""
    rules, g = kb["rules"], kb["goals"][template["goal"]]
    m = method_for(kb, template["method"], template["goal"])
    size, athlete = g["sizes"][template["size"]], template["start"]
    rows, out = card(kb, base, template), []
    intro = {s: m["intro_weeks"] if athlete and not athlete.start(s).quality else 0 for s in SPORTS}
    swim = _least_swim(methods(kb, base, g["race"]), g, athlete.css if athlete else None)
    low = max(swim, *(minutes[0] for minutes in size["easy_minutes"].values()))
    for week, row in zip(template["weeks"], rows, strict=True):
        name = f"{row['to_race']} weeks to go"
        if row["easy_share"] < m["easy_share_week"] - 1e-6:
            out.append(f"{name}: only {row['easy_share']:.0f}% easy")
        if len(row["hard_days"]) > m["hard_days_max"]:
            out.append(f"{name}: {len(row['hard_days'])} hard days")
        if row["own"] and row["minutes"] > (row["week_most"] or 1e9) + 1e-6:
            out.append(f"{name}: the week grows to {row['minutes']:.0f}")
        for sport, x in row["sports"].items():
            if x["own"] > x["long_most"] + 1e-6:
                out.append(f"{name}: {sport} {x['own']:.0f}, at most {x['long_most']:.0f}")
            if x["own"] and x["minutes"] > (x["week_most"] or 1e9) + 1e-6:
                out.append(f"{name}: {sport} grows to {x['minutes']:.0f}")
            if x["broken"]:
                intro[sport] = max(intro[sport], m["intro_weeks"])
            if intro[sport] and x["work"]:
                out.append(f"{name}: hard {sport} work before {m['intro_weeks']} easy weeks")
            if x["hard"] > x["hard_most"] + 1e-6:
                out.append(f"{name}: hard {sport} work grows to {x['hard']:.0f}")
            if row["kind"] == "load" and (x["strides"] if sport == "run" else x["sessions"]):
                intro[sport] = max(intro[sport] - 1, 0)
        if week["past"]:  # the athlete's own, and never a fault of the plan
            out = []
            continue
        out += [f"{name}: a {role} without hard work" for role in row["empty"]]
        out += [f"{name}: {f}" for f in row["near_race"]]
        if row["kind"] == "race" and row["above"]:
            out.append(f"{name}: harder than race pace")
        if row["missing_pace"]:
            out.append(f"{name}: the race pace of a brick is missing")
        out += [f"{name}: {f}" for f in _day_faults(week, athlete, m["instead"])]
        # A moment of the athlete can take the room a small week has for a sport.
        held, most = sum(m.minutes for m in row["raced"].moments), row["week_most"] or 1e9
        full = held and (row["minutes"] + low > most or 2 * held > row["minutes"])
        whole = not week["off"] + week["dropped"] and not row["raced"].races and not full
        if athlete and row["kind"] in ("load", "peak") and whole:
            gone = [s for s in SPORTS if not row["sports"][s]["sessions"]]
            out += [f"{name}: no {s}" for s in gone]
        if athlete is None:
            least = g["enough"]["sessions"]
            if row["kind"] in ("load", "peak"):
                few = [s for s in SPORTS if row["sports"][s]["sessions"] < least[s]]
                out += [f"{name}: too few times {s}" for s in few]
                if "key" not in {s["role"] for s in week["sessions"]}:
                    out.append(f"{name}: no key session")
            if week["dropped"]:
                out.append(f"{name}: a session without a day")
    out += _heavy_recovery(m, template, rows)
    heavy = [
        7 * n + d for n, r in enumerate(rows) for d in sorted({*r["hard_days"], *r["long_days"]})
    ]
    past = 7 * sum(week["past"] for week in template["weeks"])
    held = template_events.heavy_days(athlete, len(rows))
    for a, b in pairwise(sorted({*heavy, *held})):
        if {a, b} <= held:
            continue  # two of the athlete's own
        if b >= past and 24 * (b - a) < rules["hours_between"]:
            out.append(f"hard days {24 * (b - a)} hours apart in week {b // 7 + 1}")
    for phase in ("base", "build"):
        found = [r for r in rows if r["phase"] == phase]
        minutes = sum(r["minutes"] for r in found)
        share = 100 * (1 - sum(r["work"] for r in found) / minutes) if minutes else 100
        if share < m["easy_share_phase"] - 1e-6 and not past:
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


def _heavy_recovery(
    m: dict[str, Any], template: dict[str, Any], rows: list[dict[str, Any]]
) -> list[str]:
    """The recovery weeks to come that ask more than every load week around them: in all, or
    of the long ride or run (a test is as long as it is). Weeks a limit takes days out of say
    nothing about it."""
    out = []
    for n, (week, row) in enumerate(zip(template["weeks"], rows, strict=True)):
        near = slice(max(n - m["recovery_every"] + 1, 0), n + m["recovery_every"])
        around = [r for r in rows[near] if r["kind"] in ("load", "peak")]
        off = any(w["off"] for w in template["weeks"][near])
        if week["past"] or row["kind"] != "recovery" or off or not around:
            continue
        name = f"{row['to_race']} weeks to go: a recovery week with"
        if row["minutes"] > max(r["minutes"] for r in around) + 1e-6:
            out.append(f"{name} the most minutes")
        for s in week["sessions"]:
            if s["role"] == "long" and s["sport"] != "swim":
                most = max(r["sports"][s["sport"]]["longest"] for r in around)
                if s["params"]["minutes"] > most:
                    out.append(f"{name} the longest {s['sport']}")
    return out


def _day_faults(
    week: dict[str, Any], athlete: Athlete | None, instead: dict[str, Any]
) -> list[str]:
    """What does not fit on its day."""
    out = []
    sessions = [s for s in week["sessions"] if s["role"] not in (STRENGTH, FIXED)]
    for (day, sport), n in Counter((s["day"], s["sport"]) for s in sessions).items():
        if n > 1:
            out.append(f"twice {sport} on {day}")
    for day, n in Counter(s["day"] for s in week["sessions"]).items():
        if n > 2:
            out.append(f"{n} sessions on {day}")
    if len({s["day"] for s in week["sessions"]}) == len(DAYS):
        out.append("no day without training")
    rides = {s["day"] for s in sessions if s["template"] in (RACE_RIDE, PLAIN_RIDE)}
    bricks = {s["day"] for s in sessions if s["role"] == BRICK}
    if rides != bricks:
        out.append("half a brick")
    for n, s in enumerate(sessions):
        before = sessions[n - 1] if n else {"day": None, "template": None}
        rode = before["day"] == s["day"] and before["template"] in (RACE_RIDE, PLAIN_RIDE)
        if s["role"] == BRICK and not rode:
            out.append("a brick that does not start on the bike")
    if athlete is None:
        return out
    for s in week["sessions"]:
        if s["role"] == FIXED:
            continue  # the athlete's own
        if athlete.days and s["day"] not in athlete.days:
            out.append(f"{s['day']} is not a day to train")
        if s["template"] in athlete.never and s["template"] in instead:
            out.append(f"{s['template']}, which the athlete never wants")
        own = athlete.start(s["sport"])
        if s["role"] == STRENGTH:
            continue
        if (week["to_race"], s["day"]) in own.off or (own.days and s["day"] not in own.days):
            out.append(f"{s['sport']} on {s['day']}, a day without it")
    return out


def size_for(kb: dict[str, Any], goal: str, athlete: Athlete) -> str:
    """The largest size whose days the athlete has and which starts where they are in every
    sport, with an easy ride and run beside the long ones; the smallest one for everybody
    else."""
    sizes = kb["goals"][goal]["sizes"]
    order = sorted(sizes, key=lambda s: sizes[s]["week_from"])
    grown = 1 + kb["rules"]["week_growth"]
    week = sum(athlete.start(s).week or 0 for s in SPORTS) * grown

    def there(size: dict[str, Any], sport: str) -> bool:
        own, long = athlete.start(sport), size[sport][0]
        both = long + size["easy_minutes"][sport][0]
        return (own.longest or 0) >= long and (own.week or 0) * grown >= both

    fits = [
        s
        for s in order
        if (not athlete.days or len(athlete.days) >= sizes[s]["days_min"])
        and week >= sizes[s]["week_from"]
        and all(there(sizes[s], x) for x in ("ride", "run"))
    ]
    return fits[-1] if fits else order[0]


def outlook(kb: dict[str, Any], base: Method, template: dict[str, Any]) -> dict[str, Any]:
    """Whether the season brings the athlete to what the goal asks, as in
    :func:`plan_templates.outlook`, per sport and with the long bricks and the open water."""
    rows, rules, g = card(kb, base, template), kb["rules"], kb["goals"][template["goal"]]
    enough, last = g["enough"], [r for r in rows if r["to_race"] <= rules["enough_weeks"]]
    reasons, worst = [], 1.0

    def ask(code: str, reached: float, wanted: float) -> None:
        nonlocal worst
        if reached < wanted:
            reasons.append({"code": code, "reached": round(reached, 1), "wanted": wanted})
            worst = min(worst, reached / wanted)

    ask("minutes", max(r["minutes"] for r in last), enough["minutes"])
    for sport in ("ride", "run"):
        ask(sport, max(r["sports"][sport]["longest"] for r in last), enough[sport])
    # What was done a little shorter than asked is not the same as not done: under way a brick or
    # a long swim that comes close still counts for tight, never for enough.
    under_way, bricks = template["under_way"], _long_bricks(g, rows)
    close = _long_bricks(g, rows, "near_brick") if under_way else bricks
    if bricks < enough["bricks"]:  # a count: one that fell out is no share of the distance
        reasons.append({"code": "bricks", "reached": bricks, "wanted": enough["bricks"]})
        worst = min(worst, rules["tight_share"] if close >= g[BRICK]["tight"] else 0.0)
    times, metres = enough["continuous"]
    swims = sum(r["continuous"] >= metres for r in last)
    near = sum(r["continuous"] >= rules["tight_share"] * metres for r in last)
    if under_way and swims < times and near >= times - 1:
        reasons.append({"code": "continuous", "reached": swims, "wanted": times})
        worst = min(worst, rules["tight_share"])
    else:
        ask("continuous", swims, times)
    full = [r for r in last if r["kind"] in ("load", "peak")]
    keys = sum(r["key_work"] > 0 or r["raced"].trained for r in full)
    if keys < enough["keys"]:
        reasons.append({"code": "no_key", "reached": keys, "wanted": enough["keys"]})
        worst = min(worst, rules["tight_share"])
    for sport, wanted in enough["sessions"].items():
        # Another race of the athlete is a training of its sports.
        held = [r["sports"][sport]["sessions"] + r["raced"].held(sport) for r in full]
        times_a_week = held or [0]
        ask(f"{sport}_sessions", sum(times_a_week) / len(times_a_week), wanted)
    lost, left = plan_templates.race_pace_left(template, rules, rules["tight_share"])
    reasons += lost
    worst = min(worst, left)
    for sport in SPORTS:
        found = [r["sports"][sport] for r in last]
        missed = sum(x["minutes"] < rules["missed_share"] * x["usual"] for x in found)
        if missed >= rules["missed_tight"]:
            reasons.append({"code": "missed", "sport": sport, "weeks": missed})
            worst = min(worst, rules["tight_share"] if missed < rules["missed_most"] else 0.0)
    for sport in template.get("from_nothing", ()):  # complete, and said: no plan for a first time
        reasons.append({"code": "from_nothing", "sport": sport})
        worst = min(worst, rules["tight_share"])
    start = template["start"]
    if start and any((0, start.race_day) in start.start(s).off for s in SPORTS):
        reasons.append({"code": "race_day"})
        worst = 0.0
    state = (
        "on_course" if not reasons else "tight" if worst >= rules["tight_share"] else "not_enough"
    )
    return {"state": state, "reasons": reasons}
