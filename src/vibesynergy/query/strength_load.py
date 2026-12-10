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

History is the athlete's own: the sets of his synced Garmin strength sessions (weight and
reps per set, ``activity.extra.exercise_loads``, with the session's RPE) and the baselines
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

from sqlalchemy import select
from sqlalchemy.engine import Engine

from vibesynergy.core.timeutil import utc_now
from vibesynergy.query import exercise_library

SLUG = "strength-load-method"
CODE = "strength_load"  # the plan check's finding (plan_lint)
BASES = ("baseline", "test")  # what the athlete can store
SESSION = "session"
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
}
_TABLES = ("effort.rpe_to_rir", "percent_1rm")
_TEXTS = ("basic", "test")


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
    if (data.get("basic") or {}).get("weight") != "bw":
        problems.append('basic.weight must be "bw"')
    return (None if problems else data), problems


@dataclass
class Method:
    values: dict[str, Any]
    source: str  # knowledge_base | seed
    version: int | None = None
    problems: list[str] = field(default_factory=list)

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

    def text(self, table: str, lang: str = "en") -> str:
        return self.values[table]["text"][lang if lang in ("nl", "en") else "en"]


def _seed_body() -> str | None:
    from vibesynergy.query import kb_seeds

    try:
        return next((s.body_md for s in kb_seeds.load() if s.slug == SLUG), None)
    except kb_seeds.SeedError:
        return None


def load(engine: Engine | None) -> Method:
    """The method in use: the install's article when it reads, else its seed."""
    problems: list[str] = []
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
            if values is not None:
                return Method(values, "knowledge_base", row["version"])
    values, seed_problems = parse(_seed_body())
    if values is None:
        raise LoadError(f"the {SLUG} seed does not read: {'; '.join(seed_problems)}")
    return Method(values, "seed", None, [f"{SLUG}: {p}" for p in problems])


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

    def view(self) -> dict[str, Any]:
        return {
            "exercise": self.exercise,
            "date": self.day.isoformat(),
            "weight_kg": self.weight_kg,
            "reps": self.reps,
            "rir": round(self.rir, 1),
            "basis": self.basis,
            "effort_known": self.effort_known,
            "ref": self.ref,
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
            )
        ).all()
        rows = [r for r in rows if (r.extra or {}).get("exercise_loads")]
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
    out: list[Record] = []
    for row in rows:
        ref = f"garmin:{row.source_id}"
        rpe = own.get(ref) or garmin_rpe((row.extra or {}).get("rpe"))
        rir = method.rir(rpe)
        best: dict[str, Record] = {}
        for item in row.extra["exercise_loads"]:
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
        out += best.values()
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
            )
            for r in rows
        ]


@dataclass
class History:
    """Everything known before a day, newest last per exercise."""

    on: date
    records: dict[str, list[Record]] = field(default_factory=dict)

    def newest(self, exercise: str) -> Record | None:
        found = self.records.get(exercise) or []
        return found[-1] if found else None


def history(engine: Engine, on: date, library: exercise_library.Library, method: Method) -> History:
    """The athlete's lifts before ``on`` within the method's ``history_weeks`` (stored
    baselines on ``on`` itself count: he gave them for this day)."""
    start = on - timedelta(weeks=method.get("windows", "history_weeks"))
    found = _sessions(engine, library, method, start, on) + [
        r for r in _baselines(engine, on) if r.day >= start
    ]
    found.sort(key=lambda r: (r.day, r.basis != SESSION))
    out = History(on)
    for rec in found:
        out.records.setdefault(rec.exercise, []).append(rec)
    return out


# --- the decision --------------------------------------------------------------------------


def _round_down(method: Method, kg: float) -> float:
    step = method.get("progression", "round_kg") or 0.5
    return max(step, math.floor(kg / step + 1e-9) * step)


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
    raise LoadError(f"no exercise {query!r} in the library; use its id, name or Garmin code")


