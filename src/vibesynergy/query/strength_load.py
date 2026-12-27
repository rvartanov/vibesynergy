"""Strength loads (#448): a weight is an informed decision, never made up.

The maintainer, 08-12-2026: a strength weight comes from a decision order in the knowledge base;
without usable history VibeSynergy starts at the basics. The order and every number in it
(windows, percentages, the reps-in-reserve table, the initial test, the basic level) are in
the knowledge-base article ``strength-load-method`` (seed ``docs/kb/strength-load-method.md``),
read each time; this module only follows it:

1. the same exercise, done recently: its heaviest set converted to the target reps and
   reps in reserve (``recent``);
2. the same exercise, longer ago: the same, minus a percentage per period (``older``);
3. a related exercise: the exercise library's ``reference`` times its ``factor``, minus a
   margin: an estimate on the low side (``related``);
4. nothing usable: no weight. Ask the athlete for a working weight he knows (a baseline) or
   plan the initial test; until then the basic level (``basic``).

Every loaded exercise has a max (1RM) the working weights follow from (the owner, 10-12-2026):
a max the athlete knows (basis ``max``, stored as one rep with none in reserve), the initial
test (the set with reps in reserve converted with the same table) or an estimate (from recent
sets, a related exercise or the basic level; basis ``estimate``, with a line why in ``note``,
written by the AI coach). An estimate counts in the plan at once and never replaces real
history. ``baselines`` is what Training → Zones & thresholds → Starting weights shows: only
the loaded exercises in the next ``plan_weeks`` of planned sessions or done in the last
``done_weeks``.

History is the athlete's own: the sets of his synced Garmin strength sessions (weight and
reps per set, ``activity.extra.exercise_loads``, with the session's RPE; a guided workout has
only the heaviest weight per exercise, ``summarizedExerciseSets``, and takes its reps from that
day's planned session, #963) and the baselines
and test results he gave (``strength_baseline``). A baseline counts as history of the same
exercise on its own day, and its source stays ``baseline`` or ``test``. Every done session
becomes the next starting point (step 1), so the load follows how it went.

``suggest`` gives the decision for one exercise; ``check_block`` is the plan check behind
the ``strength_load`` finding (``plan_lint``): a loaded exercise line without ``weight=`` or
``src=``, or with a source VibeSynergy cannot back, gets a finding with the suggested
tokens. A finding is information, never a refusal.
"""

from __future__ import annotations

import itertools
import math
import re
import tomllib
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.engine import Engine

from vibesynergy.core import localisation
from vibesynergy.core.timeutil import user_today, utc_now
from vibesynergy.core.user_datetime import format_user_date
from vibesynergy.query import equipment, exercise_library

SLUG = "strength-load-method"
CODE = "strength_load"  # the plan check's finding (plan_lint)
BASES = ("baseline", "test", "max", "estimate")  # what can be stored
ESTIMATE = "estimate"
MAX = "max"
WAITING = frozenset({"related", ESTIMATE, "basic"})  # rows that still wait for the athlete
SESSION = "session"
SUMMARY = "summarizedExerciseSets"  # Garmin's totals per exercise of an activity
ASK = "baseline_or_test"

_BLOCK = re.compile(r"^```toml[ \t]*\n(.*?)^```[ \t]*$", re.DOTALL | re.MULTILINE)

# What the article's block must hold: table -> keys that are numbers.
_NUMBERS = {
    "windows": ("recent_weeks", "history_weeks"),
    "older": ("period_weeks", "percent_per_period", "max_percent"),
    "related": ("margin_percent",),
    "effort": ("default_reps", "target_rir", "unknown_rir", "max_rir"),
    "progression": ("max_increase_percent", "round_kg"),
    "test": ("target_reps", "target_rir", "max_sets", "rest_s"),
    "scope": ("plan_weeks", "done_weeks"),
}
_TABLES = ("effort.rpe_to_rir", "percent_1rm")
_TEXTS = ("basic", "test")
# Keys a later version of the article added (#963): an install whose own article does not have
# them yet reads them from the seed.
_LATER = (
    ("progression", "hold_weeks"),
    ("progression", "hold_under_limit"),
    ("progression", "round_barbell_kg"),
    ("loaded", "garmin"),
    ("basic", "cue"),
)


class LoadError(ValueError):
    """A baseline that cannot be stored, or an exercise VibeSynergy does not know."""


# --- the method ----------------------------------------------------------------------------


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def _table(value: Any) -> list[tuple[float, float]] | None:
    """A ``"key" = number`` table as sorted (key, value) pairs, or None."""
    if not isinstance(value, dict) or len(value) < 2:
        return None
    try:
        pairs = sorted((float(k), float(v)) for k, v in value.items() if _number(v))
    except ValueError:
        return None
    return pairs if len(pairs) == len(value) else None