def suggest(
    method: Method,
    library: exercise_library.Library,
    known: History,
    exercise: str,
    reps: int | None = None,
    rir: float | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    """The load for one exercise at ``reps`` with ``rir`` in reserve (the method's
    defaults when not given), by the method's order, with where it came from."""
    reps = reps or int(method.get("effort", "default_reps"))
    rir = method.get("effort", "target_rir") if rir is None else rir
    on = known.on
    out: dict[str, Any] = {
        "exercise": exercise,
        "name": _name(library, exercise, lang),
        "reps": reps,
        "target_rir": rir,
        "estimate": False,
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
            kg = one_rm * target * (1 - cut)
            if reps >= own.reps:  # progression: at as many reps, never far above the last
                kg = min(
                    kg,
                    own.weight_kg * (1 + method.get("progression", "max_increase_percent") / 100),
                )
            kg = _round_down(method, kg)
        out.update(step=step, source=source, weight_kg=kg, reduced_percent=round(cut * 100))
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
        kg = _round_down(
            method, one_rm * float(entry["factor"]) * (1 - margin) * (1 - cut) * target
        )
        out.update(step=3, source="related", weight_kg=kg, estimate=True, factor=entry["factor"])
        out["from"] = ref.view()
        out["why"] = (
            f"estimate from {_name(library, str(reference), lang)} "
            f"({ref.weight_kg:g} kg x {ref.reps} on {ref.day.isoformat()}) "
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


def _why(out: dict[str, Any], rec: Record) -> str:
    felt = f"RIR {rec.rir:g}" if rec.effort_known else f"RIR {rec.rir:g} assumed (no RPE)"
    what = {"session": "last session", "baseline": "baseline", "test": "initial test"}[rec.basis]
    load = f"{rec.weight_kg:g} kg" if rec.weight_kg is not None else "bodyweight"
    text = f"{what} {rec.day.isoformat()}: {load} x {rec.reps} at {felt}"
    if out.get("reduced_percent"):
        text += f", minus {out['reduced_percent']} % for the weeks without it"
    return text


def _tokens(out: dict[str, Any]) -> dict[str, Any]:
    out["weight"] = _token(out.get("weight_kg"))
    out["tokens"] = f"weight={out['weight']} src={out['source']}"
    return out


# --- the plan check ------------------------------------------------------------------------


def is_loaded(library: exercise_library.Library, step: Any) -> bool:
    """Whether a block's exercise line takes an external weight: the library says so, the
    Garmin exercise names a barbell, dumbbell or kettlebell, or the line gives a weight."""
    from vibesynergy.query import garmin_strength

    if step.kind != "exercise" or not step.name:
        return False
    entry = library.get(_key(library, step.category, step.name)) or {}
    return bool(
        entry.get("loaded") or garmin_strength._kit_of_name(step.name) or step.weight is not None
    )


class Checker:
    """The ``strength_load`` plan check, with the method, library and history read once
    per run (one history per planned day)."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._method: Method | None = None
        self._library: exercise_library.Library | None = None
        self._known: dict[date, History] = {}

    def _ready(self, on: date) -> tuple[Method, exercise_library.Library, History]:
        if self._method is None:
            self._method = load(self.engine)
            self._library = exercise_library.load(self.engine)
        assert self._library is not None
        if on not in self._known:
            self._known[on] = history(self.engine, on, self._library, self._method)
        return self._method, self._library, self._known[on]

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
        method, library, known = self._ready(on)
        out: list[dict[str, Any]] = []
        for step in block.steps:
            if not step.reps or not is_loaded(library, step):
                continue
            exercise = _key(library, step.category, step.name)
            found = suggest(method, library, known, exercise, step.reps)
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
    """Store a working weight the athlete gave, or his initial test result, and return it
    with the suggestion it now gives (at its own reps)."""
    from vibesynergy.store.schema import strength_baseline

    if basis not in BASES:
        raise LoadError(f"basis is one of {', '.join(BASES)}")
    if weight_kg is not None and (not _number(weight_kg) or not 0 < weight_kg <= 500):
        raise LoadError(
            "weight_kg is the weight in kg (above 0, at most 500), or null for bodyweight"
        )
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
        "suggestion": suggest(method, library, known, key, reps),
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
) -> dict[str, Any]:
    """What ``vibesynergy_strength_loads`` returns: the suggested load per exercise with its
    source, for one exercise, for each loaded line of a ``[garmin]`` block, or for every
    loaded exercise of the library and every exercise with history."""
    from vibesynergy.query import garmin_strength

    method = load(engine)
    library = exercise_library.load(engine)
    known = history(engine, on, library, method)
    wanted: list[tuple[str, int | None]] = []
    if exercise:
        wanted.append((resolve(library, exercise), reps))
    elif block:
        try:
            parsed = garmin_strength.parse_block(block)
        except garmin_strength.BlockError as exc:
            raise LoadError(str(exc)) from exc
        if parsed is None:
            raise LoadError("the text has no [garmin] block")
        for step in parsed.steps:
            if step.reps and is_loaded(library, step):
                wanted.append((_key(library, step.category, step.name), step.reps))
    else:
        ids = [k for k, e in library.entries.items() if e.get("loaded")]
        ids += [k for k in known.records if k not in ids]
        wanted = [(k, reps) for k in ids]
    return {
        "date": on.isoformat(),
        "loads": [suggest(method, library, known, k, r, rir, lang) for k, r in wanted],
        "method": {"article": SLUG, "source": method.source, "version": method.version},
        "problems": method.problems,
    }


def baselines(engine: Engine, lang: str = "en", on: date | None = None) -> dict[str, Any]:
    """What the portal's working-weight form shows: every library exercise (the loaded ones
    first) with the stored baselines newest first and the current suggestion where there is
    one (a loaded exercise, or any with history), and the method's text for no history."""
    from vibesynergy.store.schema import strength_baseline as sb

    method = load(engine)
    library = exercise_library.load(engine)
    day = on or date.today()
    known = history(engine, day, library, method)
    ids = list(library.entries)
    ids.sort(key=lambda k: (not library.entries[k].get("loaded"), _name(library, k, lang).lower()))
    with engine.connect() as conn:
        rows = conn.execute(select(sb).order_by(sb.c.lifted_on.desc(), sb.c.id.desc())).mappings()
        stored: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            stored.setdefault(r["exercise"], []).append(
                {
                    "id": r["id"],
                    "weight_kg": r["weight_kg"],
                    "reps": r["reps"],
                    "rir": r["rir"],
                    "basis": r["basis"],
                    "lifted_on": r["lifted_on"].isoformat(),
                    "note": r["note"],
                }
            )
    out = []
    for key in ids:
        entry = library.entries[key]
        loaded = bool(entry.get("loaded"))
        sug = None
        if loaded or known.newest(key) is not None:
            full = suggest(method, library, known, key, None, None, lang)
            sug = {
                k: full.get(k)
                for k in ("source", "step", "weight_kg", "weight", "reps", "estimate", "ask")
            }
            sug["from_date"] = (full.get("from") or {}).get("date")
        out.append(
            {
                "id": key,
                "name": _name(library, key, lang),
                "loaded": loaded,
                "suggestion": sug,
                "entries": stored.get(key, []),
            }
        )
    for key in stored.keys() - set(ids):  # an exercise the library no longer lists
        out.append(
            {"id": key, "name": key, "loaded": True, "suggestion": None, "entries": stored[key]}
        )
    return {
        "date": day.isoformat(),
        "basic": method.text("basic", lang),
        "exercises": out,
        "problems": method.problems,
    }