def parse(body_md: str | None) -> tuple[dict[str, Any] | None, list[str]]:
    """The article's values, or None with what is wrong."""
    found = _BLOCK.search(body_md or "")
    if found is None:
        return None, ["the article has no ```toml block"]
    try:
        data = tomllib.loads(found.group(1))
    except tomllib.TOMLDecodeError as exc:
        return None, [f"the toml block does not read: {exc}"]
    problems: list[str] = []
    for table, keys in _NUMBERS.items():
        for key in keys:
            if not _number((data.get(table) or {}).get(key)):
                problems.append(f"{table}.{key} must be a number")
    for path in _TABLES:
        head, _, tail = path.partition(".")
        value = (data.get(head) or {}).get(tail) if tail else data.get(head)
        if _table(value) is None:
            problems.append(f"{path} must be a table of numbers")
    for table in _TEXTS:
        text = (data.get(table) or {}).get("text")
        if not (isinstance(text, dict) and all(isinstance(text.get(k), str) for k in ("nl", "en"))):
            problems.append(f"{table}.text needs a line in nl and en")
    for table, key in (("progression", "hold_weeks"), ("loaded", "garmin")):
        value = (data.get(table) or {}).get(key, [])
        if not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
            problems.append(f"{table}.{key} must be a list of names")
    if not _number((data.get("progression") or {}).get("round_barbell_kg", 0)):
        problems.append("progression.round_barbell_kg must be a number")
    if not isinstance((data.get("progression") or {}).get("hold_under_limit", False), bool):
        problems.append("progression.hold_under_limit must be true or false")
    cue = (data.get("basic") or {}).get("cue", {"nl": "", "en": ""})
    if not (isinstance(cue, dict) and all(isinstance(cue.get(k), str) for k in ("nl", "en"))):
        problems.append("basic.cue needs a line in nl and en")
    if (data.get("basic") or {}).get("weight") != "bw":
        problems.append('basic.weight must be "bw"')
    ids = (data.get("test") or {}).get("exercises")
    if not (isinstance(ids, list) and ids and all(isinstance(i, str) for i in ids)):
        problems.append("test.exercises must be a list of exercise ids")
    return (None if problems else data), problems


@dataclass
class Method:
    values: dict[str, Any]
    source: str  # knowledge_base | seed
    version: int | None = None
    problems: list[str] = field(default_factory=list)
    kit: dict[str, Any] = field(default_factory=dict)  # what each exercise needs (#256)
    equipment: dict[str, Any] = field(default_factory=dict)  # what the athlete has (#256)

    def get(self, table: str, key: str) -> float:
        return float(self.values[table][key])

    def percent(self, reps_to_failure: float) -> float:
        """% of 1RM for a set taken to this many reps to failure (``percent_1rm``),
        straight between the table's rows and along its last row beyond it."""
        pairs = _table(self.values["percent_1rm"]) or []
        if reps_to_failure <= pairs[0][0]:
            return pairs[0][1]
        for (k0, v0), (k1, v1) in itertools.pairwise(pairs):
            if reps_to_failure <= k1:
                return v0 + (v1 - v0) * (reps_to_failure - k0) / (k1 - k0)
        (k0, v0), (k1, v1) = pairs[-2], pairs[-1]
        return max(1.0, v1 + (v1 - v0) * (reps_to_failure - k1) / (k1 - k0))

    def rir(self, rpe: float | None) -> float:
        """Reps in reserve for an RPE (``effort.rpe_to_rir``), or ``unknown_rir`` without."""
        top = self.get("effort", "max_rir")
        if rpe is None:
            return min(self.get("effort", "unknown_rir"), top)
        pairs = _table(self.values["effort"]["rpe_to_rir"]) or []
        if rpe < pairs[0][0]:
            return top
        for (k0, v0), (k1, v1) in itertools.pairwise(pairs):
            if rpe <= k1:
                return min(top, v0 + (v1 - v0) * (rpe - k0) / (k1 - k0))
        return min(top, pairs[-1][1])

    def test_exercises(self) -> list[str]:
        return [str(i) for i in self.values["test"]["exercises"]]

    def loaded_codes(self) -> list[str]:
        """Garmin exercises that take a weight though the library has no entry for them."""
        return [str(c).upper() for c in self.values["loaded"]["garmin"]]

    def holds(self, week_kind: str | None, limited: bool) -> bool:
        """Whether the weight stays at the last one: in these kinds of week, or while a limit
        of the athlete asks care with the exercise (#963)."""
        rules = self.values["progression"]
        return week_kind in rules["hold_weeks"] or (limited and rules["hold_under_limit"])

    def cue(self, lang: str) -> str:
        """How heavy it should feel, for an exercise without a weight."""
        text = self.values["basic"]["cue"][lang if lang in ("nl", "en") else "en"]
        return text.replace("{rir}", f"{self.get('effort', 'target_rir'):g}")

    def text(self, table: str, lang: str = "en") -> str:
        return self.values[table]["text"][lang if lang in ("nl", "en") else "en"]


def _seed_body() -> str | None:
    from vibesynergy.query import kb_seeds

    try:
        return next((s.body_md for s in kb_seeds.load() if s.slug == SLUG), None)
    except kb_seeds.SeedError:
        return None


def load(engine: Engine | None) -> Method:
    """The method in use, with the athlete's own weights when they gave them (#256)."""
    from vibesynergy.query import plan_builder, workout_method

    method = _load(engine)
    kit = workout_method.load(engine).settings.get(workout_method.STRENGTH_KIT) or {}
    method.kit = kit.get("needs") or {}
    data_dir = localisation.active_data_dir()
    if data_dir is None:
        return method
    own = plan_builder.chosen_settings(data_dir).get("equipment") or {}
    if any(own.get(key) for key in ("weights", "off", "away")):
        method.equipment = own
    return method


def _load(engine: Engine | None) -> Method:
    """The install's article when it reads, else its seed."""
    problems: list[str] = []
    seed, seed_problems = parse(_seed_body())
    if engine is not None:
        from vibesynergy.store.schema import kb_article

        with engine.connect() as conn:
            row = (
                conn.execute(
                    select(kb_article.c.body_md, kb_article.c.version).where(
                        kb_article.c.slug == SLUG, kb_article.c.status == "active"
                    )
                )
                .mappings()
                .first()
            )
        if row is not None:
            values, problems = parse(row["body_md"])
            if values is not None and seed is not None:
                for table, key in _LATER:
                    values.setdefault(table, {}).setdefault(key, seed[table][key])
                return Method(values, "knowledge_base", row["version"])
    if seed is None:
        raise LoadError(f"the {SLUG} seed does not read: {'; '.join(seed_problems)}")
    return Method(seed, "seed", None, [f"{SLUG}: {p}" for p in problems])


# --- history -------------------------------------------------------------------------------


@dataclass
class Record:
    """One lift of one exercise: the heaviest set of a session, or a stored baseline."""

    exercise: str  # library id, or the Garmin code when the library does not know it
    day: date
    weight_kg: float | None  # None: bodyweight
    reps: int
    rir: float
    basis: str  # session | baseline | test
    effort_known: bool = True
    ref: str | None = None  # garmin:<activity id>, or baseline:<id>
    note: str | None = None  # the line why of an estimate
    reps_known: bool = True  # False: a guided session without reps; ``reps`` is the default

    def display_load(self) -> str:
        if self.weight_kg is None:
            return "bodyweight"
        if loc := localisation.configured():
            return localisation.weight(self.weight_kg, loc)
        return f"{self.weight_kg:g} kg"

    def display_day(self) -> str:
        if loc := localisation.configured():
            return format_user_date(self.day, loc)
        return self.day.isoformat()

    def view(self) -> dict[str, Any]:
        return {
            "exercise": self.exercise,
            "date": self.day.isoformat(),
            "weight_kg": self.weight_kg,
            "reps": self.reps,
            "rir": round(self.rir, 1),
            "basis": self.basis,
            "effort_known": self.effort_known,
            "reps_known": self.reps_known,
            "ref": self.ref,
            "note": self.note,
        }


def _key(library: exercise_library.Library, category: str | None, name: str | None) -> str:
    code = f"{category}/{name}"
    return library.codes.get(code) or code


def _one_rm(method: Method, rec: Record) -> float | None:
    if rec.weight_kg is None:
        return None
    return rec.weight_kg / (method.percent(rec.reps + rec.rir) / 100)


def _sessions(
    engine: Engine, library: exercise_library.Library, method: Method, start: date, end: date
) -> list[Record]:
    """The heaviest set per exercise of each synced Garmin session from start up to (not
    including) end, with the session's RPE (the athlete's own entry wins over Garmin's)."""
    from vibesynergy.query.activity_effort import garmin_rpe
    from vibesynergy.store.schema import activity, activity_effort

    with engine.connect() as conn:
        rows = conn.execute(
            select(activity.c.source_id, activity.c.local_date, activity.c.extra).where(
                activity.c.source == "garmin",
                activity.c.local_date >= start,
                activity.c.local_date < end,
                # The database picks them: ``extra`` is large, and most of it is not strength.
                or_(
                    func.json_extract(activity.c.extra, "$.exercise_loads").is_not(None),
                    func.json_extract(activity.c.extra, f"$.{SUMMARY}").is_not(None),
                ),
            )
        ).all()
        rows = [
            r for r in rows if (r.extra or {}).get("exercise_loads") or (r.extra or {}).get(SUMMARY)
        ]
        refs = [f"garmin:{r.source_id}" for r in rows]
        own = (
            dict(
                conn.execute(
                    select(activity_effort.c.source_ref, activity_effort.c.rpe).where(
                        activity_effort.c.source_ref.in_(refs)
                    )
                ).all()
            )
            if refs
            else {}
        )
    planned = _planned_reps(engine, library, {r.local_date for r in rows if r.extra.get(SUMMARY)})
    out: list[Record] = []
    for row in rows:
        ref = f"garmin:{row.source_id}"
        rpe = own.get(ref) or garmin_rpe((row.extra or {}).get("rpe"))
        rir = method.rir(rpe)
        best: dict[str, Record] = {}
        for item in row.extra.get("exercise_loads") or []:
            if not isinstance(item, dict):
                continue
            weight, reps = item.get("weight_kg"), item.get("reps")
            if not (_number(weight) and weight and isinstance(reps, int) and reps > 0):
                continue
            key = _key(library, item.get("category"), item.get("name"))
            rec = Record(
                key, row.local_date, float(weight), reps, rir, SESSION, rpe is not None, ref
            )
            if key not in best or (_one_rm(method, rec) or 0) > (_one_rm(method, best[key]) or 0):
                best[key] = rec
        # A guided workout: the heaviest weight per exercise, without the reps (#963).
        heaviest: dict[str, float] = {}
        for item in row.extra.get(SUMMARY) or []:
            if not isinstance(item, dict) or not item.get("subCategory"):
                continue
            grams = item.get("maxWeight")
            key = _key(library, item.get("category"), item.get("subCategory"))
            if key not in best and _number(grams) and grams:
                heaviest[key] = max(heaviest.get(key, 0.0), round(grams / 1000, 2))
        for key, weight in heaviest.items():
            reps = planned.get((row.local_date, key))
            out.append(
                Record(
                    key,
                    row.local_date,
                    weight,
                    reps or int(method.get("effort", "default_reps")),
                    rir,
                    SESSION,
                    rpe is not None,
                    ref,
                    reps_known=reps is not None,
                )
            )
        out += best.values()
    return out


def _planned_reps(
    engine: Engine, library: exercise_library.Library, days: set[date]
) -> dict[tuple[date, str], int]:
    """The reps the sessions planned on ``days`` asked per exercise (the fewest when a session
    has it twice, so the load that follows is on the low side)."""
    from vibesynergy.query import garmin_strength
    from vibesynergy.store.schema import plan_session

    if not days:
        return {}
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session.c.date, plan_session.c.workout).where(
                plan_session.c.date.in_(sorted(days)), plan_session.c.status == "planned"
            )
        ).all()
    out: dict[tuple[date, str], int] = {}
    for day, workout in rows:
        try:
            block = garmin_strength.parse_block((workout or {}).get("garmin_block"))
        except garmin_strength.BlockError:
            continue
        for step in block.steps if block else []:
            if step.kind == "exercise" and step.reps:
                key = (day, _key(library, step.category, step.name))
                out[key] = min(out.get(key, step.reps), step.reps)
    return out


def _baselines(engine: Engine, end: date) -> list[Record]:
    from vibesynergy.store.schema import strength_baseline as sb

    with engine.connect() as conn:
        rows = conn.execute(
            select(sb).where(sb.c.lifted_on <= end).order_by(sb.c.lifted_on, sb.c.id)
        ).mappings()
        return [
            Record(
                r["exercise"],
                r["lifted_on"],
                r["weight_kg"],
                r["reps"],
                r["rir"],
                r["basis"],
                True,
                f"baseline:{r['id']}",
                r["note"],
            )
            for r in rows
        ]


@dataclass
class History:
    """Everything known before a day, newest last per exercise."""

    on: date
    records: dict[str, list[Record]] = field(default_factory=dict)
    # The day the weights are for, when that is later than ``on``: what the athlete has then.
    day: date | None = None

    def newest(self, exercise: str) -> Record | None:
        """The newest lift; an estimate only counts when there is no real history."""
        found = self.records.get(exercise) or []
        real = [r for r in found if r.basis != ESTIMATE]
        found = real or found
        return found[-1] if found else None


def history(engine: Engine, on: date, library: exercise_library.Library, method: Method) -> History:
    """The athlete's lifts before ``on`` within the method's ``history_weeks`` (stored
    baselines on ``on`` itself count: he gave them for this day). For a later day it is what
    is known now: the weeks until then are no weeks without training."""
    day = on
    on = min(on, user_today() + timedelta(days=1))
    start = on - timedelta(weeks=method.get("windows", "history_weeks"))
    # A max the athlete gave does not run out with the history window.
    found = _sessions(engine, library, method, start, on) + [
        r for r in _baselines(engine, on) if r.day >= start or r.basis == MAX
    ]
    found.sort(key=lambda r: (r.day, r.basis != SESSION))
    out = History(on, day=day)
    for rec in found:
        out.records.setdefault(rec.exercise, []).append(rec)
    return out


# --- the decision --------------------------------------------------------------------------


def _step(method: Method, library: exercise_library.Library, exercise: str) -> float:
    """The kilograms between two weights of this exercise: on a barbell two of the athlete's
    smallest plate, else of the plates every gym has; for the rest the article's step."""
    codes = (library.get(exercise) or {}).get("garmin") or [exercise]
    usual = method.get("progression", "round_kg") or 0.5
    if not equipment.on_barbell(codes, method.kit, method.equipment):
        return usual
    plate = (method.equipment.get("weights") or {}).get("plate")
    return 2 * plate if plate else method.get("progression", "round_barbell_kg") or usual


def _round_down(
    method: Method, library: exercise_library.Library, exercise: str, kg: float, on: date
) -> float | None:
    """``kg`` down to what the athlete can load: their own weights, else the article's step.
    None when their lightest is heavier than that."""
    if method.equipment:
        codes = (library.get(exercise) or {}).get("garmin") or [exercise]
        decides, own = equipment.liftable(kg, codes, method.kit, method.equipment, on)
        if decides:
            return own
    step = _step(method, library, exercise)
    if kg < step:  # below the method's step there is none to round to: as worked out, not up
        return math.floor(kg * 10 + 1e-9) / 10 or None
    return math.floor(kg / step + 1e-9) * step


def _token(kg: float | None) -> str:
    if kg is None:
        return "bw"
    return f"{kg:g}kg"


def _reduction(method: Method, rec: Record, on: date) -> float:
    """The share taken off for the weeks without the exercise (``older``), 0 when recent."""
    weeks = (on - rec.day).days / 7
    recent = method.get("windows", "recent_weeks")
    if weeks <= recent:
        return 0.0
    periods = math.ceil((weeks - recent) / (method.get("older", "period_weeks") or 1))
    share = periods * method.get("older", "percent_per_period")
    return min(share, method.get("older", "max_percent")) / 100


def _name(library: exercise_library.Library, exercise: str, lang: str) -> str:
    entry = library.get(exercise)
    if entry is None:
        return exercise
    return entry["name"][lang if lang in ("nl", "en") else "en"]


def resolve(library: exercise_library.Library, query: str) -> str:
    """An exercise as its library id (or a Garmin code the library does not know)."""
    found = exercise_library.find(library, query)
    if found:
        return found
    text = (query or "").strip().upper()
    if re.match(r"^[A-Z0-9_]+/[A-Z0-9_]+$", text):
        return text
    near = _near(library, text)
    raise LoadError(
        f"no exercise {query!r} in the library; use its id, name or Garmin code"
        + (f". Close to it: {', '.join(near)}" if near else "")
    )


def _near(library: exercise_library.Library, text: str, most: int = 8) -> list[str]:
    """Library ids, then Garmin codes, whose name shares the most words with ``text``."""
    from vibesynergy.query.workouts import _load_catalog

    def split(name: str) -> set[str]:
        return {w for w in re.findall(r"[A-Z0-9]+", name.upper()) if len(w) > 2}

    words = split(text)
    names = [(key, exercise_library.normalize(name)) for name, key in library.names.items()]
    codes = [(f"{cat}/{name}", name) for cat, name in _load_catalog()[0] if name]
    scored = [
        (-len(words & split(name)), len(split(name)), at, key)
        for at, found in enumerate((names, codes))
        for key, name in found
    ]
    best = min((score for score, *_ in scored), default=0)
    if not best:
        return []
    return list(dict.fromkeys(key for score, _, _, key in sorted(scored) if score == best))[:most]


def suggest(
    method: Method,
    library: exercise_library.Library,
    known: History,
    exercise: str,
    reps: int | None = None,
    rir: float | None = None,
    lang: str = "en",
    hold: bool = False,
) -> dict[str, Any]:
    """The load for one exercise at ``reps`` with ``rir`` in reserve (the method's
    defaults when not given), by the method's order, with where it came from. ``hold``: not
    above the last weight (``Method.holds``)."""
    reps = reps or int(method.get("effort", "default_reps"))
    rir = method.get("effort", "target_rir") if rir is None else rir
    on = known.on
    out: dict[str, Any] = {
        "exercise": exercise,
        "name": _name(library, exercise, lang),
        "reps": reps,
        "target_rir": rir,
        "estimate": False,
        "too_heavy": False,
        "ask": None,
        "from": None,
    }
    target = method.percent(reps + rir) / 100
    own = known.newest(exercise)
    if own is not None:
        cut = _reduction(method, own, on)
        step = 1 if cut == 0 else 2
        source = own.basis if own.basis in BASES else ("recent" if step == 1 else "older")
        kg = None
        one_rm = _one_rm(method, own)
        if one_rm is not None and own.weight_kg is not None:
            kg = one_rm * target
            if own.basis != MAX:  # never far above the last weight, at any number of reps
                top = own.weight_kg
                if own.reps_known and not hold:
                    top = max(
                        top * (1 + method.get("progression", "max_increase_percent") / 100),
                        top + _step(method, library, exercise),  # one step stays possible
                    )
                kg = min(kg, top)
            kg *= 1 - cut
            kg = _round_down(method, library, exercise, kg, known.day or on)
            out["too_heavy"] = kg is None
        out.update(step=step, source=source, weight_kg=kg, reduced_percent=round(cut * 100))
        out["estimate"] = own.basis == ESTIMATE
        out["from"] = own.view()
        out["why"] = _why(out, own)
        return _tokens(out)
    entry = library.get(exercise) or {}
    reference = entry.get("reference")
    ref = known.newest(reference) if reference else None
    one_rm = _one_rm(method, ref) if ref is not None else None
    if ref is not None and one_rm is not None:
        cut = _reduction(method, ref, on)
        margin = method.get("related", "margin_percent") / 100
        kg = one_rm * float(entry["factor"]) * (1 - margin) * (1 - cut) * target
        kg = _round_down(method, library, exercise, kg, known.day or on)
        out["too_heavy"] = kg is None
        out.update(step=3, source="related", weight_kg=kg, estimate=True, factor=entry["factor"])
        out["from"] = ref.view()
        out["why"] = (
            f"estimate from {_name(library, str(reference), lang)} "
            f"({_lift(ref)} on {ref.display_day()}) "
            f"times {entry['factor']:g}, minus "
            f"{method.get('related', 'margin_percent'):g} %: start on the low side"
        )
        return _tokens(out)
    out.update(step=4, source="basic", weight_kg=None, ask=ASK)
    out["why"] = "no usable history: " + method.text("basic", lang)
    out["basic"] = method.text("basic", lang)
    out["test"] = {
        "reps": int(method.get("test", "target_reps")),
        "rir": method.get("test", "target_rir"),
        "max_sets": int(method.get("test", "max_sets")),
        "rest_s": int(method.get("test", "rest_s")),
        "text": method.text("test", lang),
        "tokens": (
            f"sets={int(method.get('test', 'max_sets'))} "
            f"reps={int(method.get('test', 'target_reps'))} "
            f"rest={int(method.get('test', 'rest_s'))}s weight=bw src=test"
        ),
    }
    return _tokens(out)


def _lift(rec: Record) -> str:
    return f"{rec.display_load()} x {rec.reps}" if rec.reps_known else rec.display_load()


def _why(out: dict[str, Any], rec: Record) -> str:
    felt = f"RIR {rec.rir:g}" if rec.effort_known else f"RIR {rec.rir:g} assumed (no RPE)"
    what = {
        "session": "last session",
        "baseline": "baseline",
        "test": "initial test",
        MAX: "max",
        ESTIMATE: "estimate",
    }[rec.basis]
    if rec.basis == MAX:
        return f"max {rec.display_day()}: {rec.display_load()}, the weight follows from it"
    if rec.basis == ESTIMATE and rec.note:
        return f"estimate {rec.display_day()}: {rec.note}"
    text = f"{what} {rec.display_day()}: {_lift(rec)} at {felt}"
    if not rec.reps_known:
        text += " (the reps are not known, so not above that weight)"
    if out.get("reduced_percent"):
        text += f", minus {out['reduced_percent']} % for the weeks without it"
    return text


def _tokens(out: dict[str, Any]) -> dict[str, Any]:
    out["weight"] = _token(out.get("weight_kg"))
    out["tokens"] = f"weight={out['weight']} src={out['source']}"
    if out.get("too_heavy"):
        out["why"] += "; the lightest weight the athlete has is too heavy, so without weight"
    return out


# --- the plan check ------------------------------------------------------------------------


def is_loaded(
    library: exercise_library.Library, step: Any, method: Method, known: History | None = None
) -> bool:
    """Whether a block's exercise line takes an external weight: the library or the method says
    so, the Garmin exercise names a barbell, dumbbell or kettlebell, the line gives a weight, or
    the athlete did it with a weight last time (unless the line says ``weight=bw``)."""
    from vibesynergy.query import garmin_strength

    if step.kind != "exercise" or not step.name:
        return False
    key = _key(library, step.category, step.name)
    if (
        (library.get(key) or {}).get("loaded")
        or f"{step.category}/{step.name}" in method.loaded_codes()
        or garmin_strength._kit_of_name(step.name)
        or step.weight is not None
    ):
        return True
    last = known.newest(key) if known is not None and not step.bodyweight else None
    return last is not None and last.weight_kg is not None


class Situation:
    """What the plan and the athlete's limits say about a day, each read once."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._limits: list[dict[str, Any]] | None = None
        self._kinds: dict[date, str | None] | None = None

    def week_kind(self, on: date) -> str | None:
        from vibesynergy.query import plan_model
        from vibesynergy.store.schema import plan_week

        if self._kinds is None:
            plan_id = plan_model.current_plan_id(self.engine)
            with self.engine.connect() as conn:
                rows = conn.execute(
                    select(plan_week.c.monday, plan_week.c.kind).where(
                        plan_week.c.plan_id == plan_id
                    )
                ).all()
            self._kinds = {r.monday: r.kind for r in rows}
        return self._kinds.get(on - timedelta(days=on.weekday()))

    def limits(self, library: exercise_library.Library, exercise: str, on: date) -> list[str]:
        """The athlete's own words of each limit in force that names this exercise."""
        from vibesynergy.query import limits

        if self._limits is None:
            self._limits = limits.active_rows(self.engine)
        entry = library.get(exercise) or {}
        shapes = [
            {"code": code, "label": entry.get("name") or ""}
            for code in entry.get("garmin") or [exercise]
        ]
        return [
            rule["text"]
            for rule in limits.exercise_rules(self._limits, on)
            if any(limits._decisions(shape, [rule]) for shape in shapes)
        ]


class Checker:
    """The ``strength_load`` plan check, with the method, library and history read once
    per run (one history per planned day)."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._method: Method | None = None
        self._library: exercise_library.Library | None = None
        self._known: dict[date, History] = {}
        self.situation = Situation(engine)

    def ready(self, on: date) -> tuple[Method, exercise_library.Library, History]:
        if self._method is None:
            self._method = load(self.engine)
            self._library = exercise_library.load(self.engine)
        assert self._library is not None
        if on not in self._known:
            self._known[on] = history(self.engine, on, self._library, self._method)
        return self._method, self._library, self._known[on]

    def decide(self, exercise: str, reps: int, on: date) -> dict[str, Any]:
        """The load for one planned line on a day of the plan."""
        method, library, known = self.ready(on)
        limited = self.situation.limits(library, exercise, on)
        hold = method.holds(self.situation.week_kind(on), bool(limited))
        return suggest(method, library, known, exercise, reps, hold=hold)

    def check_block(self, block_text: str, on: date) -> list[dict[str, Any]]:
        """Per loaded exercise line without a load decision VibeSynergy can back: the
        exercise, the problem and the suggestion."""
        from vibesynergy.query import garmin_strength

        try:
            block = garmin_strength.parse_block(block_text)
        except garmin_strength.BlockError:
            return []
        if block is None:
            return []
        method, library, known = self.ready(on)
        out: list[dict[str, Any]] = []
        for step in block.steps:
            if not step.reps or not is_loaded(library, step, method, known):
                continue
            exercise = _key(library, step.category, step.name)
            found = self.decide(exercise, step.reps, on)
            backed = {found["source"], "basic", "test"}
            for rec in known.records.get(exercise, []):
                if rec.basis in BASES:
                    backed.add(rec.basis)
                else:
                    backed.add("recent" if _reduction(method, rec, on) == 0 else "older")
            if step.source is None or (step.weight is None and not step.bodyweight):
                problem = "missing"
            elif step.source not in backed:
                problem = "unfounded"
            else:
                continue
            out.append(
                {
                    "exercise": exercise,
                    "label": step.label or exercise,
                    "problem": problem,
                    "given": step.source,
                    "suggestion": found,
                }
            )
        return out


def message(item: dict[str, Any]) -> str:
    """The finding's text for the AI coach: what is missing and what to write."""
    found = item["suggestion"]
    head = (
        f"{item['label']}: no weight= or src="
        if item["problem"] == "missing"
        else f"{item['label']}: src={item['given']} has no history behind it"
    )
    if found["step"] == 4:
        return (
            f"{head}; there is no usable history, so ask the athlete for a working weight he "
            "knows (vibesynergy_strength_baseline_set) or plan the initial test "
            f"({found['test']['tokens']}); until then {found['tokens']}"
        )
    return f"{head}; suggested {found['tokens']} ({found['why']})"


# --- storing a baseline --------------------------------------------------------------------


def set_baseline(
    engine: Engine,
    exercise: str,
    *,
    weight_kg: float | None,
    reps: int,
    rpe: float | None = None,
    rir: float | None = None,
    lifted_on: date,
    basis: str = "baseline",
    note: str | None = None,
    author: str,
    today: date,
) -> dict[str, Any]:
    """Store a working weight the athlete gave, his max (basis ``max``: weight_kg is the 1RM,
    stored as one rep with none in reserve), his initial test result, or the AI coach's
    estimate (basis ``estimate``, with ``note`` saying why), and return it with the
    suggestion it now gives (at its own reps)."""
    from vibesynergy.store.schema import strength_baseline

    if basis not in BASES:
        raise LoadError(f"basis is one of {', '.join(BASES)}")
    if weight_kg is not None and (not _number(weight_kg) or not 0 < weight_kg <= 500):
        raise LoadError(
            "weight_kg is the weight in kg (above 0, at most 500), or null for bodyweight"
        )
    if basis == MAX:
        if weight_kg is None:
            raise LoadError("a max is a weight in kg")
        reps, rpe, rir = 1, None, 0.0
    if basis == ESTIMATE and not (note or "").strip():
        raise LoadError("an estimate needs a note: one line saying why this weight")
    if not isinstance(reps, int) or isinstance(reps, bool) or not 1 <= reps <= 30:
        raise LoadError("reps is a whole number from 1 to 30")
    if rpe is not None and rir is not None:
        raise LoadError("give rpe or rir, not both")
    if rpe is not None and not (_number(rpe) and 1 <= rpe <= 10):
        raise LoadError("rpe is from 1 to 10")
    if rir is not None and not (_number(rir) and rir <= 10):
        raise LoadError("rir is from 0 to 10")
    if lifted_on > today:
        raise LoadError("the date is in the future")
    method = load(engine)
    library = exercise_library.load(engine)
    key = resolve(library, exercise)
    reserve = method.rir(rpe) if rir is None else min(float(rir), method.get("effort", "max_rir"))
    with engine.begin() as conn:
        ident = conn.execute(
            strength_baseline.insert()
            .values(
                exercise=key,
                weight_kg=None if weight_kg is None else float(weight_kg),
                reps=reps,
                rir=reserve,
                basis=basis,
                lifted_on=lifted_on,
                note=(note or "").strip() or None,
                author=author,
                created_at=utc_now(),
            )
            .returning(strength_baseline.c.id)
        ).scalar_one()
    known = history(engine, max(today, lifted_on), library, method)
    return {
        "stored": {
            "id": ident,
            "exercise": key,
            "name": _name(library, key, "en"),
            "weight_kg": weight_kg,
            "reps": reps,
            "rir": reserve,
            "basis": basis,
            "lifted_on": lifted_on.isoformat(),
        },
        "suggestion": suggest(method, library, known, key, None if basis == MAX else reps),
    }


def loads(
    engine: Engine,
    on: date,
    *,
    exercise: str | None = None,
    reps: int | None = None,
    rir: float | None = None,
    block: str | None = None,
    lang: str = "en",
    test: bool = False,
) -> dict[str, Any]:
    """What ``vibesynergy_strength_loads`` returns: the suggested load per exercise with its
    source, for one exercise, for each loaded line of a ``[garmin]`` block, or for every
    loaded exercise of the library and every exercise with history."""
    from vibesynergy.query import garmin_strength

    method = load(engine)
    library = exercise_library.load(engine)
    known = history(engine, on, library, method)
    wanted: list[tuple[str, int | None]] = []
    skipped: list[str] = []
    if test:
        return {
            "date": on.isoformat(),
            "test_session": test_session(engine, lang),
            "method": {"article": SLUG, "source": method.source, "version": method.version},
            "problems": method.problems,
        }
    if exercise:
        key = resolve(library, exercise)
        if reps is None:  # the reps of the coming session that has it, else the method's
            weeks = timedelta(weeks=method.get("scope", "plan_weeks"))
            reps = _planned(engine, method, library, known, on, on + weeks).get(key)
        wanted.append((key, reps))
    elif block:
        try:
            parsed = garmin_strength.parse_block(block)
        except garmin_strength.BlockError as exc:
            raise LoadError(str(exc)) from exc
        if parsed is None:
            raise LoadError("the text has no [garmin] block")
        for step in parsed.steps:
            if step.reps and is_loaded(library, step, method, known):
                wanted.append((_key(library, step.category, step.name), step.reps))
            elif step.kind == "exercise":
                skipped.append(step.label or f"{step.category}/{step.name}")
    else:
        ids = [k for k, e in library.entries.items() if e.get("loaded")]
        ids += [k for k in known.records if k not in ids]
        wanted = [(k, reps) for k in ids]
    situation = Situation(engine)
    found = []
    for key, wanted_reps in wanted:
        limited = situation.limits(library, key, on)
        hold = method.holds(situation.week_kind(on), bool(limited))
        item = suggest(method, library, known, key, wanted_reps, rir, lang, hold)
        found.append({**item, "hold": hold, "limits": limited})
    return {
        "date": on.isoformat(),
        "loads": found,
        **({"without_load": skipped} if skipped else {}),
        "method": {"article": SLUG, "source": method.source, "version": method.version},
        "problems": method.problems,
    }


# --- starting weights (the portal card) ---------------------------------------------------


def _planned(
    engine: Engine,
    method: Method,
    library: exercise_library.Library,
    known: History,
    start: date,
    end: date,
) -> dict[str, int | None]:
    """The loaded exercises of the current plan's planned strength sessions from ``start`` to
    ``end``, each with the reps of its first line."""
    from vibesynergy.query import garmin_strength, plan_model
    from vibesynergy.store.schema import plan_session

    plan_id = plan_model.current_plan_id(engine)
    if plan_id is None:
        return {}
    with engine.connect() as conn:
        rows = conn.execute(
            select(plan_session.c.workout)
            .where(
                plan_session.c.plan_id == plan_id,
                plan_session.c.date.between(start, end),
                plan_session.c.status == "planned",
            )
            .order_by(plan_session.c.date, plan_session.c.id)
        ).all()
    out: dict[str, int | None] = {}
    for (workout,) in rows:
        text = (workout or {}).get("garmin_block") or ""
        try:
            block = garmin_strength.parse_block(text) if text else None
        except garmin_strength.BlockError:
            continue
        for step in block.steps if block else []:
            if is_loaded(library, step, method, known):
                out.setdefault(_key(library, step.category, step.name), step.reps)
    return out


def scope(
    engine: Engine,
    method: Method,
    library: exercise_library.Library,
    known: History,
    today: date,
) -> dict[str, int | None]:
    """The exercises the card lists, with the planned reps where a session has them: loaded
    exercises in the planned sessions of the next ``plan_weeks`` or lifted (with a weight, or
    entered by the athlete) in the last ``done_weeks``. Never a bodyweight-only, stretch or
    mobility exercise."""
    end = today + timedelta(weeks=method.get("scope", "plan_weeks"))
    found = _planned(engine, method, library, known, today, end)
    since = today - timedelta(weeks=method.get("scope", "done_weeks"))
    for key, records in known.records.items():
        recent = [r for r in records if r.day >= since]
        if any(r.weight_kg is not None for r in recent) or (
            recent and (library.get(key) or {}).get("loaded")
        ):
            found.setdefault(key, None)
    return found


def max_of(
    method: Method, library: exercise_library.Library, known: History, exercise: str
) -> dict[str, Any] | None:
    """The exercise's max (1RM) and where it comes from, best first: ``max`` (the athlete
    gave it), ``test`` (the initial test set, converted), ``estimate`` (the newest set, else a
    related exercise); None when nothing allows one (the basic level)."""
    records = known.records.get(exercise) or []
    given = [r for r in records if r.basis in (MAX, "test")]
    if given:
        rec = given[-1]
        kg = rec.weight_kg if rec.basis == MAX else _one_rm(method, rec)
        source = rec.basis
    else:
        rec = known.newest(exercise)
        kg = _one_rm(method, rec) if rec is not None else None
        source = ESTIMATE
        if rec is None or kg is None:
            entry = library.get(exercise) or {}
            ref = known.newest(str(entry.get("reference") or ""))
            kg = _one_rm(method, ref) if ref is not None else None
            if ref is None or kg is None:
                return None
            kg *= float(entry["factor"]) * (1 - method.get("related", "margin_percent") / 100)
            kg *= 1 - _reduction(method, ref, known.on)
            rec = ref
    if kg is None:
        return None
    step = method.get("progression", "round_kg") or 0.5
    shown = kg if source == MAX else round(kg / step) * step
    return {"kg": round(shown, 1), "source": source, "date": rec.day.isoformat()}


def _row(
    method: Method,
    library: exercise_library.Library,
    known: History,
    key: str,
    reps: int | None,
    lang: str,
) -> dict[str, Any]:
    found = suggest(method, library, known, key, reps, None, lang)
    source = found["source"]
    origin = found.get("from") or {}
    history_rows = sorted(
        known.records.get(key, []), key=lambda r: (r.day, r.basis != SESSION), reverse=True
    )
    return {
        "id": key,
        "name": found["name"],
        "weight_kg": found["weight_kg"],
        "reps": found["reps"],
        "source": source,
        "waiting": source in WAITING,
        "too_heavy": bool(found.get("too_heavy")),  # the athlete's lightest weight (#256)
        "estimate": bool(found["estimate"]),
        "ask": found["ask"],
        "from_exercise": (
            _name(library, origin["exercise"], lang)
            if origin and origin["exercise"] != key
            else None
        ),
        "from_date": origin.get("date"),
        "note": origin.get("note") if source == ESTIMATE else None,
        "max": max_of(method, library, known, key),
        "history": [r.view() for r in history_rows[:8]],
    }


def test_session(engine: Engine | None, lang: str = "en") -> dict[str, Any]:
    """The initial test as a session: the knowledge base's exercises (``[test]``), each with
    ramping sets of ``target_reps`` up to the set with ``target_rir`` in reserve, as a
    ``[garmin]`` block. The max follows from that set with the ``percent_1rm`` table."""
    method = load(engine)
    library = exercise_library.load(engine)
    sets, reps, rest = (
        int(method.get("test", "max_sets")),
        int(method.get("test", "target_reps")),
        int(method.get("test", "rest_s")),
    )
    items: list[dict[str, Any]] = []
    for key in method.test_exercises():
        entry = library.get(key)
        codes = (entry or {}).get("garmin") or []
        if not entry or not codes:
            continue
        name = _name(library, key, lang)
        items.append(
            {
                "id": key,
                "name": name,
                "garmin": codes[0],
                "line": (
                    f'{codes[0]} sets={sets} reps={reps} rest={rest}s weight=bw src=test "{name}"'
                ),
            }
        )
    block = "[garmin]\n" + "\n".join(i["line"] for i in items) if items else None
    return {
        "text": method.text("test", lang),
        "reps": reps,
        "rir": method.get("test", "target_rir"),
        "max_sets": sets,
        "rest_s": rest,
        "exercises": items,
        "block": block,
    }


def baselines(engine: Engine, lang: str = "en", on: date | None = None) -> dict[str, Any]:
    """What Starting weights shows: one row per loaded exercise in the coming sessions or done
    lately (``scope``), each with a weight, its source, the max and whether it still waits for
    the athlete (an estimate, or nothing yet). Rows that wait come first."""
    method = load(engine)
    library = exercise_library.load(engine)
    day = on or user_today()
    known = history(engine, day + timedelta(days=1), library, method)
    wanted = scope(engine, method, library, known, day)
    rows = [_row(method, library, known, key, reps, lang) for key, reps in wanted.items()]
    rows.sort(key=lambda r: (not r["waiting"], r["name"].lower()))
    return {
        "date": day.isoformat(),
        "basic": method.text("basic", lang),
        "waiting": sum(1 for r in rows if r["waiting"]),
        "exercises": rows,
        "test": test_session(engine, lang),
        "problems": method.problems,
    }


def confirm(engine: Engine, exercise: str, *, author: str, today: date) -> dict[str, Any]:
    """One tap on "looks right": the weight the row shows becomes the athlete's own entry."""
    method = load(engine)
    library = exercise_library.load(engine)
    key = resolve(library, exercise)
    known = history(engine, today + timedelta(days=1), library, method)
    reps = scope(engine, method, library, known, today).get(key)
    found = suggest(method, library, known, key, reps)
    if found["weight_kg"] is None:
        raise LoadError("there is no weight to confirm yet: enter a weight or do the test")
    return set_baseline(
        engine,
        key,
        weight_kg=found["weight_kg"],
        reps=found["reps"],
        rir=found["target_rir"],
        lifted_on=today,
        author=author,
        today=today,
    )
